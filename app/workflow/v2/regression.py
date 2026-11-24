"""v2 指纹回归与设计阶梯：只复用真实工作流证据，不重算仿真结论。

边界：

* 每个格点都真的跑 ``run_workflow_v2``，仿真结论仍只来自 ``results.xml`` 计数；
  本模块只做分组、比较与汇总，不改写任何 ``StageResultV2``；
* 指纹以 ``DependencyManifest`` 为准：同一 ``(case, suite, seed)`` 的重复之间
  ``verification_digest`` / ``candidate_digest`` / RTL checksum 必须完全一致，
  不一致即 ``FINGERPRINT_DRIFT`` 并整批 ``BLOCKED``——不把"资产或环境变了"
  当成偶发失败，也不跨指纹比较历史结果；
* 环境身份不完整（``EnvironmentIdentity.complete`` 为 False）时不得与基线比较，
  比较结论为 ``ENVIRONMENT_UNKNOWN``，与 :func:`compare_dependencies` 的口径一致；
* 设计阶梯只汇总仿真证据，形式/综合/后端标签不参与判定；报告固定
  ``signoff=False``，不产出签核结论。
"""
from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, Protocol, Self

from pydantic import Field, ValidationError, model_validator

from app.agent.patches import ContractSettings
from app.errors import ChipDesignError, ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import RTLBundle
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.rtl_bundle import read_bundle, store_registered_bundle
from app.verification.packages.catalog import VerificationPackage, select_parameters
from app.workflow.v2.contracts import (
    DesignId,
    FrozenModel,
    Identifier,
    Sha256,
    Visibility,
    read_repository_file,
)
from app.workflow.v2.dependencies import DependencyManifest, EnvironmentIdentity
from app.workflow.v2.graph import WorkflowResultV2, run_workflow_v2
from app.workflow.v2.registry import DesignProfile, get_design_profile
from app.workflow.v2.schemas import (
    ArtifactRTLInput,
    BundleRTLInput,
    WorkflowOptionsV2,
    WorkflowReportV2,
    WorkflowRequestV2,
)
from app.workflow.v2.simulation import validate_simulation_stage

CellStatus = Literal["PASSED", "FAILED", "BLOCKED", "INTERRUPTED", "ERROR"]
GroupStatus = Literal["PASSED", "FAILED", "BLOCKED", "FLAKY"]
ReportStatus = Literal["PASSED", "FAILED", "BLOCKED"]
#: 阶梯等级顺序（L0 同步 FIFO → L4 AXI-Lite）
LEVELS = ("L0", "L1", "L2", "L3", "L4")
MAX_CASES = 16
MAX_SEEDS = 3
MAX_REPETITIONS = 3

_UNSAFE_TAG = re.compile(r"[^0-9A-Za-z_]+")
#: v2 报告终态 → 格点观测终态；PENDING/RUNNING 不属于已归档报告。
_STATUS_MAP: dict[str, CellStatus] = {
    "PASSED": "PASSED", "FAILED": "FAILED", "BLOCKED": "BLOCKED",
    "INTERRUPTED": "INTERRUPTED",
}


# --------------------------------------------------------------------------- 计划


class RegressionCaseV2(FrozenModel):
    """一个待回归候选：case_id 唯一标识设计 + RTL 来源（golden / 缺陷样本）。"""

    case_id: Identifier
    design: DesignId
    rtl: ArtifactRef
    expected: Literal["PASSED", "FAILED"] = "PASSED"
    verification_package: VerificationPackage = "legacy"
    parameters: dict[str, int] | None = None
    rtl_bundle: RTLBundle | None = None
    specification: ArtifactRef | None = None

    @model_validator(mode="after")
    def rtl_input(self) -> Self:
        if self.rtl.kind is not ArtifactKind.RTL:
            raise ValueError("回归候选必须是 RTL Artifact")
        if not 0 < self.rtl.size_bytes <= 1024 * 1024:
            raise ValueError("回归候选大小超出 RTL 契约")
        parameters = select_parameters(self.design, self.verification_package, self.parameters)
        if self.rtl_bundle is not None:
            if (self.rtl_bundle.entry != self.rtl or self.rtl_bundle.top != self.design
                    or self.rtl_bundle.parameters != parameters):
                raise ValueError("回归工程与entry/包参数不一致")
        elif self.verification_package != "legacy" or self.rtl.name.startswith("rtl_bundle_"):
            raise ValueError("增强或多文件回归必须显式保留完整bundle")
        if self.specification is not None and self.specification.kind != ArtifactKind.SPEC:
            raise ValueError("回归规格引用类型不正确")
        return self


