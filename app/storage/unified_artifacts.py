"""统一取证的隔离字节存储。对象存在不代表数据库已接受发布。"""

from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
from typing import Annotated, Any, Protocol, Self, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import ArtifactIntegrityError, ConfigurationError
from app.models.artifacts import FILENAME_PATTERN, NAME_PATTERN, ArtifactRef, normalize_checksum
from app.models.enums import ArtifactKind
from app.security.scope import ResourceLevel, ResourceScope
from app.storage.artifact_store import ArtifactStore, guess_media_type, sha256_of

EVIDENCE_PREFIX = "_unified_evidence/v1/"
MANIFEST_PREFIX = "_unified_run_manifests/v1/"
MANIFEST_NAME = "unified-run-manifest"
MANIFEST_FILENAME = "manifest.json"
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_STAGED_BYTES = 64 * 1024 * 1024
StableId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class _Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AttemptNamespace(_Contract):
    scope: ResourceScope
    run_id: StableId
    job_id: StableId
    attempt_id: StableId
    fence: int = Field(ge=1, le=2**63 - 1)

    @model_validator(mode="after")
    def require_workspace(self) -> Self:
        if self.scope.level is not ResourceLevel.WORKSPACE:
            raise ValueError("证据必须属于工作区")
        return self

    @property
    def object_prefix(self) -> str:
        # 哈希包含完整空间身份（含 owner）；对象键不用于授权。
        digest = sha256(self.scope.model_dump_json().encode()).hexdigest()
        return f"{EVIDENCE_PREFIX}{digest}/{self.run_id}/{self.job_id}/{self.attempt_id}/{self.fence}/"


class StagedArtifact(_Contract):
    attempt: AttemptNamespace
    name: str = Field(min_length=1, max_length=128)
    filename: str = Field(min_length=1, max_length=200)
    kind: ArtifactKind
    media_type: str = Field(min_length=1, max_length=128, pattern=r"^[ -~]+$")
    checksum: str
    size_bytes: int = Field(ge=0, le=MAX_STAGED_BYTES)

    @field_validator("name", "filename")
    @classmethod
    def check_name(cls, value: str) -> str:
        if not NAME_PATTERN.fullmatch(value) or not FILENAME_PATTERN.fullmatch(value):
            raise ValueError("候选 Artifact 名称非法")
        return value

    @field_validator("checksum")
    @classmethod
    def check_digest(cls, value: str) -> str:
        return normalize_checksum(value)

    @property
    def version(self) -> int:
        return self.attempt.fence

    @property
    def object_key(self) -> str:
        digest = self.checksum.removeprefix("sha256:")
        # 不生成 meta.json，也不符合历史 ArtifactRef 的对象键格式。
        return f"{self.attempt.object_prefix}{self.name}/{digest}/bytes"

    @classmethod
    def from_inventory(cls, row: Mapping[str, Any]) -> Self:
        """数据库键、引用载荷和确定性远端键必须是同一身份。"""
        try:
            ref = cls.model_validate_json(row["ref_json"])
            attempt = ref.attempt
            expected = (attempt.attempt_id, ref.name, attempt.scope.scope_key, attempt.run_id,
                        attempt.job_id, attempt.fence, ref.object_key)
            actual = tuple(row[key] for key in (
                "attempt_id", "name", "scope_key", "run_id", "job_id", "fencing_token", "object_key",
            ))
        except (KeyError, TypeError, ValueError) as exc:
            raise ArtifactIntegrityError("暂存记录格式无效") from exc
        if actual != expected:
            raise ArtifactIntegrityError("暂存记录与对象身份不符")
        return ref


class RunManifestObject(_Contract):
    scope: ResourceScope
    ref: ArtifactRef

    @model_validator(mode="after")
    def check_manifest(self) -> Self:
        if (not self.scope.executable or self.ref.name != MANIFEST_NAME
                or self.ref.filename != MANIFEST_FILENAME or self.ref.media_type != "application/json"
                or self.ref.kind is not ArtifactKind.REPORT or not 0 < self.ref.size_bytes <= MAX_MANIFEST_BYTES):
            raise ValueError("Run Manifest 引用不合法")
        return self

    @property
    def object_key(self) -> str:
        scope_hash = sha256(self.scope.model_dump_json().encode()).hexdigest()
        return f"{MANIFEST_PREFIX}{scope_hash}/{self.ref.relative_path}/{self.checksum[7:]}/bytes"

    @property
    def checksum(self) -> str:
        return self.ref.checksum

    @property
    def size_bytes(self) -> int:
        return self.ref.size_bytes

    @property
    def media_type(self) -> str:
        return self.ref.media_type


@runtime_checkable
class ConditionalObjectStore(Protocol):
    def put_if_absent(self, key: str, data: bytes, *, media_type: str) -> bool: ...
    def get(self, key: str) -> bytes: ...


class UnifiedArtifactBytes:
    """复用现有对象桶，不创建缓存、通用索引或可被重建摄取的 sidecar。"""

    def __init__(self, artifacts: ArtifactStore) -> None:
        backend = artifacts.backend
        if not isinstance(backend, ConditionalObjectStore):
            raise ConfigurationError("统一证据需要支持原子条件创建的远程对象存储")
        self._backend = backend

    def stage(
        self, *, attempt: AttemptNamespace, name: str, filename: str, kind: ArtifactKind,
        data: bytes, media_type: str | None = None,
    ) -> StagedArtifact:
        ref = StagedArtifact(
            attempt=attempt, name=name, filename=filename, kind=kind,
            media_type=media_type or guess_media_type(filename), checksum=sha256_of(data), size_bytes=len(data),
        )
        if not self._backend.put_if_absent(ref.object_key, data, media_type=ref.media_type):
            self.read_verified(ref)
        return ref

    def stage_manifest(self, manifest: RunManifestObject, data: bytes) -> None:
        if len(data) != manifest.size_bytes or sha256_of(data) != manifest.checksum:
            raise ArtifactIntegrityError("Run Manifest 的内容与候选引用不一致")
        if not self._backend.put_if_absent(manifest.object_key, data, media_type=manifest.media_type):
            self.read_verified(manifest)

    def read_verified(self, ref: StagedArtifact | RunManifestObject) -> bytes:
        """内部校验入口；产品读取还必须证明 MySQL 发布关联。"""
        data = self._backend.get(ref.object_key)
        if len(data) != ref.size_bytes or sha256_of(data) != ref.checksum:
            raise ArtifactIntegrityError("隔离证据的大小或 SHA-256 不符", key=ref.object_key)
        return data
