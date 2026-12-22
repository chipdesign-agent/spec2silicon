"""一次 Run 一份 Debug 预算：短事务预扣、租约 fencing、节点 checkpoint 与取消。"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from app.errors import ArtifactIntegrityError, ConflictError, ResourceNotFoundError
from app.events.store import EventStore
from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.verification.debug_models import TERMINAL_DEBUG, DebugCheckpoint, DebugExecution, DebugStatus
from app.verification.patch_models import PatchProposal


def _clock(database: PlatformDatabase, conn: Any) -> datetime:
    # 多进程恢复与过期判断共用数据库时钟，不受 API 主机时钟偏差影响。
    row = database.fetch_one(conn, "SELECT UTC_TIMESTAMP(6) AS moment")
    if row is None:
        raise ArtifactIntegrityError("无法读取 Debug 租约时钟")
    return row["moment"].replace(tzinfo=UTC)


def _naive(value: datetime | None) -> datetime | None:
    return None if value is None else value.astimezone(UTC).replace(tzinfo=None)


def _decode(row: dict[str, Any]) -> DebugExecution:
    try:
        result = DebugExecution.model_validate_json(row["state_json"])
        if (text_bundle_digest(result.model_dump(mode="json")) != row["state_checksum"]
                or result.run_id != row["run_id"] or result.status != row["status"]
                or result.fence != row["fence"] or _naive(result.lease_until) != row["lease_until"]):
            raise ValueError("摘要或反范式列不匹配")
        return result
    except (ValueError, TypeError) as exc:
        raise ArtifactIntegrityError("Debug checkpoint 已损坏") from exc


class DebugExecutionStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._events = EventStore(database)

    def get(self, *, scope: ResourceScope, run_id: str) -> DebugExecution | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, "SELECT * FROM platform_debug_executions "
                                     "WHERE run_id=%s AND scope_key=%s", (run_id, scope.scope_key))
        return None if row is None else _decode(row)

    def pending(self, *, limit: int = 2, delegated: bool = False) -> tuple[tuple[ResourceScope, str], ...]:
        """数据库队列扫描；仅返回可领取项，不占用 EDA Worker 或容器租约。"""
        from app.workflow.unified.runs import _run

        if not 1 <= limit <= 64:
            raise ValueError("Debug 扫描上限必须在 1..64")
        subjects = "JSON_UNQUOTE(JSON_EXTRACT(d.state_json, '$.created_by')) LIKE 'user:%%'"
        if delegated:
            subjects += (" OR EXISTS (SELECT 1 FROM platform_model_delegations m WHERE m.task_kind='debug' "
                         "AND m.task_id=d.run_id AND m.scope_key=d.scope_key)")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT r.* FROM platform_debug_executions d "
                "JOIN platform_unified_runs r ON r.run_id=d.run_id AND r.scope_key=d.scope_key "
                "WHERE d.status IN ('QUEUED','RUNNING') "
                f"AND ({subjects}) "
                "AND (d.lease_until IS NULL OR d.lease_until<=UTC_TIMESTAMP(6)) "
                "ORDER BY d.updated_at,d.run_id LIMIT %s", (limit,),
            )
        return tuple((run.scope, run.run_id) for run in map(_run, rows))

    def block_unowned(self, *, scope: ResourceScope, run_id: str, fence: int, reason: str) -> DebugExecution:
        """后台前检失败落明确终态；不能覆盖新执行者或已登记的提案。"""
        with self._db.transaction() as conn:
            current = self._lock(conn, scope, run_id)
            if (current.status in TERMINAL_DEBUG or current.fence != fence
                    or (current.lease_until is not None and current.lease_until > _clock(self._db, conn))):
                return current
            return self._save(conn, scope, current.model_copy(update={
                "status": "BLOCKED", "reason": reason, "fence": current.fence + 1, "lease_until": None,
            }))

    def delegation(self, *, scope: ResourceScope, run_id: str) -> dict | None:
        with self._db.connection() as conn:
            return self._delegation(conn, scope, run_id)

    def _delegation(self, conn: Any, scope: ResourceScope, run_id: str) -> dict | None:
        row = self._db.fetch_one(conn, "SELECT delegation_json FROM platform_model_delegations "
                                 "WHERE task_kind='debug' AND task_id=%s AND scope_key=%s", (run_id, scope.scope_key))
        if row is None:
            return None
        try:
            value = json.loads(row["delegation_json"])
            if not isinstance(value, dict):
                raise ValueError
            return value
        except (ValueError, TypeError):
            raise ArtifactIntegrityError("Debug 模型委托已损坏") from None

    def _insert_delegation(self, conn: Any, scope: ResourceScope, execution: DebugExecution, delegation: dict) -> None:
        self._db.execute(conn, "INSERT INTO platform_model_delegations (task_kind,task_id,scope_key,delegation_json) "
                         "VALUES ('debug',%s,%s,%s)", (execution.run_id, scope.scope_key,
                                                      json.dumps(delegation, sort_keys=True)))

    def create(self, *, scope: ResourceScope, execution: DebugExecution, delegation: dict | None = None) -> DebugExecution:
        # 以父 Run 行串行化初次建账；换 actor/stage/幂等键都不能重置预算。
        with self._db.transaction() as conn:
            self._parent(conn, scope, execution.run_id, execution.base_pin_sha256)
            row = self._db.fetch_one(conn, "SELECT * FROM platform_debug_executions "
                                     "WHERE run_id=%s AND scope_key=%s FOR UPDATE",
                                     (execution.run_id, scope.scope_key))
            if row is not None:
                existing = _decode(row)
                if existing.stage_id != execution.stage_id:
                    raise ConflictError("该 Run 已固定 Debug 阶段，不能重置执行预算")
                if delegation is None or self._delegation(conn, scope, execution.run_id) is not None:
                    return existing
                if (existing.base_pin_sha256 != execution.base_pin_sha256 or existing.manifest_version != execution.manifest_version
                        or existing.status in TERMINAL_DEBUG - {"BLOCKED"}
                        or (existing.status == "BLOCKED" and existing.reason not in {"MODEL_DELEGATION_REQUIRED", "MODEL_NOT_CONFIGURED"})
                        or (existing.lease_until is not None and existing.lease_until > _clock(self._db, conn))):
                    raise ConflictError("不能替换当前 Debug 模型委托")
                if existing.calls >= min(existing.call_limit, execution.call_limit):
                    raise ConflictError("已有 Debug 预算已耗尽", reason="BUDGET_EXCEEDED")
                self._insert_delegation(conn, scope, execution, delegation)
                return self._save(conn, scope, existing.model_copy(update={
                    "status": "QUEUED", "reason": "", "lease_until": None, "fence": existing.fence + 1,
                    "model": execution.model, "created_by": execution.created_by,
                    "call_limit": min(execution.call_limit, existing.call_limit),
                    "checkpoint": DebugCheckpoint(history=existing.checkpoint.history,
                                                  pending_prompt=existing.checkpoint.pending_prompt),
                }))
            self._db.execute(conn, "INSERT INTO platform_debug_executions "
                             "(run_id,scope_key,status,fence,lease_until,state_json,state_checksum,updated_at) "
                             "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                             (execution.run_id, scope.scope_key, execution.status, execution.fence,
                              _naive(execution.lease_until), execution.model_dump_json(),
                              text_bundle_digest(execution.model_dump(mode="json")), _naive(execution.updated_at)))
            if delegation is not None:
                self._insert_delegation(conn, scope, execution, delegation)
            self._event(conn, scope, execution)
        return execution

    def claim(self, *, scope: ResourceScope, run_id: str, lease_seconds: int = 300) -> DebugExecution:
        with self._db.transaction() as conn:
            current = self._lock(conn, scope, run_id)
            if current.status in TERMINAL_DEBUG:
                return current
            self._parent(conn, scope, run_id, current.base_pin_sha256)
            now = _clock(self._db, conn)
            if current.lease_until is not None and current.lease_until > now:
                raise ConflictError("Debug 已由另一执行者持有", reason="DEBUG_BUSY")
            return self._save(conn, scope, current.model_copy(update={
                "status": "RUNNING", "fence": current.fence + 1,
                "lease_until": now + timedelta(seconds=lease_seconds), "updated_at": now,
            }))

    def reserve(self, *, scope: ResourceScope, run_id: str, fence: int,
                lease_seconds: int, prompt: ArtifactRef | None = None) -> DebugExecution:
        """调用前持久预扣；宕机产生的未知调用不退还，不靠内存计数。"""
        with self._db.transaction() as conn:
            current = self._owned(conn, scope, run_id, fence)
            if current.calls >= current.call_limit:
                return self._save(conn, scope, current.model_copy(update={
                    "status": "EXHAUSTED", "reason": "BUDGET_EXCEEDED", "lease_until": None,
                }))
            return self._save(conn, scope, current.model_copy(update={
                "calls": current.calls + 1, "lease_until": _clock(self._db, conn) + timedelta(seconds=lease_seconds),
                "checkpoint": current.checkpoint.model_copy(update={"pending_prompt": prompt}),
            }))

    def checkpoint(self, *, scope: ResourceScope, run_id: str, fence: int,
                   checkpoint: DebugCheckpoint, status: DebugStatus = "RUNNING",
                   reason: str = "") -> DebugExecution:
        with self._db.transaction() as conn:
            current = self._owned(conn, scope, run_id, fence)
            return self._save(conn, scope, current.model_copy(update={
                "checkpoint": checkpoint, "status": status, "reason": reason,
                "lease_until": None if status in TERMINAL_DEBUG else current.lease_until,
            }))

    def release(self, *, scope: ResourceScope, run_id: str, fence: int) -> None:
        # 只释放自己的租约；故障后状态仍可续跑，绝不清零调用计数。
        with self._db.transaction() as conn:
            current = self._lock(conn, scope, run_id)
            if current.fence == fence and current.status == "RUNNING":
                self._save(conn, scope, current.model_copy(update={"lease_until": None}))

    def cancel(self, *, scope: ResourceScope, run_id: str) -> DebugExecution:
        with self._db.transaction() as conn:
            return self.cancel_locked(conn, scope=scope, run_id=run_id)

    def cancel_locked(self, conn: Any, *, scope: ResourceScope, run_id: str) -> DebugExecution:
        current = self._lock(conn, scope, run_id)
        if current.status in TERMINAL_DEBUG and current.status != "PROPOSED":
            return current
        return self._save(conn, scope, current.model_copy(update={
            "status": "CANCELED", "reason": "USER_CANCELED", "fence": current.fence + 1,
            "lease_until": None,
        }))

    def attach_proposal(self, conn: Any, *, proposal: PatchProposal, fence: int) -> None:
        """与 PatchStore.insert 共用事务；取消/失租后绝不登记迟到补丁。"""
        current = self._lock(conn, proposal.scope, proposal.run_id)
        if (current.status == "PROPOSED" and current.fence == fence
                and current.proposal_id == proposal.proposal_id):
            return
        current = self._owned(conn, proposal.scope, proposal.run_id, fence)
        if (current.checkpoint.phase != "register" or current.stage_id != proposal.stage_id
                or current.base_pin_sha256 != proposal.base_pin_sha256 or current.calls != proposal.llm_calls):
            raise ArtifactIntegrityError("提案与 Debug checkpoint 不匹配")
        self._save(conn, proposal.scope, current.model_copy(update={
            "status": "PROPOSED", "proposal_id": proposal.proposal_id, "lease_until": None,
            "checkpoint": current.checkpoint.model_copy(update={"phase": "done"}),
        }))

    def _lock(self, conn: Any, scope: ResourceScope, run_id: str) -> DebugExecution:
        # 建账、续租、取消与登记都固定为父 Run/input pin → Debug 的锁序。
        self._parent(conn, scope, run_id, None)
        row = self._db.fetch_one(conn, "SELECT * FROM platform_debug_executions "
                                 "WHERE run_id=%s AND scope_key=%s FOR UPDATE", (run_id, scope.scope_key))
        if row is None:
            raise ResourceNotFoundError("Debug 执行不存在")
        return _decode(row)

    def _owned(self, conn: Any, scope: ResourceScope, run_id: str, fence: int) -> DebugExecution:
        current = self._lock(conn, scope, run_id)
        if (current.status != "RUNNING" or current.fence != fence
                or current.lease_until is None or current.lease_until <= _clock(self._db, conn)):
            raise ConflictError("Debug 已取消或执行租约失效", reason="DEBUG_FENCED")
        self._parent(conn, scope, run_id, current.base_pin_sha256)
        return current

    def _parent(self, conn: Any, scope: ResourceScope, run_id: str, checksum: str | None) -> None:
        row = self._db.fetch_one(conn, "SELECT r.state,r.cancel_requested_at,p.pin_sha256 FROM platform_unified_runs r "
                                 "JOIN platform_run_input_pins p ON p.run_id=r.run_id AND p.scope_key=r.scope_key "
                                 "WHERE r.run_id=%s AND r.scope_key=%s FOR UPDATE", (run_id, scope.scope_key))
        if row is None:
            raise ResourceNotFoundError("Debug 父 Run 或冻结输入不存在")
        if checksum is not None and (row["state"] != "FAILED" or row["pin_sha256"] != checksum
                                     or row["cancel_requested_at"] is not None):
            raise ConflictError("Debug 父 Run 已取消、重跑或冻结输入漂移", reason="BASE_PIN_DRIFT")

    def _save(self, conn: Any, scope: ResourceScope, execution: DebugExecution) -> DebugExecution:
        # 每次重新校验，防止 model_copy 绕过边界；有界状态中永不保存 prompt/RTL 全文。
        execution = DebugExecution.model_validate({**execution.model_dump(), "updated_at": _clock(self._db, conn)})
        raw = execution.model_dump_json()
        if len(raw.encode("utf-8")) > 128 * 1024:
            raise ArtifactIntegrityError("Debug checkpoint 超过大小上限")
        self._db.execute(conn, "UPDATE platform_debug_executions SET status=%s,fence=%s,lease_until=%s,"
                         "state_json=%s,state_checksum=%s,updated_at=%s WHERE run_id=%s AND scope_key=%s",
                         (execution.status, execution.fence, _naive(execution.lease_until), raw,
                          text_bundle_digest(execution.model_dump(mode="json")), _naive(execution.updated_at),
                          execution.run_id, scope.scope_key))
        self._event(conn, scope, execution)
        return execution

    def _event(self, conn: Any, scope: ResourceScope, execution: DebugExecution) -> None:
        self._events.append(conn, scope=scope, run_id=execution.run_id, kind="debug_updated", payload={
            "status": execution.status, "phase": execution.checkpoint.phase, "calls": execution.calls,
            "call_limit": execution.call_limit, "fence": execution.fence,
            "proposal_id": execution.proposal_id, "reason": execution.reason,
        })
