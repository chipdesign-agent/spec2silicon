"""Evidence-aware AI review bound to an immutable design run."""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, Request

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import _workspace_scope
from app.canvas.advice import CanvasAdviceRequest, CanvasAdviceView, CanvasRunEvidence, CanvasRunEvidenceFact, advise
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.design.store import DesignStore
from app.persistence.orfs_run_store import OrfsRunStore
from app.security.authorization import Action
from app.workflow.unified.models import StableId
from app.workflow.unified.reports import UnifiedReportService
from app.workflow.unified.runs import LogicalRunStore


def register_run_advice_routes(
    app: FastAPI,
    *,
    runs: LogicalRunStore,
    reports: UnifiedReportService,
    orfs_runs: OrfsRunStore,
    designs: DesignStore,
) -> None:
    @app.post(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/runs/{run_id}/ai-review",
        response_model=CanvasAdviceView,
    )
    def review_run(
        tenant: str,
        project: str,
        workspace: str,
        design_id: StableId,
        run_id: StableId,
        payload: CanvasAdviceRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> CanvasAdviceView:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(
            identity.principal, scope, Action.REFINE_RTL, target_type="canvas_diagram",
            target_id=payload.focus_module_id, request_id=request_id(request),
        )
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        context.authz.authorize(
            identity.principal, scope, Action.DOWNLOAD_ARTIFACT, target_type="run_evidence",
            target_id=run_id, request_id=request_id(request),
        )
        design = designs.get(scope=scope, design_id=design_id)
        if design is None:
            raise ResourceNotFoundError("Design does not exist in this workspace")
        if design.design_key != payload.design:
            raise InvalidRequestError("Canvas advice design does not match the selected design")

        logical = runs.get(scope=scope, run_id=run_id)
        if logical is not None:
            if logical.design_id != design_id:
                raise ResourceNotFoundError("Selected run does not belong to this design")
            if logical.manifest is None:
                raise ConflictError("The selected run has no published evidence manifest", run_id=run_id)
            detail = reports.detail(scope=scope, run_id=run_id)
            facts: list[CanvasRunEvidenceFact] = []
            source = f"manifest:v{detail.head.version}:{detail.head.checksum}"
            for stage in detail.stages:
                facts.append(CanvasRunEvidenceFact(name=f"stage.{stage.stage_id}.state", value=stage.state, source=source))
                if stage.outcome is not None:
                    facts.append(CanvasRunEvidenceFact(name=f"stage.{stage.stage_id}.outcome", value=stage.outcome, source=source))
                if stage.summary:
                    facts.append(CanvasRunEvidenceFact(name=f"stage.{stage.stage_id}.summary", value=stage.summary[:512], source=source))
                for name, value in sorted(stage.metrics.items()):
                    facts.append(CanvasRunEvidenceFact(name=f"stage.{stage.stage_id}.metric.{name}", value=str(value), source=source))
                if len(facts) >= 64:
                    break
            evidence = CanvasRunEvidence(
                run_kind="verification", run_id=run_id,
                design_revision_id=detail.design_revision_id, state=detail.head.current_state,
                source_checksum=detail.head.checksum, facts=tuple(facts[:64]),
            )
        else:
            physical = orfs_runs.get(scope=scope, run_id=run_id)
            if physical is None or physical.design_id != design_id:
                raise ResourceNotFoundError("Selected run does not belong to this design")
            report = physical.report
            if report is None:
                raise ConflictError("The selected physical run has no published report", run_id=run_id)
            source_ref = report.artifacts.get("6_report.json")
            source = "ORFS report"
            facts = [
                CanvasRunEvidenceFact(name="report.status", value=str(report.status), source=source),
                CanvasRunEvidenceFact(name="report.signoff", value=str(report.signoff).lower(), source=source),
                CanvasRunEvidenceFact(name="report.simulation_pass", value=str(report.simulation_pass).lower(), source=source),
                CanvasRunEvidenceFact(name="report.platform", value=report.platform, source=source),
                CanvasRunEvidenceFact(name="report.isolation", value=report.isolation, source=source),
                CanvasRunEvidenceFact(name="report.timing_scope", value=report.timing_scope, source=source),
                CanvasRunEvidenceFact(name="report.drc_scope", value=report.drc_scope, source=source),
            ]
            if report.route_drc_violations is not None:
                facts.append(CanvasRunEvidenceFact(name="report.route_drc_violations", value=str(report.route_drc_violations), source=source))
            if report.ppa is not None:
                for name, value in report.ppa.model_dump(exclude_none=True).items():
                    facts.append(CanvasRunEvidenceFact(name=f"report.ppa.{name}", value=str(value), source=source))
            evidence = CanvasRunEvidence(
                run_kind="orfs", run_id=run_id, design_revision_id=physical.revision_id,
                state=physical.status, source_checksum=None if source_ref is None else source_ref.checksum,
                facts=tuple(facts[:64]),
            )
        from app.api.v3.model_connections import web_selection
        selection = web_selection(request, context, identity, scope, Action.VIEW_EXECUTION,
                                  categories=("design", "reports"))
        return advise(payload, env={}, root=Path(__file__).resolve().parents[3],
                      run_evidence=evidence, selection=selection)


__all__ = ["register_run_advice_routes"]
