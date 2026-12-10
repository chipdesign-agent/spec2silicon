"""工具探测与仿真结果模型。

两条红线的模型级保障：

* 红线 2：工具可用性只能是 :class:`~app.models.enums.ToolStatus` 的显式取值，
  ``OK`` 必须带真实可执行路径与版本字符串。
* 红线 1：仿真结论只能由 ``results.xml`` 的 tests/failures 计数推导，
  且 ``verdict`` 与计数不一致时模型直接拒收（无法伪造 PASS）。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, ToolStatus, Verdict
from app.models.rtl_bundle import logical_path

_VERSION_RE = re.compile(r"\d+\.\d+(?:\.\d+)?")

SimulatorName = Literal[
    "verilator", "icarus", "questa", "vcs", "xcelium", "sby", "yosys", "openroad"
]


class ToolProbe(BaseModel):
    """一次工具探测的真实结果。

    ``version`` 保存**工具自己打印的版本串**（如 Verilator 的 ``5.050``），不做
    ``x.y.z`` 归一化：归一化只用于比较（:class:`VersionParts`），写进报告里的必须是原始串。
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool: str = Field(min_length=1)
    status: ToolStatus
    executable: str | None = None
    version: str | None = None
    raw_output: str = ""
    detail: str = ""
    probed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.status is ToolStatus.OK:
            if not self.executable:
                raise ValueError("status=OK 时必须提供 executable 路径")
            if not self.version:
                raise ValueError("status=OK 时必须提供真实版本字符串")
        elif self.status is ToolStatus.NOT_INSTALLED and self.executable:
            raise ValueError("status=NOT_INSTALLED 时不应有 executable")
        return self

    @property
    def usable(self) -> bool:
        return self.status is ToolStatus.OK

    @property
    def version_parts(self) -> VersionParts | None:
        """可比较的版本元组；不可解析时为 None（不影响原始 ``version`` 串）。"""
        return VersionParts.parse(self.version or "")


class VersionParts(BaseModel):
    """把版本串切成**仅用于比较**的元组（容错解析，不猜测）。

    工具版本串不做归一化：``5.050`` 原样保留在 :attr:`ToolProbe.version`，
    这里只负责把它变成可比较的 ``(5, 50, 0)``。
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    major: int = Field(ge=0)
    minor: int = Field(ge=0)
    patch: int = Field(default=0, ge=0)

    @classmethod
    def parse(cls, text: str) -> VersionParts | None:
        match = _VERSION_RE.search(text or "")
        if not match:
            return None
        parts = [int(part) for part in match.group(0).split(".")]
        while len(parts) < 3:
            parts.append(0)
        return cls(major=parts[0], minor=parts[1], patch=parts[2])

    def as_tuple(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def __lt__(self, other: VersionParts) -> bool:
        return self.as_tuple() < other.as_tuple()

    def __le__(self, other: VersionParts) -> bool:
        return self.as_tuple() <= other.as_tuple()

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


class EnvironmentReport(BaseModel):
    """一次环境探测汇总，写入 ``COMPAT.md`` 对应小节前的机器可读形态。"""

    model_config = ConfigDict(extra="forbid")

    host: str
    platform: str
    probes: list[ToolProbe]
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def status_of(self, tool: str) -> ToolProbe | None:
        for probe in self.probes:
            if probe.tool == tool:
                return probe
        return None

    @property
    def all_usable(self) -> bool:
        return bool(self.probes) and all(probe.usable for probe in self.probes)

    def markdown_table(self) -> str:
        rows = [
            "| 工具 | 状态 | 版本 | 可执行文件 |",
            "|---|---|---|---|",
        ]
        for probe in self.probes:
            rows.append(
                f"| {probe.tool} | {probe.status.value} | {probe.version or '-'} | "
                f"{probe.executable or '-'} |"
            )
        return "\n".join(rows)


class SimulationCounts(BaseModel):
    """results.xml 的计数三元组。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tests: int = Field(ge=0)
    failures: int = Field(ge=0)
    skipped: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if self.failures + self.skipped > self.tests:
            raise ValueError("failures + skipped 不能大于 tests（results.xml 自相矛盾）")
        return self


