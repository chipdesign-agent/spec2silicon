"""v2 API 服务层：提交、状态机、导出与基线提升；不依赖 FastAPI。

与旧 :class:`app.api.service.RunManager` 的差异：

* 运行元数据落 MySQL ``platform_runs``，报告正文只保留 ArtifactRef；重启后活动
  记录标 ``INTERRUPTED``，不推断成功、不自动重跑；
* 单 worker 有界队列（``max_pending``），不引入并行执行；
* ``errors`` 从报告未通过阶段派生，不从 State 编造（v2 State 没有 errors 字段）；
* ``close`` 只停止接受新任务，不终止 EDA 子进程（Python 线程限制，宁可不给假能力）。
"""
from __future__ import annotations

import json
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import product
from pathlib import Path

from pydantic import ValidationError

from app.api.v2.schemas import (
    TERMINAL_STATUSES,
    ApiRunStatusV2,
    ArtifactSearchItemV2,
    ArtifactSearchPageV2,
    ArtifactSummaryV2,
    ArtifactViewV2,
    BaselineDiffViewV2,
    BaselineEntryViewV2,
    CapabilitiesViewV2,
    DesignViewV2,
    InlineRTLInput,
    InputLimitsV2,
    RegisteredProfileCapabilityV2,
    RegressionBaselineViewV2,
    RegressionCompareViewV2,
    RunDetailV2,
    RunListV2,
    RunSummaryV2,
    V2RerunRequest,
    V2ResumeInput,
    V2RunRequest,
)
from app.errors import (
    ArtifactNotFoundError,
    ChipDesignError,
    ConfigurationError,
    InvalidRequestError,
    StorageBackendError,
    TooManyRunsError,
)
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import MAX_BUNDLE_BYTES, MAX_BUNDLE_FILES, MAX_SOURCE_BYTES, BundleTextInput, RTLBundle
from app.models.run_record import RunRecord
from app.observability.logging import get_logger
from app.persistence.run_store import RunQuery, RunStore, load_report, query_runs
from app.security.public_view import (
    public_environment,
    public_errors,
    public_failure_reason,
    public_history,
    public_isolation,
    public_report,
)
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.rtl_bundle import validate_includes
from app.verification.packages.catalog import PARAMETER_VALUES, PRIVATE_SCENES
from app.workflow.v2.dependencies import DependencyManifest
from app.workflow.v2.export import ExportResult, export_project
from app.workflow.v2.graph import new_run_id
from app.workflow.v2.registry import get_design_profile, load_registered_spec, supported_designs, validate_specification
from app.workflow.v2.regression import (
    BaselineDiffV2,
    BaselineEntryV2,
    RegressionReportV2,
    archive_regression_baseline,
    compare_with_baseline,
    load_regression_baseline,
    load_regression_report,
)
from app.workflow.v2.schemas import WorkflowReportV2
from app.workflow.v2.simulation import validate_simulation_stage

logger = get_logger("api.v2.service")

MAX_INLINE_RTL_BYTES = 64 * 1024

#: 需要公开失败原因的终态；与 schemas 里的状态枚举同源，避免每处重复写字面量集合。
_FAILURE_STATES = frozenset({"FAILED", "BLOCKED", "ERROR", "INTERRUPTED"})


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class V2RunOutcome:
    """worker 的返回值：报告与错误都由 runner 从真实证据派生。"""

    status: ApiRunStatusV2
    report_ref: ArtifactRef | None = None
    report: dict | None = None
    history: tuple[str, ...] = ()
    errors: tuple[dict, ...] = ()
    isolation: dict = field(default_factory=dict)
    #: 本次运行实际生效的执行环境（档位/限制/仿真器/镜像/位置），由 runner 采集
    environment: dict | None = None


V2Runner = Callable[[V2RunRequest, str], V2RunOutcome]