class RegressionCellV2(FrozenModel):
    """计划展开后的单个格点；``(case_id, suite, seed, repetition)`` 唯一。"""

    case_id: Identifier
    design: DesignId
    suite: Visibility
    seed: int = Field(ge=0, le=2_147_483_647, strict=True)
    repetition: int = Field(ge=1, le=MAX_REPETITIONS, strict=True)


class RegressionPlanV2(FrozenModel):
    schema_version: Literal[2, 3] = 2
    cases: tuple[RegressionCaseV2, ...] = Field(min_length=1, max_length=MAX_CASES)
    suites: tuple[Visibility, ...] = Field(min_length=1, max_length=2)
    seeds: tuple[int, ...] = Field(min_length=1, max_length=MAX_SEEDS)
    repetitions: int = Field(ge=1, le=MAX_REPETITIONS, strict=True)
    require_full_ladder: bool = Field(default=True, strict=True)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.schema_version == 2 and any(
            case.rtl_bundle is not None or case.verification_package != "legacy" for case in self.cases
        ):
            raise ValueError("新工程回归计划必须显式使用版本3")
        ids = [case.case_id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("回归 case_id 重复")
        for values in (list(self.suites), list(self.seeds)):
            if len(values) != len(set(values)):
                raise ValueError("回归维度包含重复项")
        for seed in self.seeds:
            if not 0 <= seed <= 2_147_483_647:
                raise ValueError("seed 超出范围")
        return self

    def cells(self) -> tuple[RegressionCellV2, ...]:
        """展开顺序固定：case → suite → seed → repetition。"""
        return tuple(
            RegressionCellV2(
                case_id=case.case_id, design=case.design, suite=suite,
                seed=seed, repetition=repetition,
            )
            for case in self.cases
            for suite in self.suites
            for seed in self.seeds
            for repetition in range(1, self.repetitions + 1)
        )

    def case(self, case_id: str) -> RegressionCaseV2:
        for item in self.cases:
            if item.case_id == case_id:
                return item
        raise ConfigurationError("回归计划中没有该 case", case_id=case_id)


# --------------------------------------------------------------------------- 观测


class CellObservationV2(FrozenModel):
    """单次格点的观测：结论、指纹与报告引用；不含日志全文。"""

    status: CellStatus
    reason_code: Identifier | None = None
    rtl_checksum: Sha256 | None = None
    verification_digest: Sha256 | None = None
    candidate_digest: Sha256 | None = None
    bundle_digest: Sha256 | None = None
    verification_package: VerificationPackage = "legacy"
    parameters: dict[str, int] | None = None
    environment_complete: bool = Field(default=False, strict=True)
    tests: int | None = Field(default=None, ge=0, strict=True)
    failures: int | None = Field(default=None, ge=0, strict=True)
    skipped: int | None = Field(default=None, ge=0, strict=True)
    report: ArtifactRef | None = None

    @model_validator(mode="after")
    def fingerprint_required(self) -> Self:
        if self.status in {"PASSED", "FAILED"}:
            if self.rtl_checksum is None or self.verification_digest is None:
                raise ValueError("终态观测必须带 RTL 与验证指纹")
            if self.candidate_digest is None:
                raise ValueError("终态观测必须带候选指纹")
        if self.report is not None and self.report.kind is not ArtifactKind.REPORT:
            raise ValueError("观测报告必须是 REPORT Artifact")
        return self

    def summary(self, repetition: int) -> CellSummaryV2:
        return CellSummaryV2(
            repetition=repetition, status=self.status, tests=self.tests,
            failures=self.failures, skipped=self.skipped, rtl_checksum=self.rtl_checksum,
            verification_digest=self.verification_digest, candidate_digest=self.candidate_digest,
            bundle_digest=self.bundle_digest, report=self.report,
        )


class CellSummaryV2(FrozenModel):
    """报告里保留的最小观测（便于审计重复一致性，不存大对象）。"""

    repetition: int = Field(ge=1, le=MAX_REPETITIONS, strict=True)
    status: CellStatus
    tests: int | None = None
    failures: int | None = None
    skipped: int | None = None
    rtl_checksum: Sha256 | None = None
    verification_digest: Sha256 | None = None
    candidate_digest: Sha256 | None = None
    bundle_digest: Sha256 | None = None
    report: ArtifactRef | None = None


class GroupVerdictV2(FrozenModel):
    """一个 ``(case, suite, seed)`` 组的判定；重复一致性与期望都在这里裁决。"""

    case_id: Identifier
    design: DesignId
    suite: Visibility
    seed: int = Field(ge=0, le=2_147_483_647, strict=True)
    expected: Literal["PASSED", "FAILED"]
    status: GroupStatus
    reason_code: Identifier | None = None
    rtl_checksum: Sha256 | None = None
    verification_digest: Sha256 | None = None
    candidate_digest: Sha256 | None = None
    bundle_digest: Sha256 | None = None
    verification_package: VerificationPackage = "legacy"
    parameters: dict[str, int] | None = None
    environment_complete: bool = Field(default=False, strict=True)
    observations: tuple[CellSummaryV2, ...] = Field(min_length=1, max_length=MAX_REPETITIONS)

    @model_validator(mode="after")
    def digests_for_verdict(self) -> Self:
        # CellObservationV2 已保证终态观测带指纹；这里保证“有结论的组”不会丢掉它们。
        if self.status in {"PASSED", "FAILED", "FLAKY"} and not (
            self.rtl_checksum and self.verification_digest and self.candidate_digest
        ):
            raise ValueError("有结论的组必须同时具备三份指纹")
        return self


class LadderLevelV2(FrozenModel):
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    designs: tuple[DesignId, ...] = Field(min_length=1)
    groups: int = Field(ge=1, strict=True)
    passed: bool = Field(strict=True)


# --------------------------------------------------------------------------- 基线


class BaselineEntryV2(FrozenModel):
    case_id: Identifier
    design: DesignId
    suite: Visibility
    seed: int = Field(ge=0, le=2_147_483_647, strict=True)
    status: Literal["PASSED", "FAILED"]
    rtl_checksum: Sha256
    verification_digest: Sha256
    candidate_digest: Sha256
    bundle_digest: Sha256 | None = None
    verification_package: VerificationPackage = "legacy"
    parameters: dict[str, int] | None = None
    environment_complete: bool | None = None


class RegressionBaselineV2(FrozenModel):
    schema_version: Literal[2, 3] = 2
    entries: tuple[BaselineEntryV2, ...] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def unique(self) -> Self:
        keys = [(e.case_id, e.suite, e.seed) for e in self.entries]
        if len(keys) != len(set(keys)):
            raise ValueError("基线包含重复格点")
        return self

    def index(self) -> dict[tuple[str, str, int], BaselineEntryV2]:
        return {(e.case_id, e.suite, e.seed): e for e in self.entries}


BaselineCategory = Literal[
    "STILL_PASSING", "STILL_FAILING", "NEW_FAILURE", "FIXED",
    "FLAKY", "FINGERPRINT_DRIFT", "ENVIRONMENT_UNKNOWN", "ADDED", "MISSING",
]
_BLOCKING_DIFFS = frozenset({"FINGERPRINT_DRIFT", "ENVIRONMENT_UNKNOWN", "MISSING"})
_FAILING_DIFFS = frozenset({"NEW_FAILURE", "STILL_FAILING", "FLAKY"})


class BaselineDiffV2(FrozenModel):
    case_id: Identifier
    design: DesignId
    suite: Visibility
    seed: int = Field(ge=0, le=2_147_483_647, strict=True)
    category: BaselineCategory
    detail: str = ""


# --------------------------------------------------------------------------- 报告


class RegressionReportV2(FrozenModel):
    schema_version: Literal[2, 3] = 2
    run_id: str = Field(min_length=1, max_length=128)
    plan: RegressionPlanV2
    groups: tuple[GroupVerdictV2, ...] = Field(min_length=1)
    baseline: tuple[BaselineDiffV2, ...] = ()
    ladder: tuple[LadderLevelV2, ...] = ()
    ladder_complete: bool = Field(default=False, strict=True)
    status: ReportStatus
    signoff: Literal[False] = False
    notes: tuple[str, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        keys = [(g.case_id, g.suite, g.seed) for g in self.groups]
        if len(keys) != len(set(keys)):
            raise ValueError("回归组重复")
        if self.status == "PASSED" and any(g.status != "PASSED" for g in self.groups):
            raise ValueError("存在未通过的组，不能给出 PASSED 报告")
        if (
            self.status == "PASSED" and self.ladder_complete is False
            and self.plan.require_full_ladder
        ):
            raise ValueError("要求完整阶梯时不能以不完整阶梯报告 PASSED")
        return self


# --------------------------------------------------------------------------- 运行入口


class CaseRunner(Protocol):
    """执行单个格点；真实实现是 :class:`WorkflowCaseRunner`。"""

    def run(self, *, case: RegressionCaseV2, cell: RegressionCellV2) -> CellObservationV2: ...


def _require_sha(value: str | None, *, label: str) -> str:
    if value is None:
        raise ConfigurationError("指纹缺失，不能继续回归裁决", field=label)
    return value


def _group_verdict(
    case: RegressionCaseV2,
    *,
    suite: Visibility,
    seed: int,
    observations: Sequence[CellObservationV2],
) -> GroupVerdictV2:
    if not observations:
        raise ConfigurationError("回归组没有任何观测", case_id=case.case_id, seed=seed)
    statuses = [item.status for item in observations]
    fingerprints = {
        (item.rtl_checksum, item.verification_digest, item.candidate_digest)
        for item in observations
    }
    first = observations[0]
    common = dict(
        case_id=case.case_id, design=case.design, suite=suite, seed=seed,
        expected=case.expected, rtl_checksum=first.rtl_checksum,
        verification_digest=first.verification_digest,
        candidate_digest=first.candidate_digest,
        bundle_digest=first.bundle_digest, verification_package=case.verification_package,
        parameters=case.parameters if case.rtl_bundle is None else case.rtl_bundle.parameters,
        environment_complete=all(item.environment_complete for item in observations),
        observations=tuple(
            item.summary(repetition)
            for repetition, item in enumerate(observations, start=1)
        ),
    )
    # 指纹漂移优先于状态判定：资产或环境变了，重复结果就不可比。
    if len(fingerprints) > 1:
        return GroupVerdictV2(status="BLOCKED", reason_code="FINGERPRINT_DRIFT", **common)
    bad = next(
        (item for item in observations if item.status in {"BLOCKED", "ERROR", "INTERRUPTED"}),
        None,
    )
    if bad is not None:
        return GroupVerdictV2(
            status="BLOCKED", reason_code=bad.reason_code or "CELL_NOT_EXECUTED", **common
        )
    if len(set(statuses)) > 1:
        return GroupVerdictV2(status="FLAKY", reason_code="STATUS_UNSTABLE", **common)
    status = statuses[0]
    if case.expected == "PASSED" and status != "PASSED":
        return GroupVerdictV2(status="FAILED", reason_code="STATUS_MISMATCH", **common)
    if case.expected == "FAILED" and status != "FAILED":
        return GroupVerdictV2(status="FAILED", reason_code="UNEXPECTED_PASS", **common)
    return GroupVerdictV2(status="PASSED", **common)


def _ladder(
    groups: Sequence[GroupVerdictV2], *, root: Path
) -> tuple[tuple[LadderLevelV2, ...], bool]:
    collected: dict[str, list[GroupVerdictV2]] = {}
    profiles: dict[str, DesignProfile] = {}
    for group in groups:
        profile = profiles.get(group.design)
        if profile is None:
            profile = get_design_profile(group.design, root=root)
            profiles[group.design] = profile
        collected.setdefault(profile.level, []).append(group)
    rows = tuple(
        LadderLevelV2(
            level=level,
            designs=tuple(sorted({group.design for group in collected[level]})),
            groups=len(collected[level]),
            passed=all(group.status == "PASSED" for group in collected[level]),
        )
        for level in LEVELS
        if level in collected
    )
    return rows, set(collected) == set(LEVELS)


def _diff_groups(
    groups: Sequence[GroupVerdictV2], baseline: RegressionBaselineV2
) -> tuple[BaselineDiffV2, ...]:
    """按指纹比较；环境不完整或指纹漂移一律阻断，不按状态猜测。"""
    current = {(g.case_id, g.suite, g.seed): g for g in groups}
    previous = baseline.index()
    diffs: list[BaselineDiffV2] = []
    for key in sorted(set(current) | set(previous)):
        case_id, suite, seed = key
        group = current.get(key)
        entry = previous.get(key)
        if group is None and entry is None:  # pragma: no cover - 集合并集保证不可能发生
            continue
        if group is None:
            assert entry is not None
            diffs.append(BaselineDiffV2(
                case_id=case_id, design=entry.design, suite=suite, seed=seed,
                category="MISSING", detail="基线中的格点本次没有执行",
            ))
            continue
        if entry is None:
            diffs.append(BaselineDiffV2(
                case_id=case_id, design=group.design, suite=suite, seed=seed,
                category="ADDED", detail="本次新增格点，无需与历史比较",
            ))
            continue
        if not group.environment_complete or entry.environment_complete is not True:
            diffs.append(BaselineDiffV2(
                case_id=case_id, design=group.design, suite=suite, seed=seed,
                category="ENVIRONMENT_UNKNOWN", detail="环境身份不完整，禁止与基线比较",
            ))
            continue
        if (
            group.design != entry.design or group.verification_package != entry.verification_package
            or group.parameters != entry.parameters or group.bundle_digest != entry.bundle_digest
            or group.verification_digest != entry.verification_digest
            or group.candidate_digest != entry.candidate_digest
            or group.rtl_checksum != entry.rtl_checksum
        ):
            diffs.append(BaselineDiffV2(
                case_id=case_id, design=group.design, suite=suite, seed=seed,
                category="FINGERPRINT_DRIFT", detail="验证资产或环境指纹与基线不同",
            ))
            continue
        if group.status == "FLAKY":
            category: BaselineCategory = "FLAKY"
        elif entry.status == "PASSED" and group.status != "PASSED":
            category = "NEW_FAILURE"
        elif entry.status == "FAILED" and group.status == "PASSED":
            category = "FIXED"
        elif entry.status == "FAILED":
            category = "STILL_FAILING"
        else:
            category = "STILL_PASSING"
        diffs.append(BaselineDiffV2(
            case_id=case_id, design=group.design, suite=suite, seed=seed, category=category,
        ))
    return tuple(diffs)


def compare_with_baseline(
    report: RegressionReportV2, baseline: RegressionBaselineV2
) -> tuple[BaselineDiffV2, ...]:
    """对一份已归档报告做基线比较；只读报告，不重算任何结论。"""
    return _diff_groups(report.groups, baseline)


def build_baseline(report: RegressionReportV2) -> RegressionBaselineV2:
    """把已稳定的回归结果提升为基线；有任何不稳定或指纹缺失就拒绝。"""
    entries: list[BaselineEntryV2] = []
    for group in report.groups:
        if group.status not in {"PASSED", "FAILED"}:
            raise ConfigurationError(
                "不能把未稳定或有阻断的格点提升为基线",
                case_id=group.case_id, suite=group.suite, status=group.status,
            )
        entries.append(BaselineEntryV2(
            case_id=group.case_id, design=group.design, suite=group.suite, seed=group.seed,
            status=group.status,
            rtl_checksum=_require_sha(group.rtl_checksum, label="rtl_checksum"),
            verification_digest=_require_sha(group.verification_digest, label="verification"),
            candidate_digest=_require_sha(group.candidate_digest, label="candidate"),
            bundle_digest=group.bundle_digest, verification_package=group.verification_package,
            parameters=group.parameters, environment_complete=group.environment_complete,
        ))
    return RegressionBaselineV2(schema_version=3, entries=tuple(entries))


def run_regression_v2(
    plan: RegressionPlanV2,
    runner: CaseRunner,
    *,
    run_id: str,
    baseline: RegressionBaselineV2 | None = None,
    root: Path | None = None,
) -> RegressionReportV2:
    """按计划串行执行并汇总；调用方负责提供已装配的 runner 与存储。"""
    root_path = (root or repository_root()).resolve()
    cases = {case.case_id: case for case in plan.cases}
    observations: dict[tuple[str, str, int], list[CellObservationV2]] = {}
    for cell in plan.cells():
        case = cases[cell.case_id]
        result = runner.run(case=case, cell=cell)
        observations.setdefault((cell.case_id, cell.suite, cell.seed), []).append(result)
    groups = tuple(
        _group_verdict(cases[case_id], suite=suite, seed=seed, observations=tuple(items))
        for (case_id, suite, seed), items in observations.items()
    )
    ladder, complete = _ladder(groups, root=root_path)
    diffs = () if baseline is None else _diff_groups(groups, baseline)
    status: ReportStatus = "PASSED"
    if any(group.status == "BLOCKED" for group in groups) or any(
        diff.category in _BLOCKING_DIFFS for diff in diffs
    ):
        status = "BLOCKED"
    elif any(group.status in {"FAILED", "FLAKY"} for group in groups) or any(
        diff.category in _FAILING_DIFFS for diff in diffs
    ):
        status = "FAILED"
    elif plan.require_full_ladder and not complete:
        status = "BLOCKED"
    return RegressionReportV2(
        schema_version=plan.schema_version, run_id=run_id, plan=plan, groups=groups, baseline=diffs, ladder=ladder,
        ladder_complete=complete, status=status,
        notes=(
            "阶梯只汇总公开/隐藏仿真证据；形式、综合与后端结论不参与判定",
            "signoff=False：回归报告不是签核结论",
        ),
    )


# --------------------------------------------------------------------------- 观测与候选来源


def observation_from_workflow(
    store: ArtifactStore, result: WorkflowResultV2, *, suite: Visibility, root: Path | None = None
) -> CellObservationV2:
    """把一次 v2 运行翻译成观测；缺依赖清单时拒绝猜指纹。"""
    report = result.report
    mapped = _STATUS_MAP.get(report.status)
    if mapped is None:
        return CellObservationV2(status="ERROR", reason_code="REPORT_NOT_FINAL",
                                 report=result.report_ref)
    # 最终未执行/失败记录不能被较早的有证据记录遮住。
    stage = report.final_stages().get(suite)
    counts = stage.simulation if stage is not None else None
    manifest_ref = report.dependency_manifest
    if manifest_ref is None:
        return CellObservationV2(
            status="BLOCKED", reason_code="MISSING_DEPENDENCY_MANIFEST",
            report=result.report_ref,
            tests=None if counts is None else counts.tests,
            failures=None if counts is None else counts.failures,
            skipped=None if counts is None else counts.skipped,
        )
    try:
        manifest = DependencyManifest.model_validate_json(store.read_bytes(manifest_ref))
    except (ChipDesignError, ValueError, OSError):
        return CellObservationV2(
            status="BLOCKED", reason_code="MANIFEST_UNREADABLE", report=result.report_ref,
        )
    environment_complete = manifest.environment.complete
    if (report.verification_package != "legacy" or report.rtl_bundle is not None
            or manifest.rtl_bundle is not None):
        environment_complete = False
        try:
            archived = WorkflowReportV2.model_validate_json(store.read_bytes(result.report_ref))
            if (archived != report or result.report_ref.run_id != report.run_id
                    or manifest.rtl_bundle != report.rtl_bundle or manifest.rtl != report.rtl
                    or manifest.specification != report.specification or manifest.design != report.design
                    or manifest.verification_package != report.verification_package
                    or manifest.parameters != report.parameters):
                raise ConfigurationError("回归报告与候选或归档身份不同")
            profile = get_design_profile(manifest.design, root=root, verification_package=manifest.verification_package,
                                         parameters=manifest.parameters)
            if profile.digest() != manifest.profile_checksum or manifest.rtl_bundle is None:
                raise ConfigurationError("回归登记身份变化或缺少完整工程")
            read_bundle(store, manifest.rtl_bundle)
            if stage is not None:
                validate_simulation_stage(store=store, profile=profile, manifest=manifest,
                    result=stage, visibility=suite, require_passed=mapped == "PASSED")
            elif mapped == "PASSED":
                raise ConfigurationError("回归没有实际执行suite")
        except (ChipDesignError, ValueError, OSError):
            return CellObservationV2(status="BLOCKED", reason_code="NATIVE_EVIDENCE_UNVERIFIABLE",
                                     report=result.report_ref)
        # 执行结论与可比较环境分离；缺原生环境只标unknown，不伪造工具安装状态。
        if stage is not None and manifest.environment.complete and manifest.environment.evidence is not None:
            try:
                import json

                payload = json.loads(store.read_bytes(manifest.environment.evidence))
                if payload == {"schema_version": 2, "identity": manifest.environment.comparison_payload()}:
                    validate_simulation_stage(store=store, profile=profile, manifest=manifest,
                        result=stage, visibility=suite, require_passed=mapped == "PASSED", reuse=True)
                    environment_complete = True
            except (ChipDesignError, ValueError, OSError):
                environment_complete = False
    return CellObservationV2(
        status=mapped,
        reason_code=None if mapped == "PASSED" else "WORKFLOW_NOT_PASSED",
        rtl_checksum=manifest.rtl.checksum,
        verification_digest=manifest.verification_digest,
        candidate_digest=manifest.candidate_digest,
        bundle_digest=None if manifest.rtl_bundle is None else manifest.rtl_bundle.digest,
        verification_package=manifest.verification_package, parameters=manifest.parameters,
        environment_complete=environment_complete,
        tests=None if counts is None else sum(item.tests for item in (counts, *counts.additional_suites)),
        failures=None if counts is None else sum(item.failures for item in (counts, *counts.additional_suites)),
        skipped=None if counts is None else sum(item.skipped for item in (counts, *counts.additional_suites)),
        report=result.report_ref,
    )


def _requirement(case: RegressionCaseV2, suite: Visibility, seed: int) -> str:
    # 回归候选已冻结为 Artifact，需求文本只用于审计，不参与生成与调试。
    return f"回归验证：{case.case_id} 的 {suite} 测试集（seed={seed}）"


class WorkflowCaseRunner:
    """真实格点执行：artifact RTL + 已登记规格 + 零调试预算（不触发模型）。"""

    def __init__(
        self,
        store: ArtifactStore,
        *,
        root: Path | None = None,
        env: Mapping[str, str] | None = None,
        record_dir: Path | str | None = None,
        opener: object | None = None,
        contract: ContractSettings | None = None,
        environment: EnvironmentIdentity | None = None,
    ) -> None:
        self._store = store
        self._root = (root or repository_root()).resolve()
        self._env = dict(env) if env is not None else None
        self._record_dir = record_dir
        self._opener = opener
        self._contract = contract
        self._environment = environment

    def run(self, *, case: RegressionCaseV2, cell: RegressionCellV2) -> CellObservationV2:
        request = WorkflowRequestV2(
            design=case.design,
            requirement=_requirement(case, cell.suite, cell.seed),
            verification_package=case.verification_package, parameters=case.parameters,
            rtl=(
                ArtifactRTLInput(artifact=case.rtl)
                if case.rtl_bundle is None
                else BundleRTLInput(bundle=case.rtl_bundle)
            ),
            spec_source="registered" if case.specification is None else "artifact",
            spec_artifact=case.specification,
            options=WorkflowOptionsV2(
                seed=cell.seed, max_debug_attempts=0, trace_format="none",
            ),
        )
        result = run_workflow_v2(
            request,
            env=self._env,
            root=self._root,
            store=self._store,
            record_dir=self._record_dir,
            opener=self._opener,
            contract=self._contract,
            environment=self._environment,
        )
        return observation_from_workflow(self._store, result, suite=cell.suite, root=self._root)


def _tag(stem: str) -> str:
    tag = _UNSAFE_TAG.sub("_", stem).strip("_") or "rtl"
    if not tag[0].isalpha():
        tag = f"case_{tag}"
    return tag[:48]


def golden_case(
    store: ArtifactStore, *, run_id: str, design: DesignId, root: Path | None = None,
    verification_package: VerificationPackage = "legacy", parameters: dict[str, int] | None = None,
) -> RegressionCaseV2:
    """把注册的 golden RTL 存成 Artifact（不执行仿真）。"""
    root_path = (root or repository_root()).resolve()
    profile = get_design_profile(
        design, root=root_path, verification_package=verification_package, parameters=parameters
    )
    if verification_package != "legacy":
        bundle = store_registered_bundle(store, run_id, root=root_path, top=design,
            entry=profile.golden_rtl, sources=profile.golden_sources, parameters=profile.parameter_values)
        return RegressionCaseV2(case_id=f"{design}_golden", design=design, rtl=bundle.entry,
            rtl_bundle=bundle, verification_package=verification_package, parameters=bundle.parameters)
    data = read_repository_file(root_path, profile.golden_rtl, limit=1024 * 1024)
    if not data:
        raise ConfigurationError("golden RTL 为空，不能作为回归候选", design=design)
    ref = store.put_bytes(
        run_id=run_id,
        name=f"regress_{design}_golden",
        data=data,
        kind=ArtifactKind.RTL,
        media_type="text/plain",
        filename=f"{design}.sv",
    )
    return RegressionCaseV2(case_id=f"{design}_golden", design=design, rtl=ref)


def case_from_path(
    store: ArtifactStore,
    *,
    run_id: str,
    design: DesignId,
    path: Path | str,
    expected: Literal["PASSED", "FAILED"] = "FAILED",
    root: Path | None = None,
) -> RegressionCaseV2:
    """登记一个显式路径的缺陷候选；只接受示例目录内的 .sv，拒绝 mutants。"""
    root_path = (root or repository_root()).resolve()
    example = (root_path / "examples" / design).resolve()
    source = Path(path).resolve()
    if not source.is_relative_to(example) or source.suffix != ".sv" or "mutants" in source.parts:
        raise ConfigurationError("回归候选路径越界或属于禁用集合", path=str(source))
    if not source.is_file():
        raise ConfigurationError("回归候选不存在", path=str(source))
    data = source.read_bytes()
    if not 0 < len(data) <= 1024 * 1024:
        raise ConfigurationError("回归候选大小超出 RTL 契约", path=str(source))
    ref = store.put_bytes(
        run_id=run_id,
        name=f"regress_{design}_{_tag(source.stem)}",
        data=data,
        kind=ArtifactKind.RTL,
        media_type="text/plain",
        filename=f"{source.stem}.sv",
    )
    return RegressionCaseV2(
        case_id=f"{design}_{_tag(source.stem)}", design=design, rtl=ref, expected=expected,
    )


def archive_report(
    store: ArtifactStore, *, run_id: str, report: RegressionReportV2
) -> ArtifactRef:
    """把回归报告写成 REPORT Artifact；不覆盖历史版本。"""
    return store.put_json(
        run_id=run_id,
        name=f"v2_regression_{run_id}",
        payload=report.model_dump(mode="json"),
        kind=ArtifactKind.REPORT,
        filename="regression_report.json",
    )


def load_regression_report(store: ArtifactStore, ref: ArtifactRef) -> RegressionReportV2:
    """读取已归档回归报告；类型、checksum 与结构校验由存储层和 Pydantic 共同完成。"""
    if ref.kind is not ArtifactKind.REPORT:
        raise ConfigurationError("回归报告必须是 REPORT Artifact", kind=ref.kind.value)
    try:
        return RegressionReportV2.model_validate_json(store.read_bytes(ref))
    except ValidationError as exc:
        raise ConfigurationError("归档内容不是结构化回归报告", uri=ref.uri) from exc


def load_regression_baseline(store: ArtifactStore, ref: ArtifactRef) -> RegressionBaselineV2:
    """读取显式提交的基线 Artifact；不按文件名猜，也不回落到“最新一份”。"""
    if ref.kind is not ArtifactKind.REPORT:
        raise ConfigurationError("回归基线必须是 REPORT Artifact", kind=ref.kind.value)
    try:
        return RegressionBaselineV2.model_validate_json(store.read_bytes(ref))
    except ValidationError as exc:
        raise ConfigurationError("归档内容不是结构化回归基线", uri=ref.uri) from exc


def archive_regression_baseline(
    store: ArtifactStore, *, run_id: str, report: RegressionReportV2
) -> tuple[RegressionBaselineV2, ArtifactRef]:
    """把稳定报告提升为不可变基线版本；不稳定或指纹缺失由 :func:`build_baseline` 拒绝。"""
    if report.run_id != run_id:
        raise ConfigurationError(
            "基线归档的 run 与报告不一致，拒绝把别处的结论挂到本次运行下",
            report_run=report.run_id,
            run_id=run_id,
        )
    baseline = build_baseline(report)
    ref = store.put_json(
        run_id=run_id,
        name="v2_regression_baseline",
        payload=baseline.model_dump(mode="json"),
        kind=ArtifactKind.REPORT,
        filename="regression_baseline.json",
    )
    return baseline, ref


def new_regression_run_id() -> str:
    return "regress-" + uuid.uuid4().hex[:12]
