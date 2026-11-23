"""功能覆盖证据解析；只解析真实 collector JSON，不从仿真 PASS 推算命中。"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, model_validator

from app.models.artifacts import ArtifactRef
from app.verification.packages.scenes import SceneManifest


class FunctionalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CaseEvidence(FunctionalModel):
    test: str
    completed: StrictBool
    events: StrictInt = Field(ge=0)


class EventEvidence(FunctionalModel):
    scene: str
    bin: str
    cycle: StrictInt = Field(ge=0)
    observed: dict[str, StrictInt] = Field(min_length=1, max_length=32)


class FunctionalReport(FunctionalModel):
    schema_version: Literal[1]
    specification_version: Literal[2]
    design: str
    verification_package: Literal["enhanced-v1"]
    parameters: dict[str, StrictInt]
    suite: str
    seed: StrictInt = Field(ge=0)
    bundle_digest: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    verification_digest: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    scene_manifest_checksum: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    complete: StrictBool
    bins: dict[str, StrictInt]
    cases: dict[str, CaseEvidence]
    events: tuple[EventEvidence, ...] = Field(max_length=65536)

    @model_validator(mode="after")
    def actual_counts(self) -> Self:
        if any(value < 0 for value in self.bins.values()):
            raise ValueError("bin 计数不能为负数")
        tally = Counter(event.bin for event in self.events)
        cases = Counter(event.scene for event in self.events)
        if set(tally) - set(self.bins) or any(tally[key] != value for key, value in self.bins.items()):
            raise ValueError("声明 bin 命中与实际事件计数不一致")
        if set(cases) - set(self.cases) or any(cases[key] != case.events for key, case in self.cases.items()):
            raise ValueError("case 声明与实际事件计数不一致")
        return self


class FunctionalAssessment(FunctionalModel):
    schema_version: Literal[1] = 1
    status: Literal["evaluated", "unknown"] = "unknown"
    reason: str
    report: ArtifactRef | None = None
    mandatory_total: StrictInt = Field(ge=0)
    hit: StrictInt | None = Field(default=None, ge=0)
    missing_bins: tuple[str, ...] = ()
    bundle_digest: str | None = Field(default=None, pattern=r"^sha256:[a-f0-9]{64}$")
    verification_digest: str | None = Field(default=None, pattern=r"^sha256:[a-f0-9]{64}$")
    scene_manifest_checksum: str | None = Field(default=None, pattern=r"^sha256:[a-f0-9]{64}$")

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.status == "evaluated" and (
            self.mandatory_total == 0 or self.hit is None or self.hit > self.mandatory_total
            or len(set(self.missing_bins)) != len(self.missing_bins)
            or self.hit + len(self.missing_bins) != self.mandatory_total
        ):
            raise ValueError("功能覆盖评估必须保留完整固定分母及缺失 bins")
        if self.status == "unknown" and (self.hit is not None or self.missing_bins):
            raise ValueError("未知覆盖不能附加推测命中")
        return self

    @property
    def percentage(self) -> float | None:
        if self.status != "evaluated" or not self.mandatory_total or self.hit is None:
            return None
        return 100.0 * self.hit / self.mandatory_total


def parse_functional_coverage(path: Path | None, *, manifest: SceneManifest,
                              manifest_checksum: str, bundle_digest: str,
                              verification_digest: str, parameters: dict[str, int], seed: int,
                              report_ref: ArtifactRef | None = None) -> FunctionalAssessment:
    total = len(manifest.mandatory_bins)
    identity = {"bundle_digest": bundle_digest, "verification_digest": verification_digest,
                "scene_manifest_checksum": manifest_checksum}

    def unknown(reason: str) -> FunctionalAssessment:
        return FunctionalAssessment(reason=reason, report=report_ref, mandatory_total=total, **identity)

    if total == 0:
        return unknown("登记 mandatory bins 为零，不能计算100%")
    if path is None or not path.is_file():
        return unknown("functional 报告缺失，未从 test PASS 推算覆盖")
    if path.is_symlink() or not 0 < path.stat().st_size <= 16 * 1024 * 1024:
        return unknown("functional 报告越限或为符号链接")
    try:
        report = FunctionalReport.model_validate_json(path.read_bytes())
        manifest.check_parameters(parameters)
    except (OSError, ValidationError, ValueError):
        return unknown("functional 报告结构或事件计数不完整")
    expected = {"design": manifest.design, "suite": manifest.suite, "parameters": parameters,
                "seed": seed, "scene_manifest_checksum": manifest_checksum, **identity}
    if any(getattr(report, key) != value for key, value in expected.items()):
        return unknown("functional 报告包、参数或执行指纹不匹配")
    if set(report.bins) != set(manifest.mandatory_bins):
        return unknown("functional 固定分母与登记不一致")
    for event in report.events:
        try:
            scene = manifest.scene(event.scene)
        except ValueError:
            return unknown("functional 事件引用未登记场景")
        if event.bin not in scene.bin_ids:
            return unknown("functional 事件 bin 不属于场景")
    complete = set(report.cases) == {scene.id for scene in manifest.scenes} and all(
        report.cases[scene.id].test == scene.test and report.cases[scene.id].completed
        and report.cases[scene.id].events > 0 for scene in manifest.scenes)
    if not report.complete or not complete:
        return unknown("functional 场景未全部完成或没有真实采样")
    missing = tuple(identifier for identifier in manifest.mandatory_bins if report.bins[identifier] == 0)
    return FunctionalAssessment(status="evaluated", reason="由真实 collector 事件与固定 bins 解析",
                                report=report_ref, mandatory_total=total, hit=total - len(missing),
                                missing_bins=missing, **identity)
