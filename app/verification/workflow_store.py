"""Task 工作流草稿、发布版本与 Task binding 的 MySQL 存储。

沿用 ``VerificationTaskStore`` 的约定：写路径一律 ``transaction()`` + 行锁 +
版本号 CAS，读路径校验 scope 与 checksum，任何不一致都是完整性错误而不是静默降级。

不得越过的边界：

* 草稿是**可编辑**的，已发布版本是**只追加**的；发布只写版本表，绝不回写草稿；
* 版本行只存服务端编译产物（``dag_json``/``dag_checksum``/``compiler_version``），
  客户端提交不了这些字段；
* ``platform_verification_task_bindings`` 是旁表：既有 Task 行与既有 Plan 行
  的 checksum/版本完全不变，历史 Run 不受 binding 变化影响；
* 数据库锁内不访问 MinIO、不调用工具；本模块只做 SQL。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pymysql

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    PreconditionFailedError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.verification.plan_models import (
    PlanBindingRecord,
    PlanInputPin,
    parse_plan_pin,
)
from app.verification.workflow_models import (
    TaskBindingRecord,
    WorkflowDraftRecord,
    WorkflowGraph,
    WorkflowVersionRecord,
    graph_from_json,
)

_BINDING_COLUMNS = (
    "task_id,scope_key,design_id,revision_id,plan_version_id,workflow_version_id,"
    "simulator_profile_id,binding_version,checksum,updated_by,updated_at"
)
_DRAFT_JOIN = (
    "platform_verification_workflow_drafts h "
    "JOIN platform_verification_workflow_draft_versions v "
    "ON v.scope_key=h.scope_key AND v.task_id=h.task_id AND v.version=h.version"
)
_DRAFT_SELECT = (
    "v.task_id,v.design_id,v.version,v.schema_version,v.graph_json,v.checksum,v.base_version,"
    "v.message,v.created_by,v.created_at"
)
_VERSION_SELECT = (
    "workflow_version_id,task_id,design_id,version,schema_version,graph_json,dag_json,checksum,"
    "dag_checksum,compiler_version,message,created_by,created_at"
)
_TASK_LOCK = (
    "SELECT task_id,scope_key,scope_json,design_id,status FROM platform_verification_tasks "
    "WHERE task_id=%s AND design_id=%s AND scope_key=%s"
)


def _naive(value: datetime) -> datetime:
    return value.replace(tzinfo=None) if value.tzinfo is None else value.astimezone(UTC).replace(tzinfo=None)


def _aware(value: datetime | None) -> datetime:
    if value is None:
        raise ArtifactIntegrityError("工作流行时间字段缺失")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _scope(row: dict[str, Any], expected: ResourceScope) -> ResourceScope:
    scope = ResourceScope.model_validate_json(row["scope_json"])
    if scope != expected or scope.scope_key != row["scope_key"] or not scope.executable:
        raise ArtifactIntegrityError("Verification Task 作用域与登记键不一致")
    return scope


def _require_scope(row: dict[str, Any], expected: ResourceScope) -> ResourceScope:
    """只带 ``scope_key`` 列的行（task binding）的作用域复核。"""

    if str(row["scope_key"]) != expected.scope_key or not expected.executable:
        raise ArtifactIntegrityError("Task binding 作用域与登记键不一致")
    return expected


def _graph(row: dict[str, Any], checksum: str) -> WorkflowGraph:
    graph = graph_from_json(str(row["graph_json"]))
    if graph.checksum != checksum:
        raise ArtifactIntegrityError("工作流正文与登记 checksum 不一致")
    if int(row["schema_version"]) != graph.schema_version:
        raise ArtifactIntegrityError("工作流正文 schema 与登记 schema 不一致")
    return graph


def _draft(row: dict[str, Any], scope: ResourceScope) -> WorkflowDraftRecord:
    checksum = str(row["checksum"])
    return WorkflowDraftRecord(
        task_id=str(row["task_id"]),
        scope=scope,
        design_id=str(row["design_id"]),
        version=int(row["version"]),
        graph=_graph(row, checksum),
        checksum=checksum,
        base_version=int(row["base_version"]),
        message=str(row["message"]),
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]),
    )


def _version(row: dict[str, Any], scope: ResourceScope) -> WorkflowVersionRecord:
    # 发布行的 checksum 是语义摘要（不含布局），拖动布局不得催生新版本。
    graph = graph_from_json(str(row["graph_json"]))
    if graph.semantic_checksum != str(row["checksum"]):
        raise ArtifactIntegrityError("已发布工作流正文与语义摘要不一致")
    if int(row["schema_version"]) != graph.schema_version:
        raise ArtifactIntegrityError("工作流正文 schema 与登记 schema 不一致")
    try:
        dag = json.loads(str(row["dag_json"]))
    except ValueError as exc:
        raise ArtifactIntegrityError("已发布工作流 DAG 不是合法 JSON") from exc
    if not isinstance(dag, dict):
        raise ArtifactIntegrityError("已发布工作流 DAG 结构非法")
    if text_bundle_digest(dag["graph"]) != graph.semantic_checksum:
        raise ArtifactIntegrityError("已发布 DAG 内嵌图与图正文不一致")
    record = WorkflowVersionRecord(
        workflow_version_id=str(row["workflow_version_id"]),
        task_id=str(row["task_id"]),
        scope=scope,
        design_id=str(row["design_id"]),
        version=int(row["version"]),
        graph=graph,
        dag_document=dag,
        checksum=graph.semantic_checksum,
        dag_checksum=str(row["dag_checksum"]),
        compiler_version=int(row["compiler_version"]),
        message=str(row["message"]),
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]),
    )
    if record.dag_checksum != text_bundle_digest(dag):
        raise ArtifactIntegrityError("已发布工作流 DAG 摘要不匹配")
    return record


def _binding(row: dict[str, Any], scope: ResourceScope) -> TaskBindingRecord:
    record = TaskBindingRecord(
        task_id=str(row["task_id"]),
        # binding 表不重复存 scope_json：作用域由 Task 行的 scope_json 校验（lock_task），
        # 这里只要求登记键与传入 scope 一致，否则视为存储层串位。
        scope=_require_scope(row, scope),
        design_id=str(row["design_id"]),
        revision_id=row["revision_id"],
        plan_version_id=row["plan_version_id"],
        workflow_version_id=row["workflow_version_id"],
        simulator_profile_id=row["simulator_profile_id"],
        binding_version=int(row["binding_version"]),
        checksum=str(row["checksum"]),
        updated_by=str(row["updated_by"]),
        updated_at=_aware(row["updated_at"]),
    )
    if record.checksum != record.expected_checksum:
        raise ArtifactIntegrityError("Task binding 正文与 checksum 不一致")
    return record


class VerificationWorkflowStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_unified_schema()

    # ------------------------------------------------------------------ Task

    def lock_task(
        self,
        conn: Any,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        for_update: bool = True,
    ) -> dict[str, Any]:
        """Task 是所有工作流写入的锚点：不存在 404、归档 409、跨 scope 一律拒绝。"""

        row = self._db.fetch_one(
            conn, _TASK_LOCK + (" FOR UPDATE" if for_update else ""),
            (task_id, design_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError("Verification Task 不存在", task_id=task_id)
        _scope(row, scope)
        return row

    def require_open(self, conn: Any, *, scope: ResourceScope, design_id: str, task_id: str) -> None:
        task = self.lock_task(conn, scope=scope, design_id=design_id, task_id=task_id)
        if str(task["status"]) != "open":
            raise ConflictError("Verification Task 已归档，不能修改工作流")

    def require_task(self, *, scope: ResourceScope, design_id: str, task_id: str) -> None:
        """只读入口的 Task 存在性与 scope 复核；不存在统一 404，不透露归属。"""

        with self._db.connection() as conn:
            self.lock_task(conn, scope=scope, design_id=design_id, task_id=task_id, for_update=False)

    # ---------------------------------------------------------------- 草稿

    def get_draft(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> WorkflowDraftRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_DRAFT_SELECT} FROM {_DRAFT_JOIN} "
                "WHERE h.task_id=%s AND h.design_id=%s AND h.scope_key=%s",
                (task_id, design_id, scope.scope_key),
            )
        return None if row is None else _draft(row, scope)

    def get_draft_version(
        self, *, scope: ResourceScope, design_id: str, task_id: str, version: int
    ) -> WorkflowDraftRecord | None:
        if version < 0:
            raise InvalidRequestError("草稿版本号非法")
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_DRAFT_SELECT} FROM platform_verification_workflow_draft_versions v "
                "WHERE v.task_id=%s AND v.design_id=%s AND v.scope_key=%s AND v.version=%s",
                (task_id, design_id, scope.scope_key, version),
            )
        return None if row is None else _draft(row, scope)

    def list_draft_versions(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        limit: int = 50,
        before_version: int | None = None,
    ) -> tuple[WorkflowDraftRecord, ...]:
        """编辑历史按版本倒序；游标是版本序号，不用截断页冒充全量。"""

        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        clause = "" if before_version is None else " AND v.version < %s"
        params: tuple[object, ...] = (
            (task_id, design_id, scope.scope_key, before_version, limit)
            if before_version is not None
            else (task_id, design_id, scope.scope_key, limit)
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_DRAFT_SELECT} FROM platform_verification_workflow_draft_versions v "
                f"WHERE v.task_id=%s AND v.design_id=%s AND v.scope_key=%s{clause} "
                "ORDER BY v.version DESC LIMIT %s",
                params,
            )
        return tuple(_draft(row, scope) for row in rows)

    def put_draft(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        graph: WorkflowGraph,
        expected_version: int,
        expected_checksum: str,
        actor: str,
        now: datetime,
        message: str = "",
    ) -> tuple[WorkflowDraftRecord, bool]:
        """CAS 保存草稿；正文与 head 相同则幂等回放，不产生空版本。"""

        if expected_version < 0:
            raise InvalidRequestError("expected_version 不能为负")
        if len(message) > 500:
            raise InvalidRequestError("保存说明最长 500 字符")
        if not scope.executable:
            raise InvalidRequestError("工作流草稿只属于工作区作用域")
        try:
            with self._db.transaction() as conn:
                self.require_open(conn, scope=scope, design_id=design_id, task_id=task_id)
                head = self._db.fetch_one(
                    conn,
                    "SELECT version,checksum FROM platform_verification_workflow_drafts "
                    "WHERE task_id=%s AND design_id=%s AND scope_key=%s FOR UPDATE",
                    (task_id, design_id, scope.scope_key),
                )
                current_version = 0 if head is None else int(head["version"])
                current_checksum = "" if head is None else str(head["checksum"])
                if (current_version, current_checksum) != (expected_version, expected_checksum):
                    raise PreconditionFailedError(
                        "工作流草稿已被他人修改",
                        expected_version=expected_version,
                        actual_version=current_version,
                    )
                if head is not None and current_checksum == graph.checksum:
                    return self._read_draft_locked(conn, scope=scope, design_id=design_id, task_id=task_id), False
                version = current_version + 1
                self._insert_draft_version(
                    conn, scope=scope, design_id=design_id, task_id=task_id, graph=graph,
                    version=version, base_version=current_version, message=message,
                    actor=actor, now=now,
                )
                if head is None:
                    self._db.execute(
                        conn,
                        "INSERT INTO platform_verification_workflow_drafts "
                        "(scope_key,task_id,design_id,version,schema_version,graph_json,checksum,"
                        " updated_by,updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (scope.scope_key, task_id, design_id, version, graph.schema_version,
                         graph.to_json(), graph.checksum, actor, _naive(now)),
                    )
                else:
                    self._db.execute(
                        conn,
                        "UPDATE platform_verification_workflow_drafts SET version=%s,schema_version=%s,"
                        "graph_json=%s,checksum=%s,updated_by=%s,updated_at=%s "
                        "WHERE task_id=%s AND design_id=%s AND scope_key=%s",
                        (version, graph.schema_version, graph.to_json(), graph.checksum, actor,
                         _naive(now), task_id, design_id, scope.scope_key),
                    )
                stored = self._read_draft_locked(conn, scope=scope, design_id=design_id, task_id=task_id)
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            # execute() 已经把 1062 包成 StorageBackendError，只认原始类型接不住。
            if _is_duplicate(exc):
                raise ConflictError("工作流草稿版本已存在（并发保存）", task_id=task_id) from exc
            if isinstance(exc, StorageBackendError):
                raise
            raise StorageBackendError("保存工作流草稿失败", error=str(exc)) from exc
        return stored, True

    def _insert_draft_version(
        self,
        conn: Any,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        graph: WorkflowGraph,
        version: int,
        base_version: int,
        message: str,
        actor: str,
        now: datetime,
    ) -> None:
        self._db.execute(
            conn,
            "INSERT INTO platform_verification_workflow_draft_versions "
            "(scope_key,task_id,design_id,version,schema_version,graph_json,checksum,base_version,"
            " message,created_by,created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (scope.scope_key, task_id, design_id, version, graph.schema_version, graph.to_json(),
             graph.checksum, base_version, message, actor, _naive(now)),
        )

    def _read_draft_locked(
        self, conn: Any, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> WorkflowDraftRecord:
        row = self._db.fetch_one(
            conn, f"SELECT {_DRAFT_SELECT} FROM {_DRAFT_JOIN} "
            "WHERE h.task_id=%s AND h.design_id=%s AND h.scope_key=%s",
            (task_id, design_id, scope.scope_key),
        )
        if row is None:
            raise ArtifactIntegrityError("工作流草稿 head 与版本行不同步")
        return _draft(row, scope)

    # ---------------------------------------------------------------- 发布

    def get_version(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        workflow_version_id: str | None = None,
        version: int | None = None,
    ) -> WorkflowVersionRecord | None:
        if (workflow_version_id is None) == (version is None):
            raise InvalidRequestError("必须且只能指定 workflow_version_id 或 version")
        column = "workflow_version_id" if workflow_version_id is not None else "version"
        value = workflow_version_id if workflow_version_id is not None else version
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_VERSION_SELECT} FROM platform_verification_workflow_versions "
                f"WHERE {column}=%s AND task_id=%s AND design_id=%s AND scope_key=%s",
                (value, task_id, design_id, scope.scope_key),
            )
        return None if row is None else _version(row, scope)

    def list_versions(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        limit: int = 50,
        before_version: int | None = None,
    ) -> tuple[WorkflowVersionRecord, ...]:
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        clause = "" if before_version is None else " AND version < %s"
        params: tuple[object, ...] = (
            (task_id, design_id, scope.scope_key, before_version, limit)
            if before_version is not None
            else (task_id, design_id, scope.scope_key, limit)
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_VERSION_SELECT} FROM platform_verification_workflow_versions "
                f"WHERE task_id=%s AND design_id=%s AND scope_key=%s{clause} "
                "ORDER BY version DESC LIMIT %s",
                params,
            )
        return tuple(_version(row, scope) for row in rows)

    def publish(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        graph: WorkflowGraph,
        dag_document: dict[str, object],
        dag_checksum: str,
        expected_version: int,
        expected_checksum: str,
        actor: str,
        now: datetime,
        message: str = "",
    ) -> tuple[WorkflowVersionRecord, bool]:
        """把当前草稿 head 冻结为不可变版本；head 变了就不允许发布旧图。"""

        if len(message) > 500:
            raise InvalidRequestError("发布说明最长 500 字符")
        if text_bundle_digest(dag_document["graph"]) != graph.semantic_checksum:
            raise ArtifactIntegrityError("编译 DAG 与待发布图不是同一份")
        if text_bundle_digest(dag_document) != dag_checksum:
            raise ArtifactIntegrityError("编译 DAG 摘要与正文不匹配")
        try:
            with self._db.transaction() as conn:
                self.require_open(conn, scope=scope, design_id=design_id, task_id=task_id)
                head = self._db.fetch_one(
                    conn,
                    "SELECT version,checksum FROM platform_verification_workflow_drafts "
                    "WHERE task_id=%s AND design_id=%s AND scope_key=%s FOR UPDATE",
                    (task_id, design_id, scope.scope_key),
                )
                if head is None:
                    raise ConflictError("还没有可发布的工作流草稿")
                if (int(head["version"]), str(head["checksum"])) != (expected_version, expected_checksum):
                    raise PreconditionFailedError(
                        "草稿已变化，请先重新校验后再发布",
                        expected_version=expected_version,
                        actual_version=int(head["version"]),
                    )
                if str(head["checksum"]) != graph.checksum:
                    raise PreconditionFailedError("待发布图不是当前草稿 head")
                existing = self._db.fetch_one(
                    conn,
                    "SELECT workflow_version_id FROM platform_verification_workflow_versions "
                    "WHERE task_id=%s AND checksum=%s AND compiler_version=%s",
                    (task_id, graph.semantic_checksum, dag_document["compiler_version"]),
                )
                if existing is not None:
                    replay = self.get_version(
                        scope=scope, design_id=design_id, task_id=task_id,
                        workflow_version_id=str(existing["workflow_version_id"]),
                    )
                    if replay is None:  # pragma: no cover - 刚查到
                        raise ArtifactIntegrityError("已发布工作流版本回读失败")
                    return replay, False
                latest = self._db.fetch_one(
                    conn,
                    "SELECT COALESCE(MAX(version),0) AS version FROM platform_verification_workflow_versions "
                    "WHERE task_id=%s",
                    (task_id,),
                )
                version = int(latest["version"]) + 1 if latest is not None else 1
                workflow_version_id = uuid4().hex
                self._db.execute(
                    conn,
                    "INSERT INTO platform_verification_workflow_versions "
                    "(workflow_version_id,scope_key,design_id,task_id,version,schema_version,graph_json,"
                    "dag_json,checksum,dag_checksum,compiler_version,message,created_by,created_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        workflow_version_id, scope.scope_key, design_id, task_id, version,
                        graph.schema_version, graph.to_json(),
                        json.dumps(dag_document, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                        graph.semantic_checksum, dag_checksum, int(dag_document["compiler_version"]),
                        message, actor, _naive(now),
                    ),
                )
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                raise ConflictError("工作流版本并发重复发布", task_id=task_id) from exc
            if isinstance(exc, StorageBackendError):
                raise
            raise StorageBackendError("发布工作流版本失败", error=str(exc)) from exc
        published = self.get_version(
            scope=scope, design_id=design_id, task_id=task_id, workflow_version_id=workflow_version_id
        )
        if published is None:  # pragma: no cover - 刚插入
            raise ArtifactIntegrityError("工作流版本写入后不可读")
        return published, True

    # ------------------------------------------------------------- binding

    def get_binding(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> TaskBindingRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_BINDING_COLUMNS} FROM platform_verification_task_bindings "
                "WHERE task_id=%s AND design_id=%s AND scope_key=%s",
                (task_id, design_id, scope.scope_key),
            )
        return None if row is None else _binding(row, scope)

    def put_binding(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        revision_id: str | None,
        plan_version_id: str | None,
        workflow_version_id: str | None,
        simulator_profile_id: str | None,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> TaskBindingRecord:
        """推进 Task 默认指针；每个指向都必须在本事务内按 scope 复核存在性。"""

        if not scope.executable:
            raise InvalidRequestError("Task binding 只属于工作区作用域")
        if expected_version < 0:
            raise InvalidRequestError("expected_version 不能为负")
        if revision_id is None:
            raise InvalidRequestError("Task 必须绑定明确默认 Revision")
        payload = {
            "revision_id": revision_id,
            "plan_version_id": plan_version_id,
            "workflow_version_id": workflow_version_id,
            "simulator_profile_id": simulator_profile_id,
        }
        checksum = text_bundle_digest(payload)
        with self._db.transaction() as conn:
            self.require_open(conn, scope=scope, design_id=design_id, task_id=task_id)
            self._require_revision(conn, scope=scope, design_id=design_id, revision_id=revision_id)
            if plan_version_id is not None:
                self._require_plan(conn, scope=scope, design_id=design_id, task_id=task_id,
                                   plan_version_id=plan_version_id)
            if workflow_version_id is not None:
                self._require_workflow_version(conn, scope=scope, design_id=design_id, task_id=task_id,
                                               workflow_version_id=workflow_version_id)
            if simulator_profile_id is not None:
                self._require_profile(conn, scope=scope, profile_id=simulator_profile_id)
            current = self._db.fetch_one(
                conn,
                f"SELECT {_BINDING_COLUMNS} FROM platform_verification_task_bindings "
                "WHERE task_id=%s AND design_id=%s AND scope_key=%s FOR UPDATE",
                (task_id, design_id, scope.scope_key),
            )
            current_version = 0 if current is None else int(current["binding_version"])
            if current_version != expected_version:
                raise PreconditionFailedError(
                    "Task binding 已被他人修改",
                    expected_version=expected_version,
                    actual_version=current_version,
                )
            if current is not None and str(current["checksum"]) == checksum:
                return _binding(current, scope)
            if current is None:
                self._db.execute(
                    conn,
                    "INSERT INTO platform_verification_task_bindings "
                    f"({_BINDING_COLUMNS}) VALUES ({','.join('%s' for _ in range(11))})",
                    (task_id, scope.scope_key, design_id, revision_id, plan_version_id,
                     workflow_version_id, simulator_profile_id, 1, checksum, actor, _naive(now)),
                )
            else:
                self._db.execute(
                    conn,
                    "UPDATE platform_verification_task_bindings SET revision_id=%s,plan_version_id=%s,"
                    "workflow_version_id=%s,simulator_profile_id=%s,binding_version=binding_version+1,"
                    "checksum=%s,updated_by=%s,updated_at=%s "
                    "WHERE task_id=%s AND design_id=%s AND scope_key=%s AND binding_version=%s",
                    (revision_id, plan_version_id, workflow_version_id, simulator_profile_id,
                     checksum, actor, _naive(now), task_id, design_id, scope.scope_key,
                     expected_version),
                )
        stored = self.get_binding(scope=scope, design_id=design_id, task_id=task_id)
        if stored is None:  # pragma: no cover - 刚写入
            raise ArtifactIntegrityError("Task binding 写入后不可读")
        return stored

    def _require_revision(self, conn: Any, *, scope: ResourceScope, design_id: str, revision_id: str) -> None:
        row = self._db.fetch_one(
            conn,
            "SELECT design_revision_id FROM platform_unified_revisions "
            "WHERE design_revision_id=%s AND scope_key=%s AND design_id=%s",
            (revision_id, scope.scope_key, design_id),
        )
        if row is None:
            raise ResourceNotFoundError("绑定的 Revision 不属于当前设计", revision_id=revision_id)

    def _require_plan(
        self, conn: Any, *, scope: ResourceScope, design_id: str, task_id: str, plan_version_id: str
    ) -> None:
        row = self._db.fetch_one(
            conn,
            "SELECT plan_version_id FROM platform_verification_plan_versions "
            "WHERE plan_version_id=%s AND task_id=%s AND design_id=%s AND scope_key=%s",
            (plan_version_id, task_id, design_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError("绑定的 Plan 版本不属于当前 Task", plan_version_id=plan_version_id)

    def _require_workflow_version(
        self, conn: Any, *, scope: ResourceScope, design_id: str, task_id: str, workflow_version_id: str
    ) -> None:
        row = self._db.fetch_one(
            conn,
            "SELECT workflow_version_id FROM platform_verification_workflow_versions "
            "WHERE workflow_version_id=%s AND task_id=%s AND design_id=%s AND scope_key=%s",
            (workflow_version_id, task_id, design_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError("绑定的工作流版本不属于当前 Task",
                                        workflow_version_id=workflow_version_id)

    def _require_profile(self, conn: Any, *, scope: ResourceScope, profile_id: str) -> None:
        row = self._db.fetch_one(
            conn,
            "SELECT profile_id,status FROM platform_simulator_profiles "
            "WHERE profile_id=%s AND scope_key=%s",
            (profile_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError("Simulator Profile 不存在", profile_id=profile_id)
        if str(row["status"]) != "active":
            raise ConflictError("Simulator Profile 已停用，不能绑定", profile_id=profile_id)

    def _require_profile_version(
        self, conn: Any, *, scope: ResourceScope, profile_version_id: str
    ) -> None:
        """校 Profile 版本归属与可用性。

        ``plan_bindings`` 建在 unified_14，而 profile 两张表在 unified_15，
        迁移顺序决定了这里不能有数据库级外键；归属与状态只能在这条写路径上复核。
        """

        row = self._db.fetch_one(
            conn,
            "SELECT v.status AS version_status,p.status AS profile_status "
            "FROM platform_simulator_profile_versions v "
            "JOIN platform_simulator_profiles p "
            "ON p.profile_id=v.profile_id AND p.scope_key=v.scope_key "
            "WHERE v.profile_version_id=%s AND v.scope_key=%s",
            (profile_version_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError(
                "Simulator Profile 版本不存在", profile_version_id=profile_version_id
            )
        if str(row["version_status"]) != "active":
            raise ConflictError(
                "该 Simulator Profile 版本已退役，不能用于新的运行",
                profile_version_id=profile_version_id,
            )
        if str(row["profile_status"]) != "active":
            raise ConflictError(
                "Simulator Profile 已停用，不能绑定", profile_version_id=profile_version_id
            )

    # ------------------------------------------------------- Plan 完整输入旁表

    def pin_plan(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        plan_version_id: str,
        pin: PlanInputPin,
        actor: str,
        now: datetime,
    ) -> tuple[str, bool]:
        """为一个 Plan 版本冻结 schema 2 完整输入；同内容重放幂等。

        Plan 行本身（schema 1）一字不改，因此历史 Run 的 checksum 继续可读；
        ``UNIQUE(plan_version_id)`` 保证「一个 Plan 版本一份输入」，
        内容不同就是 409，不能拿同一个版本号偷换输入。
        """

        checksum = pin.checksum
        try:
            with self._db.transaction() as conn:
                # 与草稿/发布同一道门：已归档的 Task 不再接受新的写入口。
                self.require_open(conn, scope=scope, design_id=design_id, task_id=task_id)
                self._require_plan(
                    conn, scope=scope, design_id=design_id, task_id=task_id,
                    plan_version_id=plan_version_id,
                )
                self._require_revision(
                    conn, scope=scope, design_id=design_id, revision_id=pin.revision_id
                )
                if pin.workflow_version_id is not None:
                    self._require_workflow_version(
                        conn, scope=scope, design_id=design_id, task_id=task_id,
                        workflow_version_id=pin.workflow_version_id,
                    )
                if pin.simulator_profile_version_id is not None:
                    self._require_profile_version(
                        conn, scope=scope, profile_version_id=pin.simulator_profile_version_id
                    )
                existing = self._db.fetch_one(
                    conn,
                    "SELECT plan_binding_id,checksum FROM platform_verification_plan_bindings "
                    "WHERE plan_version_id=%s AND scope_key=%s",
                    (plan_version_id, scope.scope_key),
                )
                if existing is not None:
                    if str(existing["checksum"]) != checksum:
                        raise ConflictError(
                            "该 Plan 版本已登记其他完整输入", plan_version_id=plan_version_id
                        )
                    return str(existing["plan_binding_id"]), False
                binding_id = self.pin_plan_binding(
                    conn=conn, scope=scope, design_id=design_id, task_id=task_id,
                    plan_version_id=plan_version_id, revision_id=pin.revision_id,
                    workflow_version_id=pin.workflow_version_id,
                    simulator_profile_version_id=pin.simulator_profile_version_id,
                    spec=pin.payload(), actor=actor, now=now,
                )
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            # 并发双击会撞 UNIQUE(plan_version_id)：那是重复登记，不是存储事故。
            if _is_duplicate(exc):
                raise ConflictError(
                    "该 Plan 版本已登记完整输入", plan_version_id=plan_version_id
                ) from exc
            raise
        return binding_id, True

    def pin_plan_binding(
        self,
        *,
        conn: Any,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        plan_version_id: str,
        revision_id: str,
        workflow_version_id: str | None,
        simulator_profile_version_id: str | None,
        spec: dict[str, object],
        actor: str,
        now: datetime,
    ) -> str:
        """登记 Plan 的完整输入旁表；同一 plan_version_id 只允许一条。"""

        binding_id = uuid4().hex
        self._db.execute(
            conn,
            "INSERT INTO platform_verification_plan_bindings "
            "(plan_binding_id,scope_key,design_id,task_id,plan_version_id,revision_id,"
            "workflow_version_id,simulator_profile_version_id,spec_json,checksum,created_by,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (binding_id, scope.scope_key, design_id, task_id, plan_version_id, revision_id,
             workflow_version_id, simulator_profile_version_id,
             json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
             text_bundle_digest(spec), actor, _naive(now)),
        )
        return binding_id

    def get_plan_binding(
        self, *, scope: ResourceScope, design_id: str, plan_version_id: str
    ) -> dict[str, Any] | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT plan_binding_id,task_id,design_id,plan_version_id,revision_id,"
                "workflow_version_id,simulator_profile_version_id,spec_json,checksum,created_by,created_at "
                "FROM platform_verification_plan_bindings "
                "WHERE plan_version_id=%s AND design_id=%s AND scope_key=%s",
                (plan_version_id, design_id, scope.scope_key),
            )
        if row is None:
            return None
        try:
            spec = json.loads(str(row["spec_json"]))
        except ValueError as exc:
            raise ArtifactIntegrityError("Plan 完整输入不是合法 JSON") from exc
        if not isinstance(spec, dict) or text_bundle_digest(spec) != str(row["checksum"]):
            raise ArtifactIntegrityError("Plan 完整输入与登记 checksum 不一致")
        return {**row, "spec": spec}

    def get_plan_pin(
        self, *, scope: ResourceScope, design_id: str, plan_version_id: str
    ) -> PlanBindingRecord | None:
        """读回一个 Plan 版本的完整输入；旧 Plan 没有旁表行时返回 ``None``。

        行上的四个指针与正文必须一致：不一致意味着旁表被绕开写入过，
        属于存储完整性事故（统一 500），不能当成用户请求错误回 422。
        """

        row = self.get_plan_binding(
            scope=scope, design_id=design_id, plan_version_id=plan_version_id
        )
        if row is None:
            return None
        pin = parse_plan_pin(row["spec"])
        for field, expected in (
            ("revision_id", pin.revision_id),
            ("workflow_version_id", pin.workflow_version_id),
            ("simulator_profile_version_id", pin.simulator_profile_version_id),
        ):
            stored = row.get(field)
            stored = None if stored is None else str(stored)
            if stored != expected:
                raise ArtifactIntegrityError(
                    f"Plan 完整输入的 {field} 与登记列不一致",
                    plan_version_id=plan_version_id,
                )
        return PlanBindingRecord(
            plan_binding_id=str(row["plan_binding_id"]),
            scope=scope,
            design_id=str(row["design_id"]),
            task_id=str(row["task_id"]),
            plan_version_id=str(row["plan_version_id"]),
            pin=pin,
            checksum=str(row["checksum"]),
            created_by=str(row["created_by"]),
            created_at=row["created_at"],
        )


def _is_duplicate(exc: BaseException) -> bool:
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, pymysql.err.IntegrityError) and current.args and current.args[0] == 1062:
            return True
        current = current.__cause__
    return False


__all__ = ["VerificationWorkflowStore"]
