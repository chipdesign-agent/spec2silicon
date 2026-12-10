"""设计提交与读取的应用服务（阶段十三 P0-B）。

职责边界：

* **提交**：草稿 → identity → 逐文件落内容寻址 blob → 写 manifest → 单事务登记
  revision 并推进 head。字节先行，DB 失败只留内容寻址孤儿，可被复用；
* **读取**：verify-on-read。重算三哈希、逐文件复核 ``artifact.checksum`` 与
  ``file_digest``，任一不符即 :class:`ArtifactIntegrityError`，绝不降级返回；
* **恢复**：revision → 草稿（语义 B：只改草稿，不新建 revision）。

口径来源：``docs/design-revision-and-snapshot-design.md`` §2/§6/§7 与
``docs/design-management-architecture.md`` §5/§6。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from app.design.models import (
    CommitResult,
    DesignDraftBody,
    DesignFileRow,
    DesignRecord,
    DesignRevisionRecord,
    DraftState,
)
from app.design.store import DesignStore
from app.errors import ArtifactIntegrityError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import DesignSnapshotIdentity, text_digest
from app.models.enums import ArtifactKind
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore

#: 设计 blob 的保留命名空间前缀；与 run 命名空间分离，但仍满足 ArtifactRef.run_id 规则。
NAMESPACE_PREFIX = "design-"
MESSAGE_LIMIT = 500

_DESIGN_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def design_namespace(design_id: str) -> str:
    """``design-<32hex>``：revision blob 与 manifest 的共享 run_id。"""

    if not _DESIGN_ID_RE.match(design_id or ""):
        raise InvalidRequestError("design_id 必须是 32 位小写十六进制", design_id=design_id)
    return f"{NAMESPACE_PREFIX}{design_id}"


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _hex(value: str) -> str:
    return value.split(":", 1)[1] if ":" in value else value


def _file_name(file_digest: str) -> str:
    return f"file_{_hex(file_digest)[:24]}"


def _manifest_name(snapshot_hash: str) -> str:
    return f"snapshot_{_hex(snapshot_hash)[:24]}"


def build_manifest(
    identity: DesignSnapshotIdentity,
    *,
    seq: int,
    parent_revision_id: str | None,
    files_by_path: Mapping[str, ArtifactRef],
    created_by: str,
    created_at: datetime,
    message: str = "",
) -> dict[str, Any]:
    """identity + 派生值 + 元数据 + ``files[].artifact``。

    服务端按 ``path`` 排序 ``files``（文档 §2.3）；``compile_order`` 保留提交顺序。
    每个 ``artifact.checksum`` 必须等于 identity 里的 ``file_digest``——这是
    "manifest 不能自证"之外唯一可校验的绑定。
    """

    if seq < 1:
        raise InvalidRequestError("revision seq 必须从 1 开始", seq=seq)
    if len(message) > MESSAGE_LIMIT:
        raise InvalidRequestError("提交说明过长", limit=MESSAGE_LIMIT, actual=len(message))
    payload = identity.manifest_payload()
    files: list[dict[str, Any]] = []
    for entry in payload["files"]:  # type: ignore[union-attr]
        path = str(entry["path"])
        artifact = files_by_path.get(path)
        if artifact is None:
            raise InvalidRequestError("缺少文件 ArtifactRef", path=path)
        if artifact.checksum != entry["file_digest"]:
            raise ArtifactIntegrityError(
                "Artifact checksum 与 file_digest 不一致",
                path=path,
                expected=entry["file_digest"],
                actual=artifact.checksum,
            )
        files.append({**entry, "artifact": artifact.model_dump(mode="json")})
    return {
        **payload,
        "seq": seq,
        "parent_revision_id": parent_revision_id,
        "files": files,
        "created_by": created_by,
        "created_at": _timestamp(created_at),
        "message": message,
    }


@dataclass(frozen=True)
class RevisionSnapshot:
    """一次通过校验的 revision 读取结果。"""

    revision: DesignRevisionRecord
    manifest: dict[str, Any]
    body: DesignDraftBody
    texts: Mapping[str, str]


class DesignService:
    """``DesignStore`` + ``ArtifactStore`` 的组合用例（无 EDA、无 RTL 解析）。"""

    def __init__(self, store: DesignStore, artifacts: ArtifactStore) -> None:
        self._store = store
        self._artifacts = artifacts

    # ------------------------------------------------------------------ 提交

    def commit(
        self,
        *,
        scope: ResourceScope,
        design: DesignRecord,
        body: DesignDraftBody,
        expected_draft_version: int,
        actor: str,
        now: datetime,
        message: str = "",
        revision_id: str | None = None,
    ) -> CommitResult:
        """把草稿固化为 revision；同内容重复提交返回 ``created=False``。"""

        if design.design_id != body.design_id:
            raise InvalidRequestError("草稿的 design_id 与设计不一致", design_id=body.design_id)
        if design.scope.scope_key != scope.scope_key:
            raise InvalidRequestError("设计不属于当前作用域", design_id=design.design_id)
        revision, file_rows = self._materialize_revision(
            scope=scope, design=design, body=body, actor=actor, now=now, message=message,
            revision_id=revision_id or uuid4().hex,
        )
        return self._store.commit_revision(
            scope=scope, design_id=design.design_id, revision=revision, files=file_rows,
            expected_draft_version=expected_draft_version,
        )

    def _materialize_revision(
        self, *, scope: ResourceScope, design: DesignRecord, body: DesignDraftBody,
        actor: str, now: datetime, message: str, revision_id: str,
        files_by_path: Mapping[str, ArtifactRef] | None = None,
        unified: bool = False, restored_from: str | None = None,
    ) -> tuple[DesignRevisionRecord, tuple[DesignFileRow, ...]]:
        identity = body.to_identity(design_key=design.design_key)
        namespace = design_namespace(design.design_id)
        if files_by_path is None:
            files_by_path = {item.path: self._put_file(namespace, item.path, item.text) for item in body.files}
        manifest = build_manifest(
            identity,
            seq=design.head_seq + 1,
            parent_revision_id=design.head_revision_id,
            files_by_path=files_by_path,
            created_by=actor,
            created_at=now,
            message=message,
        )
        name = _manifest_name(identity.snapshot_hash)
        if unified:
            manifest["design_revision_id"] = revision_id
            manifest["restored_from"] = restored_from
            name = f"revision_{revision_id}"
        manifest_ref = self._artifacts.put_json(
            run_id=namespace, name=name, payload=manifest, kind=ArtifactKind.REPORT,
            filename=f"{name}.json",
        )
        # 索引行从刚校验过的 manifest 投影，而不是从草稿重算：两者同源才可自证。
        file_rows = tuple(
            DesignFileRow(
                path=str(entry["path"]),
                role=str(entry.get("role", "source")),  # type: ignore[arg-type]
                file_digest=str(entry["file_digest"]),
                size_bytes=int(entry["size_bytes"]),
                artifact=files_by_path[str(entry["path"])],
            )
            for entry in manifest["files"]
        )
        revision = DesignRevisionRecord(
            design_revision_id=revision_id,
            scope=scope,
            design_id=design.design_id,
            seq=manifest["seq"],
            snapshot_hash=identity.snapshot_hash,
            files_digest=identity.files_digest,
            design_config_hash=identity.design_config_hash,
            manifest_ref=manifest_ref,
            entry_file=body.entry_file,
            top_module=body.top_module,
            verification_package=body.design_configuration.verification_package,
            file_count=len(body.files),
            total_bytes=sum(len(item.text.encode("utf-8")) for item in body.files),
            created_by=actor,
            created_at=now,
            parent_revision_id=design.head_revision_id,
            message=message[:MESSAGE_LIMIT],
            restored_from=restored_from,
            manifest_identity_required=unified,
        )
        return revision, file_rows

    def _put_file(self, namespace: str, path: str, text: str) -> ArtifactRef:
        digest = text_digest(text)
        ref = self._artifacts.put_bytes(
            run_id=namespace,
            name=_file_name(digest),
            data=text.encode("utf-8"),
            kind=ArtifactKind.RTL,
            filename=PurePosixPath(path).name,
        )
        if ref.checksum != digest:  # pragma: no cover - put_bytes 同一实现
            raise ArtifactIntegrityError(
                "写入后的 Artifact checksum 与本地计算不一致",
                path=path,
                expected=digest,
                actual=ref.checksum,
            )
        return ref

    # ------------------------------------------------------------------ 读取

    def read_revision(
        self, *, scope: ResourceScope, revision_id: str
    ) -> RevisionSnapshot:
        """读取并校验 revision；任何不符都抛错，不返回"看起来能用"的数据。"""

        revision = self._store.get_revision(scope=scope, revision_id=revision_id)
        if revision is None:
            raise ResourceNotFoundError("revision 不存在", revision_id=revision_id)
        return self.verify_revision_record(revision)

    def verify_revision_record(self, revision: DesignRevisionRecord) -> RevisionSnapshot:
        """对受信仓储行验字节，也供隔离旧账本回填复用。

        identity2（双草稿）Revision 的 ``snapshot_hash`` 覆盖结构图，legacy 链重算
        必然失配；在此显式拒绝并指认正确入口，而不是让调用方收到模糊的哈希不一致。
        """

        revision_id = revision.design_revision_id
        manifest = self._load_manifest(revision)
        schema = manifest.get("schema_version")
        if schema == 2:
            raise ArtifactIntegrityError(
                "identity2 Revision 需经统一资产链读取（AssetRevisionService.read）",
                revision_id=revision_id,
            )
        if schema != 1:
            raise ArtifactIntegrityError("未知 Revision identity schema", revision_id=revision_id)
        namespace = design_namespace(revision.design_id)
        texts: dict[str, str] = {}
        entries = manifest.get("files")
        if not isinstance(entries, list) or not entries:
            raise ArtifactIntegrityError("manifest 缺少 files[]", revision_id=revision_id)
        for entry in entries:
            path = str(entry["path"])
            artifact = ArtifactRef.model_validate(entry["artifact"])
            if artifact.run_id != namespace:
                raise ArtifactIntegrityError(
                    "文件 Artifact 不在设计命名空间", path=path, run_id=artifact.run_id
                )
            if artifact.checksum != str(entry["file_digest"]):
                raise ArtifactIntegrityError(
                    "Artifact checksum 与 manifest file_digest 不一致",
                    path=path,
                    expected=entry["file_digest"],
                    actual=artifact.checksum,
                )
            texts[path] = self._artifacts.read_text(artifact)
        if len(texts) != revision.file_count:
            raise ArtifactIntegrityError(
                "manifest 文件数与 revision 记录不一致",
                expected=revision.file_count,
                actual=len(texts),
            )
        if sum(len(text.encode("utf-8")) for text in texts.values()) != revision.total_bytes:
            raise ArtifactIntegrityError("manifest 总字节数与 revision 记录不一致")
        body = self._rebuild_body(manifest, texts, revision)
        return RevisionSnapshot(revision=revision, manifest=manifest, body=body, texts=texts)

    def _load_manifest(self, revision: DesignRevisionRecord) -> dict[str, Any]:
        try:
            payload = json.loads(self._artifacts.read_text(revision.manifest_ref))
        except ValueError as exc:
            raise ArtifactIntegrityError(
                "revision manifest 不是合法 JSON", revision_id=revision.design_revision_id
            ) from exc
        if not isinstance(payload, dict):
            raise ArtifactIntegrityError(
                "revision manifest 必须是对象", revision_id=revision.design_revision_id
            )
        if (revision.manifest_identity_required or "design_revision_id" in payload) and (
                payload.get("design_revision_id") != revision.design_revision_id
                or "restored_from" not in payload
                or payload["restored_from"] != revision.restored_from):
            raise ArtifactIntegrityError("revision manifest 的历史身份不一致",
                                         revision_id=revision.design_revision_id)
        for key, expected in (
            ("snapshot_hash", revision.snapshot_hash),
            ("files_digest", revision.files_digest),
            ("design_config_hash", revision.design_config_hash),
            ("design_id", revision.design_id),
            ("seq", revision.seq),
            ("parent_revision_id", revision.parent_revision_id),
            ("entry_file", revision.entry_file),
            ("top_module", revision.top_module),
        ):
            if payload.get(key) != expected:
                raise ArtifactIntegrityError(
                    "revision manifest 与行记录不一致",
                    key=key,
                    expected=expected,
                    actual=payload.get(key),
                )
        return payload

    def _rebuild_body(
        self,
        manifest: Mapping[str, Any],
        texts: Mapping[str, str],
        revision: DesignRevisionRecord,
    ) -> DesignDraftBody:
        try:
            body = DesignDraftBody.from_manifest(
                manifest, texts, base_revision_id=revision.design_revision_id
            )
            design_key = manifest.get("design_key")
            if not isinstance(design_key, str) or not design_key:
                raise ValueError("manifest 缺少 design_key")
            identity = body.to_identity(design_key=design_key)
        except (ValueError, ValidationError) as exc:
            raise ArtifactIntegrityError(
                "revision 内容无法还原为合法草稿", revision_id=revision.design_revision_id
            ) from exc
        for name, expected in (
            ("snapshot_hash", revision.snapshot_hash),
            ("files_digest", revision.files_digest),
            ("design_config_hash", revision.design_config_hash),
        ):
            actual = getattr(identity, name)
            if actual != expected:
                raise ArtifactIntegrityError(
                    "重算哈希与 revision 记录不一致",
                    key=name,
                    expected=expected,
                    actual=actual,
                )
        return body

    # ------------------------------------------------------------------ 恢复

    def restore(
        self,
        *,
        scope: ResourceScope,
        design: DesignRecord,
        revision_id: str,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> DraftState:
        """把历史 revision 恢复为草稿（不新建 revision）；提交仍走 CAS。"""

        snapshot = self.read_revision(scope=scope, revision_id=revision_id)
        if snapshot.body.design_id != design.design_id:
            raise InvalidRequestError("revision 不属于该设计", revision_id=revision_id)
        body = snapshot.body.model_copy(update={"base_revision_id": design.head_revision_id})
        return self._store.put_draft(
            scope=scope,
            design_id=design.design_id,
            body=body,
            expected_version=expected_version,
            actor=actor,
            now=now,
        )


__all__ = [
    "MESSAGE_LIMIT",
    "NAMESPACE_PREFIX",
    "DesignService",
    "RevisionSnapshot",
    "build_manifest",
    "design_namespace",
]
