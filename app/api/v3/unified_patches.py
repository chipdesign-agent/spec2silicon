"""工作区级 RTL Patch 审批与子 Run 派生 API（P5b）；只做授权与响应映射。

事实链在 :mod:`app.verification.patch_service`：本模块不判定漂移、不计算摘要、
不派生 Revision。响应里没有任何验证结论——补丁是否修好只由子 Run 的
``results.xml`` 说（红线 1/9）。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request, Response
from pydantic import Field, StrictInt, computed_field

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import _workspace_scope
from app.errors import ResourceNotFoundError
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.verification.debug_models import DebugExecution
from app.verification.debug_store import DebugExecutionStore
from app.verification.patch_models import (
    PatchAction,
    PatchDecision,
    PatchProposal,
    ReverifyReceipt,
    RunLineageEdge,
)
from app.verification.patch_service import PatchService
from app.verification.patch_store import PatchStore
from app.workflow.unified.models import Contract, LogicalRun, StableId
from app.workflow.unified.runs import LogicalRunStore

WORKSPACE = "/api/v3/workspaces/{tenant}/{project}/{workspace}"
RUN = f"{WORKSPACE}/runs/{{run_id}}"
PATCHES = f"{RUN}/patches"
PATCH = f"{PATCHES}/{{proposal_id}}"
ArtifactPath = Annotated[str, Query(max_length=240, pattern=r"^[A-Za-z0-9_.\-][A-Za-z0-9_.\-/]{0,190}$")]


class PatchDecisionRequest(Contract):
    expected_version: StrictInt = Field(ge=0, le=2**63 - 1)
    comment: str = Field(default="", max_length=500)


class ReverifyRequest(Contract):
    proposal_id: StableId


class PatchDecisionView(Contract):
    decision: PatchDecision
    proposal: PatchProposal


class PatchDetailView(Contract):
    proposal: PatchProposal
    decisions: tuple[PatchDecision, ...]
    lineage: RunLineageEdge | None = None

    @computed_field
    @property
    def approval_deadline(self) -> datetime:
        return self.proposal.approval_deadline

    @computed_field
    @property
    def proposal_checksum(self) -> str:
        return self.proposal.checksum

    @computed_field
    @property
    def protected_checksum(self) -> str:
        return self.proposal.protected_checksum


class AgentTraceEntry(PatchDetailView):
    """同一审批视图复用服务端的期限与摘要，不改变持久提案正文。"""


class AgentTraceView(Contract):
    run_id: StableId
    entries: tuple[AgentTraceEntry, ...]
    debug: DebugExecution | None = None
    parent: RunLineageEdge | None = None


def register_unified_patch_routes(
    app: FastAPI, *, runs: LogicalRunStore, store: PatchStore, service: PatchService,
    debug: DebugExecutionStore | None = None,
) -> None:
    def visible_scope(
        tenant: str, project: str, workspace: str, request: Request,
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        return scope

    def current_run(run_id: StableId, scope: ResourceScope = Depends(visible_scope)) -> LogicalRun:
        run = runs.get(scope=scope, run_id=run_id)
        if run is None:
            raise ResourceNotFoundError("逻辑 Run 不存在")
        return run

    def authorized_download(
        request: Request, scope: ResourceScope = Depends(visible_scope),
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        context.authz.authorize(identity.principal, scope, Action.DOWNLOAD_ARTIFACT, target_type="run_evidence",
                                target_id=request.path_params["run_id"], request_id=request_id(request))
        return scope

    def _detail(run: LogicalRun, proposal_id: str) -> PatchDetailView:
        proposal = store.get(scope=run.scope, proposal_id=proposal_id)
        if proposal is None or proposal.run_id != run.run_id:
            raise ResourceNotFoundError("补丁提案不存在", proposal_id=proposal_id)
        lineage = next(
            (edge for edge in store.children(scope=run.scope, parent_run_id=run.run_id)
             if edge.proposal_id == proposal_id),
            None,
        )
        return PatchDetailView(
            proposal=proposal,
            decisions=store.list_decisions(scope=run.scope, proposal_id=proposal_id),
            lineage=lineage,
        )

    @app.get(f"{RUN}/agent-trace")
    def agent_trace(run: LogicalRun = Depends(current_run)) -> AgentTraceView:
        entries = []
        children = {edge.proposal_id: edge for edge in store.children(scope=run.scope, parent_run_id=run.run_id)}
        for proposal in store.list_for_run(scope=run.scope, run_id=run.run_id):
            entries.append(AgentTraceEntry(
                proposal=proposal,
                decisions=store.list_decisions(scope=run.scope, proposal_id=proposal.proposal_id),
                lineage=children.get(proposal.proposal_id),
            ))
        return AgentTraceView(
            run_id=run.run_id, entries=tuple(entries),
            debug=None if debug is None else debug.get(scope=run.scope, run_id=run.run_id),
            parent=store.lineage_by_child(scope=run.scope, child_run_id=run.run_id),
        )

    @app.get(PATCHES)
    def list_patches(run: LogicalRun = Depends(current_run)) -> tuple[PatchProposal, ...]:
        return store.list_for_run(scope=run.scope, run_id=run.run_id)

    @app.get(PATCH)
    def patch_detail(proposal_id: StableId, run: LogicalRun = Depends(current_run)) -> PatchDetailView:
        return _detail(run, proposal_id)

    @app.get(f"{PATCH}/patch", response_class=Response)
    def download_patch(
        proposal_id: StableId, run: LogicalRun = Depends(current_run),
        scope: ResourceScope = Depends(authorized_download),
    ) -> Response:
        ref, data = service.patch_bytes(scope=scope, run_id=run.run_id, proposal_id=proposal_id)
        return _download(data, filename=ref.filename, checksum=ref.checksum, version=ref.version)

    @app.get(f"{PATCH}/trace", response_class=Response)
    def download_trace(
        proposal_id: StableId, run: LogicalRun = Depends(current_run),
        scope: ResourceScope = Depends(authorized_download),
    ) -> Response:
        ref, data = service.trace_bytes(scope=scope, run_id=run.run_id, proposal_id=proposal_id)
        return _download(data, filename=ref.filename, checksum=ref.checksum, version=ref.version)

    @app.get(f"{PATCH}/diff", response_class=Response)
    def download_diff(
        proposal_id: StableId, path: ArtifactPath, run: LogicalRun = Depends(current_run),
        scope: ResourceScope = Depends(authorized_download),
    ) -> Response:
        ref, data = service.diff_bytes(scope=scope, run_id=run.run_id, proposal_id=proposal_id, path=path)
        return _download(data, filename=ref.filename, checksum=ref.checksum, version=ref.version)

    def _decide(
        action: PatchAction, proposal_id: str, payload: PatchDecisionRequest,
        request: Request, response: Response, identity: Identity, run: LogicalRun,
        context: EnterpriseContext,
    ) -> PatchDecisionView:
        context.authz.require_executable_workspace(
            identity.principal, run.scope, Action.REVIEW_PATCH,
            target_type="patch_proposal", target_id=proposal_id, request_id=request_id(request),
        )
        decision, proposal = service.decide(
            scope=run.scope, actor=identity.principal.subject, run_id=run.run_id,
            proposal_id=proposal_id, action=action, expected_version=payload.expected_version,
            comment=payload.comment, now=datetime.now(UTC),
        )
        # refused 也是真实记录：CAS 失配回 412，其余拒绝回 409，正文都带决定行。
        if decision.outcome.value == "refused":
            response.status_code = 412 if decision.reason_code == "CAS_MISMATCH" else 409
        return PatchDecisionView(decision=decision, proposal=proposal)

    @app.post(f"{PATCH}/approve")
    def approve_patch(
        proposal_id: StableId, payload: PatchDecisionRequest, request: Request, response: Response,
        identity: Identity = Depends(require_csrf), run: LogicalRun = Depends(current_run),
        context: EnterpriseContext = Depends(get_context),
    ) -> PatchDecisionView:
        return _decide(PatchAction.APPROVE, proposal_id, payload, request, response, identity, run, context)

    @app.post(f"{PATCH}/reject")
    def reject_patch(
        proposal_id: StableId, payload: PatchDecisionRequest, request: Request, response: Response,
        identity: Identity = Depends(require_csrf), run: LogicalRun = Depends(current_run),
        context: EnterpriseContext = Depends(get_context),
    ) -> PatchDecisionView:
        return _decide(PatchAction.REJECT, proposal_id, payload, request, response, identity, run, context)

    @app.post(f"{RUN}/reverify")
    def reverify_run(
        payload: ReverifyRequest, request: Request, response: Response,
        identity: Identity = Depends(require_csrf), run: LogicalRun = Depends(current_run),
        context: EnterpriseContext = Depends(get_context),
    ) -> ReverifyReceipt:
        context.authz.require_executable_workspace(
            identity.principal, run.scope, Action.REVIEW_PATCH,
            target_type="patch_proposal", target_id=payload.proposal_id, request_id=request_id(request),
        )
        receipt = service.reverify(
            scope=run.scope, actor=identity.principal.subject, run_id=run.run_id,
            proposal_id=payload.proposal_id, now=datetime.now(UTC),
        )
        response.status_code = 200 if receipt.reused_existing else 202
        return receipt


def _download(data: bytes, *, filename: str, checksum: str, version: int) -> Response:
    return Response(content=data, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "X-Artifact-Checksum": checksum,
        "X-Artifact-Version": str(version), "ETag": f'"{checksum}"',
    })


__all__ = ["register_unified_patch_routes"]