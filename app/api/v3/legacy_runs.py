"""v3 工作区下的旧历史只读路由；scope 只能来自显式 legacy 映射。"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi import Path as PathParam
from pydantic import Field

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id
from app.api.v3.legacy_history import ArchivedV2Read
from app.api.v3.schemas import V3Model
from app.errors import ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.persistence.run_store import ArchivedV2Run, ArchivedV2RunStore
from app.security.authorization import Action
from app.security.public_view import public_artifact
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope

LEGACY_NOT_MAPPED = "旧历史未映射到该工作区，保持 legacy 隔离"
LegacyRunStatusV3 = Literal[
    "PENDING", "RUNNING", "PASSED", "FAILED", "BLOCKED", "INTERRUPTED", "ERROR"
]
_LegacyRunId = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
_Version = Annotated[int | None, Query(ge=1, le=2**63 - 1)]


class LegacyArtifactSummaryV3(V3Model):
    """公开 Artifact 摘要；不返回 uri 或 checksum，下载时再核对固定版本。"""

    name: str
    version: int
    filename: str
    size_bytes: int
    media_type: str
    kind: str | None = None

    @classmethod
    def from_ref(cls, ref: ArtifactRef) -> LegacyArtifactSummaryV3:
        return cls.model_validate(public_artifact(ref))


class LegacyArtifactListV3(V3Model):
    items: list[LegacyArtifactSummaryV3] = Field(default_factory=list)
    total: int


class LegacyRunDetailV3(V3Model):
    """旧 Run 的公开只读视图；请求原文与私有阶段证据不进入响应。"""

    run_id: str
    design: str
    status: LegacyRunStatusV3
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    isolation: dict[str, Any] = Field(default_factory=dict)
    environment: dict[str, Any] | None = None
    counts: str | None = None
    reason: str | None = None
    provenance_status: str
    archive_classification: str | None = None
    report: dict[str, Any] | None = None
    report_artifact: LegacyArtifactSummaryV3 | None = None
    errors: list[dict[str, Any]] = Field(default_factory=list)
    artifact_count: int
    artifacts: list[LegacyArtifactSummaryV3] = Field(default_factory=list)


def register_legacy_history_routes(
    app: FastAPI,
    *,
    archives: ArchivedV2RunStore,
    archive_read: ArchivedV2Read,
) -> None:
    """注册原生历史读取；不依赖旧 Runner、图、导出执行或回归执行链。"""

    def workspace_scope(
        context: EnterpriseContext, tenant: str, project: str, workspace: str
    ) -> ResourceScope:
        parts = (tenant, project, workspace)
        if any(not SCOPE_ID_PATTERN.fullmatch(part) for part in parts):
            raise ResourceNotFoundError("工作区不存在")
        return context.spaces.resolve_workspace(tenant, project, workspace)

    def readable_scope(
        tenant: str,
        project: str,
        workspace: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(
            identity.principal,
            scope,
            Action.READ,
            target_type="legacy_run",
            target_id=scope.workspace or "",
            request_id=request_id(request),
        )
        return scope

    def readable_archive(
        legacy_run_id: _LegacyRunId,
        scope: ResourceScope = Depends(readable_scope),
    ) -> ArchivedV2Run:
        archive = archives.get(scope=scope, run_id=legacy_run_id)
        if archive is None:
            raise ResourceNotFoundError(LEGACY_NOT_MAPPED)
        return archive

    def detail_view(archive: ArchivedV2Run) -> LegacyRunDetailV3:
        detail = archive_read.detail(archive)
        return LegacyRunDetailV3(
            run_id=detail.run_id,
            design=detail.design,
            status=detail.status,
            submitted_at=detail.submitted_at,
            started_at=detail.started_at,
            finished_at=detail.finished_at,
            isolation=detail.isolation,
            environment=detail.environment,
            counts=detail.counts,
            reason=detail.reason,
            provenance_status=detail.provenance_status,
            archive_classification=detail.archive_classification,
            report=detail.report,
            report_artifact=(
                None
                if detail.report_artifact is None
                else LegacyArtifactSummaryV3.model_validate(detail.report_artifact.model_dump())
            ),
            errors=detail.errors,
            artifact_count=detail.artifact_count,
            artifacts=[LegacyArtifactSummaryV3.model_validate(item.model_dump()) for item in detail.artifacts],
        )

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/legacy-runs/{legacy_run_id}",
        response_model=LegacyRunDetailV3,
    )
    def detail(archive: ArchivedV2Run = Depends(readable_archive)) -> LegacyRunDetailV3:
        return detail_view(archive)

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/legacy-runs/{legacy_run_id}/report"
    )
    def report(archive: ArchivedV2Run = Depends(readable_archive)) -> dict[str, Any]:
        evidence = archive_read.evidence(archive)
        if evidence is None:
            raise ResourceNotFoundError("该旧 Run 没有可读报告")
        return evidence.public_report()

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/legacy-runs/{legacy_run_id}/artifacts",
        response_model=LegacyArtifactListV3,
    )
    def artifacts(archive: ArchivedV2Run = Depends(readable_archive)) -> LegacyArtifactListV3:
        evidence = archive_read.evidence(archive)
        refs = () if evidence is None else evidence.public_refs()
        items = [LegacyArtifactSummaryV3.from_ref(ref) for ref in refs]
        return LegacyArtifactListV3(items=items, total=len(items))

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/legacy-runs/{legacy_run_id}"
        "/artifacts/{name}",
        response_class=Response,
    )
    def download_artifact(
        name: Annotated[str, PathParam(min_length=1, max_length=128)],
        request: Request,
        version: _Version = None,
        scope: ResourceScope = Depends(readable_scope),
        archive: ArchivedV2Run = Depends(readable_archive),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> Response:
        context.authz.authorize(
            identity.principal,
            scope,
            Action.DOWNLOAD_ARTIFACT,
            target_type="legacy_artifact",
            target_id=f"{archive.record.run_id}:{name}",
            request_id=request_id(request),
        )
        ref, raw = archive_read.download(archive, name=name, version=version)
        return _download(ref, raw)

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/legacy-runs/{legacy_run_id}/export",
        response_class=Response,
    )
    def export(
        request: Request,
        version: _Version = None,
        scope: ResourceScope = Depends(readable_scope),
        archive: ArchivedV2Run = Depends(readable_archive),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> Response:
        context.authz.authorize(
            identity.principal,
            scope,
            Action.DOWNLOAD_ARTIFACT,
            target_type="legacy_export",
            target_id=archive.record.run_id,
            request_id=request_id(request),
        )
        ref, raw, package = archive_read.export(archive, version=version)
        return _download(ref, raw, package=package)


def _download(ref: ArtifactRef, raw: bytes, *, package: str | None = None) -> Response:
    headers = {
        "Content-Disposition": f'attachment; filename="{ref.filename}"',
        "X-Artifact-Checksum": ref.checksum,
        "X-Artifact-Version": str(ref.version),
        "ETag": f'"{ref.checksum}"',
    }
    if package is not None:
        headers["X-Export-Package"] = package
    return Response(
        content=raw,
        media_type="application/zip" if package is not None else "application/octet-stream",
        headers=headers,
    )


__all__ = [
    "LegacyArtifactListV3",
    "LegacyArtifactSummaryV3",
    "LegacyRunDetailV3",
    "register_legacy_history_routes",
]
