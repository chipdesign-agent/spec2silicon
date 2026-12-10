"""独立增强变异契约；公开结果不含变换真值或私有原始诊断。"""
from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.workflow_contracts import DesignId, FrozenModel, Identifier, Sha256, content_digest, stable_digest

MutationClass = Literal[
    "acceptance", "data_path", "boundary", "reset", "timing", "output_hold",
    "configuration_hold", "concurrency",
]
MUTATION_CLASSES: tuple[MutationClass, ...] = (
    "acceptance", "data_path", "boundary", "reset", "timing", "output_hold",
    "configuration_hold", "concurrency",
)
MutationVerdict = Literal["KILLED", "SURVIVED", "INVALID", "TIMEOUT", "BLOCKED"]


class MutationPolicy(FrozenModel):
    mode: Literal["report-only", "required"] = "report-only"
    minimum_score: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)

    @model_validator(mode="after")
    def explicit_threshold(self) -> Self:
        if self.mode == "required" and self.minimum_score is None:
            raise ValueError("required 变异政策必须显式配置阈值，不使用旧 campaign 的基线")
        return self


class MutationTransform(FrozenModel):
    """仅供服务端登记和私有归档，不作为 HTTP 或 LLM 的输入/输出。"""

    id: Identifier
    category: MutationClass
    scene: Identifier
    path: str
    before: str = Field(min_length=1)
    after: str = Field(min_length=1)
    precondition_checksum: Sha256

    @model_validator(mode="after")
    def exact_precondition(self) -> Self:
        from app.models.rtl_bundle import logical_path

        logical_path(self.path)
        if not self.path.endswith((".sv", ".v")) or self.before == self.after:
            raise ValueError("变换只允许精确修改登记 source")
        if content_digest(self.before.encode("utf-8")) != self.precondition_checksum:
            raise ValueError("变换前置片段 checksum 不匹配")
        return self

    @staticmethod
    def _as_written(fragment: str, text: str) -> str:
        """登记片段按 LF 书写；检出为 CRLF 时同步成该文本的换行风格。"""
        return fragment.replace("\n", "\r\n") if "\r\n" in text else fragment.replace("\r\n", "\n")

    def apply(self, text: str) -> str:
        before = self._as_written(self.before, text)
        if text.count(before) != 1:
            raise ValueError("变换前置片段缺失或不唯一，禁止模糊替换")
        return text.replace(before, self._as_written(self.after, text), 1)


class MutationPlan(FrozenModel):
    schema_version: Literal[1] = 1
    design: DesignId
    verification_package: Literal["enhanced-v1"] = "enhanced-v1"
    parameters: dict[str, int]
    transforms: tuple[MutationTransform, ...] = Field(min_length=8, max_length=8)

    @model_validator(mode="after")
    def fixed_inventory(self) -> Self:
        from app.verification.packages.catalog import select_parameters

        if self.parameters != select_parameters(self.design, "enhanced-v1", self.parameters):
            raise ValueError("变异计划参数不是规范化的登记配置")
        if tuple(item.category for item in self.transforms) != MUTATION_CLASSES:
            raise ValueError("每个设计必须保留八类有序变换")
        if len({item.id for item in self.transforms}) != 8:
            raise ValueError("变换 ID 不得重复")
        return self

    @property
    def digest(self) -> str:
        return stable_digest(self.model_dump(mode="json"))


class MutationSuiteResult(FrozenModel):
    """私有逐 suite 记录，真实 XML/配置与全部失败产物均留存。"""

    suite: Identifier
    visibility: Literal["visible", "hidden"]
    expected_tests: int = Field(ge=1, strict=True)
    verdict: MutationVerdict
    reason_code: Identifier | None = None
    tests: int | None = Field(default=None, ge=0, strict=True)
    failures: int | None = Field(default=None, ge=0, strict=True)
    skipped: int | None = Field(default=None, ge=0, strict=True)
    exit_code: int | None = None
    timed_out: bool = False
    bundle_digest: Sha256
    verification_digest: Sha256
    results_xml: ArtifactRef | None = None
    execution: ArtifactRef | None = None
    configuration: ArtifactRef | None = None
    artifacts: tuple[ArtifactRef, ...] = ()

    @model_validator(mode="after")
    def native_evidence(self) -> Self:
        if self.verdict in {"KILLED", "SURVIVED"}:
            if (self.results_xml is None or self.execution is None or self.configuration is None
                    or self.results_xml.kind != ArtifactKind.RESULTS_XML
                    or self.execution.kind != ArtifactKind.REPORT or self.configuration.kind != ArtifactKind.REPORT
                    or self.tests != self.expected_tests or self.failures is None or self.skipped != 0
                    or self.timed_out):
                raise ValueError("可判读分类必须有完整原生 XML/执行/配置及登记计数")
            if not 0 <= self.failures <= self.tests:
                raise ValueError("XML failure 计数越界")
            if self.verdict == "KILLED" and (self.failures == 0 or self.exit_code not in {0, 1, 2}):
                raise ValueError("KILLED 只能来自真实测试 failure，异常进程退出不算检出")
            if self.verdict == "SURVIVED" and (self.failures != 0 or self.exit_code != 0):
                raise ValueError("SURVIVED 必须全部测试真实通过")
        return self


