"""Run-bound external physical evidence, stored as immutable versioned artifacts."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ArtifactIntegrityError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore

MAX_EVIDENCE_BYTES = 12 * 1024 * 1024
Category = Literal["thermal", "ir_em", "yield"]
Source = Literal["tool_estimate", "silicon_measurement", "foundry_report"]
MEDIA = {".txt": "text/plain", ".rpt": "text/plain", ".csv": "text/csv",
         ".json": "application/json", ".pdf": "application/pdf", ".png": "image/png",
         ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_ID = re.compile(r"^[0-9a-f]{32}$")


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    category: Category
    source: Source
    filename: str
    conditions: str = Field(max_length=500)
    uploaded_by: str
    created_at: datetime
    artifact: ArtifactRef


class EvidenceView(BaseModel):
    id: str
    category: Category
    source: Source
    filename: str
    conditions: str
    uploaded_by: str
    created_at: datetime
    checksum: str
    size_bytes: int
    version: int


def view(record: EvidenceRecord) -> EvidenceView:
    return EvidenceView(**record.model_dump(exclude={"artifact"}), checksum=record.artifact.checksum,
                        size_bytes=record.artifact.size_bytes, version=record.artifact.version)


class PhysicalEvidenceStore:
    def __init__(self, artifacts: ArtifactStore, scope: ResourceScope, design_id: str, run_id: str) -> None:
        self.artifacts = artifacts
        # Include all authorization coordinates in the namespace, without exposing paths or hitting ID limits.
        coordinates = [scope.tenant, scope.project, scope.workspace, design_id, run_id]
        digest = hashlib.sha256(json.dumps(coordinates, separators=(",", ":")).encode()).hexdigest()
        self.namespace = "physical-evidence-" + digest

    def add(self, *, category: Category, source: Source, filename: str, conditions: str,
            uploaded_by: str, data: bytes) -> EvidenceView:
        if (not filename or len(filename) > 180 or "/" in filename or "\\" in filename
                or any(ord(c) < 32 for c in filename) or filename in {".", ".."}):
            raise InvalidRequestError("文件名无效")
        ext = PurePosixPath(filename).suffix.lower()
        if ext not in MEDIA or not 0 < len(data) <= MAX_EVIDENCE_BYTES or len(conditions) > 500:
            raise InvalidRequestError("不支持的文件类型或大小")
        signatures = {".pdf": b"%PDF-", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}
        if ext in signatures and not data.startswith(signatures[ext]):
            raise InvalidRequestError("文件内容与扩展名不匹配")
        if ext not in signatures:
            try:
                data.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise InvalidRequestError("文本报告需要 UTF-8 编码") from exc
        id = uuid.uuid4().hex
        artifact = self.artifacts.put_bytes(run_id=self.namespace, name="file-" + id, data=data,
            kind=ArtifactKind.REPORT, media_type=MEDIA[ext], filename="report" + ext)
        record = EvidenceRecord(id=id, category=category, source=source, filename=filename,
            conditions=conditions, uploaded_by=uploaded_by, created_at=datetime.now(UTC), artifact=artifact)
        # Publish metadata last. An interrupted upload remains unlisted and never replaces prior evidence.
        self.artifacts.put_json(run_id=self.namespace, name="meta-" + id, payload=record.model_dump(mode="json"))
        return view(record)

    def get(self, id: str) -> EvidenceRecord:
        if not _ID.fullmatch(id):
            raise ResourceNotFoundError("证据不存在")
        ref = self.artifacts.latest(self.namespace, "meta-" + id)
        if ref is None:
            raise ResourceNotFoundError("证据不存在")
        record = EvidenceRecord.model_validate_json(self.artifacts.read_bytes(ref))
        if (record.id != id or record.artifact.run_id != self.namespace
                or record.artifact.name != "file-" + id):
            raise ArtifactIntegrityError("证据引用与运行不匹配")
        return record

    def list(self) -> list[EvidenceView]:
        refs = self.artifacts.manifest(self.namespace)
        ids = {ref.name[5:] for ref in refs if ref.name.startswith("meta-") and _ID.fullmatch(ref.name[5:])}
        return sorted((view(self.get(id)) for id in ids), key=lambda item: item.created_at, reverse=True)

    def review_context(self) -> list[dict[str, str]]:
        """Bounded text only. Binary attachments are listed without content interpretation."""
        result: list[dict[str, str]] = []
        remaining = 12000
        for item in self.list()[:20]:
            record = self.get(item.id)
            entry = {"id": "external:" + item.id, "category": item.category, "source": item.source,
                     "filename": item.filename, "conditions": item.conditions}
            if PurePosixPath(item.filename).suffix.lower() in {".txt", ".rpt", ".csv", ".json"} and remaining:
                excerpt = self.artifacts.read_bytes(record.artifact).decode("utf-8-sig")[:min(remaining, 3000)]
                entry["excerpt"] = excerpt
                remaining -= len(excerpt)
            result.append(entry)
        return result
