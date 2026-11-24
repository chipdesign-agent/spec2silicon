"""按空间隔离的 Artifact 门面（A 批）。

* 物理命名空间：企业 run_id 由 :func:`app.security.scope.scoped_run_id` 生成，
  同时带 workgroup 与 attempt，保证不同租户/重试不会写到同一个键；
* 授权边界：读取时校验外层 ``ScopedArtifactRef`` 与当前门面的作用域、attempt、
  run_id 完全一致，拒绝把别的空间的引用塞进来（防越权读取）；
* 不改动 :class:`~app.storage.artifact_store.ArtifactStore` 的历史语义：它仍然
  是版本化、只增不删、写入时校验 checksum；本模块只是外层身份与访问检查。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import AccessDeniedError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.security.scope import ResourceScope, scoped_run_id
from app.storage.artifact_store import ArtifactStore


class ScopedArtifactRef(BaseModel):
    """企业 Artifact 外层引用：空间 + attempt + 原 ArtifactRef。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scope: ResourceScope
    attempt: int = Field(ge=1, le=999)
    inner: ArtifactRef

    @model_validator(mode="after")
    def _check_scope(self) -> ScopedArtifactRef:
        if not self.scope.executable:
            raise ValueError("企业 Artifact 必须属于工作区作用域")
        return self

    @property
    def run_id(self) -> str:
        return self.inner.run_id

    @property
    def uri(self) -> str:
        return self.inner.uri

    def to_manifest(self) -> dict[str, object]:
        return {
            "scope": self.scope.describe(),
            "attempt": self.attempt,
            "artifact": self.inner.to_manifest(),
        }


class ScopedArtifactStore:
    """一个 attempt 的 Artifact 访问门面；跨空间/跨 attempt 读取直接拒绝。"""

    def __init__(
        self,
        store: ArtifactStore,
        *,
        scope: ResourceScope,
        base_run_id: str,
        attempt: int = 1,
    ) -> None:
        if not scope.executable:
            raise ResourceNotFoundError("Artifact 只能属于工作区作用域")
        if not 1 <= attempt <= 999:
            raise ResourceNotFoundError("attempt 必须在 1..999 之间", attempt=attempt)
        self._store = store
        self._scope = scope
        self._attempt = attempt
        self._run_id = scoped_run_id(scope, base_run_id, attempt=attempt)

    # ------------------------------------------------------------------ 属性

    @property
    def store(self) -> ArtifactStore:
        return self._store

    @property
    def scope(self) -> ResourceScope:
        return self._scope

    @property
    def attempt(self) -> int:
        return self._attempt

    @property
    def run_id(self) -> str:
        return self._run_id

    def derive_attempt(self, attempt: int) -> ScopedArtifactStore:
        """同一 base run 的新 attempt；作用域与 base run_id 保持不变。"""

        return ScopedArtifactStore(
            self._store, scope=self._scope, base_run_id=self._base_run_id(), attempt=attempt
        )

    def _base_run_id(self) -> str:
        prefix = f"{self._scope.tenant}.{self._scope.project}.{self._scope.workspace}.a"
        if not self._run_id.startswith(prefix):
            raise AccessDeniedError("企业 run_id 与当前作用域不匹配")
        remainder = self._run_id[len(prefix) :]
        _, _, base = remainder.partition(".")
        if not base:
            raise AccessDeniedError("无法还原 base run_id")
        return base

    # ------------------------------------------------------------------ 写

    def put_bytes(
        self,
        *,
        name: str,
        data: bytes,
        kind: ArtifactKind,
        media_type: str | None = None,
        filename: str | None = None,
    ) -> ScopedArtifactRef:
        ref = self._store.put_bytes(
            run_id=self._run_id,
            name=name,
            data=data,
            kind=kind,
            media_type=media_type,
            filename=filename,
        )
        return self._wrap(ref)

    def put_json(
        self,
        *,
        name: str,
        payload: Any,
        kind: ArtifactKind = ArtifactKind.REPORT,
        filename: str | None = None,
    ) -> ScopedArtifactRef:
        ref = self._store.put_json(
            run_id=self._run_id, name=name, payload=payload, kind=kind, filename=filename
        )
        return self._wrap(ref)

    # ------------------------------------------------------------------ 读

    def read_bytes(self, ref: ScopedArtifactRef, *, verify: bool = True) -> bytes:
        return self._store.read_bytes(self._check(ref), verify=verify)

    def read_authoritative_bytes(self, ref: ScopedArtifactRef) -> bytes:
        """按 Scope 校验后直接读取权威副本；远程不可用时抛 503。"""

        return self._store.read_authoritative_bytes(self._check(ref))

    def path_of(self, ref: ScopedArtifactRef) -> Path:
        return self._store.path_of(self._check(ref))

    def versions(self, name: str) -> tuple[ScopedArtifactRef, ...]:
        return tuple(self._wrap(ref) for ref in self._store.versions(self._run_id, name))

    def latest(self, name: str) -> ScopedArtifactRef | None:
        ref = self._store.latest(self._run_id, name)
        return None if ref is None else self._wrap(ref)

    def manifest(self) -> tuple[ScopedArtifactRef, ...]:
        return tuple(self._wrap(ref) for ref in self._store.manifest(self._run_id))

    # ------------------------------------------------------------------ 内部

    def _wrap(self, ref: ArtifactRef) -> ScopedArtifactRef:
        if ref.run_id != self._run_id:
            raise AccessDeniedError("Artifact 不属于当前 attempt 的命名空间")
        return ScopedArtifactRef(scope=self._scope, attempt=self._attempt, inner=ref)

    def _check(self, ref: ScopedArtifactRef) -> ArtifactRef:
        if ref.scope != self._scope:
            raise AccessDeniedError("Artifact 不属于当前工作区")
        if ref.attempt != self._attempt:
            raise AccessDeniedError("Artifact 不属于当前 attempt")
        if ref.inner.run_id != self._run_id:
            raise AccessDeniedError("Artifact 的 run 命名空间不匹配")
        return ref.inner


__all__ = ["ScopedArtifactRef", "ScopedArtifactStore"]
