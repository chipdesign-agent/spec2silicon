"""独立源码/结构草稿版本与 CAS；此仓储不访问对象存储。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import pymysql

from app.design.draft_assets import DraftKind, PreparedDraft
from app.design.models import AssetDesignCreate, AssetDesignPatch, AssetDesignView, DesignMetadata, DraftState
from app.design.store import DUPLICATE_ENTRY, _aware, _naive
from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    PreconditionFailedError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.artifacts import ArtifactRef
from app.persistence.ide_operations import IdeOperation, IdeOperationStore
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope

_TABLES: dict[DraftKind, tuple[str, str]] = {
    "source": ("platform_design_draft_heads", "platform_design_draft_versions"),
    "structure": ("platform_structure_drafts", "platform_structure_versions"),
}

#: 单页上限与 IDE 分页契约一致；存储层独立复验，不依赖调用方。
MAX_DESIGN_LIST_LIMIT = 200

_DESIGN_VIEW_COLUMNS = (
    "d.design_id,d.design_key,d.display_name,d.top_module,d.status,h.head_revision_id,"
    "COALESCE(h.head_seq,0) AS head_seq,d.created_by,d.created_at,d.updated_at,m.description,m.category,"
    "m.tags_json,m.template_source,m.draft_authority,m.version,m.checksum"
)

#: 统一模式下 head 权威在 ``platform_unified_design_heads``；``platform_designs`` 的同名列不再推进，
#: 直接读它会把已提交 Revision 的设计报成 head_seq=0。兼容旧行：没有 head 行时回退为 0/NULL。
_DESIGN_VIEW_SOURCE = (
    "FROM platform_designs d "
    "LEFT JOIN platform_design_metadata m ON m.design_id=d.design_id AND m.scope_key=d.scope_key "
    "LEFT JOIN platform_unified_design_heads h ON h.design_id=d.design_id AND h.scope_key=d.scope_key"
)

#: 排序白名单：只有能稳定 keyset 的列可排序（时间与 ID，或版本序号与 ID）。
DESIGN_LIST_SORTS: tuple[str, ...] = ("created_at:desc", "created_at:asc", "head_seq:desc", "head_seq:asc")
DESIGN_LIST_STATUSES: tuple[str, ...] = ("active", "archived", "all")


@dataclass(frozen=True)
class DesignListQuery:
    """列表查询：过滤与排序在服务端白名单内，keyset 锚点由签名游标解出。"""

    query: str | None
    status: Literal["active", "archived", "all"]
    category: str | None
    tag: str | None
    sort: Literal["created_at:desc", "created_at:asc", "head_seq:desc", "head_seq:asc"]
    limit: int
    after_id: str | None = None
    after_created_at: datetime | None = None
    after_version: int | None = None


@dataclass(frozen=True)
class DesignListPage:
    """一页结果；``next_*`` 是下一页的 keyset 锚点，``total`` 是同过滤条件下的精确总量。"""

    items: tuple[AssetDesignView, ...]
    next_id: str | None
    next_created_at: datetime | None
    next_version: int | None
    total: int


def _view_from_row(row: Any) -> AssetDesignView:
    """行 → 视图；metadata 摘要逐行复验，损坏即 fail-closed。"""

    try:
        metadata = DesignMetadata() if row["version"] is None else DesignMetadata(
            description=row["description"], category=row["category"], tags=json.loads(row["tags_json"]),
            template_source=row["template_source"],
        )
        if row["version"] is not None and metadata.checksum != row["checksum"]:
            raise ArtifactIntegrityError("设计 metadata 摘要不匹配")
        return AssetDesignView(
            **{key: row[key] for key in ("design_id", "design_key", "display_name", "top_module", "status",
                                        "head_revision_id", "head_seq", "created_by")},
            metadata=metadata, metadata_version=row["version"] or 0,
            draft_authority="legacy" if row["version"] is None else row["draft_authority"],
            created_at=_aware(row["created_at"]), updated_at=_aware(row["updated_at"]),
        )
    except (ValueError, TypeError) as exc:
        raise ArtifactIntegrityError("设计 metadata 不符合已知契约") from exc


@dataclass(frozen=True)
class AssetDraftState:
    prepared: PreparedDraft
    version: int
    updated_by: str
    updated_at: datetime


def design_receipt(view: AssetDesignView, states: dict[str, int]) -> dict[str, object]:
    """只保存有界身份与版本摘要；重放时重新读行，不缓存正文。"""
    return {
        "schema": 1, "design_id": view.design_id, "design_key": view.design_key,
        "metadata_version": view.metadata_version, "metadata_checksum": view.checksum,
        "source_version": states.get("source", 0), "structure_version": states.get("structure", 0),
    }


class DraftAssetStore:
    def __init__(self, database: PlatformDatabase) -> None:
        database.ensure_unified_schema()
        self.database = database
        self._operations = IdeOperationStore(database)

    def design_view(self, *, scope: ResourceScope, design_id: str) -> AssetDesignView:
        with self.database.connection() as conn:
            return self._design_view(conn, scope, design_id)

    def _design_view(self, conn: Any, scope: ResourceScope, design_id: str, *, lock: bool = False) -> AssetDesignView:
        row = self.database.fetch_one(
            conn, f"SELECT {_DESIGN_VIEW_COLUMNS} {_DESIGN_VIEW_SOURCE} "
            "WHERE d.scope_key=%s AND d.design_id=%s" + (" FOR UPDATE" if lock else ""),
            (scope.scope_key, design_id),
        )
        if row is None:
            raise ResourceNotFoundError("设计不存在")
        return _view_from_row(row)

    def list_designs(self, *, scope: ResourceScope, query: DesignListQuery) -> DesignListPage:
        """分页列表：过滤固定后 keyset 稳定翻页；搜索/标签/分类都走参数化查询。"""

        if not 1 <= query.limit <= MAX_DESIGN_LIST_LIMIT:
            raise InvalidRequestError("limit 超出范围", limit=query.limit)
        if query.sort not in DESIGN_LIST_SORTS:
            raise InvalidRequestError("不支持的排序", sort=query.sort)
        if query.status not in DESIGN_LIST_STATUSES:
            raise InvalidRequestError("不支持的状态过滤", status=query.status)
        field, _, direction = query.sort.partition(":")
        descending = direction == "desc"
        column = "d.created_at" if field == "created_at" else "COALESCE(h.head_seq,0)"
        comparison = "<" if descending else ">"
        conditions = ["d.scope_key=%s"]
        params: list[Any] = [scope.scope_key]
        if query.status != "all":
            conditions.append("d.status=%s")
            params.append(query.status)
        needle = (query.query or "").strip().casefold()
        if needle:
            # INSTR 无通配符语义：客户端无法借 % 或 _ 扩大匹配范围。
            conditions.append("(INSTR(LOWER(d.design_key),%s)>0 OR INSTR(LOWER(d.display_name),%s)>0 "
                              "OR INSTR(LOWER(d.top_module),%s)>0)")
            params.extend([needle, needle, needle])
        if query.category:
            conditions.append("m.category=%s")
            params.append(query.category)
        if query.tag:
            conditions.append("JSON_CONTAINS(m.tags_json,%s)")
            params.append(json.dumps(query.tag))
        # count 只统计同过滤条件下的总量；keyset 锚点只影响取哪一页，不得缩小 count。
        filter_where, filter_params = " AND ".join(conditions), tuple(params)
        if query.after_id is not None:
            anchor = query.after_created_at if field == "created_at" else query.after_version
            if anchor is None:
                raise InvalidRequestError("游标缺少排序坐标")
            anchor = _naive(anchor) if field == "created_at" else anchor
            conditions.append(f"({column} {comparison} %s OR ({column} = %s AND d.design_id {comparison} %s))")
            params.extend([anchor, anchor, query.after_id])
        where = " AND ".join(conditions)
        order = f"{column} {'DESC' if descending else 'ASC'}, d.design_id {'DESC' if descending else 'ASC'}"
        with self.database.connection() as conn:
            counted = self.database.fetch_one(
                conn, f"SELECT COUNT(*) AS total {_DESIGN_VIEW_SOURCE} WHERE {filter_where}", filter_params,
            )
            rows = self.database.fetch_all(
                conn, f"SELECT {_DESIGN_VIEW_COLUMNS} {_DESIGN_VIEW_SOURCE} WHERE {where} "
                f"ORDER BY {order} LIMIT %s",
                tuple([*params, query.limit + 1]),
            )
        items = tuple(_view_from_row(row) for row in rows[: query.limit])
        total = int(counted["total"]) if counted is not None else len(items)
        if len(rows) <= query.limit:
            return DesignListPage(items=items, next_id=None, next_created_at=None, next_version=None, total=total)
        last = rows[query.limit - 1]
        return DesignListPage(
            items=items, next_id=str(last["design_id"]), next_created_at=_aware(last["created_at"]),
            next_version=int(last["head_seq"]), total=total,
        )

    def _write_metadata(self, conn: Any, scope: ResourceScope, design_id: str, metadata: DesignMetadata,
                        version: int, authority: str, actor: str, now: datetime) -> None:
        self.database.execute(
            conn, "INSERT INTO platform_design_metadata (design_id,scope_key,description,category,tags_json,"
            "template_source,draft_authority,version,checksum,updated_by,updated_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE "
            "description=VALUES(description),category=VALUES(category),tags_json=VALUES(tags_json),"
            "template_source=VALUES(template_source),draft_authority=VALUES(draft_authority),"
            "version=VALUES(version),checksum=VALUES(checksum),updated_by=VALUES(updated_by),updated_at=VALUES(updated_at)",
            (design_id, scope.scope_key, metadata.description, metadata.category, json.dumps(metadata.tags),
             metadata.template_source, authority, version, metadata.checksum, actor, _naive(now)),
        )

    def patch_design(self, *, scope: ResourceScope, design_id: str, patch: AssetDesignPatch,
                     expected_version: int, expected_checksum: str, actor: str, now: datetime) -> AssetDesignView:
        patch = AssetDesignPatch.model_validate(patch.model_dump(exclude_unset=True))
        db = self.database
        with db.transaction() as conn:
            before = self._design_view(conn, scope, design_id, lock=True)
            if (before.metadata_version, before.checksum) != (expected_version, expected_checksum):
                raise PreconditionFailedError("设计属性已变化")
            values = patch.model_dump(exclude_unset=True, exclude={"schema_version"})
            if before.status != "active" and values.get("status") != "active":
                raise ConflictError("归档设计不能修改，除非显式恢复 active")
            status = values.pop("status", before.status)
            name = values.pop("display_name", before.display_name)
            metadata = DesignMetadata.model_validate({**before.metadata.model_dump(), **values})
            self._write_metadata(conn, scope, design_id, metadata, before.metadata_version + 1,
                                 before.draft_authority, actor, now)
            db.execute(conn, "UPDATE platform_designs SET display_name=%s,status=%s,updated_at=%s,"
                       "archived_at=CASE WHEN %s='active' THEN NULL ELSE COALESCE(archived_at,%s) END "
                       "WHERE scope_key=%s AND design_id=%s",
                       (name, status, _naive(now), status, _naive(now), scope.scope_key, design_id))
            self._audit(conn, scope, design_id, actor, now, "patch_metadata",
                        {"metadata_version": before.metadata_version + 1, "status": status})
            return self._design_view(conn, scope, design_id)

    def create_design(self, *, scope: ResourceScope, request: AssetDesignCreate, design_id: str,
                      source: PreparedDraft, structure: PreparedDraft, top_module: str,
                      operation: IdeOperation, actor: str, now: datetime) -> tuple[AssetDesignView, bool]:
        """父工作区锁串行化同键并发；行已存在则重放回执或冲突。"""
        existing = self._operations.read(operation)
        if existing is not None:
            return self.design_view(scope=scope, design_id=str(existing["design_id"])), False
        self._check_prepared(source, design_id)
        self._check_prepared(structure, design_id)
        db = self.database
        try:
            with db.transaction() as conn:
                parent = db.fetch_one(
                    conn, "SELECT workspace_id FROM platform_workspaces WHERE tenant_id=%s AND "
                    "project_id=%s AND workspace_id=%s FOR UPDATE",
                    (scope.tenant, scope.project, scope.workspace),
                )
                if parent is None:
                    raise ResourceNotFoundError("工作区不存在", workspace=scope.scope_key)
                replay = self._operations.lookup(conn, operation)
                if replay is not None:
                    return self.design_view(scope=scope, design_id=str(replay["design_id"])), False
                clash = db.fetch_one(
                    conn, "SELECT design_id FROM platform_designs WHERE scope_key=%s AND design_key=%s",
                    (scope.scope_key, request.design_key),
                )
                if clash is not None:
                    raise ConflictError("design_key 已存在", design_key=request.design_key)
                db.execute(
                    conn, "INSERT INTO platform_designs (design_id, scope_key, tenant_id, project_id, "
                    "workspace_id, owner_subject, design_key, source, status, display_name, top_module, "
                    "head_revision_id, head_seq, draft_json, draft_checksum, draft_version, draft_updated_by, "
                    "draft_updated_at, created_by, created_at, updated_at, archived_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,'user','active',%s,%s,NULL,0,NULL,NULL,0,NULL,NULL,%s,%s,%s,NULL)",
                    (design_id, scope.scope_key, scope.tenant, scope.project, scope.workspace, scope.owner,
                     request.design_key, request.display_name or request.design_key, top_module,
                     actor, _naive(now), _naive(now)),
                )
                self._write_metadata(conn, scope, design_id, request.metadata(), 0, "assets", actor, now)
                states = tuple(self._insert(conn, scope, prepared, 0, actor, now, initial=True)
                               for prepared in (source, structure))
                self._audit(conn, scope, design_id, actor, now, "create_assets",
                            {"design_key": request.design_key, "mode": request.mode})
                view = self._design_view(conn, scope, design_id)
                self._operations.insert(conn, operation, design_receipt(
                    view, {state.prepared.kind: state.version for state in states}), now,
                )
        except pymysql.err.IntegrityError as exc:
            if exc.args and exc.args[0] == DUPLICATE_ENTRY:
                raise ConflictError("设计已存在（design_id 冲突）", design_id=design_id) from exc
            raise StorageBackendError("登记设计失败", error=str(exc)) from exc
        return view, True

    def get(self, *, scope: ResourceScope, design_id: str, kind: DraftKind,
            version: int | None = None) -> AssetDraftState:
        heads, versions = _TABLES[kind]
        condition = "v.version=h.version" if version is None else "v.version=%s"
        params = (scope.scope_key, design_id) if version is None else (scope.scope_key, design_id, version)
        extra = ",v.semantic_checksum,v.presence" if kind == "structure" else ""
        with self.database.connection() as conn:
            row = self.database.fetch_one(
                conn, "SELECT h.checksum AS head_checksum,v.schema_version,v.version,"
                "v.manifest_ref_json,v.checksum,v.base_revision_id,"
                f"v.created_by,v.created_at{extra} FROM {heads} h JOIN {versions} v "
                "ON h.scope_key=v.scope_key AND h.design_id=v.design_id "
                f"WHERE h.scope_key=%s AND h.design_id=%s AND {condition}", params,
            )
        if row is None:
            raise ResourceNotFoundError("独立草稿版本不存在")
        if row["schema_version"] != (4 if kind == "source" else 1):
            raise ArtifactIntegrityError("未知草稿版本 schema")
        if version is None and row["head_checksum"] != row["checksum"]:
            raise ArtifactIntegrityError("草稿 head 与不可变版本摘要不一致")
        prepared = PreparedDraft(
            kind=kind, design_id=design_id, manifest=ArtifactRef.model_validate_json(row["manifest_ref_json"]),
            checksum=row["checksum"], base_revision_id=row["base_revision_id"],
            semantic_checksum=row.get("semantic_checksum"), presence=row.get("presence"),
        )
        return AssetDraftState(prepared, int(row["version"]), row["created_by"], _aware(row["created_at"]))

    def adopt_legacy(
        self, *, scope: ResourceScope, design_id: str, legacy: DraftState,
        source: PreparedDraft, structure: PreparedDraft, actor: str, now: datetime,
    ) -> tuple[AssetDraftState, AssetDraftState]:
        """双对象已上传后原子切换；失败仅留下未引用对象，不产生半个 head。"""
        if source.kind != "source" or structure.kind != "structure":
            raise ConflictError("初始化必须同时提供源码与结构")
        self._check_prepared(source, design_id)
        self._check_prepared(structure, design_id)
        if legacy.body.design_id != design_id or legacy.body.checksum() != legacy.checksum:
            raise ArtifactIntegrityError("待迁移旧草稿身份不一致")
        db = self.database
        with db.transaction() as conn:
            design = self._lock_design(conn, scope, design_id, actor)
            if design["draft_version"] != legacy.version or design["draft_checksum"] != legacy.checksum:
                raise PreconditionFailedError("迁移期间旧草稿已变化")
            metadata = db.fetch_one(conn, "SELECT description,category,tags_json,template_source,"
                                    "draft_authority,version,checksum FROM platform_design_metadata "
                                    "WHERE scope_key=%s AND design_id=%s FOR UPDATE", (scope.scope_key, design_id))
            self._check_base(conn, scope, source)
            self._check_base(conn, scope, structure)
            if metadata is None:
                self._write_metadata(conn, scope, design_id, DesignMetadata(), 0, "assets", actor, now)
            else:
                # 保留用户已填写的描述/分类/标签，只推进 authority；不再无条件拒绝。
                if metadata["draft_authority"] == "assets":
                    raise ConflictError("设计已切换独立草稿 authority")
                try:
                    kept = DesignMetadata(description=metadata["description"], category=metadata["category"],
                                          tags=json.loads(metadata["tags_json"]),
                                          template_source=metadata["template_source"])
                except (ValueError, TypeError) as exc:
                    raise ArtifactIntegrityError("设计 metadata 不符合已知契约") from exc
                if kept.checksum != metadata["checksum"]:
                    raise ArtifactIntegrityError("设计 metadata 摘要不匹配")
                self._write_metadata(conn, scope, design_id, kept, int(metadata["version"]) + 1,
                                     "assets", actor, now)
            states = tuple(self._insert(conn, scope, prepared, 0, actor, now, initial=True)
                           for prepared in (source, structure))
            self._audit(conn, scope, design_id, actor, now, "adopt_legacy", {"legacy_version": legacy.version})
        return states

    def put(self, *, scope: ResourceScope, design_id: str, prepared: PreparedDraft,
            expected_version: int, expected_checksum: str, actor: str, now: datetime) -> AssetDraftState:
        self._check_prepared(prepared, design_id)
        db = self.database
        with db.transaction() as conn:
            self._lock_design(conn, scope, design_id, actor)
            self._check_authority(conn, scope, design_id)
            self.require_heads(conn, scope, design_id, {prepared.kind: (expected_version, expected_checksum)})
            self._check_base(conn, scope, prepared)
            state = self._insert(conn, scope, prepared, expected_version + 1, actor, now, initial=False)
            self._audit(conn, scope, design_id, actor, now, f"save_{prepared.kind}",
                        {"version": state.version, "checksum": prepared.checksum})
        return state

    def require_heads(self, conn: Any, scope: ResourceScope, design_id: str,
                      expected: dict[DraftKind, tuple[int, str]]) -> None:
        """由持有 Design 行锁的事务调用；后续 Commit/Restore 也复用双 CAS。"""
        for kind in ("source", "structure"):
            if kind not in expected:
                continue
            heads, _ = _TABLES[kind]
            row = self.database.fetch_one(conn, f"SELECT version,checksum FROM {heads} "
                                          "WHERE scope_key=%s AND design_id=%s FOR UPDATE",
                                          (scope.scope_key, design_id))
            if row is None or (int(row["version"]), row["checksum"]) != expected[kind]:
                raise PreconditionFailedError("草稿版本或摘要已变化", draft_kind=kind)

    def _lock_design(self, conn: Any, scope: ResourceScope, design_id: str, actor: str) -> dict[str, Any]:
        row = self.database.fetch_one(conn, "SELECT status,draft_version,draft_checksum FROM platform_designs "
                                      "WHERE scope_key=%s AND design_id=%s FOR UPDATE", (scope.scope_key, design_id))
        if row is None:
            raise ResourceNotFoundError("设计不存在")
        if row["status"] != "active":
            raise ConflictError("归档设计不能修改")
        from app.design.collaboration import require_checkout
        require_checkout(self.database, conn, scope, design_id, actor)
        return row

    def _check_authority(self, conn: Any, scope: ResourceScope, design_id: str) -> None:
        row = self.database.fetch_one(conn, "SELECT draft_authority FROM platform_design_metadata "
                                      "WHERE scope_key=%s AND design_id=%s", (scope.scope_key, design_id))
        if row is None or row["draft_authority"] != "assets":
            raise ConflictError("设计尚未切换独立草稿 authority")

    @staticmethod
    def _check_prepared(prepared: PreparedDraft, design_id: str) -> None:
        if prepared.design_id != design_id or prepared.manifest.run_id != f"design-{design_id}":
            raise ArtifactIntegrityError("草稿引用不属于指定设计")
        if prepared.kind == "structure" and (prepared.semantic_checksum is None or prepared.presence is None):
            raise ArtifactIntegrityError("结构草稿缺少语义摘要或存在性标记")

    def _check_base(self, conn: Any, scope: ResourceScope, prepared: PreparedDraft) -> None:
        if prepared.base_revision_id is None:
            return
        row = self.database.fetch_one(conn, "SELECT design_revision_id FROM platform_unified_revisions "
                                      "WHERE scope_key=%s AND design_id=%s AND design_revision_id=%s",
                                      (scope.scope_key, prepared.design_id, prepared.base_revision_id))
        if row is None:
            raise ResourceNotFoundError("草稿来源 Revision 不属于当前设计")

    def _insert(self, conn: Any, scope: ResourceScope, prepared: PreparedDraft, version: int,
                actor: str, now: datetime, *, initial: bool) -> AssetDraftState:
        heads, versions = _TABLES[prepared.kind]
        columns = ("scope_key,design_id,version,schema_version,manifest_ref_json,checksum,"
                   "base_revision_id,created_by,created_at")
        values = (scope.scope_key, prepared.design_id, version, 4 if prepared.kind == "source" else 1,
                  prepared.manifest.model_dump_json(), prepared.checksum, prepared.base_revision_id, actor, _naive(now))
        if prepared.kind == "structure":
            columns += ",semantic_checksum,presence"
            values += (prepared.semantic_checksum, prepared.presence)
        self.database.execute(conn, f"INSERT INTO {versions} ({columns}) "
                              f"VALUES ({','.join('%s' for _ in values)})", values)
        if initial:
            self.database.execute(conn, f"INSERT INTO {heads} "
                                  "(scope_key,design_id,version,checksum,updated_by,updated_at) "
                                  "VALUES (%s,%s,%s,%s,%s,%s)",
                                  (scope.scope_key, prepared.design_id, version, prepared.checksum, actor, _naive(now)))
        else:
            self.database.execute(conn, f"UPDATE {heads} SET version=%s,checksum=%s,updated_by=%s,updated_at=%s "
                                  "WHERE scope_key=%s AND design_id=%s",
                                  (version, prepared.checksum, actor, _naive(now), scope.scope_key, prepared.design_id))
        self.database.execute(conn, "UPDATE platform_designs SET updated_at=%s WHERE scope_key=%s AND design_id=%s",
                              (_naive(now), scope.scope_key, prepared.design_id))
        return AssetDraftState(prepared, version, actor, now)

    def _audit(self, conn: Any, scope: ResourceScope, design_id: str, actor: str, now: datetime,
               operation: str, context: dict[str, object]) -> None:
        self.database.execute(
            conn, "INSERT INTO platform_audit (subject,action,scope_key,scope_level,tenant_id,project_id,"
            "workspace_id,owner_subject,target_type,target_id,outcome,reason,request_id,context_json,created_at) "
            "VALUES (%s,'edit_design',%s,%s,%s,%s,%s,%s,'design',%s,'allowed',%s,'',%s,%s)",
            (actor, scope.scope_key, scope.level.value, scope.tenant, scope.project, scope.workspace, scope.owner,
             design_id, operation, json.dumps(context, ensure_ascii=False), _naive(now)),
        )
