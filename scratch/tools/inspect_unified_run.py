"""Read-only status inspector for a run in the active isolated scratch database."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.persistence.db_profiles import DatabaseProfile
from app.persistence.platform_db import PlatformDatabase, PlatformSettings


def main() -> int:
    pid = int(sys.argv[1])
    run_id = sys.argv[2]
    raw = open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
    for item in raw:
        if b"=" in item:
            key, value = item.split(b"=", 1)
            os.environ[key.decode()] = value.decode()
    instance_path = ROOT / "scratch" / "unified-live-b3e9e489df33" / "instance.json"
    instance = json.loads(instance_path.read_text(encoding="utf-8"))
    env_output = subprocess.run(
        ["docker", "inspect", "--type", "container", "--format",
         "{{range .Config.Env}}{{println .}}{{end}}", instance["containers"]["mysql"]],
        capture_output=True, text=True, check=True,
    ).stdout
    root_password = next(
        (line.split("=", 1)[1] for line in env_output.splitlines()
         if line.startswith("MYSQL_ROOT_PASSWORD=")),
        None,
    )
    if not root_password:
        raise RuntimeError("isolated MySQL credentials are unavailable")
    settings = PlatformSettings(
        host="127.0.0.1", port=int(instance["mysql_port"]), user="root",
        password=root_password, database=instance["schema"], profile=DatabaseProfile.SCRATCH,
    )
    db = PlatformDatabase(settings)
    with db.connection() as conn:
        run = db.fetch_one(
            conn,
            "SELECT run_id,scope_key,state,requested_resources_json,approved_resources_json,"
            "created_at,finished_at FROM platform_unified_runs WHERE run_id=%s",
            (run_id,),
        )
        stages = db.fetch_all(
            conn,
            "SELECT stage_id,stage_kind,state,reason FROM platform_unified_stages WHERE run_id=%s "
            "ORDER BY position",
            (run_id,),
        )
        attempts = db.fetch_all(
            conn,
            "SELECT attempt_id,job_id,fencing_token,session_id,expires_at,deadline_at,revoked_at "
            "FROM platform_unified_attempt_leases WHERE run_id=%s ORDER BY expires_at DESC",
            (run_id,),
        )
        jobs = db.fetch_all(
            conn,
            "SELECT a.attempt_id,a.job_id,a.attempt,a.state,a.outcome,a.reason "
            "FROM platform_unified_stage_jobs j JOIN platform_attempts a ON a.job_id=j.job_id "
            "WHERE j.run_id=%s ORDER BY a.attempt",
            (run_id,),
        )
        resources = db.fetch_all(
            conn,
            "SELECT l.job_id,l.attempt,l.cpus,l.memory_mib,l.released_at "
            "FROM platform_unified_stage_jobs j JOIN platform_resource_leases l ON l.job_id=j.job_id "
            "WHERE j.run_id=%s ORDER BY l.acquired_at DESC",
            (run_id,),
        )
        remote = db.fetch_all(
            conn,
            "SELECT execution_id,stage_id,attempt_id,provider_version_id,transport,state,remote_job_id,"
            "submitted_at,finished_at FROM platform_remote_executions WHERE run_id=%s ORDER BY submitted_at",
            (run_id,),
        )
        pending_jobs = db.fetch_all(
            conn,
            "SELECT j.job_id,j.base_run_id,j.state,j.outcome,j.reason,j.requested_cpus,"
            "j.requested_memory_mib,j.approved_cpus,j.approved_memory_mib,j.attempt,j.worker_id,"
            "j.host_id,j.queued_at FROM platform_jobs j WHERE j.scope_key=%s "
            "AND j.state IN ('QUEUED','RUNNING') ORDER BY j.queued_at",
            ("local/default/dev",),
        )
        active_resources = db.fetch_all(
            conn,
            "SELECT lease_id,job_id,attempt,cpus,memory_mib,host_id,acquired_at "
            "FROM platform_resource_leases WHERE released_at IS NULL ORDER BY acquired_at",
        )
        worker_sessions = db.fetch_all(
            conn,
            "SELECT worker_id,host_id,session_id,expires_at FROM platform_unified_worker_sessions "
            "WHERE scope_key=%s",
            ("local/default/dev",),
        )
        scheduler_leases = db.fetch_all(
            conn, "SELECT lease_name,holder,fencing_token,expires_at FROM platform_scheduler_leases",
        )
        worker_leases = db.fetch_all(
            conn,
            "SELECT worker_id,host_id,state,capacity_cpus,capacity_memory_mib,expires_at,last_job_id "
            "FROM platform_worker_leases",
        )
        host_capacities = db.fetch_all(
            conn,
            "SELECT host_id,capacity_cpus,capacity_memory_mib,reserved_cpus,reserved_memory_mib "
            "FROM platform_hosts",
        )
        quotas = db.fetch_all(
            conn,
            "SELECT quota_key,kind,max_concurrent,max_cpus,max_memory_mib FROM platform_quotas",
        )
    print(json.dumps({"run": run, "stages": stages, "attempts": attempts,
                      "jobs": jobs, "resources": resources, "remote_executions": remote,
                      "pending_jobs": pending_jobs, "active_resources": active_resources,
                      "worker_sessions": worker_sessions, "scheduler_leases": scheduler_leases,
                      "worker_leases": worker_leases, "host_capacities": host_capacities,
                      "quotas": quotas},
                     default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
