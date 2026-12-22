"""统一报告的只读 API：全量索引、任意清单比较、原生子资源。

控制器只做鉴权、参数收窄与游标签名，业务与取证解释全在
:class:`app.workflow.unified.reports.UnifiedReportService`。这里不解析任何
报告字节，也不把 Run 状态翻译成结论（红线 1、8、9）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from pydantic import Field, StringConstraints

from app.api.v3.config import IDE_CURSOR_KEY_ENV
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id
from app.api.v3.designs import _workspace_scope
from app.api.v3.ide_contract import CursorBinding, CursorCodec, CursorPosition, Page
from app.api.v3.unified_runs import WORKSPACE
from app.errors import ConfigurationError, StorageBackendError
from app.models.artifacts import NAME_PATTERN
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.workflow.unified.models import Checksum, Contract, Name, StableId
from app.workflow.unified.reports import (
    MAX_PAGE_LIMIT,
    FormalPayload,
    NetlistSlicePayload,
    ReportComparison,
    ReportDetail,
    SubResourceView,
    SynthesisPayload,
    TestcasePayload,
    UnifiedReportService,
    WaveformIndexPayload,
    WaveformWindowPayload,
)
from app.workflow.unified.runs import ReportQuery

REPORTS = f"{WORKSPACE}/reports"
REPORT = f"{REPORTS}/{{run_id}}"
_RUN_ID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
_STATE = Annotated[str, StringConstraints(
    pattern=r"^(QUEUED|RUNNING|CANCELING|PASSED|FAILED|BLOCKED|TIMEOUT|CANCELED)$"
)]
_ORDER = Annotated[str, Query(pattern=r"^(newest|oldest)$")]
_Q = Annotated[str | None, Query(max_length=128)]
_VERSION = Annotated[int | None, Query(ge=1, le=2**63 - 1)]
_STAGE = Annotated[str | None, Query(max_length=128, pattern=NAME_PATTERN.pattern)]
_TIME = Annotated[int, Query(ge=0)]
_MAX_POINTS = Annotated[int, Query(ge=1, le=200_000)]
_SIGNALS = Annotated[tuple[str, ...], Query(max_length=64)]
_RTL_NAME = Annotated[str, StringConstraints(min_length=1, max_length=512)]

TestcaseView = SubResourceView[TestcasePayload]
FormalView = SubResourceView[FormalPayload]
SynthesisView = SubResourceView[SynthesisPayload]
WaveformIndexView = SubResourceView[WaveformIndexPayload]
WaveformWindowView = SubResourceView[WaveformWindowPayload]
PresenceView = SubResourceView


class ReportItemView(Contract):
    """报告索引的一行；全部字段来自数据库登记的权威指针，不解析清单正文。"""

    run_id: StableId
    state: str
    design_id: StableId
    design_revision_id: StableId
    workflow_id: Name
    workflow_version: int
    manifest_version: int = Field(ge=1)
    manifest_checksum: Checksum
    created_at: datetime
    finished_at: datetime | None
    published_at: datetime | None
    verification_plan_version: int | None = Field(default=None, ge=1)


class ReportQueryView(Contract):
    """回显本次翻页绑定的条件；条件变了旧游标即失效。"""

    states: tuple[str, ...] = ()
    design_id: StableId | None = None
    workflow_id: Name | None = None
    query: str | None = Field(default=None, max_length=128)
    order: str
    limit: int = Field(ge=1, le=MAX_PAGE_LIMIT)


class ReportPageView(Page[ReportItemView]):
    total: int = Field(ge=0)
    filters: ReportQueryView


def register_unified_report_routes(
    app: FastAPI, *, service: UnifiedReportService, cursor_key: bytes | None,
) -> None:
    def codec() -> CursorCodec:
        # 与 IDE 列表同一策略：没有签名密钥就 fail-closed，不退化成明文游标。
        if cursor_key is None:
            raise ConfigurationError("报告分页需要配置游标签名密钥", env=IDE_CURSOR_KEY_ENV)
        return CursorCodec(cursor_key)

    def visible_reports(
        tenant: str, project: str, workspace: str, request: Request,
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        return scope

    def evidence_scope(
        run_id: StableId, request: Request,
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = visible_reports(
            tenant=request.path_params["tenant"], project=request.path_params["project"],
            workspace=request.path_params["workspace"], request=request, identity=identity, context=context,
        )
        context.authz.authorize(identity.principal, scope, Action.DOWNLOAD_ARTIFACT, target_type="run_evidence",
                                target_id=run_id, request_id=request_id(request))
        return scope

    @app.get(REPORTS, response_model=ReportPageView)
    def list_reports(
        request: Request, scope: ResourceScope = Depends(visible_reports),
        states: Annotated[tuple[_STATE, ...], Query()] = (), design_id: Annotated[_RUN_ID | None, Query()] = None,
        workflow_id: Annotated[Name | None, Query()] = None, q: _Q = None, order: _ORDER = "newest",
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = 50,
        cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
        identity: Identity = Depends(get_identity),
    ) -> ReportPageView:
        oldest = order == "oldest"
        # 签名密钥缺失时立刻 fail-closed：即使本次请求不需要游标，也不留下明文分页的口子。
        signer = codec()
        filters = ReportQueryView(states=tuple(states), design_id=design_id, workflow_id=workflow_id,
                                  query=q, order=order, limit=limit)
        binding = CursorBinding(
            scope_key=scope.scope_key, subject=identity.principal.subject,
            resource=f"{scope.scope_key}/reports", filters=filters.model_dump(mode="json"),
            sort=f"created_at:{'asc' if oldest else 'desc'}",
        )
        position = signer.decode(cursor, binding=binding) if cursor is not None else None
        page = service.page(scope=scope, request=ReportQuery(
            states=filters.states, design_id=design_id, workflow_id=workflow_id, query=q,
            oldest_first=oldest, limit=limit,
            after_created_at=position.created_at if position is not None else None,
            after_run_id=position.id if position is not None else None,
        ))
        items = tuple(_item(entry) for entry in page.items)
        next_cursor = None
        if page.next_run_id is not None and page.next_created_at is not None:
            next_cursor = signer.encode(
                CursorPosition(id=page.next_run_id, created_at=page.next_created_at), binding=binding,
            )
        return ReportPageView(items=items, next_cursor=next_cursor, has_more=next_cursor is not None,
                              count=page.total, total=page.total, filters=filters)

    @app.get(REPORT, response_model=ReportDetail)
    def report_detail(run_id: StableId, version: _VERSION = None,
                      scope: ResourceScope = Depends(evidence_scope)) -> ReportDetail:
        return service.detail(scope=scope, run_id=run_id, version=version)

    @app.get(f"{REPORT}/comparison", response_model=ReportComparison)
    def report_comparison(
        run_id: StableId, with_run_id: Annotated[_RUN_ID, Query()], version: _VERSION = None,
        with_version: _VERSION = None, scope: ResourceScope = Depends(evidence_scope),
    ) -> ReportComparison:
        # 是否「两个不同的清单版本」只有解析 head 后才可知，交由服务层判定。
        # 对侧 Run 的鉴权在读文件时按同一作用域收窄，不假设两侧同主。
        return service.compare(scope=scope, run_id=run_id, version=version,
                               with_run_id=with_run_id, with_version=with_version)

    @app.get(f"{REPORT}/testcases", response_model=TestcaseView)
    def report_testcases(run_id: StableId, version: _VERSION = None, stage_id: _STAGE = None,
                         scope: ResourceScope = Depends(evidence_scope)) -> TestcaseView:
        return service.testcases(scope=scope, run_id=run_id, version=version, stage_id=stage_id)

    @app.get(f"{REPORT}/formal", response_model=FormalView)
    def report_formal(run_id: StableId, version: _VERSION = None, stage_id: _STAGE = None,
                      scope: ResourceScope = Depends(evidence_scope)) -> FormalView:
        return service.formal(scope=scope, run_id=run_id, version=version, stage_id=stage_id)

    @app.get(f"{REPORT}/synthesis", response_model=SynthesisView)
    def report_synthesis(run_id: StableId, version: _VERSION = None, stage_id: _STAGE = None,
                         scope: ResourceScope = Depends(evidence_scope)) -> SynthesisView:
        return service.synthesis(scope=scope, run_id=run_id, version=version, stage_id=stage_id)

    @app.get(f"{REPORT}/synthesis/netlist-slice", response_model=SubResourceView[NetlistSlicePayload])
    def report_netlist_slice(
        run_id: StableId, version: Annotated[int, Query(ge=1, le=2**63 - 1)],
        stage_id: Annotated[str, Query(max_length=128, pattern=NAME_PATTERN.pattern)],
        path: Annotated[list[_RTL_NAME], Query(max_length=32)] = [],
        instance: Annotated[_RTL_NAME | None, Query()] = None,
        net: Annotated[_RTL_NAME | None, Query()] = None,
        scope: ResourceScope = Depends(evidence_scope),
    ) -> SubResourceView[NetlistSlicePayload]:
        return service.netlist_slice(scope=scope, run_id=run_id, version=version, stage_id=stage_id,
                                     path=tuple(path), instance=instance, net=net)

    @app.get(f"{REPORT}/coverage", response_model=PresenceView)
    def report_coverage(run_id: StableId, version: _VERSION = None,
                        scope: ResourceScope = Depends(evidence_scope)) -> PresenceView:
        return service.coverage(scope=scope, run_id=run_id, version=version)

    @app.get(f"{REPORT}/mutation", response_model=PresenceView)
    def report_mutation(run_id: StableId, version: _VERSION = None,
                        scope: ResourceScope = Depends(evidence_scope)) -> PresenceView:
        return service.mutation(scope=scope, run_id=run_id, version=version)

    @app.get(f"{REPORT}/waveform", response_model=WaveformIndexView)
    def report_waveform(run_id: StableId, version: _VERSION = None, stage_id: _STAGE = None,
                        scope: ResourceScope = Depends(evidence_scope)) -> WaveformIndexView:
        return service.waveform_index(scope=scope, run_id=run_id, version=version, stage_id=stage_id)

    @app.get(f"{REPORT}/waveform/window", response_model=WaveformWindowView)
    def report_waveform_window(
        run_id: StableId, start_time: _TIME, end_time: _TIME, version: _VERSION = None,
        stage_id: _STAGE = None, signals: _SIGNALS = (), max_points: _MAX_POINTS = 20_000,
        scope: ResourceScope = Depends(evidence_scope),
    ) -> WaveformWindowView:
        return service.waveform_window(
            scope=scope, run_id=run_id, version=version, stage_id=stage_id,
            start_time=start_time, end_time=end_time,
            signals=tuple(signals) if signals else None, max_points=max_points,
        )


def _item(entry) -> ReportItemView:
    run = entry.run
    manifest = run.manifest
    if manifest is None:
        # 过滤条件已保证有权威指针；走到这里说明登记本身不一致，绝不猜一个版本返回。
        raise StorageBackendError("报告索引行缺少已登记的权威清单指针", run_id=run.run_id)
    return ReportItemView(
        run_id=run.run_id, state=run.state.value, design_id=run.design_id,
        design_revision_id=run.design_revision_id, workflow_id=run.workflow_id,
        workflow_version=run.workflow_version, manifest_version=manifest.version,
        manifest_checksum=manifest.checksum, created_at=run.created_at, finished_at=run.finished_at,
        published_at=entry.published_at, verification_plan_version=run.verification_plan_version,
    )
