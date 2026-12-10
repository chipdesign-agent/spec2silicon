"""派生文件索引（阶段十三 P2-A）。

口径来源：``docs/design-provenance-and-revision-diff.md`` §4.4 与
``docs/design-management-architecture.md`` §4.1/§10。

三条边界：

1. **权威是 manifest**：``platform_design_revisions`` 的 manifest ``files[]`` 是唯一
   权威，``platform_design_files`` 只是投影。索引可被覆盖/删除后重建，重建过程
   绝不触碰 revision 行或 manifest 本体；
2. **同事务写入**：提交时 ``DesignStore.commit_revision`` 在插入 revision 与推进
   head 之间写索引（:func:`app.design.store.insert_design_file_rows`），任何一步
   失败整事务回滚，不留"revision 在、文件查不到"的中间态；
3. **重建即校验**：:meth:`DesignIndexService.rebuild` 逐个 revision 走 verify-on-read
   并把 manifest 投影与索引逐字段比对，不一致的同事务整版替换；``dry_run`` 只
   报告差异，不写库。

幂等提交（同 ``snapshot_hash`` 命中既有 revision）不回填索引：历史 revision 的
索引缺口由 rebuild 修复，而不是在幂等路径上做写操作。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.design.asset_revision_service import AssetRevisionService
from app.design.models import DesignFileRow, DesignRevisionRecord
from app.design.service import DesignService
from app.design.store import REVISION_LIST_LIMIT, DesignStore, insert_design_file_rows
from app.errors import ArtifactIntegrityError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef, normalize_checksum
from app.models.rtl_bundle import logical_path
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope

#: 查询端点默认/最大条数。
INDEX_QUERY_LIMIT = 100
INDEX_LIST_LIMIT = 200

#: rebuild 报告里最多列出的"不一致 revision"数；超出只置 ``truncated``。
REBUILD_ITEM_LIMIT = 100

_INDEX_COLUMNS = "design_revision_id, design_id, seq, path, role, file_digest, size_bytes"


@dataclass(frozen=True)
class IndexedFile:
    """``platform_design_files`` 一行：ArtifactRef 的四字段投影。"""

    design_revision_id: str
    design_id: str
    seq: int
    path: str
    role: str
    file_digest: str
    size_bytes: int


@dataclass(frozen=True)
class IndexComparison:
    """一个 revision 的"manifest 期望值"与"索引实存值"的逐路径比较。"""

    design_revision_id: str
    seq: int
    expected: int
    stored: int
    matched: int
    missing: tuple[str, ...]
    extra: tuple[str, ...]
    mismatched: tuple[str, ...]

    @property
    def consistent(self) -> bool:
        return not (self.missing or self.extra or self.mismatched)


@dataclass(frozen=True)
class RebuildReport:
    """一次重建/巡检的结果；``items`` 只列写前不一致的 revision。"""

    design_id: str
    dry_run: bool
    revisions: int
    rebuilt_revisions: int
    consistent: bool
    items: tuple[IndexComparison, ...]
    truncated: bool = False


def _row_indexed(row: Mapping[str, Any]) -> IndexedFile:
    return IndexedFile(
        design_revision_id=str(row["design_revision_id"]),
        design_id=str(row["design_id"]),
        seq=int(row["seq"]),
        path=str(row["path"]),
        role=str(row["role"]),
        file_digest=str(row["file_digest"]),
        size_bytes=int(row["size_bytes"]),
    )


def index_rows(
    revision: DesignRevisionRecord, manifest: Mapping[str, Any]
) -> tuple[DesignFileRow, ...]:
    """把已通过校验的 manifest 投影成索引行；任何不一致都抛错。

    先复核 manifest 身份六字段与 revision 行相同，再复核文件数、路径唯一性与
    总字节数，最后交给 :class:`DesignFileRow` 校验摘要/Artifact 绑定。
    """

    for key, expected in (
        ("design_id", revision.design_id),
        ("seq", revision.seq),
        ("snapshot_hash", revision.snapshot_hash),
        ("files_digest", revision.files_digest),
        ("entry_file", revision.entry_file),
        ("top_module", revision.top_module),
    ):
        if manifest.get(key) != expected:
            raise ArtifactIntegrityError(
                "manifest 与 revision 行不一致",
                revision_id=revision.design_revision_id,
                key=key,
                expected=expected,
                actual=manifest.get(key),
            )
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ArtifactIntegrityError(
            "manifest 缺少 files[]", revision_id=revision.design_revision_id
        )
    if len(entries) != revision.file_count:
        raise ArtifactIntegrityError(
            "manifest 文件数与 revision.file_count 不一致",
            revision_id=revision.design_revision_id,
            expected=revision.file_count,
            actual=len(entries),
        )
    rows: list[DesignFileRow] = []
    seen: set[str] = set()
    total = 0
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ArtifactIntegrityError(
                "manifest files[] 条目必须是对象", revision_id=revision.design_revision_id
            )
        missing_keys = [
            key
            for key in ("path", "file_digest", "size_bytes", "artifact")
            if key not in entry
        ]
        if missing_keys:
            raise ArtifactIntegrityError(
                "manifest 文件条目缺少字段",
                revision_id=revision.design_revision_id,
                missing=missing_keys,
            )
        row = DesignFileRow(
            path=str(entry["path"]),
            role=str(entry.get("role", "source")),  # type: ignore[arg-type]
            file_digest=str(entry["file_digest"]),
            size_bytes=int(entry["size_bytes"]),
            artifact=ArtifactRef.model_validate(entry["artifact"]),
        )
        if row.path in seen:
            raise ArtifactIntegrityError(
                "manifest files[] 路径重复",
                revision_id=revision.design_revision_id,
                path=row.path,
            )
        seen.add(row.path)
        total += row.size_bytes
        rows.append(row)
    if total != revision.total_bytes:
        raise ArtifactIntegrityError(
            "manifest 总字节数与 revision.total_bytes 不一致",
            revision_id=revision.design_revision_id,
            expected=revision.total_bytes,
            actual=total,
        )
    return tuple(rows)


def compare_index(
    expected: Sequence[DesignFileRow],
    stored: Mapping[str, IndexedFile],
    *,
    design_revision_id: str,
    seq: int,
) -> IndexComparison:
    """逐路径比较期望行与实存行；``mismatched`` 指字段不同，不是缺失。"""

    expected_map = {row.path: row for row in expected}
    expected_paths = set(expected_map)
    stored_paths = set(stored)
    missing = tuple(sorted(expected_paths - stored_paths))
    extra = tuple(sorted(stored_paths - expected_paths))
    mismatched = tuple(
        sorted(
            path
            for path in expected_paths & stored_paths
            if (
                stored[path].role != expected_map[path].role
                or stored[path].file_digest != expected_map[path].file_digest
                or stored[path].size_bytes != expected_map[path].size_bytes
            )
        )
    )
    matched = len(expected_paths & stored_paths) - len(mismatched)
    return IndexComparison(
        design_revision_id=design_revision_id,
        seq=seq,
        expected=len(expected_map),
        stored=len(stored),
        matched=matched,
        missing=missing,
        extra=extra,
        mismatched=mismatched,
    )


class DesignFileIndexStore:
    """``platform_design_files`` 的读写入口。

    写入只有两条：提交事务内的 INSERT（复用
    :func:`app.design.store.insert_design_file_rows`）与重建时的整版替换。
    替换会先删本 revision 的旧行再插入，**不触碰** revision 表。
    """

    def __init__(self, database: PlatformDatabase, *, unified: bool = False) -> None:
        self._db = database
        self._unified = unified
        self._table = "platform_unified_design_files" if unified else "platform_design_files"
        if unified:
            from app.design.ledger import RevisionLedgerStore

            RevisionLedgerStore(database)
        else:
            database.ensure_schema()

    def rows_for_revision(
        self, *, scope: ResourceScope, design_revision_id: str
    ) -> dict[str, IndexedFile]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_INDEX_COLUMNS} FROM {self._table} "
                " WHERE design_revision_id = %s AND scope_key = %s",
                (design_revision_id, scope.scope_key),
            )
        return {str(row["path"]): _row_indexed(row) for row in rows}

    def replace_revision(
        self,
        *,
        scope: ResourceScope,
        revision: DesignRevisionRecord,
        rows: Sequence[DesignFileRow],
    ) -> None:
        """用 ``rows`` 整版替换该 revision 的索引行（单事务）。"""

        if len(rows) != revision.file_count:
            raise ArtifactIntegrityError(
                "索引行数与 revision.file_count 不一致",
                revision_id=revision.design_revision_id,
                expected=revision.file_count,
                actual=len(rows),
            )
        with self._db.transaction() as conn:
            if not self._unified:
                self._db.require_legacy_revision_writable(conn)
            self._db.execute(
                conn,
                f"DELETE FROM {self._table} "
                " WHERE design_revision_id = %s AND scope_key = %s",
                (revision.design_revision_id, scope.scope_key),
            )
            insert_design_file_rows(conn, scope=scope, revision=revision, rows=rows, unified=self._unified)

    def query(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        path: str | None = None,
        digest: str | None = None,
        limit: int = INDEX_QUERY_LIMIT,
    ) -> tuple[IndexedFile, ...]:
        """按路径和/或摘要跨 revision 查文件；两个过滤都不给即拒绝（防全表扫）。"""

        if not 1 <= limit <= INDEX_LIST_LIMIT:
            raise InvalidRequestError(
                f"limit 必须在 1..{INDEX_LIST_LIMIT}", limit=limit
            )
        clause, params = _index_filters(scope, design_id, path=path, digest=digest)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_INDEX_COLUMNS} FROM {self._table} WHERE {clause}"
                " ORDER BY seq DESC, path ASC LIMIT %s",
                (*params, limit),
            )
        return tuple(_row_indexed(row) for row in rows)

    def count(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        path: str | None = None,
        digest: str | None = None,
    ) -> int:
        """与 :meth:`query` 同一组过滤的命中总数（不受 limit 影响）。"""

        clause, params = _index_filters(scope, design_id, path=path, digest=digest)
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT COUNT(*) AS total FROM {self._table} WHERE {clause}",
                params,
            )
        return 0 if row is None else int(row["total"])


def _index_filters(
    scope: ResourceScope,
    design_id: str,
    *,
    path: str | None,
    digest: str | None,
) -> tuple[str, tuple[Any, ...]]:
    if path is None and digest is None:
        raise InvalidRequestError("至少给出 path 或 digest 过滤条件")
    clauses = ["scope_key = %s", "design_id = %s"]
    params: list[Any] = [scope.scope_key, design_id]
    if path is not None:
        try:
            canonical_path = logical_path(path)
        except ValueError as exc:
            raise InvalidRequestError("path 非法", value=path) from exc
        clauses.append("path = %s")
        params.append(canonical_path)
    if digest is not None:
        try:
            canonical_digest = normalize_checksum(digest)
        except ValueError as exc:
            raise InvalidRequestError("digest 必须是 64 位十六进制 SHA-256", value=digest) from exc
        clauses.append("file_digest = %s")
        params.append(canonical_digest)
    return " AND ".join(clauses), tuple(params)


class DesignIndexService:
    """索引巡检与重建：``rebuild`` 是修复历史索引缺口的唯一路径。

    ``revisions`` 注入统一资产链读取器（schema 分派：identity2 走双草稿权威
    校验，identity1 走 legacy verify）；未注入时只支持 identity1 历史。
    """

    def __init__(
        self, *, designs: DesignService, store: DesignStore, index: DesignFileIndexStore,
        revisions: AssetRevisionService | None = None,
    ) -> None:
        self._designs = designs
        self._store = store
        self._index = index
        self._revisions = revisions

    def rebuild(
        self, *, scope: ResourceScope, design_id: str, dry_run: bool = False
    ) -> RebuildReport:
        """逐 revision 校验并（可选）修复索引；``dry_run`` 只报告不写库。

        每个 revision 都走 ``read_revision`` 的 verify-on-read：重建的可信度
        来自真实字节复核，而不是对 manifest JSON 二次信任。
        """

        if self._store.get(scope=scope, design_id=design_id) is None:
            raise ResourceNotFoundError("设计不存在", design_id=design_id)
        revisions = 0
        rebuilt = 0
        dirty = 0
        items: list[IndexComparison] = []
        truncated = False
        cursor: int | None = None
        while True:
            page = self._store.list_revisions(
                scope=scope,
                design_id=design_id,
                limit=REVISION_LIST_LIMIT,
                before_seq=cursor,
            )
            if not page:
                break
            for revision in page:
                if self._revisions is not None:
                    # schema 分派读取：identity2 走双草稿权威校验，identity1 走 legacy verify。
                    snapshot = self._revisions.read(
                        scope=scope, design_id=design_id, revision_id=revision.design_revision_id
                    )
                else:
                    snapshot = self._designs.read_revision(
                        scope=scope, revision_id=revision.design_revision_id
                    )
                if snapshot.revision.design_id != design_id:
                    raise ArtifactIntegrityError(
                        "revision 不属于该设计",
                        design_id=design_id,
                        revision_id=revision.design_revision_id,
                    )
                expected = index_rows(snapshot.revision, snapshot.manifest)
                before = compare_index(
                    expected,
                    self._index.rows_for_revision(
                        scope=scope, design_revision_id=revision.design_revision_id
                    ),
                    design_revision_id=revision.design_revision_id,
                    seq=revision.seq,
                )
                revisions += 1
                if before.consistent:
                    continue
                dirty += 1
                if len(items) < REBUILD_ITEM_LIMIT:
                    items.append(before)
                else:
                    truncated = True
                if dry_run:
                    continue
                self._index.replace_revision(
                    scope=scope, revision=snapshot.revision, rows=expected
                )
                after = compare_index(
                    expected,
                    self._index.rows_for_revision(
                        scope=scope, design_revision_id=revision.design_revision_id
                    ),
                    design_revision_id=revision.design_revision_id,
                    seq=revision.seq,
                )
                if not after.consistent:
                    raise ArtifactIntegrityError(
                        "重建后索引仍与 manifest 不一致",
                        revision_id=revision.design_revision_id,
                    )
                rebuilt += 1
            cursor = page[-1].seq
            if len(page) < REVISION_LIST_LIMIT:
                break
        return RebuildReport(
            design_id=design_id,
            dry_run=dry_run,
            revisions=revisions,
            rebuilt_revisions=rebuilt,
            consistent=dirty == 0,
            items=tuple(items),
            truncated=truncated,
        )


__all__ = [
    "INDEX_LIST_LIMIT",
    "INDEX_QUERY_LIMIT",
    "REBUILD_ITEM_LIMIT",
    "DesignFileIndexStore",
    "DesignIndexService",
    "IndexComparison",
    "IndexedFile",
    "RebuildReport",
    "compare_index",
    "index_rows",
]
