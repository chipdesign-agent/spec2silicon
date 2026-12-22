"""企业 v3 的受限 V2 兼容路由；不导入旧 API 服务或旧 Runner。"""
from __future__ import annotations

from typing import Annotated, Literal, cast

from fastapi import Depends, FastAPI, Path, Query, Request, Response

from app.api.v3.compat_v2_schemas import (
    ApiRunStatusV2,
    ArtifactSummaryV2,
    ArtifactViewV2,
    RunDetailV2,
    RunListV2,
    RunSummaryV2,
    V2RerunRequest,
    V2RunRequest,
)
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import _workspace_scope
from app.api.v3.legacy_history import ArchivedV2Read, unified_report_view
from app.design.ledger import RevisionLedgerStore
from app.design.models import DesignRevisionRecord
from app.errors import DesignBindingRequiredError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.workflow_contracts import DesignId
from app.persistence.run_store import ArchivedV2Run, ArchivedV2RunStore, RunQuery
from app.scheduling.models import IDEMPOTENCY_PATTERN
from app.security.archive_visibility import archive_provenance
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.storage.unified_artifacts import MANIFEST_NAME
from app.verification.registry import supported_designs
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.models import LogicalRun, RunState, StableId
from app.workflow.unified.profiles import SIMULATION_PROFILE, ManagedRunSubmission
from app.workflow.unified.runs import LogicalRunStore, Submission

_STATUS: dict[RunState, ApiRunStatusV2] = {
    RunState.QUEUED: "PENDING", RunState.RUNNING: "RUNNING", RunState.CANCELING: "RUNNING",
    RunState.FAILED: "FAILED", RunState.PASSED: "PASSED", RunState.BLOCKED: "BLOCKED",
    RunState.TIMEOUT: "BLOCKED", RunState.CANCELED: "INTERRUPTED",
}
_ScopePart = Annotated[str | None, Query(max_length=64)]
_CompatRunId = Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]


class ScopedRerunRequest(V2RerunRequest):
    design_revision_id: StableId | None = None


def _explicit_scope(
    context: EnterpriseContext, tenant: str | None, project: str | None, workspace: str | None,
) -> ResourceScope:
    if not tenant or not project or not workspace:
        raise InvalidRequestError("V2 兼容入口要求显式 tenant、project、workspace")
    return _workspace_scope(context, tenant, project, workspace)


def _fixed_revision(value: str | None) -> str:
    if value is None:
        raise DesignBindingRequiredError("请提交服务端草稿，显式传入已授权工作区及 design_revision_id")
    return value


def _idempotency(request: Request) -> str:
    key = request.headers.get("idempotency-key", "")
    if IDEMPOTENCY_PATTERN.fullmatch(key) is None:
        raise InvalidRequestError("V2 兼容写入要求有效的 Idempotency-Key")
    return key


def _view(run: LogicalRun, top: str) -> RunDetailV2:
    if top not in supported_designs():
        raise ResourceNotFoundError("Run 不属于 V2 登记设计")
    manifest = None if run.manifest is None else ArtifactSummaryV2.from_ref(run.manifest)
    return RunDetailV2(
        run_id=run.run_id, design=cast(DesignId, top), status=_STATUS[run.state], submitted_at=run.created_at,
        finished_at=run.finished_at, provenance_status="revision", artifact_count=int(manifest is not None),
        reason=run.state.value if run.state in {RunState.TIMEOUT, RunState.CANCELED} else None,
        artifacts=[] if manifest is None else [manifest],
    )


def _submitted(result: Submission, response: Response, top: str) -> RunDetailV2:
    response.status_code = 202 if result.created else 200
    return _view(result.run, top)


