"""Revision-bound analysis that uses the existing Design Artifact namespace."""
from __future__ import annotations

import hashlib
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ValidationError

from app.design.asset_revision_service import AssetRevisionService
from app.design.revision_assets import AssetRevisionSnapshot, execution_snapshot
from app.design.service import design_namespace
from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.models.enums import ArtifactKind
from app.scheduling.design_jobs import lint_input
from app.security.scope import ResourceScope
from app.tools.eda.rtl_index import RECIPE, IndexUnavailable, RtlIndex, elaborate, parse_index


class IndexArtifact(BaseModel):
    version: int
    checksum: str
    size_bytes: int


class RtlIndexView(BaseModel):
    revision_id: str
    status: Literal["READY", "NOT_INDEXED", "NOT_INSTALLED", "UNSUPPORTED", "TIMEOUT", "TOO_LARGE", "OOM"]
    artifact: IndexArtifact | None = None
    index: RtlIndex | None = None


class AssetRtlIndexService:
    def __init__(self, revisions: AssetRevisionService, image: str | None) -> None:
        self.revisions = revisions
        self.image = image
        self._build = Lock()

    def analyze(self, *, scope: ResourceScope, design_id: str, revision_id: str,
                actor: str | None = None) -> RtlIndexView:
        snapshot = self.revisions.read(scope=scope, design_id=design_id, revision_id=revision_id)
        snapshot_hash = snapshot.revision.snapshot_hash
        name = "rtl_index_" + hashlib.sha256(f"{RECIPE}:{revision_id}:{snapshot_hash}".encode()).hexdigest()
        namespace = design_namespace(design_id)
        store = self.revisions.objects.artifacts

        def ready() -> RtlIndexView | None:
            ref = store.latest(namespace, name)
            if ref is None:
                return None
            try:
                index = RtlIndex.model_validate_json(self.revisions.objects.read_ref(ref))
            except ValidationError as exc:
                raise ArtifactIntegrityError("RTL index has an invalid schema") from exc
            if (index.design_id, index.revision_id, index.snapshot_hash, index.top) != (
                design_id, revision_id, snapshot_hash, snapshot.revision.top_module
            ):
                raise ArtifactIntegrityError("RTL index does not belong to the selected snapshot")
            return RtlIndexView(revision_id=revision_id, status="READY", index=index,
                                artifact=IndexArtifact(version=ref.version, checksum=ref.checksum,
                                                       size_bytes=ref.size_bytes))

        cached = ready()
        if cached:
            return cached
        if not self.image:
            return RtlIndexView(revision_id=revision_id, status="NOT_INSTALLED")
        if actor is None:
            return RtlIndexView(revision_id=revision_id, status="NOT_INDEXED")
        if not scope.project or not scope.workspace:
            raise InvalidRequestError("RTL analysis requires a workspace scope")
        if not self._build.acquire(blocking=False):
            raise ConflictError("An RTL index build is already active")
        try:
            cached = ready()
            if cached:
                return cached
            hydrated = execution_snapshot(self.revisions.objects, snapshot) if isinstance(
                snapshot, AssetRevisionSnapshot
            ) else snapshot
            try:
                bundle = lint_input(hydrated)
                native = elaborate(bundle, image=self.image, tenant=scope.tenant, project=scope.project,
                                   workspace=scope.workspace, subject=actor)
                index = parse_index(native, bundle=bundle, design_id=design_id, revision_id=revision_id,
                                    snapshot_hash=snapshot_hash)
            except IndexUnavailable as exc:
                return RtlIndexView(revision_id=revision_id, status=exc.status)
            except ValidationError:
                return RtlIndexView(revision_id=revision_id, status="UNSUPPORTED")
            ref = store.put_bytes(run_id=namespace, name=name, filename="rtl-index.json",
                                  kind=ArtifactKind.REPORT, media_type="application/json",
                                  data=index.model_dump_json().encode("utf-8"))
            return RtlIndexView(revision_id=revision_id, status="READY", index=index,
                                artifact=IndexArtifact(version=ref.version, checksum=ref.checksum,
                                                       size_bytes=ref.size_bytes))
        finally:
            self._build.release()
