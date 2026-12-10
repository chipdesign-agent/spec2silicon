"""Run → Design Revision 绑定（阶段十三 P0-C）。

口径来源：``docs/run-design-binding-design.md`` §2/§2.1/§4 与
``docs/design-management-architecture.md`` §4.1。

三条硬约束：

1. **事前、不可变、可索引**：绑定只 INSERT，PK 是 ``run_id``；同一 revision 可建
   N 个 run，表上**没有** ``UNIQUE(design_revision_id)``；
2. **自包含**：``inputs_json`` 存逐文件 ArtifactRef 八字段投影，
   ``binding_checksum`` 覆盖全部绑定内容（``created_*`` 除外），因此绑定行
   脱离 revision 表也能自证；
3. **三层校验**：L1 提交前建绑定（:func:`build_binding`），L2 执行前回读绑定行
   复算（:class:`RunBindingService`），L3 证据写回由调用方带三个引用值。

``run_overrides`` 整份落 ``run_overrides_json``：``binding_checksum`` 覆盖它，
只存 ``toolchain_json`` 时 Worker 无法复算（文档 §2.1）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pymysql
from pydantic import BaseModel, ConfigDict, Field

from app.design.service import DesignService, RevisionSnapshot, design_namespace
from app.design.store import DUPLICATE_ENTRY
from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import RunConfigOverrides, artifact_identity
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope

#: 绑定 payload 的版本号；算法一旦上线不可原地改（总纲 §9 R4）。
BINDING_SCHEMA_VERSION = 1
BINDING_LIST_LIMIT = 200

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REVISION_ID_PATTERN = r"^[0-9a-f]{32}$"
_CHECKSUM_PATTERN = r"^sha256:[0-9a-f]{64}$"

_COLUMNS = (
    "run_id, scope_key, design_id, design_revision_id, snapshot_hash, design_config_hash, "
    "manifest_ref_json, entry_file, top_module, inputs_json, run_overrides_json, toolchain_json, "
    "config_hash, binding_checksum, created_by, created_at"
)

_INSERT_SQL = (
    "INSERT INTO platform_run_design_bindings "
    "(" + _COLUMNS + ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo is not None else value


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


@dataclass(frozen=True)
class BoundInput:
    """绑定里的一个文件：路径 + 角色 + 摘要 + ArtifactRef 八字段投影。"""

    path: str
    role: str
    file_digest: str
    artifact: ArtifactRef

    def payload(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "role": self.role,
            "file_digest": self.file_digest,
            "artifact": artifact_identity(self.artifact),
        }


@dataclass(frozen=True)
class DesignBindingRef:
    """payload 里的 ``design_binding``：只有三键，**不能**自证。

    Worker 必须按 ``run_id`` 回读绑定行复算 checksum，再与本对象比对。
    """

    design_revision_id: str
    snapshot_hash: str
    binding_checksum: str

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> DesignBindingRef:
        """严格解析：缺键、多键、非法摘要一律拒绝（客户端不能拼装引用）。"""

        return _BindingRefModel.model_validate(payload).to_ref()

    def payload(self) -> dict[str, str]:
        return {
            "design_revision_id": self.design_revision_id,
            "snapshot_hash": self.snapshot_hash,
            "binding_checksum": self.binding_checksum,
        }


class _BindingRefModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    design_revision_id: str = Field(pattern=_REVISION_ID_PATTERN)
    snapshot_hash: str = Field(pattern=_CHECKSUM_PATTERN)
    binding_checksum: str = Field(pattern=_CHECKSUM_PATTERN)

    def to_ref(self) -> DesignBindingRef:
        return DesignBindingRef(
            design_revision_id=self.design_revision_id,
            snapshot_hash=self.snapshot_hash,
            binding_checksum=self.binding_checksum,
        )


def binding_payload(
    *,
    run_id: str,
    design_id: str,
    design_revision_id: str,
    snapshot_hash: str,
    design_config_hash: str,
    config_hash: str,
    entry_file: str,
    top_module: str,
    inputs: Sequence[BoundInput],
    run_overrides: RunConfigOverrides,
) -> dict[str, Any]:
    """``binding_checksum`` 的唯一输入（文档 §2.1）。

    刻意**不含** ``created_by``/``created_at``：审计字段改动不等于输入变化；
    也**不单列** ``toolchain``：它在 ``run_overrides.toolchain`` 内，另列会产生
    双权威（``toolchain_json`` 只是查询投影）。
    """

    return {
        "schema_version": BINDING_SCHEMA_VERSION,
        "run_id": run_id,
        "design_id": design_id,
        "design_revision_id": design_revision_id,
        "snapshot_hash": snapshot_hash,
        "design_config_hash": design_config_hash,
        "config_hash": config_hash,
        "entry_file": entry_file,
        "top_module": top_module,
        "inputs": [item.payload() for item in inputs],
        "run_overrides": run_overrides.payload(),
    }


@dataclass(frozen=True)
class RunDesignBinding:
    """``platform_run_design_bindings`` 一行（不可变；只有 INSERT 路径）。"""

    run_id: str
    scope: ResourceScope
    design_id: str
    design_revision_id: str
    snapshot_hash: str
    design_config_hash: str
    manifest_ref: ArtifactRef
    entry_file: str
    top_module: str
    inputs: tuple[BoundInput, ...]
    run_overrides: RunConfigOverrides
    config_hash: str
    binding_checksum: str
    created_by: str
    created_at: datetime

    def payload(self) -> dict[str, Any]:
        return binding_payload(
            run_id=self.run_id,
            design_id=self.design_id,
            design_revision_id=self.design_revision_id,
            snapshot_hash=self.snapshot_hash,
            design_config_hash=self.design_config_hash,
            config_hash=self.config_hash,
            entry_file=self.entry_file,
            top_module=self.top_module,
            inputs=self.inputs,
            run_overrides=self.run_overrides,
        )

    def recompute_checksum(self) -> str:
        return text_bundle_digest(self.payload())

    def reference(self) -> DesignBindingRef:
        return DesignBindingRef(
            design_revision_id=self.design_revision_id,
            snapshot_hash=self.snapshot_hash,
            binding_checksum=self.binding_checksum,
        )


def config_hash_for(design_config_hash: str, overrides: RunConfigOverrides) -> str:
    """run 级配置哈希：同 revision 换 seed/阶段/工具链只改这里。"""

    return text_bundle_digest(
        {"design_config_hash": design_config_hash, "run_overrides": overrides.payload()}
    )


def build_binding(
    *,
    run_id: str,
    snapshot: RevisionSnapshot,
    overrides: RunConfigOverrides | None,
    created_by: str,
    created_at: datetime,
) -> RunDesignBinding:
    """L1：用已通过 verify-on-read 的 revision 生成绑定对象（纯内存，不写库）。

    三项断言与文档 §4 L1 一致：``snapshot_hash``/``design_config_hash`` 与
    revision 行相同，且每个文件的 ``artifact.checksum == file_digest``。
    """

    if not _RUN_ID_RE.match(run_id or ""):
        raise InvalidRequestError("run_id 非法", run_id=run_id)
    if not snapshot.revision.scope.executable:
        raise InvalidRequestError("绑定只属于工作区级作用域")
    revision = snapshot.revision
    manifest = snapshot.manifest
    if manifest.get("snapshot_hash") != revision.snapshot_hash:
        raise ArtifactIntegrityError(
            "manifest snapshot_hash 与 revision 不一致",
            revision_id=revision.design_revision_id,
            expected=revision.snapshot_hash,
            actual=manifest.get("snapshot_hash"),
        )
    if manifest.get("design_config_hash") != revision.design_config_hash:
        raise ArtifactIntegrityError(
            "manifest design_config_hash 与 revision 不一致",
            revision_id=revision.design_revision_id,
        )
    if manifest.get("entry_file") != revision.entry_file or manifest.get("top_module") != revision.top_module:
        raise ArtifactIntegrityError(
            "manifest 的 entry_file/top_module 与 revision 不一致",
            revision_id=revision.design_revision_id,
        )
    namespace = design_namespace(revision.design_id)
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ArtifactIntegrityError("manifest 缺少 files[]", revision_id=revision.design_revision_id)
    inputs: list[BoundInput] = []
    for entry in entries:
        path = str(entry["path"])
        artifact = ArtifactRef.model_validate(entry["artifact"])
        digest = str(entry["file_digest"])
        if artifact.checksum != digest:
            raise ArtifactIntegrityError(
                "Artifact checksum 与 file_digest 不一致", path=path, expected=digest, actual=artifact.checksum
            )
        if artifact.run_id != namespace:
            raise ArtifactIntegrityError("文件 Artifact 不在设计命名空间", path=path, run_id=artifact.run_id)
        inputs.append(
            BoundInput(
                path=path, role=str(entry.get("role", "source")), file_digest=digest, artifact=artifact
            )
        )
    if len(inputs) != revision.file_count:
        raise ArtifactIntegrityError(
            "绑定输入数与 revision 记录不一致",
            expected=revision.file_count,
            actual=len(inputs),
        )
    resolved = overrides if overrides is not None else RunConfigOverrides()
    config_hash = config_hash_for(revision.design_config_hash, resolved)
    checksum = text_bundle_digest(
        binding_payload(
            run_id=run_id,
            design_id=revision.design_id,
            design_revision_id=revision.design_revision_id,
            snapshot_hash=revision.snapshot_hash,
            design_config_hash=revision.design_config_hash,
            config_hash=config_hash,
            entry_file=revision.entry_file,
            top_module=revision.top_module,
            inputs=inputs,
            run_overrides=resolved,
        )
    )
    return RunDesignBinding(
        run_id=run_id,
        scope=revision.scope,
        design_id=revision.design_id,
        design_revision_id=revision.design_revision_id,
        snapshot_hash=revision.snapshot_hash,
        design_config_hash=revision.design_config_hash,
        manifest_ref=revision.manifest_ref,
        entry_file=revision.entry_file,
        top_module=revision.top_module,
        inputs=tuple(inputs),
        run_overrides=resolved,
        config_hash=config_hash,
        binding_checksum=checksum,
        created_by=created_by,
        created_at=created_at,
    )


@dataclass(frozen=True)
class InsertedBinding:
    """``created=False`` 表示同 ``run_id`` 的重放（内容一致）。"""

    binding: RunDesignBinding
    created: bool


def _row_binding(row: dict[str, Any], scope: ResourceScope) -> RunDesignBinding:
    inputs = [
        BoundInput(
            path=str(item["path"]),
            role=str(item.get("role", "source")),
            file_digest=str(item["file_digest"]),
            artifact=ArtifactRef.model_validate(item["artifact"]),
        )
        for item in json.loads(row["inputs_json"])
    ]
    return RunDesignBinding(
        run_id=str(row["run_id"]),
        scope=scope,
        design_id=str(row["design_id"]),
        design_revision_id=str(row["design_revision_id"]),
        snapshot_hash=str(row["snapshot_hash"]),
        design_config_hash=str(row["design_config_hash"]),
        manifest_ref=ArtifactRef.model_validate(json.loads(row["manifest_ref_json"])),
        entry_file=str(row["entry_file"]),
        top_module=str(row["top_module"]),
        inputs=tuple(inputs),
        run_overrides=RunConfigOverrides.model_validate(json.loads(row["run_overrides_json"])),
        config_hash=str(row["config_hash"]),
        binding_checksum=str(row["binding_checksum"]),
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]) or datetime.now(UTC),
    )


class BindingStore:
    """绑定行的写入与查询；**没有** UPDATE/DELETE 路径。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def insert_in_transaction(self, conn: pymysql.connections.Connection, binding: RunDesignBinding) -> None:
        """写入新绑定，由调用者的事务决定是否与作业行一同提交。"""

        if not binding.scope.executable:
            raise InvalidRequestError("绑定只属于工作区级作用域")
        if binding.recompute_checksum() != binding.binding_checksum:
            raise ArtifactIntegrityError(
                "绑定 checksum 与内容不一致", run_id=binding.run_id, expected=binding.binding_checksum
            )
        toolchain = None if binding.run_overrides.toolchain is None else binding.run_overrides.toolchain
        params: tuple[Any, ...] = (
            binding.run_id,
            binding.scope.scope_key,
            binding.design_id,
            binding.design_revision_id,
            binding.snapshot_hash,
            binding.design_config_hash,
            json.dumps(binding.manifest_ref.model_dump(mode="json"), ensure_ascii=False),
            binding.entry_file,
            binding.top_module,
            _dumps([item.payload() for item in binding.inputs]),
            _dumps(binding.run_overrides.payload()),
            _dumps(None if toolchain is None else toolchain.model_dump(mode="json")),
            binding.config_hash,
            binding.binding_checksum,
            binding.created_by,
            _naive(binding.created_at),
        )
        with conn.cursor() as cursor:
            cursor.execute(_INSERT_SQL, params)

    def insert(self, binding: RunDesignBinding) -> InsertedBinding:
        """独立 v2 写入；同 ``run_id`` 重放按幂等返回，内容不同即 409。"""

        try:
            with self._db.transaction() as conn:
                self.insert_in_transaction(conn, binding)
        except pymysql.err.IntegrityError as exc:
            if exc.args and exc.args[0] == DUPLICATE_ENTRY:
                existing = self.get(run_id=binding.run_id, scope=binding.scope)
                if existing is None:  # pragma: no cover - 唯一键冲突后必然可见
                    raise ConflictError("绑定已存在但回读不到", run_id=binding.run_id) from exc
                if existing.binding_checksum != binding.binding_checksum:
                    raise ConflictError(
                        "同一 run_id 已绑定不同的设计内容", run_id=binding.run_id
                    ) from exc
                return InsertedBinding(binding=existing, created=False)
            raise StorageBackendError(
                "写入设计绑定失败", run_id=binding.run_id, error=str(exc)
            ) from exc
        return InsertedBinding(binding=binding, created=True)

    def get(self, *, run_id: str, scope: ResourceScope) -> RunDesignBinding | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_run_design_bindings "
                " WHERE run_id = %s AND scope_key = %s",
                (run_id, scope.scope_key),
            )
        return None if row is None else _row_binding(row, scope)

    def get_by_revision(
        self, *, scope: ResourceScope, design_revision_id: str, limit: int = 50
    ) -> tuple[RunDesignBinding, ...]:
        """“这个 revision 被跑过几次”——Regression 的入口索引。"""

        self._check_limit(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_COLUMNS} FROM platform_run_design_bindings "
                " WHERE design_revision_id = %s AND scope_key = %s"
                " ORDER BY created_at DESC, run_id DESC LIMIT %s",
                (design_revision_id, scope.scope_key, limit),
            )
        return tuple(_row_binding(row, scope) for row in rows)

    def list_by_design(
        self, *, scope: ResourceScope, design_id: str, limit: int = 50
    ) -> tuple[RunDesignBinding, ...]:
        self._check_limit(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_COLUMNS} FROM platform_run_design_bindings "
                " WHERE design_id = %s AND scope_key = %s"
                " ORDER BY created_at DESC, run_id DESC LIMIT %s",
                (design_id, scope.scope_key, limit),
            )
        return tuple(_row_binding(row, scope) for row in rows)

    @staticmethod
    def _check_limit(limit: int) -> None:
        if not 1 <= limit <= BINDING_LIST_LIMIT:
            raise InvalidRequestError(
                f"limit 必须在 1..{BINDING_LIST_LIMIT}", limit=limit
            )