def classify_suites(suites: tuple[MutationSuiteResult, ...]) -> MutationVerdict:
    """任何无法判读项都优先保留，不能以另一个 suite 的 failure 掩盖。"""
    if not suites:
        return "BLOCKED"
    for status in ("BLOCKED", "TIMEOUT", "INVALID"):
        if any(item.verdict == status for item in suites):
            return status
    return "KILLED" if any(item.verdict == "KILLED" for item in suites) else "SURVIVED"


class MutationControl(FrozenModel):
    status: Literal["PASSED", "BLOCKED"]
    golden_digest: Sha256 | None = None
    expected_suites: int = Field(ge=1, strict=True)
    completed_suites: int = Field(ge=0, strict=True)
    evidence_digest: Sha256
    reason_code: Identifier | None = None

    @model_validator(mode="after")
    def all_controls(self) -> Self:
        if self.completed_suites > self.expected_suites:
            raise ValueError("控制 suite 计数越界")
        if self.status == "PASSED" and (self.golden_digest is None or self.completed_suites != self.expected_suites):
            raise ValueError("控制成功必须包含该配置全部公开和隐藏 suite")
        return self


class MutationEntry(FrozenModel):
    id: Identifier
    category: MutationClass
    scene: Identifier
    verdict: MutationVerdict
    candidate_digest: Sha256 | None = None
    evidence_digest: Sha256
    reason_code: Identifier | None = None

    @model_validator(mode="after")
    def readable_candidate(self) -> Self:
        if self.verdict in {"KILLED", "SURVIVED"} and self.candidate_digest is None:
            raise ValueError("可判读变异必须绑定实际候选工程")
        return self


class MutationEvidence(FrozenModel):
    kind: Literal["mutation"] = "mutation"
    schema_version: Literal[1] = 1
    design: DesignId
    verification_package: Literal["enhanced-v1"] = "enhanced-v1"
    parameters: dict[str, int]
    bundle_digest: Sha256
    specification_digest: Sha256
    verification_digest: Sha256
    environment_digest: Sha256
    environment_known: bool = False
    plan_digest: Sha256
    policy: MutationPolicy
    control: MutationControl
    entries: tuple[MutationEntry, ...] = Field(min_length=8, max_length=8)
    quality_status: Literal["unknown", "evaluated"]
    quality_passed: bool | None = None
    report: ArtifactRef
    simulation_pass: Literal[False] = False

    @property
    def total(self) -> int:
        return 8

    @property
    def readable(self) -> int:
        return sum(item.verdict in {"KILLED", "SURVIVED"} for item in self.entries)

    @property
    def killed(self) -> int:
        return sum(item.verdict == "KILLED" for item in self.entries)

    @property
    def score(self) -> float | None:
        return 100.0 * self.killed / self.total if self.quality_status == "evaluated" else None

    @property
    def gate_passed(self) -> bool:
        complete = self.control.status == "PASSED" and self.quality_status == "evaluated"
        return complete and (self.policy.mode != "required" or self.quality_passed is True)

    @model_validator(mode="after")
    def fixed_denominator(self) -> Self:
        if (
            tuple(item.category for item in self.entries) != MUTATION_CLASSES
            or len({item.id for item in self.entries}) != 8
        ):
            raise ValueError("报告不得删除变异或改变八类固定分母")
        complete = self.control.status == "PASSED" and self.readable == self.total
        if (self.quality_status == "evaluated") != complete:
            raise ValueError("不完整 campaign 的质量只能为 unknown")
        if self.control.status != "PASSED" and any(item.verdict != "BLOCKED" for item in self.entries):
            raise ValueError("Golden 控制未通过时全部八条必须 BLOCKED")
        expected = (self.killed * 100.0 / self.total >= self.policy.minimum_score
                    if complete and self.policy.minimum_score is not None else None)
        if self.quality_passed != expected:
            raise ValueError("质量结论必须按全部登记变异和显式阈值计算")
        if self.report.kind != ArtifactKind.REPORT:
            raise ValueError("公开变异证据必须引用脱敏报告")
        return self
