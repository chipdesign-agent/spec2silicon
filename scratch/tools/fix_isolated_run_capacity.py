"""Safely cancel an unstarted duplicate and align isolated host capacity with the worker."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.persistence.db_profiles import DatabaseProfile
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.scheduling.quota import QuotaStore
from app.security.scope import ResourceScope
from app.workflow.unified.orchestrator import Orchestrator


def main() -> int:
    instance = json.loads((ROOT / "scratch/unified-live-b3e9e489df33/instance.json")
                          .read_text(encoding="utf-8"))
    env_output = subprocess.run(
        ["docker", "inspect", "--type", "container", "--format",
         "{{range .Config.Env}}{{println .}}{{end}}", instance["containers"]["mysql"]],
        capture_output=True, text=True, check=True,
    ).stdout
    password = next((line.split("=", 1)[1] for line in env_output.splitlines()
                     if line.startswith("MYSQL_ROOT_PASSWORD=")), None)
    if not password:
        raise RuntimeError("isolated MySQL credentials are unavailable")
    db = PlatformDatabase(PlatformSettings(
        host="127.0.0.1", port=int(instance["mysql_port"]), user="root",
        password=password, database=instance["schema"], profile=DatabaseProfile.SCRATCH,
    ))
    scope = ResourceScope.workspace_scope("local", "default", "dev", "user:local-admin")
    earlier_run = "7566d044325947eea4a967fbaca914e7"
    with db.connection() as conn:
        run = db.fetch_one(
            conn, "SELECT state FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s",
            (earlier_run, scope.scope_key),
        )
        remote = db.fetch_one(
            conn, "SELECT execution_id FROM platform_remote_executions WHERE run_id=%s LIMIT 1",
            (earlier_run,),
        )
        lease = db.fetch_one(
            conn, "SELECT lease_id FROM platform_resource_leases l JOIN platform_unified_stage_jobs j "
            "ON j.job_id=l.job_id WHERE j.run_id=%s AND l.released_at IS NULL LIMIT 1",
            (earlier_run,),
        )
        worker = db.fetch_one(
            conn, "SELECT capacity_cpus,capacity_memory_mib FROM platform_worker_leases "
            "WHERE host_id=%s AND state='ACTIVE' ORDER BY expires_at DESC LIMIT 1",
            (instance["host_id"],),
        )
    if run is None or str(run["state"]) != "QUEUED" or remote is not None or lease is not None:
        raise RuntimeError("Earlier Run is not safely cancelable as an unstarted queued duplicate")
    if worker is None:
        raise RuntimeError("Current isolated Worker capacity is unavailable")
    canceled = Orchestrator(db).request_cancellation(scope=scope, run_id=earlier_run)
    if canceled.state.value != "CANCELED":
        raise RuntimeError(f"Earlier queued Run did not cancel cleanly: {canceled.state.value}")
    cpu = int(worker["capacity_cpus"])
    memory = int(worker["capacity_memory_mib"])
    QuotaStore(db).register_host(
        instance["host_id"], capacity_cpus=cpu, capacity_memory_mib=memory,
        reserved_cpus=0, reserved_memory_mib=0,
    )
    with db.connection() as conn:
        host = db.fetch_one(
            conn,
            "SELECT capacity_cpus,capacity_memory_mib,reserved_cpus,reserved_memory_mib "
            "FROM platform_hosts WHERE host_id=%s",
            (instance["host_id"],),
        )
        capacity = db.fetch_one(
            conn,
            "SELECT capacity_cpus-reserved_cpus AS cpus,"
            "capacity_memory_mib-reserved_memory_mib AS memory_mib "
            "FROM platform_hosts WHERE host_id=%s",
            (instance["host_id"],),
        )
    print(json.dumps({"canceled_unstarted_run": earlier_run,
                      "host": host, "available_capacity": capacity}, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
