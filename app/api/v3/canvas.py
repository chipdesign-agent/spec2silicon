"""企业 v3 Canvas（F 批）：双视图、锚点、局部 patch 提案与重跑计划。

边界：

* 只读已归档报告、工程清单与 Specification；客户端不能提交文件、断言或
  证据归属，锚点与文件身份一律由服务端重建后校验；
* 局部动作只生成提案/计划并归档，不启动执行、不改写历史、不覆盖失败版本；
* 过期 graph/bundle/file checksum 一律 409；越界 patch 与接口变化 422；
* 未执行阶段显示 idle，``modified`` 只由已确认提案标记，不改写旧结论。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Query, Request

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.run_evidence import load_report
from app.api.v3.schemas import (
    CanvasConfirmRequest,
    CanvasConfirmView,
    CanvasPlanView,
    CanvasProposalDetailView,
    CanvasProposalListV3,
    CanvasProposalRequest,
    CanvasProposalSummary,
    CanvasRerunRequest,
)
from app.canvas.actions import (
    build_patch_proposal,
    fallback_plan,
    plan_rerun,
    reproduction_manifest,
    verify_proposal_base,
)
from app.canvas.advice import CanvasAdviceRequest, CanvasAdviceView, advise
from app.canvas.anchors import build_anchors, graph_revision
from app.canvas.models import (
    PROPOSAL_ID_PATTERN,
    CanvasProjection,
    CanvasView,
    PatchProposal,
    RunSnapshot,
    SourceKind,
    StructureStatus,
)
from app.canvas.projection import project_structure, project_trajectory, trajectory_edges
from app.canvas.snapshot import snapshot_from_report
from app.canvas.store import CanvasProposalRecord, CanvasStore
from app.errors import (
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    ResultEvidenceError,
)
from app.models.enums import ArtifactKind
from app.models.specification import DesignSpec
from app.models.workflow_report_v2 import WorkflowReportV2
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import JOB_ID_PATTERN
from app.security.authorization import Action
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope
from app.storage.scoped import ScopedArtifactRef, ScopedArtifactStore

WORKSPACE_RUNS = "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{base_run_id}"
WORKSPACE_CANVAS = "/api/v3/workspaces/{tenant}/{project}/{workspace}/canvas"
REPO_ROOT = Path(__file__).resolve().parents[3]


def register_canvas_routes(app: FastAPI, *, database: PlatformDatabase) -> None:
    """挂载 Canvas 读取、提案、确认与重跑计划路由；不执行任何 run。"""

    store = CanvasStore(database)

    @app.post(f"{WORKSPACE_CANVAS}/advice", response_model=CanvasAdviceView)
    def canvas_advice(
        tenant: str,
        project: str,
        workspace: str,
        payload: CanvasAdviceRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasAdviceView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(
            identity,
            context,
            scope,
            Action.REFINE_RTL,
            "canvas_diagram",
            payload.focus_module_id or "scope",
            request,
        )
        from app.api.v3.model_connections import web_selection
        selection = web_selection(request, context, identity, scope, Action.REFINE_RTL)
        return advise(payload, env={}, root=REPO_ROOT, selection=selection)

    @app.get(f"{WORKSPACE_RUNS}/canvas", response_model=CanvasView)
    def get_canvas(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        request: Request,
        attempt: int = Query(default=1, ge=1, le=999),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(base_run_id)
        _authorize(identity, context, scope, Action.READ, "run", base_run_id, request)
        scoped, snapshot, spec = _load(context, scope, base_run_id, attempt)
        records = store.list_for_run(scope=scope, base_run_id=base_run_id)
        return _canvas_view(snapshot, spec, scope=scope, records=records)

    @app.post(f"{WORKSPACE_RUNS}/canvas/proposals",
              response_model=CanvasProposalDetailView, status_code=201)
    def create_proposal(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        payload: CanvasProposalRequest,
        request: Request,
        attempt: int = Query(default=1, ge=1, le=999),
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasProposalDetailView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(base_run_id)
        _authorize(
            identity,
            context,
            scope,
            Action.REFINE_RTL,
            "canvas_node",
            f"{base_run_id}:{payload.node_id}",
            request,
        )
        scoped, snapshot, _ = _load(context, scope, base_run_id, attempt)
        proposal_id = uuid.uuid4().hex
        proposal = build_patch_proposal(
            snapshot,
            scope=scope,
            proposal_id=proposal_id,
            node_id=payload.node_id,
            graph_revision_value=payload.graph_revision,
            bundle_digest=payload.bundle_digest,
            instruction=payload.instruction,
            changes=payload.to_changes(),
            cross_file=payload.cross_file,
        )
        patch_ref = scoped.put_json(
            name=f"{snapshot.design}_canvas_patch",
            payload=proposal.model_dump(mode="json"),
            kind=ArtifactKind.REPORT,
            filename=f"patch_proposal_{proposal_id}.json",
        )
        record = store.create(
            CanvasProposalRecord(
                proposal_id=proposal_id,
                scope=scope,
                base_run_id=base_run_id,
                attempt=attempt,
                design_id=snapshot.design,
                node_id=proposal.node_id,
                stage=proposal.stage,
                node_attempt=proposal.attempt,
                graph_revision=proposal.graph_revision,
                bundle_digest=proposal.bundle_digest,
                rtl_checksum=snapshot.rtl_checksum,
                instruction_checksum=proposal.instruction_checksum,
                patch_checksum=proposal.checksum,
                patch_ref=patch_ref.inner,
                status="proposed",
                reason="",
                created_by=identity.principal.subject,
                created_at=datetime.now(UTC),
            )
        )
        return CanvasProposalDetailView.from_proposal(record, proposal)

    @app.get(f"{WORKSPACE_RUNS}/canvas/proposals", response_model=CanvasProposalListV3)
    def list_proposals(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasProposalListV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(base_run_id)
        _authorize(identity, context, scope, Action.READ, "canvas_proposal", base_run_id, request)
        records = store.list_for_run(scope=scope, base_run_id=base_run_id, limit=limit)
        items = [CanvasProposalSummary.from_record(record) for record in records]
        return CanvasProposalListV3(items=items, total=len(items))

    @app.get(
        f"{WORKSPACE_RUNS}/canvas/proposals/{{proposal_id}}",
        response_model=CanvasProposalDetailView,
    )
    def get_proposal(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        proposal_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasProposalDetailView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(base_run_id)
        _proposal_id(proposal_id)
        _authorize(
            identity, context, scope, Action.READ, "canvas_proposal", proposal_id, request
        )
        record = _record(store, scope=scope, base_run_id=base_run_id, proposal_id=proposal_id)
        scoped = _scoped(context, scope, base_run_id, record.attempt)
        return CanvasProposalDetailView.from_proposal(record, _load_proposal(scoped, record))

    @app.post(
        f"{WORKSPACE_RUNS}/canvas/proposals/{{proposal_id}}/confirm",
        response_model=CanvasConfirmView,
    )
    def confirm_proposal(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        proposal_id: str,
        payload: CanvasConfirmRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasConfirmView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(base_run_id)
        _proposal_id(proposal_id)
        _authorize(
            identity,
            context,
            scope,
            Action.REFINE_RTL,
            "canvas_proposal",
            proposal_id,
            request,
        )
        record = _record(store, scope=scope, base_run_id=base_run_id, proposal_id=proposal_id)
        if record.status != "proposed":
            raise ConflictError(
                "提案已确认或已失效，请重新加载 Canvas", proposal_id=proposal_id
            )
        scoped = _scoped(context, scope, base_run_id, record.attempt)
        report = load_report(scoped)
        snapshot = snapshot_from_report(report)
        proposal = _load_proposal(scoped, record)
        current = graph_revision(snapshot)
        if payload.graph_revision != current:
            _expire(store, scope, proposal_id, "graph_revision 已过期")
            raise ConflictError(
                "graph_revision 已过期，请重新加载 Canvas", expected=current
            )
        if payload.bundle_digest != snapshot.bundle_digest:
            _expire(store, scope, proposal_id, "bundle_digest 已变化")
            raise ConflictError(
                "bundle_digest 与当前 run 的工程清单不一致",
                expected=snapshot.bundle_digest,
            )
        try:
            verify_proposal_base(snapshot, proposal)
        except ConflictError as exc:
            _expire(store, scope, proposal_id, exc.message)
            raise
        plan = plan_rerun(
            snapshot, scope=scope, node_id=record.node_id, rtl_changed=True
        )
        manifest = reproduction_manifest(snapshot, plan=plan, proposal=proposal)
        manifest_ref = scoped.put_json(
            name=f"{snapshot.design}_canvas_manifest",
            payload=manifest.model_dump(mode="json"),
            kind=ArtifactKind.REPORT,
            filename=f"reproduction_{proposal_id}.json",
        )
        updated = store.confirm(
            record,
            actor=identity.principal.subject,
            now=datetime.now(UTC),
            plan=plan,
            manifest_ref=manifest_ref.inner,
            manifest_checksum=manifest.checksum,
        )
        return CanvasConfirmView(
            proposal_id=updated.proposal_id,
            status=updated.status,
            plan=plan,
            manifest=manifest,
            note=(
                "确认只归档 patch、计划与复现 manifest；"
                "请通过既有 run 接口以 design 入口提交新 run"
            ),
        )

    @app.post(f"{WORKSPACE_RUNS}/canvas/rerun-plan", response_model=CanvasPlanView)
    def plan_rerun_from_node(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        payload: CanvasRerunRequest,
        request: Request,
        attempt: int = Query(default=1, ge=1, le=999),
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasPlanView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(base_run_id)
        _authorize(
            identity,
            context,
            scope,
            Action.RERUN_FROM_NODE,
            "canvas_node",
            f"{base_run_id}:{payload.node_id}",
            request,
        )
        _, snapshot, _ = _load(context, scope, base_run_id, attempt)
        plan = plan_rerun(
            snapshot,
            scope=scope,
            node_id=payload.node_id,
            requested_entry=payload.requested_entry,
            tool_changed=payload.tool_changed,
            resources_changed=payload.resources_changed,
        )
        return CanvasPlanView(
            plan=plan,
            note="计划不会启动执行；提交新 run 时必须沿用同一入口与 required 阶段",
        )

    @app.post(f"{WORKSPACE_RUNS}/canvas/fallback", response_model=CanvasPlanView)
    def fallback_to_old_bundle(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        request: Request,
        attempt: int = Query(default=1, ge=1, le=999),
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasPlanView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(base_run_id)
        _authorize(
            identity, context, scope, Action.RERUN_FROM_NODE, "run", base_run_id, request
        )
        _, snapshot, _ = _load(context, scope, base_run_id, attempt)
        plan = fallback_plan(snapshot, scope=scope)
        return CanvasPlanView(
            plan=plan,
            note="回退以旧 bundle 新建 run；历史与失败版本保持不变",
        )


# --------------------------------------------------------------------------- 内部工具


def _scope_id(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise InvalidRequestError("作用域 ID 非法", value=value)
    return candidate


def _workspace_scope(
    context: EnterpriseContext, tenant: str, project: str, workspace: str
) -> ResourceScope:
    return context.spaces.resolve_workspace(
        _scope_id(tenant), _scope_id(project), _scope_id(workspace)
    )


def _run_id(value: str) -> str:
    candidate = (value or "").strip()
    if not JOB_ID_PATTERN.match(candidate):
        raise InvalidRequestError("run_id 非法", value=value)
    return candidate


def _proposal_id(value: str) -> str:
    candidate = (value or "").strip()
    if not PROPOSAL_ID_PATTERN.match(candidate):
        raise InvalidRequestError("proposal_id 必须是 32 位十六进制", value=value)
    return candidate


def _authorize(
    identity: Identity,
    context: EnterpriseContext,
    scope: ResourceScope,
    action: Action,
    target_type: str,
    target_id: str,
    request: Request,
) -> None:
    context.authz.authorize(
        identity.principal,
        scope,
        action,
        target_type=target_type,
        target_id=target_id,
        request_id=request_id(request),
    )


def _scoped(
    context: EnterpriseContext,
    scope: ResourceScope,
    base_run_id: str,
    attempt: int,
) -> ScopedArtifactStore:
    return ScopedArtifactStore(
        context.artifacts, scope=scope, base_run_id=base_run_id, attempt=attempt
    )


def _load_spec(
    scoped: ScopedArtifactStore, report: WorkflowReportV2
) -> DesignSpec | None:
    if report.specification is None:
        return None
    raw = scoped.read_authoritative_bytes(
        ScopedArtifactRef(
            scope=scoped.scope, attempt=scoped.attempt, inner=report.specification
        )
    )
    try:
        spec = DesignSpec.model_validate_json(raw)
    except ValueError as exc:
        raise ResultEvidenceError("归档规格无法解析", run_id=scoped.run_id) from exc
    if spec.design != report.design:
        raise ResultEvidenceError(
            "归档规格与报告设计不一致", run_id=scoped.run_id, design=spec.design
        )
    return spec


def _load(
    context: EnterpriseContext,
    scope: ResourceScope,
    base_run_id: str,
    attempt: int,
) -> tuple[ScopedArtifactStore, RunSnapshot, DesignSpec | None]:
    scoped = _scoped(context, scope, base_run_id, attempt)
    report = load_report(scoped)
    return scoped, snapshot_from_report(report), _load_spec(scoped, report)


def _load_proposal(
    scoped: ScopedArtifactStore, record: CanvasProposalRecord
) -> PatchProposal:
    raw = scoped.read_authoritative_bytes(
        ScopedArtifactRef(
            scope=scoped.scope, attempt=scoped.attempt, inner=record.patch_ref
        )
    )
    try:
        proposal = PatchProposal.model_validate_json(raw)
    except ValueError as exc:
        raise ResultEvidenceError(
            "提案归档无法解析", proposal_id=record.proposal_id
        ) from exc
    if proposal.proposal_id != record.proposal_id:
        raise ResultEvidenceError(
            "提案归档与登记不一致", proposal_id=record.proposal_id
        )
    return proposal


def _record(
    store: CanvasStore,
    *,
    scope: ResourceScope,
    base_run_id: str,
    proposal_id: str,
) -> CanvasProposalRecord:
    record = store.get(scope=scope, proposal_id=proposal_id)
    if record is None or record.base_run_id != base_run_id:
        raise ResourceNotFoundError("提案不存在", proposal_id=proposal_id)
    return record


def _expire(
    store: CanvasStore, scope: ResourceScope, proposal_id: str, reason: str
) -> None:
    """基线漂移时把提案标记为过期；标记失败不掩盖 409。"""

    store.expire(scope=scope, proposal_id=proposal_id, reason=reason)


def _canvas_view(
    snapshot: RunSnapshot,
    spec: DesignSpec | None,
    *,
    scope: ResourceScope,
    records: tuple[CanvasProposalRecord, ...],
) -> CanvasView:
    revision = graph_revision(snapshot)
    structure = (
        project_structure(spec)
        if spec is not None
        else CanvasProjection(
            design=snapshot.design,
            specification_digest=None,
            structure_status=StructureStatus.UNSUPPORTED,
            structure_source=SourceKind.UNKNOWN,
            notes=(
                "报告没有可读的 Specification 引用，结构视图不可用",
                "轨迹与历史仍可浏览；不按信号名推断拓扑",
            ),
        )
    )
    modified = {
        f"{record.stage}.{record.node_attempt}"
        for record in records
        if record.status == "confirmed"
    }
    trajectory = project_trajectory(
        snapshot, graph_revision=revision, modified_nodes=modified
    )
    return CanvasView(
        run_id=snapshot.run_id,
        design=snapshot.design,
        graph_revision=revision,
        bundle_digest=snapshot.bundle_digest,
        rtl_checksum=snapshot.rtl_checksum,
        specification_digest=structure.specification_digest,
        files=snapshot.bundle_files,
        structure=structure,
        trajectory=trajectory,
        edges=trajectory_edges(trajectory),
        anchors=build_anchors(snapshot, scope=scope),
        notes=(
            "布局/缩放/折叠不改变执行图、身份或门禁",
            "execution_status 只来自阶段结论；modified 是独立的已确认提案标签",
        ),
    )


__all__ = ["register_canvas_routes"]
