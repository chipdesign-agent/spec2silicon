"""物理评审与显式确认的 RTL 派生接口。"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import Depends, FastAPI, Request, Response

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import _workspace_scope
from app.errors import InvalidRequestError, ResourceNotFoundError
from app.persistence.orfs_run_store import OrfsRunStore
from app.persistence.platform_db import PlatformDatabase
from app.storage.artifact_store import ArtifactStore
from app.security.authorization import Action
from app.tools.eda.physical_changes import baseline_for, check_placement
from app.tools.eda.physical_risk import (
    ManualTrial, PhysicalRiskAdvice, PhysicalRiskEvidence, PhysicalRiskQuestion, collect_physical_risk,
    review_physical, RtlConfirmation, derive_physical_rtl,
)
from app.tools.eda.physical_evidence import (
    MAX_EVIDENCE_BYTES, Category, Source, EvidenceView, PhysicalEvidenceStore,
)
from app.workflow.unified.models import StableId


def register_physical_risk_routes(app: FastAPI, *, runs: OrfsRunStore, database: PlatformDatabase,
                                  artifacts: ArtifactStore) -> None:
    path = "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/physical-runs/{run_id}/risk-review"

    def evidence_store(tenant: str, project: str, workspace: str, design_id: str, run_id: str,
                       request: Request, identity: Identity, context: EnterpriseContext,
                       action: Action) -> PhysicalEvidenceStore:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, action, target_type="physical_evidence",
                                target_id=run_id, request_id=request_id(request))
        run = runs.get(scope=scope, run_id=run_id)
        if run is None or run.design_id != design_id:
            raise ResourceNotFoundError("Physical run does not belong to this design")
        return PhysicalEvidenceStore(artifacts, scope, design_id, run_id)

    @app.get(path + "/evidence", response_model=list[EvidenceView])
    def list_evidence(tenant: str, project: str, workspace: str, design_id: StableId, run_id: StableId,
                      request: Request, identity: Identity = Depends(get_identity),
                      context: EnterpriseContext = Depends(get_context)) -> list[EvidenceView]:
        return evidence_store(tenant, project, workspace, design_id, run_id, request, identity, context,
                              Action.VIEW_EXECUTION).list()

    @app.post(path + "/evidence", response_model=EvidenceView, status_code=201)
    async def upload_evidence(tenant: str, project: str, workspace: str, design_id: StableId, run_id: StableId,
                              category: Category, source: Source, filename: str, request: Request,
                              conditions: str = "", identity: Identity = Depends(require_csrf),
                              context: EnterpriseContext = Depends(get_context)) -> EvidenceView:
        store = evidence_store(tenant, project, workspace, design_id, run_id, request, identity, context,
                               Action.MODIFY_RUN)
        length = request.headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > MAX_EVIDENCE_BYTES):
            raise InvalidRequestError("证据文件超过 12 MiB 上限")
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_EVIDENCE_BYTES:
                raise InvalidRequestError("证据文件超过 12 MiB 上限")
            chunks.append(chunk)
        return store.add(category=category, source=source, filename=filename, conditions=conditions,
                         uploaded_by=identity.principal.subject, data=b"".join(chunks))

    @app.get(path + "/evidence/{evidence_id}")
    def download_evidence(tenant: str, project: str, workspace: str, design_id: StableId, run_id: StableId,
                          evidence_id: str, request: Request, identity: Identity = Depends(get_identity),
                          context: EnterpriseContext = Depends(get_context)) -> Response:
        store = evidence_store(tenant, project, workspace, design_id, run_id, request, identity, context,
                               Action.DOWNLOAD_ARTIFACT)
        record = store.get(evidence_id)
        data = artifacts.read_bytes(record.artifact)
        return Response(data, media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename=report; filename*=UTF-8''" + quote(record.filename, safe=""),
            "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
            "X-Artifact-Checksum": record.artifact.checksum, "X-Artifact-Version": str(record.artifact.version),
        })

    def evidence_for(tenant: str, project: str, workspace: str, design_id: str, run_id: str,
                     request: Request, identity: Identity, context: EnterpriseContext,
                     *, model_review: bool) -> PhysicalRiskEvidence:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        if model_review:
            context.authz.authorize(identity.principal, scope, Action.DOWNLOAD_ARTIFACT,
                target_type="run_evidence", target_id=run_id, request_id=request_id(request))
        run = runs.get(scope=scope, run_id=run_id)
        if run is None or run.design_id != design_id:
            raise ResourceNotFoundError("Physical run does not belong to this design")
        return collect_physical_risk(run_id=run_id, revision_id=run.revision_id,
            status=run.status, report=run.report)

    @app.get(path, response_model=PhysicalRiskEvidence)
    def physical_evidence(tenant: str, project: str, workspace: str, design_id: StableId, run_id: StableId,
                          request: Request, identity: Identity = Depends(get_identity),
                          context: EnterpriseContext = Depends(get_context)) -> PhysicalRiskEvidence:
        return evidence_for(tenant, project, workspace, design_id, run_id, request, identity, context, model_review=False)

    @app.post(path, response_model=PhysicalRiskAdvice)
    def physical_review(tenant: str, project: str, workspace: str, design_id: StableId, run_id: StableId,
                        payload: PhysicalRiskQuestion | ManualTrial, request: Request, identity: Identity = Depends(require_csrf),
                        context: EnterpriseContext = Depends(get_context)) -> PhysicalRiskAdvice:
        evidence = evidence_for(tenant, project, workspace, design_id, run_id, request, identity, context,
                                model_review=True)
        excerpt = None
        rtl_data = None
        baseline = None
        manual = isinstance(payload, ManualTrial)
        if manual or payload.include_rtl or payload.region_context or payload.intent == "change":
            from app.design.asset_revision_service import AssetRevisionService
            scope = _workspace_scope(context, tenant, project, workspace)
            run = runs.get(scope=scope, run_id=run_id)
            if run is None:
                raise ResourceNotFoundError("Physical run not found")
            revisions = AssetRevisionService(database, artifacts)
            snapshot = revisions.read(scope=scope, design_id=design_id, revision_id=run.revision_id)
            source, _ = revisions.documents(snapshot)
            path = run.params.get("rtl_path") or source.entry_file
            file = next((item for item in source.files if item.path == path), None)
            if file is None:
                raise ResourceNotFoundError("Run RTL is unavailable in the selected revision")
            if not manual and payload.include_rtl:
                rtl_data = artifacts.read_bytes(file.artifact)
                excerpt = rtl_data[:12000].decode("utf-8", errors="replace")
            if manual or payload.region_context or payload.intent == "change":
                region = payload.region if manual else (payload.region_context.region if payload.region_context else None)
                baseline = baseline_for(run, region, path)
                from app.errors import ConflictError
                if (run.params.get("rtl_ref") or {}).get("checksum") != file.artifact.checksum:
                    raise ConflictError("Baseline RTL does not match the selected revision")
                if isinstance(payload, ManualTrial):
                    result = payload.preview(evidence, baseline)
                    if result.proposal:
                        check_placement(run, result.proposal, artifacts)
                    return result
        scope = _workspace_scope(context, tenant, project, workspace)
        reports = None
        if payload.include_reports:
            reports = evidence_store(tenant, project, workspace, design_id, run_id, request, identity, context,
                                     Action.DOWNLOAD_ARTIFACT).review_context()
        from app.api.v3.model_connections import web_selection
        categories = ("design", "reports") if payload.include_rtl else ("reports",)
        selection = web_selection(request, context, identity, scope, Action.VIEW_EXECUTION, categories=categories)
        result = review_physical(evidence, payload.question, env={}, rtl_excerpt=excerpt, rtl_data=rtl_data,
                               external_reports=reports, selection=selection, baseline=baseline,
                               region_context=payload.region_context, change=payload.intent == "change")
        if baseline and result.proposal:
            check_placement(run, result.proposal, artifacts)
        return result

    @app.post(path + '/revision')
    def commit_rtl(tenant: str, project: str, workspace: str, design_id: StableId, run_id: StableId,
                   payload: RtlConfirmation, request: Request, identity: Identity = Depends(require_csrf),
                   context: EnterpriseContext = Depends(get_context)) -> dict[str, str]:
        from app.design.asset_revision_service import AssetRevisionService
        scope = _workspace_scope(context, tenant, project, workspace)
        for action in (Action.VIEW_EXECUTION, Action.DOWNLOAD_ARTIFACT, Action.EDIT_DESIGN, Action.COMMIT_DESIGN_REVISION):
            context.authz.authorize(identity.principal, scope, action, target_type='design', target_id=design_id,
                                    request_id=request_id(request), require_workspace_member=True)
        run = runs.get(scope=scope, run_id=run_id)
        if not run or run.design_id != design_id:
            raise ResourceNotFoundError('Physical run does not belong to this design')
        revision = derive_physical_rtl(AssetRevisionService(database, artifacts), scope, run,
                                       payload.preview, identity.principal.subject)
        return {'revision_id': revision, 'parent_revision_id': run.revision_id}
