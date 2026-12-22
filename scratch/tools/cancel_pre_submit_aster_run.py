"""Cancel an Aster Run proven to have failed before remote submission."""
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
from app.scheduling.leases import ResourceLeaseStore
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.scheduling.unified_sessions import WorkerSessionStore
from app.security.scope import ResourceScope
from app.workflow.unified.models import RunState
from app.workflow.unified.orchestrator import Orchestrator

RUN_ID = "8decb84c1ba2470e9fb95f458a27a3e4"
DESIGN_ID = "448e4bc4563f4c6d82ee497fa9ef75cf"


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
        host="127.0.0.1", port=int(instance["mysql_port"]), user="root", password=password,
        database=instance["schema"], profile=DatabaseProfile.SCRATCH,
    ))
    scope = ResourceScope.workspace_scope("local", "default", "dev", "user:local-admin")
    with db.connection() as conn:
        run = db.fetch_one(conn,
                           "SELECT state FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s",
                           (RUN_ID, scope.scope_key))
        attempt = db.fetch_one(
            conn,
            "SELECT l.job_id,l.attempt_id,l.fencing_token,l.session_id,a.attempt,j.state AS job_state "
            "FROM platform_unified_attempt_leases l JOIN platform_unified_stage_jobs s "
            "ON s.job_id=l.job_id JOIN platform_jobs j ON j.job_id=l.job_id "
            "JOIN platform_attempts a ON a.attempt_id=l.attempt_id AND a.job_id=l.job_id "
            "AND a.fencing_token=l.fencing_token "
            "WHERE s.run_id=%s AND l.run_id=%s ORDER BY l.expires_at DESC LIMIT 1",
            (RUN_ID, RUN_ID),
        )
        remote = db.fetch_one(conn,
                              "SELECT execution_id FROM platform_remote_executions "
                              "WHERE run_id=%s LIMIT 1", (RUN_ID,))
    if run is None or attempt is None or remote is not None:
        raise RuntimeError("Run is missing its active attempt or already has a remote execution")
    if RunState(run["state"]) not in {RunState.RUNNING, RunState.CANCELING}:
        raise RuntimeError(f"Run is no longer active: {run['state']}")
    error_log = ROOT / "scratch/unified-live-b3e9e489df33/worker-errors.log"
    log_text = error_log.read_text(encoding="utf-8", errors="replace") if error_log.exists() else ""
    if "SubmitIdentity" not in log_text or DESIGN_ID not in log_text:
        raise RuntimeError("Cannot prove the worker stopped before the remote submission boundary")
    job_dirs = ROOT / "scratch/http-cli-runner/jobs"
    if job_dirs.exists() and any(job_dirs.iterdir()):
        raise RuntimeError("HTTP CLI Runner has job records; refusing to release the active lease")

    lease_store = ResourceLeaseStore(db)
    active = next((lease for lease in lease_store.active_for_host(instance["host_id"])
                   if lease.job_id == attempt["job_id"]
                   and lease.attempt == int(attempt["attempt"])
                   and lease.fencing_token == int(attempt["fencing_token"])), None)
    if active is None:
        raise RuntimeError("The matching active resource lease was not found")

    orchestrator = Orchestrator(db)
    canceled = orchestrator.request_cancellation(scope=scope, run_id=RUN_ID)
    if canceled.state not in {RunState.CANCELING, RunState.CANCELED}:
        raise RuntimeError(f"Unexpected cancellation state: {canceled.state.value}")
    released = lease_store.confirm_stopped(
        attempt["job_id"], attempt=int(attempt["attempt"]),
        fencing_token=int(attempt["fencing_token"]),
        confirmed_by="pre_submit_error",
    )
    if not released:
        raise RuntimeError("Could not release the exact fenced resource lease")
    final = UnifiedAttemptStore(db, sessions=WorkerSessionStore(db)).reconcile(
        scope=scope, run_id=RUN_ID,
    )
    if final.state is not RunState.CANCELED:
        raise RuntimeError(f"Run did not reach CANCELED: {final.state.value}")
    print(json.dumps({"run_id": RUN_ID, "state": final.state.value,
                      "job_id": attempt["job_id"], "attempt_id": attempt["attempt_id"],
                      "remote_execution_created": False, "resource_lease_released": released},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
