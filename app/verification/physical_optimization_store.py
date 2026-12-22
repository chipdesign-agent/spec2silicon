"""独立会话账本：审批 CAS、预算预扣、数据库时钟租约和同事务事件。"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from app.errors import ArtifactIntegrityError, ConflictError, QuotaExceededError, ResourceNotFoundError
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.verification.physical_optimization_models import ACTIVE, Approval, Plan, Session, SessionEvent, Trial

PREFIX = "platform_physical_optimization_"
KINDS = frozenset(
    {
        "created",
        "message",
        "analyzing",
        "plan_ready",
        "approved",
        "executing",
        "trial_updated",
        "recap",
        "blocked",
        "cancel_requested",
        "canceled",
        "resumed",
    }
)


def clock(db: PlatformDatabase, conn) -> datetime:
    row = db.fetch_one(conn, "SELECT UTC_TIMESTAMP(6) AS now")
    return row["now"].replace(tzinfo=UTC)


def decoded(row, model, field="state_json"):
    if row is None:
        raise ResourceNotFoundError("优化会话或版本不存在")
    value = model.model_validate_json(row[field])
    if text_bundle_digest(value.model_dump(mode="json")) != row["checksum"]:
        raise ArtifactIntegrityError("优化账本摘要不一致")
    if model is Session and (
        value.session_id != row["session_id"]
        or value.scope_key != row["scope_key"]
        or value.design_id != row["design_id"]
        or value.actor != row["actor"]
        or value.status != row["state"]
    ):
        raise ArtifactIntegrityError("优化会话身份与索引不一致")
    if model is Plan and value.version != row["version"]:
        raise ArtifactIntegrityError("计划版本与索引不一致")
    if model is Trial and (
        value.trial_id != row["trial_id"]
        or value.session_id != row["session_id"]
        or value.plan_version != row["plan_version"]
    ):
        raise ArtifactIntegrityError("试验归属与索引不一致")
    return value


class PhysicalOptimizationStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self.db = database

    def get(self, scope: ResourceScope, sid: str) -> Session:
        with self.db.connection() as conn:
            row = self.db.fetch_one(
                conn, f"SELECT * FROM {PREFIX}sessions WHERE scope_key=%s AND session_id=%s", (scope.scope_key, sid)
            )
        return decoded(row, Session)

    def list(self, scope: ResourceScope, design_id: str | None = None, *, limit: int = 30) -> tuple[Session, ...]:
        with self.db.connection() as conn:
            rows = self.db.fetch_all(
                conn,
                f"SELECT * FROM {PREFIX}sessions WHERE scope_key=%s "
                + ("AND design_id=%s " if design_id else "")
                + "ORDER BY updated_at DESC,session_id LIMIT %s",
                (scope.scope_key, *((design_id,) if design_id else ()), min(max(limit, 1), 100)),
            )
        return tuple(decoded(row, Session) for row in rows)

    def pending(self) -> tuple[Session, ...]:
        with self.db.connection() as conn:
            rows = self.db.fetch_all(
                conn,
                f"SELECT * FROM {PREFIX}sessions WHERE state IN "
                "('QUEUED','ANALYZING','APPROVED','EXECUTING','STOP_AFTER_CURRENT') "
                "ORDER BY updated_at,session_id LIMIT 32",
            )
        return tuple(decoded(row, Session) for row in rows)

    def _lock(self, conn, scope: ResourceScope, sid: str) -> Session:
        row = self.db.fetch_one(
            conn,
            f"SELECT * FROM {PREFIX}sessions WHERE scope_key=%s AND session_id=%s FOR UPDATE",
            (scope.scope_key, sid),
        )
        return decoded(row, Session)

    def _save(self, conn, session: Session, kind: str, payload: dict | None = None) -> Session:
        if kind not in KINDS:
            raise ValueError("未登记事件类型")
        now = clock(self.db, conn)
        session = Session.model_validate(session.model_dump() | {"updated_at": now, "event_seq": session.event_seq + 1})
        body = json.dumps(
            payload or {"status": session.status, "version": session.version, "reason": session.reason},
            ensure_ascii=False,
        )
        if len(body.encode()) > 8192:
            raise ValueError("事件必须使用小数据与引用")
        self.db.execute(
            conn,
            f"UPDATE {PREFIX}sessions SET state=%s,state_json=%s,checksum=%s,updated_at=%s "
            "WHERE session_id=%s AND scope_key=%s",
            (
                session.status,
                session.model_dump_json(),
                text_bundle_digest(session.model_dump(mode="json")),
                now.replace(tzinfo=None),
                session.session_id,
                session.scope_key,
            ),
        )
        self.db.execute(
            conn,
            f"INSERT INTO {PREFIX}events (scope_key,session_id,seq,kind,payload_json,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (session.scope_key, session.session_id, session.event_seq, kind, body, now.replace(tzinfo=None)),
        )
        return session

    def create(self, scope: ResourceScope, session: Session, key: str) -> Session:
        request_hash = text_bundle_digest(session.request.model_dump(mode="json"))
        idem = hashlib.sha256(key.encode()).hexdigest()
        with self.db.transaction() as conn:
            self.db.execute(
                conn,
                f"INSERT INTO {PREFIX}sessions (session_id,scope_key,design_id,actor,request_key,request_checksum,"
                "state,state_json,checksum,updated_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE session_id=session_id",
                (
                    session.session_id,
                    scope.scope_key,
                    session.design_id,
                    session.actor,
                    idem,
                    request_hash,
                    session.status,
                    session.model_dump_json(),
                    text_bundle_digest(session.model_dump(mode="json")),
                    session.updated_at.replace(tzinfo=None),
                ),
            )
            row = self.db.fetch_one(
                conn,
                f"SELECT * FROM {PREFIX}sessions WHERE scope_key=%s AND actor=%s AND request_key=%s FOR UPDATE",
                (scope.scope_key, session.actor, idem),
            )
            if row["request_checksum"] != request_hash or row["design_id"] != session.design_id:
                raise ConflictError("幂等键已用于不同优化请求")
            old = decoded(row, Session)
            if old.event_seq:
                return old
            old = self._save(conn, old, "created")
            self._message(conn, old, "user", session.request.question)
            return old

    def _message(self, conn, session: Session, role: str, text: str) -> None:
        self.db.execute(
            conn,
            f"INSERT INTO {PREFIX}messages (scope_key,session_id,seq,role,text,created_at) VALUES (%s,%s,%s,%s,%s,%s)",
            (
                session.scope_key,
                session.session_id,
                session.event_seq,
                role,
                text[:2000],
                session.updated_at.replace(tzinfo=None),
            ),
        )

    def messages(self, scope: ResourceScope, sid: str) -> list[dict]:
        self.get(scope, sid)
        with self.db.connection() as conn:
            rows = self.db.fetch_all(
                conn,
                f"SELECT seq,role,text,created_at FROM {PREFIX}messages "
                "WHERE scope_key=%s AND session_id=%s ORDER BY seq DESC LIMIT 50",
                (scope.scope_key, sid),
            )
        return [{**row, "created_at": row["created_at"].replace(tzinfo=UTC).isoformat()} for row in reversed(rows)]

    def message(self, scope: ResourceScope, sid: str, version: int, text: str) -> Session:
        with self.db.transaction() as conn:
            old = self._lock(conn, scope, sid)
            if old.version != version or old.status in ACTIVE or old.cancel_requested:
                raise ConflictError("会话正在执行或计划版本已变化")
            if old.round >= old.request.budget.rounds:
                raise QuotaExceededError("优化轮数预算已用尽")
            new = self._save(
                conn,
                old.model_copy(
                    update={
                        "status": "QUEUED",
                        "round": old.round + 1,
                        "model_calls": 0,
                        "approval": None,
                        "approved_by": None,
                        "reason": "",
                        "lease_until": None,
                        "fence": old.fence + 1,
                    }
                ),
                "message",
            )
            self._message(conn, new, "user", text)
            return new

    def claim(self, scope: ResourceScope, sid: str) -> Session | None:
        with self.db.transaction() as conn:
            old = self._lock(conn, scope, sid)
            now = clock(self.db, conn)
            if old.status not in ACTIVE or (old.lease_until is not None and old.lease_until > now):
                return None
            new = old.model_copy(
                update={
                    "fence": old.fence + 1,
                    "lease_until": now + timedelta(seconds=180),
                    "status": "ANALYZING" if old.status == "QUEUED" else old.status,
                }
            )
            return self._save(conn, new, "analyzing" if old.status in {"QUEUED", "ANALYZING"} else "executing")

    def fenced(self, conn, scope: ResourceScope, sid: str, fence: int) -> Session:
        old = self._lock(conn, scope, sid)
        if old.fence != fence or old.lease_until is None or old.lease_until <= clock(self.db, conn):
            raise ConflictError("优化租约已失效，拒绝旧执行者回写")
        return old

    def checkpoint(self, scope: ResourceScope, sid: str, fence: int, updates: dict, kind: str) -> Session:
        with self.db.transaction() as conn:
            old = self.fenced(conn, scope, sid, fence)
            if old.cancel_requested and updates.get("status") != "CANCELED":
                updates = updates | {"status": old.status}
            return self._save(conn, old.model_copy(update=updates | {"lease_until": None}), kind)

    def reserve_call(self, scope: ResourceScope, sid: str, fence: int) -> None:
        with self.db.transaction() as conn:
            old = self.fenced(conn, scope, sid, fence)
            if old.cancel_requested or old.model_calls >= old.request.budget.model_calls_per_round:
                raise QuotaExceededError("模型调用已取消或预算耗尽")
            self._save(
                conn,
                old.model_copy(
                    update={
                        "model_calls": old.model_calls + 1,
                        "lease_until": clock(self.db, conn) + timedelta(seconds=180),
                    }
                ),
                "analyzing",
            )

    def plan(self, scope: ResourceScope, sid: str, version: int) -> Plan:
        with self.db.connection() as conn:
            row = self.db.fetch_one(
                conn,
                f"SELECT * FROM {PREFIX}plans WHERE scope_key=%s AND session_id=%s AND version=%s",
                (scope.scope_key, sid, version),
            )
        return decoded(row, Plan, "plan_json")

    def put_plan(self, scope: ResourceScope, sid: str, plan: Plan, *, fence: int | None = None) -> Session:
        with self.db.transaction() as conn:
            old = self.fenced(conn, scope, sid, fence) if fence is not None else self._lock(conn, scope, sid)
            if plan.version != old.version + 1 or old.cancel_requested or (fence is None and old.status in ACTIVE):
                raise ConflictError("计划已变化或正在执行")
            self.db.execute(
                conn,
                f"INSERT INTO {PREFIX}plans (scope_key,session_id,version,plan_json,checksum) VALUES (%s,%s,%s,%s,%s)",
                (scope.scope_key, sid, plan.version, plan.model_dump_json(), plan.checksum),
            )
            new = self._save(
                conn,
                old.model_copy(
                    update={
                        "version": plan.version,
                        "plan_checksum": plan.checksum,
                        "evidence_ref": plan.evidence_ref,
                        "approval": None,
                        "approved_by": None,
                        "lease_until": None,
                        "status": "WAITING_APPROVAL",
                        "summary": plan.proposal.summary,
                        "request": old.request.model_copy(
                            update={
                                "targets": plan.targets,
                                "budget": plan.budget,
                                "verification_run_id": plan.verification_run_id,
                            }
                        ),
                        "reason": "",
                    }
                ),
                "plan_ready",
                {"version": plan.version, "checksum": plan.checksum},
            )
            self._message(conn, new, "assistant", plan.proposal.summary)
            return new

    def approve(self, scope: ResourceScope, sid: str, approval: Approval, actor: str) -> Session:
        with self.db.transaction() as conn:
            old = self._lock(conn, scope, sid)
            if old.approval == approval and old.status in {"APPROVED", "EXECUTING", "COMPLETED"}:
                return old
            if (
                old.status != "WAITING_APPROVAL"
                or old.version != approval.expected_version
                or old.plan_checksum != approval.checksum
            ):
                raise ConflictError("计划已变化或不在待审批状态")
            return self._save(
                conn,
                old.model_copy(
                    update={
                        "status": "APPROVED",
                        "approval": approval,
                        "approved_by": actor,
                        "fence": old.fence + 1,
                        "lease_until": None,
                    }
                ),
                "approved",
            )

    def trials(self, scope: ResourceScope, sid: str) -> tuple[Trial, ...]:
        with self.db.connection() as conn:
            rows = self.db.fetch_all(
                conn,
                f"SELECT * FROM {PREFIX}trials WHERE scope_key=%s AND session_id=%s ORDER BY plan_version,trial_id",
                (scope.scope_key, sid),
            )
        return tuple(decoded(row, Trial) for row in rows)

    def put_trial(
        self, scope: ResourceScope, sid: str, fence: int, trial: Trial, *, reserve_run: bool = False
    ) -> Trial:
        with self.db.transaction() as conn:
            old = self.fenced(conn, scope, sid, fence)
            row = self.db.fetch_one(
                conn,
                f"SELECT * FROM {PREFIX}trials WHERE scope_key=%s AND session_id=%s AND trial_id=%s",
                (scope.scope_key, sid, trial.trial_id),
            )
            previous = decoded(row, Trial) if row else None
            if old.cancel_requested and (
                previous is None or (previous.verification_run_id is None and trial.verification_run_id is not None)
            ):
                raise ConflictError("优化已取消，拒绝新的派发意图")
            if reserve_run and (previous is None or previous.orfs_run_id is None):
                if old.cancel_requested or old.total_runs >= old.request.budget.orfs_runs:
                    raise QuotaExceededError("ORFS 已取消或运行预算耗尽")
                old = old.model_copy(update={"total_runs": old.total_runs + 1})
            self.db.execute(
                conn,
                f"INSERT INTO {PREFIX}trials (scope_key,session_id,trial_id,plan_version,state_json,checksum) "
                "VALUES (%s,%s,%s,%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE state_json=VALUES(state_json),checksum=VALUES(checksum)",
                (
                    scope.scope_key,
                    sid,
                    trial.trial_id,
                    trial.plan_version,
                    trial.model_dump_json(),
                    text_bundle_digest(trial.model_dump(mode="json")),
                ),
            )
            self._save(
                conn,
                old,
                "trial_updated",
                {
                    "trial_id": trial.trial_id,
                    "status": trial.status,
                    "orfs_run_id": trial.orfs_run_id,
                    "verification_run_id": trial.verification_run_id,
                },
            )
        return trial

    def cancel(self, scope: ResourceScope, sid: str) -> Session:
        with self.db.transaction() as conn:
            old = self._lock(conn, scope, sid)
            if old.status in {"CANCELED", "COMPLETED"}:
                return old
            waiting = old.status in {"EXECUTING", "APPROVED", "STOP_AFTER_CURRENT"}
            return self._save(
                conn,
                old.model_copy(
                    update={
                        "cancel_requested": True,
                        "status": "STOP_AFTER_CURRENT" if waiting else "CANCELED",
                        "fence": old.fence + (0 if waiting else 1),
                        "lease_until": old.lease_until if waiting else None,
                    }
                ),
                "cancel_requested",
            )

    def resume(self, scope: ResourceScope, sid: str, model: dict) -> Session:
        with self.db.transaction() as conn:
            old = self._lock(conn, scope, sid)
            if old.status != "BLOCKED" or old.cancel_requested:
                raise ConflictError("只有未取消的阻塞会话可以恢复")
            if model != old.model:
                raise ConflictError("模型委托变化，需要新建会话")
            state = "APPROVED" if old.approval else "QUEUED"
            return self._save(
                conn,
                old.model_copy(update={"status": state, "reason": "", "fence": old.fence + 1, "lease_until": None}),
                "resumed",
            )

    def events(self, scope: ResourceScope, sid: str, after: int) -> tuple[SessionEvent, ...]:
        self.get(scope, sid)
        with self.db.connection() as conn:
            rows = self.db.fetch_all(
                conn,
                f"SELECT seq,kind,payload_json,created_at FROM {PREFIX}events "
                "WHERE scope_key=%s AND session_id=%s AND seq>%s ORDER BY seq LIMIT 100",
                (scope.scope_key, sid, after),
            )
        return tuple(
            SessionEvent(
                seq=row["seq"],
                kind=row["kind"],
                payload=json.loads(row["payload_json"]),
                created_at=row["created_at"].replace(tzinfo=UTC),
            )
            for row in rows
        )


def trial_id(sid: str, version: int, candidate_id: str) -> str:
    return uuid5(NAMESPACE_URL, f"physical-optimization:{sid}:{version}:{candidate_id}").hex