def register_unified_v2_routes(
    app: FastAPI, *, runs: LogicalRunStore, ledger: RevisionLedgerStore, submissions: ManagedRunSubmission,
    manifests: RunManifestStore, archives: ArchivedV2RunStore, archive_read: ArchivedV2Read,
) -> None:
    def revision_for(scope: ResourceScope, revision_id: str) -> DesignRevisionRecord:
        revision = ledger.get_revision(scope=scope, revision_id=revision_id)
        if revision is None or revision.scope != scope:
            raise ResourceNotFoundError("已提交 Revision 不存在")
        return revision

    @app.post("/v2/runs", status_code=202)
    def create(
        payload: V2RunRequest, request: Request, response: Response,
        identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context),
        tenant: _ScopePart = None, project: _ScopePart = None, workspace: _ScopePart = None,
    ) -> RunDetailV2:
        revision_id = _fixed_revision(payload.design_revision_id)
        scope = _explicit_scope(context, tenant, project, workspace)
        context.authz.require_executable_workspace(
            identity.principal, scope, Action.CREATE_RUN, target_type="revision", target_id=revision_id,
            request_id=request_id(request),
        )
        if (payload.rtl is not None or payload.resume is not None or payload.spec_source != "registered"
                or payload.verification_package != "legacy" or payload.parameters is not None
                or payload.llm_mode is not None or payload.resource_profile is not None
                or payload.execution_target is not None or payload.options is not None):
            raise InvalidRequestError("V2 兼容仅验证已提交 Revision；流程或资源配置请使用工作区 v3 运行入口")
        revision = revision_for(scope, revision_id)
        if revision.top_module != payload.design:
            raise InvalidRequestError("V2 design 必须与固定 Revision 的 Top 一致")
        from app.security.execution_authorization import delegation
        result = submissions.submit(
            authorization=delegation(identity, scope),
            scope=scope, actor=identity.principal.subject, design_id=revision.design_id,
            design_revision_id=revision_id, profile=SIMULATION_PROFILE, version=1,
            idempotency_key=_idempotency(request), pin_reason="legacy_job_entry",
        )
        return _submitted(result, response, revision.top_module)

    @app.post("/v2/runs/{run_id}/rerun", status_code=202)
    def rerun(
        run_id: _CompatRunId, payload: ScopedRerunRequest, request: Request, response: Response,
        identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context),
        tenant: _ScopePart = None, project: _ScopePart = None, workspace: _ScopePart = None,
    ) -> RunDetailV2:
        revision_id = _fixed_revision(payload.design_revision_id)
        scope = _explicit_scope(context, tenant, project, workspace)
        context.authz.require_executable_workspace(
            identity.principal, scope, Action.CREATE_RUN, target_type="run", target_id=run_id,
            request_id=request_id(request),
        )
        if payload.stage != "verify" or any(v is not None for v in (payload.rtl, payload.eda_stages, payload.options)):
            raise InvalidRequestError("V2 兼容仅支持 verify；不会沿用或修改旧执行状态")
        base = runs.get(scope=scope, run_id=run_id)
        if base is None:
            raise ResourceNotFoundError("V2 兼容续跑要求一个可见的统一 Run")
        revision = revision_for(scope, revision_id)
        if revision.design_id != base.design_id:
            raise ResourceNotFoundError("原 Run 所属设计没有该 Revision")
        if revision.top_module not in supported_designs():
            raise InvalidRequestError("V2 兼容只支持登记设计")
        from app.security.execution_authorization import delegation
        result = submissions.submit(
            authorization=delegation(identity, scope),
            scope=scope, actor=identity.principal.subject, design_id=base.design_id,
            design_revision_id=revision_id, profile=SIMULATION_PROFILE, version=1,
            resources=base.spec.requested_resources, idempotency_key=_idempotency(request),
            pin_reason="legacy_job_entry",
        )
        return _submitted(result, response, revision.top_module)

    def visible_scope(
        request: Request, identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
        tenant: _ScopePart = None, project: _ScopePart = None, workspace: _ScopePart = None,
    ) -> ResourceScope:
        scope = _explicit_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, target_type="workspace",
                                target_id=scope.scope_key, request_id=request_id(request))
        return scope

    def visible_run(run_id: _CompatRunId, scope: ResourceScope = Depends(visible_scope)) -> LogicalRun | ArchivedV2Run:
        run = runs.get(scope=scope, run_id=run_id)
        if run is not None:
            revision = revision_for(scope, run.design_revision_id)
            if (revision.top_module not in supported_designs() or revision.design_id != run.design_id
                    or revision.snapshot_hash != run.snapshot_hash):
                raise ResourceNotFoundError("Run 不属于 V2 登记设计")
            return run
        archive = archives.get(scope=scope, run_id=run_id)
        if archive is None or archive.record.design not in supported_designs():
            raise ResourceNotFoundError("V2 Run 不存在")
        return archive

    def downloadable_scope(
        run_id: _CompatRunId, request: Request, scope: ResourceScope = Depends(visible_scope),
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        context.authz.authorize(identity.principal, scope, Action.DOWNLOAD_ARTIFACT, target_type="run_evidence",
                                target_id=run_id, request_id=request_id(request))
        return scope

    @app.get("/v2/runs")
    def list_runs(
        scope: ResourceScope = Depends(visible_scope), limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0, q: Annotated[str, Query(max_length=200)] = "",
        status: ApiRunStatusV2 | None = None, sort: Literal["newest", "oldest"] = "newest",
    ) -> RunListV2:
        items, total, counts = archives.query(scope=scope, query=RunQuery(limit, offset, q, status, sort),
                                             designs=supported_designs())
        return RunListV2(
            total=total, offset=offset, limit=limit, has_more=offset + len(items) < total, status_counts=counts,
            items=[RunSummaryV2(
                run_id=item.run_id, design=cast(DesignId, item.design), status=cast(ApiRunStatusV2, item.status),
                submitted_at=item.submitted_at, finished_at=item.finished_at, artifact_count=item.artifact_count,
                counts=item.counts, provenance_status=archive_provenance(item.classification),
                archive_classification=item.classification,
            ) for item in items],
        )

    @app.get("/v2/runs/stats")
    def stats(scope: ResourceScope = Depends(visible_scope)) -> dict[str, int]:
        _, total, counts = archives.query(scope=scope, query=RunQuery(limit=1), designs=supported_designs())
        return {"total": total, **{state: counts.get(state.upper(), 0) for state in
                                   ("pending", "running", "passed", "failed", "blocked", "interrupted", "error")}}

    def read_report(run: LogicalRun | ArchivedV2Run, *, top: str | None = None) -> dict | None:
        if isinstance(run, ArchivedV2Run):
            evidence = archive_read.evidence(run)
            return None if evidence is None else evidence.public_report()
        if run.manifest is None:
            return None
        raw = manifests.read(scope=run.scope, run_id=run.run_id, ref=run.manifest)
        design = top or revision_for(run.scope, run.design_revision_id).top_module
        return unified_report_view(run, raw, status=_STATUS[run.state], design=design)

    @app.get("/v2/runs/{run_id}")
    def detail(run: LogicalRun | ArchivedV2Run = Depends(visible_run)) -> RunDetailV2:
        if isinstance(run, ArchivedV2Run):
            return archive_read.detail(run)
        view = _view(run, revision_for(run.scope, run.design_revision_id).top_module)
        return view.model_copy(update={"report": read_report(run, top=view.design)})

    @app.get("/v2/runs/{run_id}/report")
    def report(run: LogicalRun | ArchivedV2Run = Depends(visible_run)) -> dict:
        payload = read_report(run)
        if payload is None:
            raise ResourceNotFoundError("该 Run 没有可读报告")
        return payload

    def public_refs(run: LogicalRun | ArchivedV2Run) -> tuple[ArtifactRef, ...]:
        if isinstance(run, ArchivedV2Run):
            evidence = archive_read.evidence(run)
            return () if evidence is None else evidence.public_refs()
        return () if run.manifest is None else (run.manifest,)

    @app.get("/v2/runs/{run_id}/artifacts")
    def artifacts(run: LogicalRun | ArchivedV2Run = Depends(visible_run)) -> dict:
        items = [ArtifactViewV2.from_ref(ref) for ref in public_refs(run)]
        return {"items": items, "total": len(items)}

    @app.get("/v2/runs/{run_id}/artifacts/{name}", response_class=Response)
    def download(
        name: str, version: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
        scope: ResourceScope = Depends(downloadable_scope), run: LogicalRun | ArchivedV2Run = Depends(visible_run),
    ) -> Response:
        if isinstance(run, ArchivedV2Run):
            ref, raw = archive_read.download(run, name=name, version=version)
        else:
            selected = run.manifest.version if version is None and run.manifest is not None else version
            if name != MANIFEST_NAME or selected is None:
                raise ResourceNotFoundError("该版本的 Run Artifact 不存在")
            ref, raw = manifests.read_version(scope=scope, run_id=run.run_id, version=selected)
        return _download(ref, raw)

    @app.get("/v2/runs/{run_id}/export", response_class=Response)
    def export(
        version: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
        _scope: ResourceScope = Depends(downloadable_scope), run: LogicalRun | ArchivedV2Run = Depends(visible_run),
    ) -> Response:
        if not isinstance(run, ArchivedV2Run):
            raise ResourceNotFoundError("统一 Run 未生成 V2 ZIP；请下载固定版本的 Run Manifest")
        ref, raw, package = archive_read.export(run, version=version)
        return _download(ref, raw, package=package)


def _download(ref: ArtifactRef, raw: bytes, *, package: str | None = None) -> Response:
    headers = {
        "Content-Disposition": f'attachment; filename="{ref.filename}"', "X-Artifact-Checksum": ref.checksum,
        "X-Artifact-Version": str(ref.version), "ETag": f'"{ref.checksum}"',
    }
    if package is not None:
        headers["X-Export-Package"] = package
    media_type = "application/zip" if package is not None else "application/octet-stream"
    return Response(content=raw, media_type=media_type, headers=headers)


__all__ = ["ScopedRerunRequest", "register_unified_v2_routes"]
