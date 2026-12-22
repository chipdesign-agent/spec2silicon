"""Resume verified publication for an already-finished HTTP CLI Attempt."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.design.binding import BindingStore, RunBindingService
from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
from app.persistence.db_profiles import DatabaseProfile
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.registry.store import RegistryStore
from app.runtime.env import load_env_file
from app.scheduling.leases import ResourceLeaseStore, WorkerLeaseStore
from app.scheduling.models import AttemptRecord, ClaimResult, aware
from app.scheduling.queue import JobQueue
from app.scheduling.stage_scheduler import StageScheduler
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.scheduling.unified_publication import remote_simulation_attempt_identity
from app.scheduling.unified_sessions import WorkerSession, WorkerSessionStore
from app.scheduling.unified_simulation import ManagedEDARuntime
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings
from app.storage.unified_artifacts import StagedArtifact, UnifiedArtifactBytes
from app.verification.execution_models import ExecutionState
from app.verification.execution_service import RemoteExecutionService
from app.verification.execution_store import RemoteExecutionStore
from app.verification.provider_service import EdaProviderService
from app.verification.provider_store import EdaProviderStore
from app.protocols.store import ProtocolStore
from app.sandbox.models import ContainerState
from app.scheduling.models import JobOutcome, JobState
from app.workflow.unified.manifest import RunManifestStore

RUN_ID = "0367f10f51b5443b9507e5680b3fc030"
EXPECTED_TESTS = 2
REMOTE_JOB = "cli-344e10d4208a430181a005fffd017157"
WORKER_ID = "worker-b3e9e489df33"


def _container_env(name: str) -> dict[str, str]:
    raw = subprocess.run(
        ["docker", "inspect", "--type", "container", "--format",
         "{{range .Config.Env}}{{println .}}{{end}}", name],
        capture_output=True, text=True, check=True,
    ).stdout
    return dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)


def main() -> int:
    instance = json.loads((ROOT / "scratch/unified-live-b3e9e489df33/instance.json")
                          .read_text(encoding="utf-8"))
    mysql_env = _container_env(instance["containers"]["mysql"])
    minio_env = _container_env(instance["containers"]["minio"])
    db = PlatformDatabase(PlatformSettings(
        host="127.0.0.1", port=int(instance["mysql_port"]), user="root",
        password=mysql_env["MYSQL_ROOT_PASSWORD"], database=instance["schema"],
        profile=DatabaseProfile.SCRATCH,
    ))
    scope = ResourceScope.workspace_scope("local", "default", "dev", "user:local-admin")
    with db.connection() as conn:
        run = db.fetch_one(conn,
                           "SELECT state FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s",
                           (RUN_ID, scope.scope_key))
        link = db.fetch_one(
            conn, "SELECT j.job_id,j.attempt,j.fencing_token,j.worker_id,j.host_id,j.state "
            "FROM platform_unified_stage_jobs s JOIN platform_jobs j ON j.job_id=s.job_id "
            "WHERE s.run_id=%s", (RUN_ID,),
        )
        attempt_row = db.fetch_one(
            conn, "SELECT attempt_id,job_id,attempt,fencing_token,worker_id,host_id,state,outcome,reason,"
            "started_at,finished_at FROM platform_attempts WHERE job_id=%s ORDER BY attempt DESC LIMIT 1",
            (link["job_id"],) if link else ("",),
        )
        remote_row = db.fetch_one(
            conn, "SELECT execution_id,state,remote_job_id,result_digest,attempt_id,provider_version_id "
            "FROM platform_remote_executions WHERE run_id=%s LIMIT 1", (RUN_ID,),
        )
        staged_row = db.fetch_one(
            conn, "SELECT * FROM platform_unified_staged_artifacts WHERE attempt_id=%s AND name='results'",
            (attempt_row["attempt_id"],) if attempt_row else ("",),
        )
        receipt_row = None if remote_row is None else db.fetch_one(
            conn, "SELECT seq FROM platform_execution_receipts WHERE execution_id=%s AND kind='collect' "
            "ORDER BY seq DESC LIMIT 1", (remote_row["execution_id"],),
        )
    if (run is None or run["state"] != "RUNNING" or link is None or link["state"] != "RUNNING"
            or attempt_row is None or remote_row is None or remote_row["state"] != ExecutionState.SUCCEEDED.value
            or remote_row["remote_job_id"] != REMOTE_JOB or staged_row is None or receipt_row is None):
        raise RuntimeError("The existing Attempt is not in the verified, recoverable publication state")

    runner_dir = ROOT / "scratch/http-cli-runner/jobs" / REMOTE_JOB
    state = json.loads((runner_dir / "state.json").read_text(encoding="utf-8"))
    if state.get("state") != "succeeded" or state.get("tests") != EXPECTED_TESTS or state.get("failures") != 0:
        raise RuntimeError("The HTTP CLI Runner job is not a real successful Cocotb execution")

    env = os.environ
    load_env_file(ROOT / ".env", env=env, override=False)
    env.update({
        "CDA_MYSQL_PROFILE": "scratch", "CDA_MYSQL_TABLE": "artifacts",
        "CDA_MYSQL_SCRATCH_HOST": "127.0.0.1",
        "CDA_MYSQL_SCRATCH_PORT": str(instance["mysql_port"]),
        "CDA_MYSQL_SCRATCH_USER": "root",
        "CDA_MYSQL_SCRATCH_PASSWORD": mysql_env["MYSQL_ROOT_PASSWORD"],
        "CDA_MYSQL_SCRATCH_DATABASE": instance["schema"],
        "CDA_MINIO_ENDPOINT": instance["minio_endpoint"],
        "CDA_MINIO_ACCESS_KEY": minio_env["MINIO_ROOT_USER"],
        "CDA_MINIO_SECRET_KEY": minio_env["MINIO_ROOT_PASSWORD"],
        "CDA_MINIO_BUCKET": instance["bucket"], "CDA_MINIO_SECURE": "0",
        "CDA_STORAGE_BACKEND": "minio+mysql",
        "CHIPDESIGN_ARTIFACTS_DIR": str(ROOT / "scratch/unified-live-b3e9e489df33/artifacts"),
    })
    index = MySQLArtifactIndex(MySQLSettings(
        host="127.0.0.1", port=int(instance["mysql_port"]), user="root",
        password=mysql_env["MYSQL_ROOT_PASSWORD"], database=instance["schema"],
        table="artifacts", profile=DatabaseProfile.SCRATCH,
    ))
    backend = MinioArtifactBackend(MinioSettings(
        instance["minio_endpoint"], minio_env["MINIO_ROOT_USER"], minio_env["MINIO_ROOT_PASSWORD"],
        bucket=instance["bucket"], profile=DatabaseProfile.SCRATCH,
    ))
    artifacts = ArtifactStore(ROOT / "scratch/unified-live-b3e9e489df33/artifacts/cache",
                              index=index, backend=backend)
    objects = UnifiedArtifactBytes(artifacts)
    ledger = RevisionLedgerStore(db)
    stages = StageScheduler(db, bindings=RunBindingService(
        designs=RevisionLedgerService(ledger, artifacts), bindings=BindingStore(db),
    ), objects=objects)
    sessions = WorkerSessionStore(db)
    attempts = UnifiedAttemptStore(db, sessions=sessions)
    remote = RemoteExecutionService(
        store=RemoteExecutionStore(db),
        providers=EdaProviderService(
            EdaProviderStore(db), protocols=ProtocolStore(db), registry=RegistryStore(db),
        ),
    )
    runtime = ManagedEDARuntime(db, managed=None, stages=stages, objects=objects, remote=remote)

    job = JobQueue(db).get(link["job_id"], scope=scope)
    worker = next((item for item in WorkerLeaseStore(db).active() if item.worker_id == WORKER_ID), None)
    lease = next((item for item in ResourceLeaseStore(db).active_for_host(instance["host_id"])
                  if item.job_id == link["job_id"]), None)
    if job is None or worker is None or lease is None:
        raise RuntimeError("Current Job, Worker, or scheduler resource lease is missing")
    attempt = AttemptRecord.model_validate(dict(
        attempt_row, started_at=aware(attempt_row["started_at"]),
        finished_at=None if attempt_row["finished_at"] is None else aware(attempt_row["finished_at"]),
    ))
    claim = ClaimResult(job=job, attempt=attempt, worker=worker, lease=lease)
    session_id = None
    with db.connection() as conn:
        session_row = db.fetch_one(
            conn, "SELECT session_id FROM platform_unified_attempt_leases "
            "WHERE run_id=%s AND attempt_id=%s", (RUN_ID, attempt.attempt_id),
        )
        if session_row is not None:
            session_id = session_row["session_id"]
    if not session_id:
        raise RuntimeError("Current Attempt worker session is missing")
    session = WorkerSession(scope=scope, worker_id=worker.worker_id, host_id=worker.host_id,
                            session_id=str(session_id))
    verified = stages.prepare_inputs(run_id=RUN_ID, job=job)

    def ensure_current() -> None:
        with db.transaction() as conn:
            attempts.require_authority_in_transaction(
                conn, session=session, run_id=RUN_ID, claim=claim,
            )

    result = runtime(claim, verified, session=session, ensure_current=ensure_current)
    if result.outcome is not JobOutcome.PASSED or result.stop_confirmed_by is None:
        raise RuntimeError(f"Recovered publication did not pass: {result.outcome.value}/{result.reason}")
    manifest = RunManifestStore(db, objects=objects)
    if not manifest.finalize(scope=scope, run_id=RUN_ID):
        raise RuntimeError("Published stage evidence did not produce the Run manifest")
    with db.connection() as conn:
        final = db.fetch_one(conn, "SELECT state FROM platform_unified_runs WHERE run_id=%s", (RUN_ID,))
        published = db.fetch_one(
            conn, "SELECT attempt_id,remote_execution_id FROM platform_unified_stage_publications "
            "WHERE run_id=%s AND stage_id='simulation'", (RUN_ID,),
        )
    if final is None or final["state"] != "PASSED" or published is None:
        raise RuntimeError("Final Run publication is incomplete")
    print(json.dumps({
        "run_id": RUN_ID, "state": final["state"], "job_outcome": result.outcome.value,
        "remote_job_id": REMOTE_JOB, "tests": EXPECTED_TESTS, "failures": 0,
        "published_attempt_id": published["attempt_id"],
        "remote_execution_id": published["remote_execution_id"], "manifest_published": True,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
