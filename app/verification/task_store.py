"""Verification Task / Plan 的 MySQL 存储；Task 可更新，Plan 只追加。"""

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
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.verification.task_models import (
    VerificationContext,
    VerificationPlanBody,
    VerificationPlanVersionRecord,
    VerificationTaskRecord,
    VerificationTaskStatus,
    VerificationTaskSummary,
)

_TASK_COLUMNS = (
    "task_id,scope_key,scope_json,design_id,task_key,name,description,status,version,"
    "checksum,created_by,created_at,updated_by,updated_at"
)
_PLAN_COLUMNS = (
    "p.plan_version_id,p.task_id,p.scope_key,p.design_id,p.version,p.body_json,p.checksum,"
    "p.message,p.created_by,p.created_at,t.scope_json"
)
_PLAN_FROM = (
    "platform_verification_plan_versions p "
    "JOIN platform_verification_tasks t "
    "ON t.task_id=p.task_id AND t.scope_key=p.scope_key AND t.design_id=p.design_id"
)
_SUMMARY_COLUMNS = (
    "t.*, "
    "(SELECT p.plan_version_id FROM platform_verification_plan_versions p "
    " WHERE p.task_id=t.task_id AND p.scope_key=t.scope_key AND p.design_id=t.design_id "
    " ORDER BY p.version DESC LIMIT 1) AS latest_plan_version_id, "
    "(SELECT p.version FROM platform_verification_plan_versions p "
    " WHERE p.task_id=t.task_id AND p.scope_key=t.scope_key AND p.design_id=t.design_id "
    " ORDER BY p.version DESC LIMIT 1) AS latest_plan_version, "
    "(SELECT COUNT(*) FROM platform_unified_runs r "
    " WHERE r.verification_task_id=t.task_id AND r.scope_key=t.scope_key AND r.design_id=t.design_id) AS run_count, "
    "(SELECT r.run_id FROM platform_unified_runs r "
    " WHERE r.verification_task_id=t.task_id AND r.scope_key=t.scope_key AND r.design_id=t.design_id "
    " ORDER BY r.created_at DESC,r.run_id DESC LIMIT 1) AS latest_run_id, "
    "(SELECT r.state FROM platform_unified_runs r "
    " WHERE r.verification_task_id=t.task_id AND r.scope_key=t.scope_key AND r.design_id=t.design_id "
    " ORDER BY r.created_at DESC,r.run_id DESC LIMIT 1) AS latest_run_state"
)


def _naive(value: datetime) -> datetime:
    return value.replace(tzinfo=None) if value.tzinfo is None else value.astimezone(UTC).replace(tzinfo=None)


def _aware(value: datetime | None) -> datetime:
    if value is None:
        raise ArtifactIntegrityError("Task 时间字段缺失")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _scope(row: dict[str, Any], expected: ResourceScope) -> ResourceScope:
    scope = ResourceScope.model_validate_json(row["scope_json"])
    if scope != expected or scope.scope_key != row["scope_key"] or not scope.executable:
        raise ArtifactIntegrityError("Verification Task 作用域与登记键不一致")
    return scope


def _task(row: dict[str, Any], scope: ResourceScope) -> VerificationTaskRecord:
    record = VerificationTaskRecord(
        task_id=str(row["task_id"]),
        scope=_scope(row, scope),
        design_id=str(row["design_id"]),
        task_key=str(row["task_key"]),
        name=str(row["name"]),
        description=str(row["description"]),
        status=VerificationTaskStatus(str(row["status"])),
        version=int(row["version"]),
        checksum=str(row["checksum"]),
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]),
        updated_by=str(row["updated_by"]),
        updated_at=_aware(row["updated_at"]),
    )
    if record.checksum != record.expected_checksum:
        raise ArtifactIntegrityError("Verification Task 正文与 checksum 不一致")
    return record


def _plan(row: dict[str, Any], scope: ResourceScope) -> VerificationPlanVersionRecord:
    body = VerificationPlanBody.model_validate_json(row["body_json"])
    checksum = str(row["checksum"])
    if body.checksum != checksum:
        raise ArtifactIntegrityError("Verification Plan 正文与 checksum 不一致")
    return VerificationPlanVersionRecord(
        plan_version_id=str(row["plan_version_id"]),
        task_id=str(row["task_id"]),
        scope=_scope(row, scope),
        design_id=str(row["design_id"]),
        version=int(row["version"]),
        body=body,
        checksum=checksum,
        message=str(row["message"]),
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]),
    )


class VerificationTaskStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_unified_schema()

    def create(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_key: str,
        name: str,
        description: str,
        actor: str,
        now: datetime,
        initial_plan: VerificationPlanBody | None = None,
        initial_message: str = "",
    ) -> tuple[VerificationTaskRecord, VerificationPlanVersionRecord | None]:
        if not scope.executable:
            raise InvalidRequestError("Verification Task 只属于工作区作用域")
        task_id = uuid4().hex
        status = VerificationTaskStatus.OPEN
        payload = {
            "task_key": task_key,
            "name": name,
            "description": description,
            "status": status.value,
        }
        checksum = text_bundle_digest(payload)
        try:
            with self._db.transaction() as conn:
                design = self._db.fetch_one(
                    conn,
                    "SELECT design_id,status FROM platform_designs "
                    "WHERE design_id=%s AND scope_key=%s FOR UPDATE",
                    (design_id, scope.scope_key),
                )
                if design is None:
                    raise ResourceNotFoundError("设计不存在", design_id=design_id)
                if str(design["status"]) != "active":
                    raise ConflictError("设计已归档，不能创建 Verification Task")
                self._db.execute(
                    conn,
                    "INSERT INTO platform_verification_tasks "
                    "(task_id,scope_key,scope_json,design_id,task_key,name,description,status,"
                    " version,checksum,created_by,created_at,updated_by,updated_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1,%s,%s,%s,%s,%s)",
                    (
                        task_id,
                        scope.scope_key,
                        scope.model_dump_json(),
                        design_id,
                        task_key,
                        name,
                        description,
                        status.value,
                        checksum,
                        actor,
                        _naive(now),
                        actor,
                        _naive(now),
                    ),
                )
                plan = (
                    None
                    if initial_plan is None
                    else self._insert_plan(
                        conn,
                        scope=scope,
                        design_id=design_id,
                        task_id=task_id,
                        version=1,
                        body=initial_plan,
                        message=initial_message,
                        actor=actor,
                        now=now,
                    )
                )
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                raise ConflictError("Verification Task 标识已存在", task_key=task_key) from exc
            if isinstance(exc, StorageBackendError):
                raise
            raise StorageBackendError("创建 Verification Task 失败", error=str(exc)) from exc
        task = self.get(scope=scope, design_id=design_id, task_id=task_id)
        if task is None:  # pragma: no cover - 刚插入
            raise ArtifactIntegrityError("Verification Task 写入后不可读")
        return task, plan

    def get(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> VerificationTaskRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_TASK_COLUMNS} FROM platform_verification_tasks "
                "WHERE task_id=%s AND design_id=%s AND scope_key=%s",
                (task_id, design_id, scope.scope_key),
            )
        return None if row is None else _task(row, scope)

    def get_for_scope(
        self, *, scope: ResourceScope, task_id: str
    ) -> VerificationTaskRecord | None:
        """按工作区解析 Task 引用；Design 由已登记行决定，不接受路径伪造。"""

        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_TASK_COLUMNS} FROM platform_verification_tasks "
                "WHERE task_id=%s AND scope_key=%s",
                (task_id, scope.scope_key),
            )
        return None if row is None else _task(row, scope)

    def get_summary(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> VerificationTaskSummary | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_SUMMARY_COLUMNS} FROM platform_verification_tasks t "
                "WHERE t.task_id=%s AND t.design_id=%s AND t.scope_key=%s",
                (task_id, design_id, scope.scope_key),
            )
        return None if row is None else _summary(row, scope)

    def list_summaries(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        limit: int = 50,
        include_archived: bool = False,
    ) -> tuple[VerificationTaskSummary, ...]:
        if not 1 <= limit <= 100:
            raise InvalidRequestError("limit 必须在 1..100")
        clause = "" if include_archived else " AND t.status='open'"
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_SUMMARY_COLUMNS} FROM platform_verification_tasks t "
                f"WHERE t.design_id=%s AND t.scope_key=%s{clause} "
                "ORDER BY t.updated_at DESC,t.task_id DESC LIMIT %s",
                (design_id, scope.scope_key, limit),
            )
        return tuple(_summary(row, scope) for row in rows)

    def list_workspace_summaries(
        self,
        *,
        scope: ResourceScope,
        limit: int,
        include_archived: bool,
        design_id: str | None = None,
        after_updated_at: datetime | None = None,
        after_task_id: str | None = None,
    ) -> tuple[tuple[VerificationTaskSummary, ...], int, bool]:
        if not 1 <= limit <= 100:
            raise InvalidRequestError("limit 必须在 1..100")
        if (after_updated_at is None) != (after_task_id is None):
            raise InvalidRequestError("任务游标位置不完整")

        clauses = ["t.scope_key=%s"]
        base_params: list[object] = [scope.scope_key]
        if not include_archived:
            clauses.append("t.status='open'")
        if design_id is not None:
            clauses.append("t.design_id=%s")
            base_params.append(design_id)
        where = " AND ".join(clauses)
        position_clause = ""
        page_params = list(base_params)
        if after_updated_at is not None and after_task_id is not None:
            position_time = _naive(after_updated_at)
            position_clause = " AND (t.updated_at<%s OR (t.updated_at=%s AND t.task_id<%s))"
            page_params.extend((position_time, position_time, after_task_id))

        with self._db.connection() as conn:
            count_row = self._db.fetch_one(
                conn,
                f"SELECT COUNT(*) AS total FROM platform_verification_tasks t WHERE {where}",
                tuple(base_params),
            )
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_SUMMARY_COLUMNS} FROM platform_verification_tasks t "
                f"WHERE {where}{position_clause} "
                "ORDER BY t.updated_at DESC,t.task_id DESC LIMIT %s",
                (*page_params, limit + 1),
            )
        if count_row is None:
            raise ArtifactIntegrityError("Verification Task workspace count 缺失")
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        return tuple(_summary(row, scope) for row in page_rows), int(count_row["total"]), has_more

    def update(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        expected_version: int,
        name: str,
        description: str,
        status: VerificationTaskStatus,
        actor: str,
        now: datetime,
    ) -> VerificationTaskRecord:
        with self._db.transaction() as conn:
            current = self._db.fetch_one(
                conn,
                f"SELECT {_TASK_COLUMNS} FROM platform_verification_tasks "
                "WHERE task_id=%s AND design_id=%s AND scope_key=%s FOR UPDATE",
                (task_id, design_id, scope.scope_key),
            )
            if current is None:
                raise ResourceNotFoundError("Verification Task 不存在")
            if int(current["version"]) != expected_version:
                raise ConflictError(
                    "Verification Task 已被他人修改",
                    expected=expected_version,
                    actual=int(current["version"]),
                )
            checksum = text_bundle_digest({
                "task_key": str(current["task_key"]),
                "name": name,
                "description": description,
                "status": status.value,
            })
            changed = self._db.execute(
                conn,
                "UPDATE platform_verification_tasks SET name=%s,description=%s,status=%s,"
                "version=version+1,checksum=%s,updated_by=%s,updated_at=%s "
                "WHERE task_id=%s AND design_id=%s AND scope_key=%s AND version=%s",
                (
                    name,
                    description,
                    status.value,
                    checksum,
                    actor,
                    _naive(now),
                    task_id,
                    design_id,
                    scope.scope_key,
                    expected_version,
                ),
            )
            if changed == 0:  # pragma: no cover - 行锁下不应发生
                raise ConflictError(
                    "Verification Task 已被他人修改",
                    expected=expected_version,
                    actual=int(current["version"]) + 1,
                )
        stored = self.get(scope=scope, design_id=design_id, task_id=task_id)
        if stored is None:  # pragma: no cover - 刚更新
            raise ArtifactIntegrityError("Verification Task 更新后不可读")
        return stored

    def append_plan(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        body: VerificationPlanBody,
        message: str,
        actor: str,
        now: datetime,
    ) -> tuple[VerificationPlanVersionRecord, bool]:
        with self._db.transaction() as conn:
            task = self._db.fetch_one(
                conn,
                "SELECT task_id,status FROM platform_verification_tasks "
                "WHERE task_id=%s AND design_id=%s AND scope_key=%s FOR UPDATE",
                (task_id, design_id, scope.scope_key),
            )
            if task is None:
                raise ResourceNotFoundError("Verification Task 不存在")
            if str(task["status"]) != VerificationTaskStatus.OPEN.value:
                raise ConflictError("Verification Task 已归档，不能追加计划")
            existing = self._db.fetch_one(
                conn,
                f"SELECT {_PLAN_COLUMNS} FROM {_PLAN_FROM} "
                "WHERE p.task_id=%s AND p.design_id=%s AND p.scope_key=%s AND p.checksum=%s",
                (task_id, design_id, scope.scope_key, body.checksum),
            )
            if existing is not None:
                return _plan(existing, scope), False
            latest = self._db.fetch_one(
                conn,
                "SELECT COALESCE(MAX(version),0) AS version FROM platform_verification_plan_versions "
                "WHERE task_id=%s",
                (task_id,),
            )
            version = int(latest["version"]) + 1 if latest is not None else 1
            plan = self._insert_plan(
                conn,
                scope=scope,
                design_id=design_id,
                task_id=task_id,
                version=version,
                body=body,
                message=message,
                actor=actor,
                now=now,
            )
        return plan, True

    def list_plans(
        self, *, scope: ResourceScope, design_id: str, task_id: str, limit: int = 100
    ) -> tuple[VerificationPlanVersionRecord, ...]:
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_PLAN_COLUMNS} FROM {_PLAN_FROM} "
                "WHERE p.task_id=%s AND p.design_id=%s AND p.scope_key=%s "
                "ORDER BY p.version DESC LIMIT %s",
                (task_id, design_id, scope.scope_key, limit),
            )
        return tuple(_plan(row, scope) for row in rows)

    def get_plan(
        self, *, scope: ResourceScope, design_id: str, task_id: str, plan_version_id: str
    ) -> VerificationPlanVersionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_PLAN_COLUMNS} FROM {_PLAN_FROM} "
                "WHERE p.plan_version_id=%s AND p.task_id=%s AND p.design_id=%s AND p.scope_key=%s",
                (plan_version_id, task_id, design_id, scope.scope_key),
            )
        return None if row is None else _plan(row, scope)

    def lock_context(
        self,
        conn: Any,
        *,
        scope: ResourceScope,
        design_id: str,
        context: VerificationContext,
    ) -> VerificationPlanVersionRecord:
        """在 Run 创建事务内锁定 Task/Plan，阻断归档竞态和半关联。"""

        task = self._db.fetch_one(
            conn,
            "SELECT task_id,scope_key,scope_json,design_id,status FROM platform_verification_tasks "
            "WHERE task_id=%s AND design_id=%s AND scope_key=%s FOR UPDATE",
            (context.task_id, design_id, scope.scope_key),
        )
        if task is None:
            raise ResourceNotFoundError("Verification Task 不存在")
        _scope(task, scope)
        if str(task["status"]) != VerificationTaskStatus.OPEN.value:
            raise ConflictError("Verification Task 已归档，不能创建 Run")
        row = self._db.fetch_one(
            conn,
            f"SELECT {_PLAN_COLUMNS} FROM {_PLAN_FROM} "
            "WHERE p.plan_version_id=%s AND p.task_id=%s AND p.design_id=%s "
            "AND p.scope_key=%s FOR UPDATE",
            (context.plan_version_id, context.task_id, design_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError("Verification Plan 不存在")
        plan = _plan(row, scope)
        if plan.version != context.plan_version or plan.checksum != context.plan_checksum:
            raise ArtifactIntegrityError("Verification Run 的 Plan 身份已变化")
        return plan

    def _insert_plan(
        self,
        conn: Any,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        version: int,
        body: VerificationPlanBody,
        message: str,
        actor: str,
        now: datetime,
    ) -> VerificationPlanVersionRecord:
        plan_version_id = uuid4().hex
        self._db.execute(
            conn,
            "INSERT INTO platform_verification_plan_versions "
            "(plan_version_id,task_id,scope_key,design_id,version,body_json,checksum,message,"
            " created_by,created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                plan_version_id,
                task_id,
                scope.scope_key,
                design_id,
                version,
                json.dumps(body.payload(), ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                body.checksum,
                message,
                actor,
                _naive(now),
            ),
        )
        return VerificationPlanVersionRecord(
            plan_version_id=plan_version_id,
            task_id=task_id,
            scope=scope,
            design_id=design_id,
            version=version,
            body=body,
            checksum=body.checksum,
            message=message,
            created_by=actor,
            created_at=now,
        )


def _is_duplicate(exc: BaseException) -> bool:
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, pymysql.err.IntegrityError) and current.args and current.args[0] == 1062:
            return True
        current = current.__cause__
    return False


def _summary(row: dict[str, Any], scope: ResourceScope) -> VerificationTaskSummary:
    return VerificationTaskSummary(
        task=_task(row, scope),
        latest_plan_version_id=row.get("latest_plan_version_id"),
        latest_plan_version=(
            None if row.get("latest_plan_version") is None else int(row["latest_plan_version"])
        ),
        run_count=int(row.get("run_count") or 0),
        latest_run_id=row.get("latest_run_id"),
        latest_run_state=row.get("latest_run_state"),
    )


__all__ = ["VerificationTaskStore"]