@dataclass(frozen=True)
class VerifiedBinding:
    """L2 通过后的结果：绑定行 + 已逐文件校验字节的 revision 快照。"""

    binding: RunDesignBinding
    snapshot: RevisionSnapshot


class RunBindingService:
    """L2：执行前按 ``run_id`` 回读绑定行，复算 checksum 并校验 payload 三键。"""

    def __init__(self, *, designs: DesignService, bindings: BindingStore) -> None:
        self._designs = designs
        self._bindings = bindings

    def verify(
        self, *, run_id: str, scope: ResourceScope, reference: DesignBindingRef
    ) -> VerifiedBinding:
        """不一致一律抛错：调用方（Worker）据此把 run 标 ``BLOCKED``。"""

        row = self._bindings.get(run_id=run_id, scope=scope)
        if row is None:
            raise ResourceNotFoundError("绑定不存在", run_id=run_id)
        if row.recompute_checksum() != row.binding_checksum:
            raise ArtifactIntegrityError(
                "绑定行 checksum 与其中内容不一致", run_id=run_id, expected=row.binding_checksum
            )
        if (
            row.design_revision_id != reference.design_revision_id
            or row.snapshot_hash != reference.snapshot_hash
            or row.binding_checksum != reference.binding_checksum
        ):
            raise ConflictError("payload 的 design_binding 与绑定行不一致", run_id=run_id)
        snapshot = self._designs.read_revision(scope=scope, revision_id=row.design_revision_id)
        if snapshot.revision.snapshot_hash != row.snapshot_hash:
            raise ArtifactIntegrityError(
                "绑定 snapshot_hash 与 revision 不一致",
                run_id=run_id,
                expected=row.snapshot_hash,
                actual=snapshot.revision.snapshot_hash,
            )
        if (
            snapshot.revision.design_id != row.design_id
            or snapshot.revision.design_config_hash != row.design_config_hash
            or snapshot.revision.entry_file != row.entry_file
            or snapshot.revision.top_module != row.top_module
            or artifact_identity(snapshot.revision.manifest_ref) != artifact_identity(row.manifest_ref)
        ):
            raise ArtifactIntegrityError("绑定元数据与 revision 不一致", run_id=run_id)
        manifest_digests = {
            str(entry["path"]): str(entry["file_digest"]) for entry in snapshot.manifest.get("files", [])
        }
        if manifest_digests != {item.path: item.file_digest for item in row.inputs}:
            raise ArtifactIntegrityError("绑定 inputs 与 revision manifest 不一致", run_id=run_id)
        return VerifiedBinding(binding=row, snapshot=snapshot)


__all__ = [
    "BINDING_SCHEMA_VERSION",
    "BINDING_LIST_LIMIT",
    "BindingStore",
    "BoundInput",
    "DesignBindingRef",
    "InsertedBinding",
    "RunBindingService",
    "RunDesignBinding",
    "VerifiedBinding",
    "binding_payload",
    "build_binding",
    "config_hash_for",
]
