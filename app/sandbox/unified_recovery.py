"""本宿主已撤权的统一容器对账；未观测到停止不归还物理容量。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.errors import ChipDesignError
from app.observability.logging import get_logger
from app.persistence.platform_db import PlatformDatabase
from app.sandbox.controller import HostSandboxController
from app.sandbox.models import (
    LABEL_ATTEMPT,
    LABEL_FENCING,
    LABEL_JOB,
    LABEL_MANAGED,
    LABEL_OWNER,
    LABEL_SCOPE,
    LABEL_SUBJECT,
    ContainerInspection,
    ContainerRef,
    ContainerState,
    classify_failure,
)
from app.security.scope import ResourceScope

logger = get_logger("sandbox.unified_recovery")
_TERMINAL = frozenset({ContainerState.EXITED, ContainerState.DEAD})


@dataclass(frozen=True)
class RecoveryBatch:
    cursor: str
    stopped: tuple[str, ...]
    unresolved: tuple[str, ...]


class UnifiedSandboxRecovery:
    def __init__(self, database: PlatformDatabase, controller: HostSandboxController) -> None:
        self._db = database
        self._controller = controller

    def scan(self, *, scope: ResourceScope, host_id: str, after: str = "") -> RecoveryBatch:
        """只扫描已撤权且仍占用本宿主容量的 Attempt，缺执行记录只报告。"""
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT l.lease_id,l.job_id,l.attempt,l.fencing_token,l.subject,"
                "e.execution_id,e.container_id,e.container_name,e.image_id "
                "FROM platform_resource_leases l "
                "JOIN platform_unified_attempt_leases a ON a.job_id=l.job_id AND a.fencing_token=l.fencing_token "
                "AND a.scope_key=l.scope_key "
                "LEFT JOIN platform_executions e ON e.job_id=l.job_id AND e.attempt=l.attempt "
                "AND e.fencing_token=l.fencing_token AND e.scope_key=l.scope_key AND e.owner_subject=%s "
                "AND NOT EXISTS (SELECT 1 FROM platform_executions x WHERE x.job_id=e.job_id AND x.attempt=e.attempt "
                "AND x.execution_id<>e.execution_id) "
                "WHERE l.scope_key=%s AND l.host_id=%s AND l.released_at IS NULL AND a.revoked_at IS NOT NULL "
                "AND l.lease_id>%s ORDER BY l.lease_id LIMIT 32", (scope.owner, scope.scope_key, host_id, after),
            )
        stopped: list[str] = []
        unresolved: list[str] = []
        for row in rows:
            # 完整容器身份必须唯一；缺记录或重复记录均不能推断未启动。
            target = stopped if row["execution_id"] is not None and self._recover(scope, row) else unresolved
            target.append(row["lease_id"])
        cursor = rows[-1]["lease_id"] if len(rows) == 32 else ""
        return RecoveryBatch(cursor, tuple(stopped), tuple(unresolved))

    def _recover(self, scope: ResourceScope, row: dict[str, Any]) -> bool:
        try:
            observed = self._controller.inspect(row["container_id"])
            if not _matches(scope, row, observed):
                return False
            if observed.state not in _TERMINAL:
                ref = ContainerRef(container_id=observed.container_id, name=observed.name,
                                   image=observed.image_id, labels=observed.labels)
                if not self._controller.stop(ref).stopped:
                    return False
                observed = self._controller.inspect(ref)
                if not _matches(scope, row, observed) or observed.state not in _TERMINAL:
                    return False
        except ChipDesignError:
            logger.warning("无法复核已撤权容器停止", extra={"job_id": row["job_id"]})
            return False
        return self._confirm_stopped(scope, row, observed)

    def _confirm_stopped(self, scope: ResourceScope, row: dict[str, Any], observed: ContainerInspection) -> bool:
        failure = classify_failure(exit_code=observed.exit_code, oom_killed=observed.oom_killed)
        with self._db.transaction() as conn:
            lease = self._db.fetch_one(
                conn, "SELECT released_at FROM platform_resource_leases WHERE lease_id=%s AND scope_key=%s "
                "AND job_id=%s AND fencing_token=%s FOR UPDATE",
                (row["lease_id"], scope.scope_key, row["job_id"], row["fencing_token"]),
            )
            if lease is None or lease["released_at"] is not None:
                return False
            execution = self._db.fetch_one(
                conn, "SELECT finished_at,state FROM platform_executions WHERE execution_id=%s AND scope_key=%s "
                "AND fencing_token=%s AND container_id=%s FOR UPDATE",
                (row["execution_id"], scope.scope_key, row["fencing_token"], row["container_id"]),
            )
            if execution is None or (execution["finished_at"] is not None and execution["state"] not in _TERMINAL):
                return False
            if execution["finished_at"] is None:
                self._db.execute(
                    conn, "UPDATE platform_executions SET state=%s,exit_code=%s,oom_killed=%s,failure_class=%s,"
                    "finished_at=UTC_TIMESTAMP(6) WHERE execution_id=%s AND finished_at IS NULL",
                    (observed.state, observed.exit_code, observed.oom_killed, failure, row["execution_id"]),
                )
            return self._db.execute(
                conn, "UPDATE platform_resource_leases SET released_at=UTC_TIMESTAMP(6),"
                "released_by='unified_container_recovery' WHERE lease_id=%s AND released_at IS NULL",
                (row["lease_id"],),
            ) == 1


def _matches(scope: ResourceScope, row: dict[str, Any], obs: ContainerInspection) -> bool:
    wanted = {
        LABEL_MANAGED: "1", LABEL_SCOPE: scope.scope_key, LABEL_OWNER: scope.owner, LABEL_SUBJECT: row["subject"],
        LABEL_JOB: row["job_id"], LABEL_ATTEMPT: str(row["attempt"]), LABEL_FENCING: str(row["fencing_token"]),
    }
    return (obs.container_id == row["container_id"] and obs.name == row["container_name"]
            and obs.image_id == row["image_id"] and all(obs.labels.get(key) == value for key, value in wanted.items()))
