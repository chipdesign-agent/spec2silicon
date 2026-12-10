"""unified_17 三张表的写入与读回（提案 / 审批决定 / 子 Run 谱系）。

口径与 :mod:`app.workflow.unified.input_pin_store` 一致：

* 提案正文（files / protected_inputs）以有界 JSON 清单落 ``files_json``，
  补丁全文与 Agent 轨迹只存 ``ArtifactRef``（正文在 MinIO）；
* 读回一律复核——正文摘要与登记 ``checksum`` 相等、``protected_digest`` 与
  正文推导值相等、反范式列与正文一致；任一不符都是存储完整性事故
  （``ArtifactIntegrityError``），不当成用户请求错误；
* 幂等由库保证：提案按内容派生主键、决定按
  ``UNIQUE(proposal_id, action, request_digest)``、谱系按
  ``UNIQUE(parent_run_id, proposal_id, reverify_operation)``；
  撞唯一键返回 ``False`` / 既有行，由服务层决定复用还是拒绝。

本模块只做存取与 CAS，不做批准判定：复验、预算、世代上限都在
:mod:`app.verification.patch_service`。锁内只碰 MySQL，不访问对象存储。
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pymysql

from app.errors import ArtifactIntegrityError, ConflictError, ResourceNotFoundError, StorageBackendError
from app.events.store import EventStore
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.storage.artifact_store import sha256_of
from app.verification.debug_store import DebugExecutionStore
from app.verification.patch_models import (
    REASON_CODES,
    PatchAction,
    PatchDecision,
    PatchProposal,
    ProposalState,
    RunLineageEdge,
)

_PROPOSAL_COLUMNS = (
    "proposal_id", "scope_key", "run_id", "stage_id", "attempt_id", "design_id",
    "base_revision_id", "base_pin_sha256", "protected_digest", "schema_version",
    "state", "decision_version", "generation", "llm_calls", "agent_config_digest",
    "trace_ref_json", "patch_ref_json", "files_json", "reason_json", "checksum",
    "created_by", "created_at", "closed_at",
)
_DECISION_COLUMNS = (
    "decision_id", "scope_key", "proposal_id", "run_id", "action",
    "expected_version", "applied_version", "request_digest",
    "verified_pin_sha256", "verified_protected_digest",
    "outcome", "reason_code", "comment", "actor", "occurred_at",
)
_LINEAGE_COLUMNS = (
    "lineage_id", "scope_key", "parent_run_id", "child_run_id", "proposal_id",
    "decision_id", "reverify_operation", "design_id", "parent_revision_id",
    "new_revision_id", "plan_version_id", "generation", "created_by", "created_at",
)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _is_duplicate(exc: BaseException) -> bool:
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, pymysql.err.IntegrityError) and current.args and current.args[0] == 1062:
            return True
        current = current.__cause__
    return False


def _insert_sql(table: str, columns: Sequence[str]) -> str:
    return (
        f"INSERT INTO {table} ({','.join(columns)}) "
        f"VALUES ({','.join(['%s'] * len(columns))})"
    )


class PatchStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._events = EventStore(database)
        self._debug = DebugExecutionStore(database)

    def lock_run(self, conn: Any, *, scope: ResourceScope, run_id: str) -> dict:
        row = self._db.fetch_one(conn, "SELECT * FROM platform_unified_runs "
                                 "WHERE run_id=%s AND scope_key=%s FOR UPDATE", (run_id, scope.scope_key))
        if row is None:
            raise ResourceNotFoundError("逻辑 Run 不存在")
        return row

    def clock(self, conn: Any) -> datetime:
        return _aware(self._db.fetch_one(conn, "SELECT UTC_TIMESTAMP(6) AS now")["now"])

    def cancel_run(self, *, scope: ResourceScope, run_id: str) -> None:
        """取消修复分支，不改父 EDA 结论、不递归取消已经创建的子 Run。"""
        with self.repair_guard(scope=scope, run_id=run_id), self._db.transaction() as conn:
            run = self.lock_run(conn, scope=scope, run_id=run_id)
            current = self._debug.get(scope=scope, run_id=run_id)
            rows = self._db.fetch_all(conn, "SELECT p.proposal_id,p.checksum FROM platform_rtl_patch_proposals p "
                "WHERE p.run_id=%s AND p.scope_key=%s AND p.state IN ('proposed','approved') "
                "AND NOT EXISTS (SELECT 1 FROM platform_run_lineage l WHERE l.proposal_id=p.proposal_id) "
                "ORDER BY p.proposal_id", (run_id, scope.scope_key))
            for row in rows:
                operation = sha256_of(f"{run_id}:{row['proposal_id']}:{row['checksum']}".encode("ascii"))[7:39]
                child = self._db.fetch_one(conn, "SELECT run_id FROM platform_unified_runs "
                    "WHERE scope_key=%s AND actor=%s AND idempotency_key_sha256=%s",
                    (scope.scope_key, run["actor"], sha256_of(f"reverify:{operation}".encode("ascii"))))
                if child is not None:
                    # 子 Run 已提交但谱系事务中断：先恢复原操作，不封死唯一恢复入口。
                    raise ConflictError("子 Run 绑定尚未恢复，请先重试 reverify 再取消修复分支",
                                        reason="REVERIFY_INCOMPLETE")
            active = bool(rows) or (current is not None and current.status in {"QUEUED", "RUNNING"})
            fresh_cancel = run["state"] == "FAILED" and run["cancel_requested_at"] is None
            if not active and not fresh_cancel:
                return
            now = self.clock(conn)
            if active and current is not None:
                self._debug.cancel_locked(conn, scope=scope, run_id=run_id)
            for row in rows:
                proposal = self.lock(conn, scope=scope, proposal_id=row["proposal_id"])
                self.transition(conn, scope=scope, proposal_id=proposal.proposal_id,
                                expected_version=proposal.decision_version, source=proposal.state,
                                target=ProposalState.CANCELED, closed_at=now, reasons=("RUN_CANCELED",))
            if fresh_cancel:
                self._db.execute(conn, "UPDATE platform_unified_runs SET cancel_requested_at=UTC_TIMESTAMP(6) "
                                 "WHERE run_id=%s AND scope_key=%s", (run_id, scope.scope_key))
            self._events.append(conn, scope=scope, run_id=run_id, kind="repair_canceled", payload={})

    def expire(self, *, limit: int = 16) -> int:
        """审批有效期固定为 24 小时，使用 DB 时钟；每次只处理有界候选。"""
        from app.workflow.unified.runs import _run

        if not 1 <= limit <= 64:
            raise ValueError("审批到期扫描上限必须在 1..64")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, "SELECT r.*,p.proposal_id FROM platform_rtl_patch_proposals p "
                "JOIN platform_unified_runs r ON r.run_id=p.run_id AND r.scope_key=p.scope_key "
                "WHERE p.state='proposed' AND p.created_at<=UTC_TIMESTAMP(6)-INTERVAL 24 HOUR "
                "ORDER BY p.created_at,p.proposal_id LIMIT %s", (limit,))
        count = 0
        for row in rows:
            run = _run(row)
            with self._db.transaction() as conn:
                self.lock_run(conn, scope=run.scope, run_id=run.run_id)
                proposal = self.lock(conn, scope=run.scope, proposal_id=row["proposal_id"])
                now = self.clock(conn)
                if proposal.state is ProposalState.PROPOSED and proposal.approval_deadline <= now:
                    count += self.transition(conn, scope=run.scope, proposal_id=proposal.proposal_id,
                        expected_version=proposal.decision_version, source=proposal.state,
                        target=ProposalState.EXPIRED, closed_at=now, reasons=("PROPOSAL_STALE",))
        return count

    @contextmanager
    def reverify_guard(self, *, scope: ResourceScope, proposal_id: str) -> Iterator[None]:
        proposal = self.get(scope=scope, proposal_id=proposal_id)
        if proposal is None:
            raise ResourceNotFoundError("补丁提案不存在")
        with self.repair_guard(scope=scope, run_id=proposal.run_id):
            yield

    @contextmanager
    def repair_guard(self, *, scope: ResourceScope, run_id: str) -> Iterator[None]:
        """派生与取消共享 Run 级互斥；不持有行锁事务，断连接自动释放。"""
        with self._db.connection(autocommit=True) as conn:
            row = self._db.fetch_one(conn, "SELECT SHA2(CONCAT(DATABASE(), ':', %s), 256) AS name",
                                     (f"repair:{scope.scope_key}:{run_id}",))
            name = row["name"]
            acquired = self._db.fetch_one(conn, "SELECT GET_LOCK(%s, 0) AS acquired", (name,))
            if acquired["acquired"] != 1:
                raise ConflictError("该提案的子 Run 正在派生，请稍后重试", reason="REVERIFY_BUSY")
            try:
                yield
            finally:
                self._db.fetch_one(conn, "SELECT RELEASE_LOCK(%s) AS released", (name,))

    # ------------------------------------------------------------------ 提案

    def insert(self, proposal: PatchProposal, *, reasons: Sequence[str] = (),
               debug_fence: int | None = None) -> tuple[PatchProposal, bool]:
        """登记提案；主键由内容摘要派生，同内容重放返回既有行。"""

        if not set(reasons) <= REASON_CODES:
            raise ArtifactIntegrityError("提案缺项码不在白名单")
        existing = self.get(scope=proposal.scope, proposal_id=proposal.proposal_id)
        if existing is not None:
            if existing.checksum != proposal.checksum:
                raise ConflictError("提案幂等键已用于不同内容", proposal_id=proposal.proposal_id)
            self._attach_debug(existing, debug_fence)
            return existing, False
        values = (
            proposal.proposal_id, proposal.scope.scope_key, proposal.run_id, proposal.stage_id,
            proposal.attempt_id, proposal.design_id, proposal.base_revision_id,
            proposal.base_pin_sha256, proposal.protected_checksum, proposal.schema_version,
            proposal.state.value, proposal.decision_version, proposal.generation, proposal.llm_calls,
            proposal.agent_config_digest,
            _json(None if proposal.trace_ref is None else proposal.trace_ref.model_dump(mode="json")),
            _json(proposal.patch_ref.model_dump(mode="json")),
            _json({
                "files": [item.model_dump(mode="json") for item in proposal.files],
                "protected_inputs": [item.model_dump(mode="json") for item in proposal.protected_inputs],
            }),
            _json(list(reasons)), proposal.checksum, proposal.created_by,
            _naive(proposal.created_at), None if proposal.closed_at is None else _naive(proposal.closed_at),
        )
        try:
            with self._db.transaction() as conn:
                run = self.lock_run(conn, scope=proposal.scope, run_id=proposal.run_id)
                if run["state"] != "FAILED" or run["cancel_requested_at"] is not None:
                    raise ConflictError("提案登记前父 Run 已取消或不再失败", reason="RUN_CANCELED")
                if debug_fence is not None:
                    self._debug.attach_proposal(conn, proposal=proposal, fence=debug_fence)
                self._db.execute(conn, _insert_sql("platform_rtl_patch_proposals", _PROPOSAL_COLUMNS), values)
                self._events.append(conn, scope=proposal.scope, run_id=proposal.run_id, kind="patch_proposed",
                                    payload={"proposal_id": proposal.proposal_id, "state": proposal.state.value})
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                stored = self.get(scope=proposal.scope, proposal_id=proposal.proposal_id)
                if stored is None:  # pragma: no cover - 刚撞键却读不到
                    raise ArtifactIntegrityError("提案写入冲突后不可读") from exc
                if stored.checksum != proposal.checksum:
                    raise ConflictError("提案幂等键已用于不同内容", proposal_id=proposal.proposal_id) from exc
                self._attach_debug(stored, debug_fence)
                return stored, False
            raise
        return proposal, True

    def _attach_debug(self, proposal: PatchProposal, fence: int | None) -> None:
        if fence is not None:
            with self._db.transaction() as conn:
                self._debug.attach_proposal(conn, proposal=proposal, fence=fence)

    def get(self, *, scope: ResourceScope, proposal_id: str) -> PatchProposal | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn, "SELECT * FROM platform_rtl_patch_proposals WHERE proposal_id=%s AND scope_key=%s",
                (proposal_id, scope.scope_key),
            )
        return None if row is None else self._hydrate_proposal(row, scope=scope)

    def list_for_run(
        self, *, scope: ResourceScope, run_id: str, limit: int = 50
    ) -> tuple[PatchProposal, ...]:
        if not scope.executable or not 1 <= limit <= 100:
            raise ArtifactIntegrityError("提案列表参数无效")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT * FROM platform_rtl_patch_proposals "
                "WHERE scope_key=%s AND run_id=%s ORDER BY created_at DESC, proposal_id DESC LIMIT %s",
                (scope.scope_key, run_id, limit),
            )
        return tuple(self._hydrate_proposal(row, scope=scope) for row in rows)

    def lock(self, conn: Any, *, scope: ResourceScope, proposal_id: str) -> PatchProposal:
        """审批短事务内的行锁；锁内只做 MySQL 读写，不访问对象存储。"""

        row = self._db.fetch_one(
            conn, "SELECT * FROM platform_rtl_patch_proposals "
            "WHERE proposal_id=%s AND scope_key=%s FOR UPDATE",
            (proposal_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError("补丁提案不存在", proposal_id=proposal_id)
        return self._hydrate_proposal(row, scope=scope)

    def transition(
        self, conn: Any, *, scope: ResourceScope, proposal_id: str, expected_version: int,
        source: ProposalState, target: ProposalState, closed_at: datetime,
        reasons: Sequence[str] = (),
    ) -> bool:
        """按 ``decision_version`` 与来源状态做 CAS 迁移；不匹配返回 ``False``。"""

        if not set(reasons) <= REASON_CODES:
            raise ArtifactIntegrityError("提案缺项码不在白名单")
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE platform_rtl_patch_proposals SET state=%s,decision_version=decision_version+1,"
                "closed_at=%s,reason_json=%s "
                "WHERE proposal_id=%s AND scope_key=%s AND decision_version=%s AND state=%s",
                (target.value, _naive(closed_at), _json(list(reasons)),
                 proposal_id, scope.scope_key, expected_version, source.value),
            )
            moved = bool(cursor.rowcount)
        if moved:
            proposal = self.lock(conn, scope=scope, proposal_id=proposal_id)
            self._events.append(conn, scope=scope, run_id=proposal.run_id, kind="patch_updated", payload={
                "proposal_id": proposal_id, "state": target.value, "decision_version": proposal.decision_version,
                "reasons": list(reasons),
            })
        return moved

    def _hydrate_proposal(self, row: dict[str, Any], *, scope: ResourceScope) -> PatchProposal:
        try:
            envelope = json.loads(str(row["files_json"]))
            trace_raw = json.loads(str(row["trace_ref_json"]))
            patch_raw = json.loads(str(row["patch_ref_json"]))
            reasons = json.loads(str(row["reason_json"]))
        except ValueError as exc:
            raise ArtifactIntegrityError("补丁提案清单不是合法 JSON") from exc
        if not isinstance(envelope, dict) or not isinstance(reasons, list):
            raise ArtifactIntegrityError("补丁提案清单形状无效")
        try:
            proposal = PatchProposal.model_validate({
                "proposal_id": row["proposal_id"], "scope": scope, "run_id": row["run_id"],
                "stage_id": row["stage_id"], "attempt_id": row["attempt_id"],
                "design_id": row["design_id"], "base_revision_id": row["base_revision_id"],
                "base_pin_sha256": row["base_pin_sha256"],
                "protected_inputs": envelope.get("protected_inputs"),
                "files": envelope.get("files"),
                "trace_ref": trace_raw, "patch_ref": patch_raw,
                "generation": row["generation"], "llm_calls": row["llm_calls"],
                "agent_config_digest": row["agent_config_digest"],
                "schema_version": row["schema_version"], "state": row["state"],
                "decision_version": row["decision_version"],
                "created_by": row["created_by"], "created_at": _aware(row["created_at"]),
                "closed_at": _aware(row["closed_at"]),
            })
        except ValueError as exc:
            raise ArtifactIntegrityError("补丁提案正文无效", proposal_id=row["proposal_id"]) from exc
        if str(row["checksum"]) != proposal.checksum:
            raise ArtifactIntegrityError("补丁提案正文与登记摘要不一致", proposal_id=proposal.proposal_id)
        if str(row["protected_digest"]) != proposal.protected_checksum:
            raise ArtifactIntegrityError("补丁提案受保护摘要与正文不一致", proposal_id=proposal.proposal_id)
        expected = (
            str(row["proposal_id"]), str(row["scope_key"]), str(row["run_id"]), str(row["stage_id"]),
            row["attempt_id"], str(row["design_id"]), str(row["base_revision_id"]),
            str(row["base_pin_sha256"]), str(row["agent_config_digest"]),
            row["schema_version"], str(row["state"]), row["decision_version"],
            row["generation"], row["llm_calls"], str(row["created_by"]),
        )
        actual = (
            proposal.proposal_id, scope.scope_key, proposal.run_id, proposal.stage_id,
            proposal.attempt_id, proposal.design_id, proposal.base_revision_id,
            proposal.base_pin_sha256, proposal.agent_config_digest,
            proposal.schema_version, proposal.state.value, proposal.decision_version,
            proposal.generation, proposal.llm_calls, proposal.created_by,
        )
        if expected != actual or not set(reasons) <= REASON_CODES:
            raise ArtifactIntegrityError("补丁提案列与正文不一致", proposal_id=proposal.proposal_id)
        return proposal

    # ------------------------------------------------------------------ 决定

    def insert_decision(self, conn: Any, decision: PatchDecision) -> bool:
        """同事务写入决定；撞 ``UNIQUE(proposal_id,action,request_digest)`` 返回 ``False``。"""

        values = (
            decision.decision_id, decision.scope.scope_key, decision.proposal_id, decision.run_id,
            decision.action.value, decision.expected_version, decision.applied_version,
            decision.request_digest, decision.verified_pin_sha256, decision.verified_protected_digest,
            decision.outcome.value, decision.reason_code, decision.comment, decision.actor,
            _naive(decision.occurred_at),
        )
        try:
            self._db.execute(conn, _insert_sql("platform_rtl_patch_decisions", _DECISION_COLUMNS), values)
            self._events.append(conn, scope=decision.scope, run_id=decision.run_id, kind="patch_decided", payload={
                "proposal_id": decision.proposal_id, "decision_id": decision.decision_id,
                "outcome": decision.outcome.value, "reason": decision.reason_code,
            })
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                return False
            raise
        return True

    def decision_by_request(
        self, conn: Any, *, scope: ResourceScope, proposal_id: str, action: PatchAction, request_digest: str,
    ) -> PatchDecision | None:
        row = self._db.fetch_one(
            conn, "SELECT * FROM platform_rtl_patch_decisions "
            "WHERE proposal_id=%s AND scope_key=%s AND action=%s AND request_digest=%s",
            (proposal_id, scope.scope_key, action.value, request_digest),
        )
        return None if row is None else self._hydrate_decision(row, scope=scope)

    def list_decisions(
        self, *, scope: ResourceScope, proposal_id: str, limit: int = 100
    ) -> tuple[PatchDecision, ...]:
        if not 1 <= limit <= 200:
            raise ArtifactIntegrityError("决定列表参数无效")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT * FROM platform_rtl_patch_decisions "
                "WHERE scope_key=%s AND proposal_id=%s ORDER BY occurred_at, decision_id LIMIT %s",
                (scope.scope_key, proposal_id, limit),
            )
        return tuple(self._hydrate_decision(row, scope=scope) for row in rows)

    def _hydrate_decision(self, row: dict[str, Any], *, scope: ResourceScope) -> PatchDecision:
        try:
            decision = PatchDecision.model_validate({
                "decision_id": row["decision_id"], "scope": scope,
                "proposal_id": row["proposal_id"], "run_id": row["run_id"],
                "action": row["action"], "expected_version": row["expected_version"],
                "applied_version": row["applied_version"], "request_digest": row["request_digest"],
                "verified_pin_sha256": row["verified_pin_sha256"],
                "verified_protected_digest": row["verified_protected_digest"],
                "outcome": row["outcome"], "reason_code": row["reason_code"],
                "comment": row["comment"], "actor": row["actor"],
                "occurred_at": _aware(row["occurred_at"]),
            })
        except ValueError as exc:
            raise ArtifactIntegrityError("审批决定正文无效", decision_id=row["decision_id"]) from exc
        if str(row["scope_key"]) != scope.scope_key:
            raise ArtifactIntegrityError("审批决定作用域不一致", decision_id=decision.decision_id)
        return decision

    # ------------------------------------------------------------------ 谱系

    def insert_lineage(self, edge: RunLineageEdge) -> bool:
        """登记父→子绑定；撞任一唯一约束返回 ``False``，由服务层回读复用。"""

        values = (
            edge.lineage_id, edge.scope.scope_key, edge.parent_run_id, edge.child_run_id,
            edge.proposal_id, edge.decision_id, edge.reverify_operation, edge.design_id,
            edge.parent_revision_id, edge.new_revision_id, edge.plan_version_id,
            edge.generation, edge.created_by, _naive(edge.created_at),
        )
        try:
            with self._db.transaction() as conn:
                self._db.execute(conn, _insert_sql("platform_run_lineage", _LINEAGE_COLUMNS), values)
                self._events.append(conn, scope=edge.scope, run_id=edge.parent_run_id, kind="run_child_created",
                                    payload={"proposal_id": edge.proposal_id, "child_run_id": edge.child_run_id,
                                             "new_revision_id": edge.new_revision_id, "generation": edge.generation})
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                return False
            raise
        return True

    def lineage_by_operation(
        self, *, scope: ResourceScope, parent_run_id: str, proposal_id: str, reverify_operation: str,
    ) -> RunLineageEdge | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn, "SELECT * FROM platform_run_lineage "
                "WHERE parent_run_id=%s AND proposal_id=%s AND reverify_operation=%s AND scope_key=%s",
                (parent_run_id, proposal_id, reverify_operation, scope.scope_key),
            )
        return None if row is None else self._hydrate_lineage(row, scope=scope)

    def lineage_by_child(self, *, scope: ResourceScope, child_run_id: str) -> RunLineageEdge | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn, "SELECT * FROM platform_run_lineage WHERE child_run_id=%s AND scope_key=%s",
                (child_run_id, scope.scope_key),
            )
        return None if row is None else self._hydrate_lineage(row, scope=scope)

    def children(self, *, scope: ResourceScope, parent_run_id: str) -> tuple[RunLineageEdge, ...]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT * FROM platform_run_lineage "
                "WHERE parent_run_id=%s AND scope_key=%s ORDER BY created_at, lineage_id",
                (parent_run_id, scope.scope_key),
            )
        return tuple(self._hydrate_lineage(row, scope=scope) for row in rows)

    def _hydrate_lineage(self, row: dict[str, Any], *, scope: ResourceScope) -> RunLineageEdge:
        try:
            edge = RunLineageEdge.model_validate({
                "lineage_id": row["lineage_id"], "scope": scope,
                "parent_run_id": row["parent_run_id"], "child_run_id": row["child_run_id"],
                "proposal_id": row["proposal_id"], "decision_id": row["decision_id"],
                "reverify_operation": row["reverify_operation"], "design_id": row["design_id"],
                "parent_revision_id": row["parent_revision_id"],
                "new_revision_id": row["new_revision_id"], "plan_version_id": row["plan_version_id"],
                "generation": row["generation"], "created_by": row["created_by"],
                "created_at": _aware(row["created_at"]),
            })
        except ValueError as exc:
            raise ArtifactIntegrityError("子 Run 谱系正文无效", lineage_id=row["lineage_id"]) from exc
        if str(row["scope_key"]) != scope.scope_key:
            raise ArtifactIntegrityError("子 Run 谱系作用域不一致", lineage_id=edge.lineage_id)
        return edge

    # ------------------------------------------------------------------ 证据归属

    def attempt_belongs(self, *, scope: ResourceScope, run_id: str, stage_id: str, attempt_id: str) -> bool:
        """提案声称的 attempt 必须真实属于该 Run 的该阶段；不允许编造证据身份。"""

        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn, "SELECT a.attempt_id FROM platform_unified_stage_jobs sj "
                "JOIN platform_attempts a ON a.job_id=sj.job_id "
                "JOIN platform_unified_attempt_leases l ON l.attempt_id=a.attempt_id "
                "AND l.job_id=a.job_id AND l.fencing_token=a.fencing_token AND l.run_id=sj.run_id "
                "WHERE sj.run_id=%s AND sj.stage_id=%s AND l.scope_key=%s AND a.attempt_id=%s",
                (run_id, stage_id, scope.scope_key, attempt_id),
            )
        return row is not None


__all__ = ["PatchStore"]