def derive_simulation_verdict(counts: SimulationCounts, expected_tests: int | None) -> Verdict:
    """红线 1 的唯一判定入口：只看 results.xml 计数，不看退出码。"""
    if expected_tests is not None and counts.tests != expected_tests:
        return Verdict.FAIL
    if counts.tests == 0 or counts.skipped > 0:
        return Verdict.UNKNOWN
    if counts.failures > 0:
        return Verdict.FAIL
    return Verdict.PASS


class SimulationSummary(BaseModel):
    """仿真结论。**只能在解析到真实 results.xml 后构造**。"""
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1)
    design: str = Field(min_length=1)
    simulator: SimulatorName
    counts: SimulationCounts
    results_xml: ArtifactRef
    log: ArtifactRef | None = None
    waveform: ArtifactRef | None = None
    seed: int | None = None
    duration_s: float = Field(default=0.0, ge=0.0)
    expected_tests: int | None = Field(default=None, ge=0)
    verdict: Verdict

    @model_validator(mode="after")
    def _verdict_matches_counts(self) -> Self:
        if self.results_xml.kind.value != "RESULTS_XML":
            raise ValueError("results_xml 必须是 RESULTS_XML 类型的 Artifact")
        derived = self.derive_verdict()
        if self.verdict is not derived:
            raise ValueError(
                f"verdict={self.verdict.value} 与 results.xml 计数不一致，"
                f"按红线 1 拒收（应为 {derived.value}）"
            )
        return self

    def derive_verdict(self) -> Verdict:
        return derive_simulation_verdict(self.counts, self.expected_tests)

    @property
    def passed(self) -> bool:
        return self.verdict is Verdict.PASS

    @classmethod
    def from_counts(
        cls,
        *,
        run_id: str,
        design: str,
        simulator: SimulatorName,
        results_xml: ArtifactRef,
        counts: SimulationCounts,
        expected_tests: int | None = None,
        log: ArtifactRef | None = None,
        waveform: ArtifactRef | None = None,
        seed: int | None = None,
        duration_s: float = 0.0,
    ) -> SimulationSummary:
        derived = derive_simulation_verdict(counts, expected_tests)
        return cls(
            run_id=run_id,
            design=design,
            simulator=simulator,
            counts=counts,
            results_xml=results_xml,
            log=log,
            waveform=waveform,
            seed=seed,
            duration_s=duration_s,
            expected_tests=expected_tests,
            verdict=derived,
        )


class SourceLocation(BaseModel):
    """工具原生诊断的位置映射；仅表示诊断位置，不表示仿真失败根因。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    tool: Literal["verilator"] = "verilator"
    path: str
    line: int = Field(ge=1, strict=True)
    column: int | None = Field(default=None, ge=1, strict=True)
    severity: Literal["error", "warning"]
    bundle_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    artifact: ArtifactRef
    evidence: ArtifactRef

    @model_validator(mode="after")
    def identity(self) -> Self:
        logical_path(self.path)
        if self.artifact.kind != ArtifactKind.RTL or self.evidence.kind != ArtifactKind.LOG:
            raise ValueError("诊断位置必须绑定RTL文件和原生日志")
        if self.artifact.run_id != self.evidence.run_id:
            raise ValueError("诊断位置和证据必须来自同一run")
        return self


class LintSummary(BaseModel):
    """Verilator lint 结论。

    **lint 不是仿真结论**：``clean`` 只说明“能过静态检查”，不得据此判定 PASS（红线 1）。
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1)
    design: str = Field(min_length=1)
    rtl: str = Field(min_length=1)
    exit_code: int
    timed_out: bool = False
    error_count: int = Field(default=0, ge=0)
    warning_count: int = Field(default=0, ge=0)
    log: ArtifactRef
    source_locations: tuple[SourceLocation, ...] = Field(default=(), max_length=64)

    @property
    def clean(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and self.error_count == 0