def _public_report(report: dict | None, store: ArtifactStore | None = None, *, root: Path | None = None) -> dict | None:
    """仅在HTTP视图增加可复算的工程身份，不改数据库、Artifact或历史证据。"""
    if report is None or not isinstance(report.get("rtl_bundle"), dict):
        return report
    public = dict(report)
    public["verification_identity"] = None
    try:
        bundle = RTLBundle.model_validate(report["rtl_bundle"])
    except ValidationError:
        return public
    public["rtl_bundle"] = {**report["rtl_bundle"], "digest": bundle.digest}
    if store is not None and report.get("dependency_manifest") is not None:
        store = store.authoritative_view()
        try:
            ref = ArtifactRef.model_validate(report["dependency_manifest"])
            manifest = DependencyManifest.model_validate_json(store.read_bytes(ref))
            if (ref.kind != ArtifactKind.REPORT or ref.run_id != report.get("run_id")
                    or manifest.design != report.get("design")
                    or manifest.verification_package != report.get("verification_package", "legacy")
                    or manifest.parameters != report.get("parameters")
                    or manifest.rtl_bundle != bundle or manifest.rtl.model_dump(mode="json") != report.get("rtl")
                    or manifest.specification.model_dump(mode="json") != report.get("specification")):
                return public
            environment_ref = manifest.environment.evidence
            complete = False
            if manifest.environment.complete and environment_ref is not None:
                try:
                    environment = json.loads(store.read_bytes(environment_ref))
                    if environment == {"schema_version": 2, "identity": manifest.environment.comparison_payload()}:
                        archived = WorkflowReportV2.model_validate(report)
                        profile = get_design_profile(manifest.design, root=root,
                            verification_package=manifest.verification_package, parameters=manifest.parameters)
                        final = archived.final_stages()
                        for visibility in ("visible", "hidden"):
                            stage = final.get(visibility)
                            if stage is None:
                                raise InvalidRequestError("缺少原生执行环境来源")
                            validate_simulation_stage(store=store, profile=profile, manifest=manifest,
                                result=stage, visibility=visibility, require_passed=False, reuse=True)
                        complete = True
                except StorageBackendError:
                    raise
                except (ChipDesignError, ValueError, TypeError, OSError):
                    # 保留完整指纹，但缺原生构建环境时不能标记可比较或可复用。
                    complete = False
            public["verification_identity"] = {"verification_digest": manifest.verification_digest,
                "candidate_digest": manifest.candidate_digest, "specification_digest": manifest.specification_digest,
                "profile_checksum": manifest.profile_checksum, "environment_complete": complete,
                "source": ref.model_dump(mode="json")}
        except StorageBackendError:
            raise
        except (ChipDesignError, ValueError, TypeError, OSError):
            # 历史缺失保持unknown，不以静态capabilities回填。
            public["verification_identity"] = None
    return public


def _counts(report: dict | None) -> str | None:
    """按阶段汇总真实仿真计数；没有仿真证据时返回 None，不补零。"""
    if report is None:
        return None
    parts: list[str] = []
    for name in ("visible", "hidden"):
        candidates = [
            stage
            for stage in report.get("stages", ())
            if stage.get("stage") == name and stage.get("simulation")
        ]
        if not candidates:
            continue
        latest = max(candidates, key=lambda stage: int(stage.get("attempt", 0)))
        counts = latest["simulation"]
        suites = (counts, *counts.get("additional_suites", ()))
        totals = {
            key: (sum(item[key] for item in suites) if all(type(item.get(key)) is int for item in suites) else None)
                  for key in ("tests", "failures", "skipped")}
        parts.append(f"{name}: tests={totals['tests']} failures={totals['failures']} skipped={totals['skipped']}")
    return "; ".join(parts) or None


