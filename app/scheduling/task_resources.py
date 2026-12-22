"""Workspace-scoped scheduler resource accounting."""
from datetime import UTC, datetime
import json
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope


class TaskResourceUsage(BaseModel):
    concurrent: int
    cpus: int
    memory_mib: int


class TaskResourceHost(BaseModel):
    host_id: str
    capacity_cpus: int
    capacity_memory_mib: int
    workspace_allocated: TaskResourceUsage


class TaskRuntimeSample(BaseModel):
    execution_id: str
    stage: str
    sampled_at: datetime
    cpu_percent: float | None = None
    memory_used_mib: int | None = None
    memory_limit_mib: int | None = None
    run_id: str | None = None
    origin: Literal["orfs", "managed"] | None = None
    risk: Literal["normal", "watch", "warning", "high", "critical"] | None = None
    seconds_to_limit: int | None = None
    remaining_s: int | None = None
    memory_peak_mib: int | None = None
    available_mib: int | None = None
    reserve_mib: int | None = None
    swap_mib: int | None = None
    pressure_pct: float | None = None
    limit_hits: int | None = None
    oom_kills: int | None = None
    cause: Literal["oom", "timeout", "interrupted", "host_memory_low"] | None = None


class TaskResourceStatus(BaseModel):
    source: str = "scheduler_leases"
    observed_at: datetime
    workspace_allocated: TaskResourceUsage
    hosts: list[TaskResourceHost]
    live_worker_sessions: int = 0
    runtime_samples: list[TaskRuntimeSample]
    recent_issues: list[TaskRuntimeSample] = Field(default_factory=list)
    runtime_metrics_available: bool = False


class TaskResourceService:
    """Report registered capacity and leases, never infer runtime utilization."""

    def __init__(self, database: PlatformDatabase) -> None:
        self.db = database
        database.ensure_schema()

    def status(self, scope: ResourceScope) -> TaskResourceStatus:
        with self.db.connection() as conn:
            rows = self.db.fetch_all(
                conn, "SELECT l.host_id, COUNT(*) AS concurrent, COALESCE(SUM(l.cpus),0) AS cpus, "
                "COALESCE(SUM(l.memory_mib),0) AS memory_mib, h.capacity_cpus, h.capacity_memory_mib, "
                "h.reserved_cpus, h.reserved_memory_mib FROM platform_resource_leases l "
                "LEFT JOIN platform_hosts h ON h.host_id=l.host_id "
                "WHERE l.scope_key=%s AND l.released_at IS NULL "
                "GROUP BY l.host_id,h.capacity_cpus,h.capacity_memory_mib,h.reserved_cpus,h.reserved_memory_mib",
                (scope.scope_key,),
            )
            samples = self.db.fetch_all(
                conn, """
                WITH ws AS (SELECT %s AS scope_key),
                observations AS (
                    SELECT v.run_id,v.payload_json,v.created_at,v.event_id
                    FROM platform_run_events v JOIN ws ON v.scope_key=ws.scope_key
                    WHERE v.kind='resource_sample' AND v.created_at>=UTC_TIMESTAMP(6)-INTERVAL 30 SECOND
                    ORDER BY v.event_id DESC LIMIT 500
                ), issues AS (
                    SELECT v.run_id,v.payload_json,v.created_at,v.event_id
                    FROM platform_run_events v JOIN ws ON v.scope_key=ws.scope_key
                    WHERE v.kind='resource_issue' AND v.created_at>=UTC_TIMESTAMP(6)-INTERVAL 1 DAY
                    ORDER BY v.event_id DESC LIMIT 50
                )
                SELECT e.execution_id,e.stage,m.sampled_at,m.cpu_percent,m.memory_used_mib,m.memory_limit_mib,
                       NULL AS run_id,NULL AS payload_json,0 AS event_id
                FROM platform_executions e JOIN ws ON e.scope_key=ws.scope_key
                JOIN platform_metrics_samples m ON m.sample_id=(
                    SELECT s.sample_id FROM platform_metrics_samples s WHERE s.execution_id=e.execution_id
                    ORDER BY s.sampled_at DESC,s.sample_id DESC LIMIT 1)
                WHERE e.state='running' AND e.finished_at IS NULL AND m.sampled_at>=UTC_TIMESTAMP(6)-INTERVAL 30 SECOND
                UNION ALL
                SELECT NULL,NULL,created_at,NULL,NULL,NULL,run_id,payload_json,event_id FROM observations
                UNION ALL
                SELECT NULL,NULL,created_at,NULL,NULL,NULL,run_id,payload_json,event_id FROM issues
                ORDER BY event_id DESC,sampled_at DESC
                """, (scope.scope_key,),
            )
            sessions = self.db.fetch_one(
                conn, "SELECT COUNT(*) AS total FROM platform_unified_worker_sessions s "
                "JOIN platform_worker_leases w ON s.worker_id=w.worker_id AND s.host_id=w.host_id "
                "WHERE s.scope_key=%s AND s.expires_at>UTC_TIMESTAMP(6) "
                "AND w.state='ACTIVE' AND w.expires_at>UTC_TIMESTAMP(6)",
                (scope.scope_key,),
            )
        hosts = []
        totals = dict(concurrent=0, cpus=0, memory_mib=0)
        for row in rows:
            usage = TaskResourceUsage(**{k: int(row[k]) for k in totals})
            for key in totals:
                totals[key] += getattr(usage, key)
            if row["capacity_cpus"] is not None:
                hosts.append(TaskResourceHost(host_id=row["host_id"],
                    capacity_cpus=max(1, int(row["capacity_cpus"]) - int(row["reserved_cpus"])),
                    capacity_memory_mib=max(512, int(row["capacity_memory_mib"]) - int(row["reserved_memory_mib"])),
                    workspace_allocated=usage))
        observed: list[TaskRuntimeSample] = []
        issues: list[TaskRuntimeSample] = []
        seen: set[str] = set()
        for row in samples:
            try:
                data = json.loads(row["payload_json"]) if row.get("payload_json") else row
                if not isinstance(data, dict):
                    continue
                sample = TaskRuntimeSample.model_validate({
                    **data, "run_id": row.get("run_id"), "sampled_at": row["sampled_at"].replace(tzinfo=UTC),
                })
            except (ValidationError, ValueError, TypeError):
                continue
            if sample.execution_id in seen:
                continue
            seen.add(sample.execution_id)
            if sample.cause:
                issues.append(sample)
            elif not data.get("finished"):
                observed.append(sample)
        return TaskResourceStatus(observed_at=datetime.now(UTC), workspace_allocated=TaskResourceUsage(**totals),
                                  live_worker_sessions=int(sessions["total"]) if sessions else 0,
                                  hosts=hosts, runtime_samples=observed[:50], recent_issues=issues,
                                  runtime_metrics_available=bool(observed))
