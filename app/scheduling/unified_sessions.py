"""以 MySQL 时间管理统一 Worker 的进程代次，和物理资源租约分离。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from app.design.ledger import RevisionLedgerStore
from app.errors import ConflictError, InvalidRequestError
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import ClaimResult
from app.security.scope import ResourceScope

_NODE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")


@dataclass(frozen=True)
class WorkerSession:
    scope: ResourceScope
    worker_id: str
    host_id: str
    session_id: str


class WorkerSessionStore:
    def __init__(self, database: PlatformDatabase, *, ttl_seconds: int = 30) -> None:
        if not 5 <= ttl_seconds <= 120:
            raise InvalidRequestError("Worker 会话租期必须是 5 到 120 秒")
        RevisionLedgerStore(database)
        self._db = database
        self._ttl = ttl_seconds

    def open(self, *, scope: ResourceScope, worker_id: str, host_id: str) -> WorkerSession:
        if not scope.executable or not _NODE_ID.fullmatch(worker_id) or not _NODE_ID.fullmatch(host_id):
            raise InvalidRequestError("Worker 会话必须指定工作区及有效 worker/host ID")
        session = WorkerSession(scope, worker_id, host_id, uuid4().hex)
        with self._db.transaction() as conn:
            self._db.execute(
                conn, "INSERT INTO platform_unified_worker_sessions "
                "(scope_key,worker_id,host_id,session_id,expires_at) "
                "VALUES (%s,%s,%s,%s,UTC_TIMESTAMP(6) + INTERVAL %s SECOND) "
                "ON DUPLICATE KEY UPDATE worker_id=worker_id",
                (scope.scope_key, worker_id, host_id, session.session_id, self._ttl),
            )
            row = self._db.fetch_one(
                conn, "SELECT session_id FROM platform_unified_worker_sessions "
                "WHERE scope_key=%s AND worker_id=%s FOR UPDATE", (scope.scope_key, worker_id),
            )
            if row is not None and row["session_id"] == session.session_id:
                return session
            changed = self._db.execute(
                conn, "UPDATE platform_unified_worker_sessions "
                "SET session_id=%s,host_id=%s,expires_at=UTC_TIMESTAMP(6) + INTERVAL %s SECOND "
                "WHERE scope_key=%s AND worker_id=%s AND expires_at<=UTC_TIMESTAMP(6)",
                (session.session_id, host_id, self._ttl, scope.scope_key, worker_id),
            )
            if changed != 1:
                raise ConflictError("该 Worker 已有有效会话")
        return session

    def renew(self, session: WorkerSession) -> None:
        with self._db.transaction() as conn:
            self.require_live_in_transaction(conn, session)
            changed = self._db.execute(
                conn, "UPDATE platform_unified_worker_sessions SET expires_at=UTC_TIMESTAMP(6) + INTERVAL %s SECOND "
                "WHERE scope_key=%s AND worker_id=%s AND session_id=%s AND expires_at>UTC_TIMESTAMP(6)",
                (self._ttl, session.scope.scope_key, session.worker_id, session.session_id),
            )
            if changed == 0:
                # 同一微秒重放也可能返回 0；以当前数据库时间再校验权威会话。
                self.require_live_in_transaction(conn, session)
            self._db.execute(
                conn, "UPDATE platform_unified_attempt_leases "
                "SET expires_at=LEAST(deadline_at, UTC_TIMESTAMP(6) + INTERVAL %s SECOND) "
                "WHERE session_id=%s AND scope_key=%s AND revoked_at IS NULL "
                "AND expires_at>UTC_TIMESTAMP(6) AND deadline_at>UTC_TIMESTAMP(6)",
                (self._ttl, session.session_id, session.scope.scope_key),
            )

    def release(self, session: WorkerSession) -> None:
        """Expire this idle session by generation. Resource leases stay with the controller."""
        with self._db.transaction() as conn:
            self._db.execute(
                conn, "UPDATE platform_unified_worker_sessions SET expires_at=UTC_TIMESTAMP(6) "
                "WHERE scope_key=%s AND worker_id=%s AND host_id=%s AND session_id=%s "
                "AND expires_at>UTC_TIMESTAMP(6)",
                (session.scope.scope_key, session.worker_id, session.host_id, session.session_id),
            )

    def grant_in_transaction(self, conn: Any, *, session: WorkerSession, run_id: str, claim: ClaimResult) -> None:
        """Attempt、fence、物理租约和发布资格在同一领取事务内登记。"""
        if (claim.job.scope, claim.worker.worker_id, claim.worker.host_id) != (
            session.scope, session.worker_id, session.host_id,
        ):
            raise ConflictError("Attempt 与 Worker 会话身份不一致")
        changed = self._db.execute(
            conn, "INSERT INTO platform_unified_attempt_leases "
            "(attempt_id,scope_key,run_id,job_id,fencing_token,session_id,expires_at,deadline_at) "
            "SELECT %s,scope_key,%s,%s,%s,session_id,"
            "LEAST(expires_at, UTC_TIMESTAMP(6) + INTERVAL %s SECOND), UTC_TIMESTAMP(6) + INTERVAL %s SECOND "
            "FROM platform_unified_worker_sessions WHERE scope_key=%s AND worker_id=%s AND session_id=%s "
            "AND expires_at>UTC_TIMESTAMP(6)",
            (claim.attempt.attempt_id, run_id, claim.job.job_id, claim.attempt.fencing_token,
             claim.job.approved.timeout_s, claim.job.approved.timeout_s,
             session.scope.scope_key, session.worker_id, session.session_id),
        )
        if changed != 1:
            raise ConflictError("领取时 Worker 会话已失效")

    def require_live_in_transaction(self, conn: Any, session: WorkerSession) -> None:
        """持锁检查当前代次；事务的后续写入按会话→Run→Job→Attempt 的顺序。"""
        row = self._db.fetch_one(
            conn, "SELECT session_id FROM platform_unified_worker_sessions "
            "WHERE scope_key=%s AND worker_id=%s AND host_id=%s AND session_id=%s "
            "AND expires_at>UTC_TIMESTAMP(6) FOR UPDATE",
            (session.scope.scope_key, session.worker_id, session.host_id, session.session_id),
        )
        if row is None:
            raise ConflictError("Worker 会话已失效")
