"""本宿主已撤权的统一容器对账；未观测到停止不归还物理容量。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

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
    def __init__(self, database: PlatformDatabase, controller: HostSandboxController,
                 *, log_root: Path | None = None) -> None:
        self._log_root = log_root
        self._db = database
        self._controller = controller

    def scan(self, *, scope: ResourceScope, host_id: str, after: str = "") -> RecoveryBatch:
        """只扫描已撤权且仍占用本宿主容量的 Attempt，缺执行记录只报告。"""
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT l.lease_id,l.job_id,l.attempt,l.fencing_token,l.subject,"
                "a.attempt_id,a.run_id,a.session_id,a.scope_key AS attempt_scope_key,"
                "s.stage_id,st.stage_kind,e.execution_id,e.container_id,e.container_name,e.image_id,"
                "r.execution_id AS remote_execution_id,"
                "JSON_CONTAINS(JSON_EXTRACT(p.payload_json,'$.plan_pin.providers'),"
                "JSON_OBJECT('stage','simulation','backend','provider')) AS remote_provider "
                "FROM platform_resource_leases l "
                "JOIN platform_unified_attempt_leases a ON a.job_id=l.job_id AND a.fencing_token=l.fencing_token "
                "AND a.scope_key=l.scope_key "
                "JOIN platform_unified_stage_jobs s ON s.run_id=a.run_id AND s.job_id=a.job_id "
                "JOIN platform_unified_stages st ON st.run_id=s.run_id AND st.stage_id=s.stage_id "
                "LEFT JOIN platform_run_input_pins p ON p.run_id=a.run_id AND p.scope_key=a.scope_key "
                "LEFT JOIN platform_executions e ON e.job_id=l.job_id AND e.attempt=l.attempt "
                "AND e.fencing_token=l.fencing_token AND e.scope_key=l.scope_key AND e.owner_subject=%s "
                "AND NOT EXISTS (SELECT 1 FROM platform_executions x WHERE x.job_id=e.job_id AND x.attempt=e.attempt "
                "AND x.execution_id<>e.execution_id) "
                "LEFT JOIN platform_remote_executions r ON r.attempt_id=a.attempt_id AND r.scope_key=a.scope_key "
                "WHERE l.scope_key=%s AND l.host_id=%s AND l.released_at IS NULL AND a.revoked_at IS NOT NULL "
                "AND l.lease_id>%s ORDER BY l.lease_id LIMIT 32", (scope.owner, scope.scope_key, host_id, after),
            )
        stopped: list[str] = []
        unresolved: list[str] = []
        for row in rows:
            # 完整容器身份必须唯一；缺记录或重复记录均不能推断未启动。
            if row["execution_id"] is not None:
                confirmed = self._recover(scope, row)
            elif (row.get("remote_execution_id") is None
                  and row.get("stage_kind") == "simulation"
                  and row.get("remote_provider") in (1, True)):
                confirmed = self._confirm_pre_execution_provider_stopped(scope, row)
            else:
                confirmed = False
            target = stopped if confirmed else unresolved
            target.append(row["lease_id"])
        cursor = rows[-1]["lease_id"] if len(rows) == 32 else ""
        return RecoveryBatch(cursor, tuple(stopped), tuple(unresolved))

    def _confirm_pre_execution_provider_stopped(
        self, scope: ResourceScope, row: dict[str, Any]
    ) -> bool:
        """Release only a remote-provider lease whose durable submit marker is absent.

        RemoteExecutionService writes ``platform_remote_executions`` before making
        the HTTP request. With a pinned remote simulation provider, a revoked
        attempt, no live worker session, and no remote/local execution marker, the
        runner was never called. Locking the attempt and resource lease makes this
        proof mutually exclusive with a late remote submit.
        """
        attempt_id = row.get("attempt_id")
        if not attempt_id:
            return False
        with self._db.transaction() as conn:
            attempt = self._db.fetch_one(
                conn,
                "SELECT run_id,job_id,scope_key,session_id,fencing_token,revoked_at,expires_at "
                "FROM platform_unified_attempt_leases WHERE attempt_id=%s FOR UPDATE",
                (attempt_id,),
            )
            if (attempt is None or attempt["run_id"] != row["run_id"]
                    or attempt["job_id"] != row["job_id"]
                    or attempt["scope_key"] != scope.scope_key
                    or int(attempt["fencing_token"]) != int(row["fencing_token"])
                    or attempt["revoked_at"] is None):
                return False
            live_session = self._db.fetch_one(
                conn,
                "SELECT session_id FROM platform_unified_worker_sessions "
                "WHERE scope_key=%s AND session_id=%s AND expires_at>UTC_TIMESTAMP(6)",
                (scope.scope_key, attempt["session_id"]),
            )
            if live_session is not None:
                return False
            pin = self._db.fetch_one(
                conn,
                "SELECT JSON_CONTAINS(JSON_EXTRACT(payload_json,'$.plan_pin.providers'),"
                "JSON_OBJECT('stage','simulation','backend','provider')) AS remote_provider "
                "FROM platform_run_input_pins WHERE run_id=%s AND scope_key=%s FOR UPDATE",
                (row["run_id"], scope.scope_key),
            )
            if pin is None or pin["remote_provider"] not in (1, True):
                return False
            local_execution = self._db.fetch_one(
                conn,
                "SELECT execution_id FROM platform_executions WHERE job_id=%s AND attempt=%s "
                "AND fencing_token=%s AND scope_key=%s LIMIT 1",
                (row["job_id"], row["attempt"], row["fencing_token"], scope.scope_key),
            )
            remote_execution = self._db.fetch_one(
                conn,
                "SELECT execution_id FROM platform_remote_executions "
                "WHERE attempt_id=%s AND scope_key=%s LIMIT 1",
                (attempt_id, scope.scope_key),
            )
            if local_execution is not None or remote_execution is not None:
                return False
            lease = self._db.fetch_one(
                conn,
                "SELECT released_at FROM platform_resource_leases WHERE lease_id=%s "
                "AND scope_key=%s AND job_id=%s AND fencing_token=%s FOR UPDATE",
                (row["lease_id"], scope.scope_key, row["job_id"], row["fencing_token"]),
            )
            if lease is None or lease["released_at"] is not None:
                return False
            return self._db.execute(
                conn,
                "UPDATE platform_resource_leases SET released_at=UTC_TIMESTAMP(6),"
                "released_by='unified_pre_execution_recovery' WHERE lease_id=%s AND released_at IS NULL",
                (row["lease_id"],),
            ) == 1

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
        log_ref = None
        if self._log_root is not None:
            try:
                sink = self._log_root / 'recovery' / f'{uuid4().hex}.log'
                sink.parent.mkdir(parents=True, exist_ok=True)
                ref = ContainerRef(container_id=observed.container_id, name=observed.name,
                                   image=observed.image_id, labels=observed.labels)
                result = self._controller.capture_logs(ref, sink=sink)
                if not result.timed_out and result.exit_code == 0 and sink.is_file():
                    log_ref = sink.relative_to(self._log_root).as_posix()
            except (ChipDesignError, OSError):
                logger.warning('恢复日志采集失败，保留实例', extra={'job_id': row['job_id']})
        return self._confirm_stopped(scope, row, observed, log_ref)

    def _confirm_stopped(self, scope: ResourceScope, row: dict[str, Any], observed: ContainerInspection,
                         log_ref: str | None = None) -> bool:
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
            if log_ref:
                self._db.execute(
                    conn, 'UPDATE platform_executions SET log_ref=%s WHERE execution_id=%s AND log_ref IS NULL',
                    (log_ref, row['execution_id']),
                )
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