class V2RunManager:
    """提交 → 单 worker 串行执行 → 状态库收口；查询与下载只读状态与 Artifact。"""

    def __init__(
        self,
        *,
        runner: V2Runner,
        artifacts: ArtifactStore,
        records: RunStore,
        repo_root: Path,
        workers: int = 1,
        max_pending: int = 8,
    ) -> None:
        if workers != 1:
            raise ValueError("v2 API 只允许单 worker：不引入并行执行")
        if max_pending < 1:
            raise ValueError("max_pending 至少为 1")
        self._runner = runner
        self._artifacts = artifacts
        self._records = records
        self._root = Path(repo_root).expanduser().resolve()
        self._max_pending = max_pending
        self._lock = threading.RLock()
        self._capabilities: CapabilitiesViewV2 | None = None
        self._futures: dict[str, Future[None]] = {}
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cda-v2-api")

    def capabilities(self) -> CapabilitiesViewV2:
        """只枚举静态登记配置，不调用worker、EDA、Docker、存储或网络探测。

        登记组合来自仓库内静态 profile，同一实例第一次构建后缓存；
        否则每次页面加载都要重新校验全部 profile（本机实测 3–5 秒）。
        """
        with self._lock:
            if self._capabilities is None:
                self._capabilities = self._build_capabilities()
            return self._capabilities

    def _build_capabilities(self) -> CapabilitiesViewV2:
        profiles: list[RegisteredProfileCapabilityV2] = []
        for design in supported_designs():
            for package in ("legacy", "enhanced-v1"):
                legacy = get_design_profile(design, root=self._root)
                choices = (PARAMETER_VALUES[design] if package == "enhanced-v1"
                           else {key: (value,) for key, value in legacy.parameter_values.items()})
                keys = tuple(choices)
                for values in product(*(choices[key] for key in keys)):
                    parameters = dict(zip(keys, values, strict=True))
                    profile = get_design_profile(design, root=self._root,
                        verification_package=package, parameters=parameters)
                    view = DesignViewV2.from_profile(profile)
                    profiles.append(RegisteredProfileCapabilityV2(design=design, verification_package=package,
                        specification_version=load_registered_spec(profile, root=self._root).version,
                        parameters=parameters, parameter_values={key: list(value) for key, value in choices.items()},
                        formal_tasks=view.formal_tasks,
                        visible_suite_ids=[suite.module for suite in profile.suites("visible")],
                        hidden_scene_ids=list(PRIVATE_SCENES) if package == "enhanced-v1" else []))
        return CapabilitiesViewV2(features={name: True for name in (
            "rtl_bundle", "structured_specification", "verification_packages", "scene_matrix",
            "coverage_quality", "mutation", "formal_registered_tasks", "cdc_rdc_structure",
            "bundle_debug", "stage_resume", "artifact_search", "regression_fingerprints",
                        "console_wizard", "run_queries", "resource_profiles")},
            input_limits=InputLimitsV2(inline_rtl_bytes=MAX_INLINE_RTL_BYTES, bundle_files=MAX_BUNDLE_FILES,
                                      source_bytes=MAX_SOURCE_BYTES, bundle_bytes=MAX_BUNDLE_BYTES), profiles=profiles)

    # ------------------------------------------------------------------ 提交

    def submit(self, request: V2RunRequest) -> RunDetailV2:
        self._validate(request)
        with self._lock:
            active = self._records.count_active()
            if active >= self._max_pending:
                raise TooManyRunsError(
                    "排队任务已满，请稍后再试", active=active, limit=self._max_pending
                )
            run_id = new_run_id()
            record = RunRecord(
                run_id=run_id,
                design=request.design,
                status="PENDING",
                request=request.model_dump(mode="json"),
                submitted_at=_now(),
            )
            self._records.create(record)
            self._futures[run_id] = self._pool.submit(self._execute, run_id, request)
            return self._render(record, artifacts=[])

    def _validate(self, request: V2RunRequest) -> None:
        profile = get_design_profile(request.design, root=self._root,
                                     verification_package=request.verification_package,
                                     parameters=request.parameters)
        if request.specification is not None:
            validate_specification(profile, request.specification, root=self._root)
        if isinstance(request.rtl, BundleTextInput):
            try:
                validate_includes({item.path: item.text for item in request.rtl.files},
                                  request.rtl.include_dirs)
            except ConfigurationError as exc:
                raise InvalidRequestError(exc.message, **exc.context) from exc
        if request.options is not None:
            allowed = {task.name for task in profile.formal_tasks}
            if not set(request.options.formal_tasks) <= allowed:
                raise InvalidRequestError(
                    "请求包含未登记的形式任务",
                    tasks=sorted(set(request.options.formal_tasks) - allowed),
                )
        if isinstance(request.rtl, InlineRTLInput):
            size = len(request.rtl.text.encode("utf-8"))
            if size > MAX_INLINE_RTL_BYTES:
                raise InvalidRequestError(
                    "内联 RTL 超过64 KiB UTF-8字节，请使用bundle工程输入",
                    size_bytes=size,
                )

    def rerun(self, run_id: str, payload: V2RerunRequest) -> RunDetailV2:
        """在既有 run 上续跑：需求与规格继承 base，只允许换 RTL 与运行选项。"""
        record = self._require(run_id)
        if record.status in {"PENDING", "RUNNING"}:
            raise InvalidRequestError(
                "运行尚未结束，不能续跑", run_id=run_id, status=record.status
            )
        if not record.request:
            raise InvalidRequestError(
                "该 run 没有原始请求记录，无法续跑；请直接新开一次运行", run_id=run_id
            )
        try:
            base = V2RunRequest.model_validate(record.request)
        except ValidationError as exc:
            raise InvalidRequestError(
                "该 run 的原始请求与当前契约不兼容，无法续跑", run_id=run_id
            ) from exc
        try:
            request = V2RunRequest(
                design=record.design,
                requirement=base.requirement,
                verification_package=base.verification_package,
                parameters=base.parameters,
                # None 表示沿用 base：具体引用由 runner 从 base 报告里读，客户端不可指定。
                rtl=payload.rtl,
                spec_source="registered",
                llm_mode=base.llm_mode,
                options=payload.options,
                resume=V2ResumeInput(
                    base_run_id=run_id, stage=payload.stage, eda_stages=payload.eda_stages
                ),
            )
        except ValidationError as exc:
            # 例如续跑却指定 registered RTL：必须回 4xx，不能落到 500。
            raise InvalidRequestError("续跑载荷与服务端约定不一致", run_id=run_id) from exc
        return self.submit(request)

    def _execute(self, run_id: str, request: V2RunRequest) -> None:
        try:
            self._records.mark_running(run_id, started_at=_now(), isolation={}, environment=None)
        except ChipDesignError:
            logger.warning("v2 run record missing before start", extra={"run_id": run_id})
            return

        status: str
        outcome: V2RunOutcome | None = None
        environment: dict | None = None
        try:
            outcome = self._runner(request, run_id)
            status = outcome.status
            if status not in TERMINAL_STATUSES:
                raise ValueError(f"runner 返回了非终态：{status}")
        except ChipDesignError as exc:
            logger.info("v2 run blocked", extra={"run_id": run_id, "code": exc.code})
            status = "BLOCKED"
            errors: tuple[dict, ...] = (exc.to_dict(),)
            history: tuple[str, ...] = ("运行被拒绝：未完成全部阶段，详见 errors",)
            report_ref = None
            report = None
            isolation: dict = {}
        except Exception as exc:  # noqa: BLE001 - 未预期异常落成 ERROR，不回显堆栈
            logger.exception("v2 run crashed", extra={"run_id": run_id})
            status = "ERROR"
            errors = ({"code": "INTERNAL_ERROR", "message": f"{type(exc).__name__}: {exc}"},)
            history = ("内部异常：未完成的工作不得当作成功",)
            report_ref = None
            report = None
            isolation = {}
        else:
            errors = tuple(outcome.errors)
            history = tuple(outcome.history)
            report_ref = outcome.report_ref
            report = outcome.report
            isolation = dict(outcome.isolation)
            environment = outcome.environment

        try:
            self._records.finish(
                run_id,
                status=status,
                finished_at=_now(),
                report_ref=None if report_ref is None else report_ref.model_dump(mode="json"),
                counts=_counts(report),
                errors=errors,
                history=history,
                isolation=isolation,
                environment=environment,
            )
        except ChipDesignError:
            logger.exception("v2 run record already closed", extra={"run_id": run_id})

    # ------------------------------------------------------------------ 查询

    @property
    def artifacts(self) -> ArtifactStore:
        return self._artifacts

    @property
    def records(self) -> RunStore:
        return self._records

    @property
    def repo_root(self) -> Path:
        return self._root

    def get(self, run_id: str) -> RunDetailV2:
        if run_id.startswith("private-mutation-"):
            raise ArtifactNotFoundError("私有验证归档不通过普通 API 查询或下载")
        record = self._records.get(run_id)
        if record is None:
            raise ArtifactNotFoundError("run 不存在（v2 状态库无记录）", run_id=run_id)
        return self._render(record, artifacts=self._artifact_summaries(run_id))

    def list(
        self, *, limit: int = 50, offset: int = 0, q: str = "",
        status: str | None = None, sort: str = "newest",
    ) -> RunListV2:
        page = query_runs(self._records, RunQuery(limit=limit, offset=offset, q=q, status=status, sort=sort))
        return RunListV2(
            items=[self._summary(record) for record in page.items], total=page.total,
            offset=offset, limit=limit, has_more=offset + len(page.items) < page.total,
            status_counts=page.status_counts,
        )

    def stats(self) -> dict[str, int]:
        stats = self._records.stats()
        return {
            "total": stats.get("total", 0),
            "pending": stats.get("PENDING", 0),
            "running": stats.get("RUNNING", 0),
            "passed": stats.get("PASSED", 0),
            "failed": stats.get("FAILED", 0),
            "blocked": stats.get("BLOCKED", 0),
            "interrupted": stats.get("INTERRUPTED", 0),
            "error": stats.get("ERROR", 0),
        }

    def artifacts_of(self, run_id: str) -> list[ArtifactViewV2]:
        self._require(run_id)  # 只查 MySQL 元数据，不触发详情报告读取
        return self._artifact_views(run_id)

    def search_artifacts(
        self,
        *,
        query: str = "",
        kind: ArtifactKind | None = None,
        limit: int = 50,
        runs: int = 50,
    ) -> ArtifactSearchPageV2:
        """跨 run 检索 Artifact 元信息：只读索引/清单，不打开文件内容。

        扫描范围是最近 ``runs`` 个 run：不建全局二级索引，也不假装全量搜索。
        "truncated" 同时表达“还有未扫描的 run”与“结果被 ``limit`` 截断”。
        """
        needle = query.strip().casefold()
        scanned = self._records.records(limit=runs + 1)  # 多取一条用于判断是否还有更多
        selected = scanned[:runs]
        matches: list[ArtifactSearchItemV2] = []
        for record in selected:
            if record.run_id.startswith("private-mutation-"):
                continue
            for ref in self._artifacts.manifest(record.run_id):
                if kind is not None and ref.kind is not kind:
                    continue
                if needle and not any(
                    needle in value.casefold()
                    for value in (ref.name, ref.filename, ref.checksum)
                ):
                    continue
                matches.append(
                    ArtifactSearchItemV2(
                        **ArtifactViewV2.from_ref(ref).model_dump(),
                        run_id=record.run_id,
                        design=record.design,
                        run_status=record.status,
                        submitted_at=record.submitted_at,
                    )
                )
        return ArtifactSearchPageV2(
            items=matches[:limit],
            total=len(matches),
            scanned_runs=len(selected),
            scanned_limit=runs,
            truncated=len(scanned) > runs or len(matches) > limit,
        )

    def artifact(self, run_id: str, name: str, version: int | None = None) -> ArtifactRef:
        self._require(run_id)
        refs = self._artifacts.versions(run_id, name)
        if not refs:
            raise ArtifactNotFoundError("Artifact 不存在", run_id=run_id, name=name)
        if version is None:
            return refs[-1]
        for ref in refs:
            if ref.version == version:
                return ref
        raise ArtifactNotFoundError(
            "Artifact 版本不存在", run_id=run_id, name=name, version=version
        )

    def report(self, run_id: str) -> dict:
        record = self._require(run_id)
        report = load_report(record, self._artifacts)
        if report is None:
            raise ArtifactNotFoundError(
                "该运行尚未产出 v2 报告（进行中或阶段即中止）", run_id=run_id
            )
        return report

    def report_artifact(self, run_id: str) -> ArtifactRef:
        record = self._require(run_id)
        if record.report_ref is None:
            raise ArtifactNotFoundError("该运行没有报告 Artifact", run_id=run_id)
        return ArtifactRef.model_validate(record.report_ref)

    # ------------------------------------------------------------------ 导出

    def export(self, run_id: str) -> ExportResult:
        record = self._require(run_id)
        payload = load_report(record, self._artifacts)
        if payload is None:
            raise ArtifactNotFoundError(
                "没有报告就无法导出：不允许凭空生成工程包", run_id=run_id
            )
        try:
            report = WorkflowReportV2.model_validate(payload)
        except ValidationError as exc:
            raise ConfigurationError("状态库中的报告结构非法，拒绝导出", run_id=run_id) from exc
        report_ref = None if record.report_ref is None else ArtifactRef.model_validate(
            record.report_ref
        )
        logger.info(
            "v2 export", extra={"run_id": run_id, "status": report.status}
        )
        return export_project(
            store=self._artifacts.authoritative_view(),
            root=self._root,
            run_id=run_id,
            report=report,
            report_ref=report_ref,
        )

    # ------------------------------------------------------------------ 回归

    def compare(
        self, report_ref: ArtifactRef, baseline_ref: ArtifactRef
    ) -> RegressionCompareViewV2:
        report = load_regression_report(self._artifacts, report_ref)
        baseline = load_regression_baseline(self._artifacts, baseline_ref)
        diffs = compare_with_baseline(report, baseline)
        summary: dict[str, int] = {}
        for diff in diffs:
            summary[diff.category] = summary.get(diff.category, 0) + 1
        blocking = sorted(
            {
                diff.category
                for diff in diffs
                if diff.category in {"FINGERPRINT_DRIFT", "ENVIRONMENT_UNKNOWN", "MISSING"}
            }
        )
        return RegressionCompareViewV2(
            report_run_id=report.run_id,
            baseline_entries=len(baseline.entries),
            items=[self._diff_view(diff) for diff in diffs],
            summary=summary,
            blocking=blocking,
        )

    def promote_baseline(self, report_ref: ArtifactRef) -> RegressionBaselineViewV2:
        report: RegressionReportV2 = load_regression_report(self._artifacts, report_ref)
        baseline, ref = archive_regression_baseline(
            self._artifacts, run_id=report.run_id, report=report
        )
        return RegressionBaselineViewV2(
            run_id=report.run_id,
            entries=[self._baseline_entry(entry) for entry in baseline.entries],
            artifact=ArtifactViewV2.from_ref(ref),
        )

    # ------------------------------------------------------------------ 生命周期

    def close(self) -> None:
        """停止接受新任务；排队任务取消；已在跑的线程无法强杀（不杀 EDA 子进程）。"""
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._records.close()

    # ------------------------------------------------------------------ 内部

    def _require(self, run_id: str) -> RunRecord:
        if run_id.startswith("private-mutation-"):
            raise ArtifactNotFoundError("私有验证归档不通过普通 API 查询或下载")
        record = self._records.get(run_id)
        if record is None:
            raise ArtifactNotFoundError("run 不存在（v2 状态库无记录）", run_id=run_id)
        return record

    def _artifact_views(self, run_id: str) -> list[ArtifactViewV2]:
        return [ArtifactViewV2.from_ref(ref) for ref in self._artifacts.manifest(run_id)]

    def _artifact_summaries(self, run_id: str) -> list[ArtifactSummaryV2]:
        return [ArtifactSummaryV2.from_ref(ref) for ref in self._artifacts.manifest(run_id)]

    def _summary(self, record: RunRecord) -> RunSummaryV2:
        return RunSummaryV2(
            run_id=record.run_id,
            design=record.design,
            status=record.status,  # type: ignore[arg-type]
            submitted_at=record.submitted_at,
            started_at=record.started_at,
            finished_at=record.finished_at,
            isolation=public_isolation(record.isolation),
            environment=public_environment(record.environment),
            artifact_count=len(self._artifacts.manifest(record.run_id)),
            counts=record.counts,
            reason=public_failure_reason(record.errors) if record.status in _FAILURE_STATES else None,
        )

    def _render(
        self, record: RunRecord, *, artifacts: Sequence[ArtifactSummaryV2]
    ) -> RunDetailV2:
        request: V2RunRequest | None = None
        if record.request:
            try:
                request = V2RunRequest.model_validate(record.request)
            except ValidationError:
                # 历史记录与当前契约不兼容时保持 None，不猜请求内容
                request = None
        report_ref = None if record.report_ref is None else ArtifactRef.model_validate(
            record.report_ref
        )
        report = load_report(record, self._artifacts)
        return RunDetailV2(
            run_id=record.run_id,
            design=record.design,  # type: ignore[arg-type]
            status=record.status,  # type: ignore[arg-type]
            submitted_at=record.submitted_at,
            started_at=record.started_at,
            finished_at=record.finished_at,
            isolation=public_isolation(record.isolation),
            environment=public_environment(record.environment),
            artifact_count=len(artifacts),
            counts=record.counts,
            reason=public_failure_reason(record.errors) if record.status in _FAILURE_STATES else None,
            request=request,
            report=public_report(_public_report(report, self._artifacts, root=self._root)),
            report_artifact=None if report_ref is None else ArtifactSummaryV2.from_ref(report_ref),
            errors=public_errors(record.errors),
            history=public_history(record.history),
            artifacts=list(artifacts),
        )

    @staticmethod
    def _diff_view(diff: BaselineDiffV2) -> BaselineDiffViewV2:
        return BaselineDiffViewV2(
            case_id=diff.case_id,
            design=diff.design,
            suite=diff.suite,
            seed=diff.seed,
            category=diff.category,
            detail=diff.detail,
        )

    @staticmethod
    def _baseline_entry(entry: BaselineEntryV2) -> BaselineEntryViewV2:
        return BaselineEntryViewV2(
            case_id=entry.case_id,
            design=entry.design,
            suite=entry.suite,
            seed=entry.seed,
            status=entry.status,
            rtl_checksum=entry.rtl_checksum,
            verification_digest=entry.verification_digest,
            candidate_digest=entry.candidate_digest,
        )


__all__ = ["MAX_INLINE_RTL_BYTES", "V2RunManager", "V2RunOutcome", "V2Runner"]
