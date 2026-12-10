"""旧 v2 退役阶段 0：隔离验证统一 API→Worker→真实 results.xml。"""
from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import pymysql
import uvicorn

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v3.app import create_v3_app
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import CONTEXT_ATTR
from app.design.models import DesignDraftBody
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
from app.persistence.db_profiles import DatabaseProfile
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.space_store import SpaceAdminStore
from app.persistence.unified_backfill import prepare_unified_inventory
from app.persistence.unified_backup import backup
from app.runtime.process import ProcessExecutor
from app.sandbox.controller import HostSandboxController
from app.scheduling.quota import QuotaStore
from app.scheduling.serve import build_unified_worker
from app.security.authorization import WorkspaceVisibility
from app.security.identity import PrincipalKind
from app.security.oidc import MemoryLoginAttemptStore, OidcClient, OidcSettings
from app.security.scope import Role
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.storage.factory import MINIO_MYSQL, StorageSettings
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings
from app.tools.eda.results_xml import assess_results_bytes

TERMINAL_STATES = {"PASSED", "FAILED", "BLOCKED", "CANCELED", "TIMEOUT", "OOM", "INTERRUPTED"}


def _docker(*argv: str, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(
        ["docker", *argv],
        cwd="/",
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"docker {argv[0]} 失败（退出码 {completed.returncode}）：{completed.stderr.strip()}")
    return completed.stdout.strip()


def _stop_and_remove(name: str) -> None:
    for argv in (("stop", name), ("rm", "-f", "-v", name)):
        try:
            _docker(*argv)
        except RuntimeError:
            continue


def _wait(check, timeout: float = 180.0) -> None:
    deadline = time.monotonic() + timeout
    last: BaseException | None = None
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (pymysql.MySQLError, httpx.HTTPError, RuntimeError) as exc:
            last = exc
        time.sleep(0.5)
    raise TimeoutError("隔离依赖未在限定时间内就绪") from last


def _checked(response: httpx.Response, expected: int | tuple[int, ...] = 200):
    allowed = (expected,) if isinstance(expected, int) else expected
    assert response.status_code in allowed, (response.status_code, response.text)
    return response.json()


def _session_headers(session) -> dict[str, str]:
    return {
        "Cookie": f"cda_session={session.token}; cda_csrf={session.csrf_token}",
        "X-CSRF-Token": session.csrf_token,
    }


@contextmanager
def _api_loopback(app):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(
            app, log_level="warning", ws="none", proxy_headers=False, timeout_graceful_shutdown=3,
        ))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline, "隔离 API 未开始监听"
                time.sleep(0.02)
            yield origin
        finally:
            server.should_exit = True
            thread.join(10)
            assert not thread.is_alive(), "隔离 API 未退出"


def _draft_body(design_id: str, source: str) -> DesignDraftBody:
    return DesignDraftBody.model_validate({
        "schema": 3,
        "design_id": design_id,
        "top_module": "fifo",
        "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": source}],
        "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "design_configuration": {"verification_package": "legacy"},
    })


def _write_json(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _rows(db: PlatformDatabase, sql: str, params: tuple[object, ...] = ()) -> list[dict]:
    with db.connection() as conn:
        return list(db.fetch_all(conn, sql, params))


def main() -> None:
    suffix = uuid4().hex[:12]
    evidence = ROOT / "scratch" / f"v2-retirement-phase0-runtime-{suffix}"
    evidence.mkdir(mode=0o700)
    work = Path("/tmp") / f"v2-retirement-phase0-runtime-{suffix}"
    work.mkdir(mode=0o700)
    schema, bucket = f"cda_unified_scratch_{suffix}", f"cda-unified-scratch-{suffix}"
    mysql, minio = f"cda-v2retire-mysql-{suffix}", f"cda-v2retire-minio-{suffix}"
    password, minio_secret = secrets.token_urlsafe(30), secrets.token_urlsafe(30)
    minio_user = "scratch-" + suffix
    profile = DatabaseProfile.SCRATCH
    report_path = evidence / "verification.json"
    failure_path = evidence / "failure.json"
    infra_names = [mysql, minio]
    worker_errors: list[str] = []
    execution_name: str | None = None
    report: dict = {}

    try:
        with ExitStack() as stack:
            _docker(
                "run", "--pull=never", "--detach", "--name", mysql, "-p", "127.0.0.1::3306",
                "-e", "MYSQL_ROOT_PASSWORD", "-e", "MYSQL_ROOT_HOST=%", "-e", f"MYSQL_DATABASE={schema}",
                "mysql:8.4", env={**os.environ, "MYSQL_ROOT_PASSWORD": password},
            )
            stack.callback(_stop_and_remove, mysql)
            _docker(
                "run", "--pull=never", "--detach", "--name", minio, "-p", "127.0.0.1::9000",
                "--entrypoint", "/opt/bitnami/minio/bin/minio", "-e", "MINIO_ROOT_USER",
                "-e", "MINIO_ROOT_PASSWORD", "bitnamilegacy/minio:latest", "server",
                "/bitnami/minio/data", "--address", ":9000",
                env={**os.environ, "MINIO_ROOT_USER": minio_user, "MINIO_ROOT_PASSWORD": minio_secret},
            )
            stack.callback(_stop_and_remove, minio)

            sql_port = int(_docker("port", mysql, "3306/tcp").rsplit(":", 1)[1])
            minio_endpoint = _docker("port", minio, "9000/tcp")
            cfg = dict(host="127.0.0.1", port=sql_port, user="root", password=password, database=schema)

            def mysql_ready() -> bool:
                with pymysql.connect(**cfg, connect_timeout=1, read_timeout=2, write_timeout=2):
                    return True

            _wait(mysql_ready)
            _wait(lambda: httpx.get(f"http://{minio_endpoint}/minio/health/live", timeout=2).status_code == 200)

            db = PlatformDatabase(PlatformSettings(**cfg, profile=profile))
            index = MySQLArtifactIndex(MySQLSettings(**cfg, profile=profile))
            remote = MinioArtifactBackend(MinioSettings(
                minio_endpoint, minio_user, minio_secret, bucket, profile=profile,
            ))
            assert db.apply_schema() and index.apply_schema()
            remote.create_bucket()
            artifacts = ArtifactStore(work / "cache", index=index, backend=remote)
            before = backup(db, index, remote, work / "before")
            prepare_unified_inventory(
                db, index, remote, work / "before", before.manifest_sha256, artifacts=artifacts,
            )

            spaces = SpaceAdminStore(db)
            scope = ("v2retire", "phase0", "fifo")
            spaces.create_tenant(scope[0], "v2 retirement phase 0")
            spaces.create_project(*scope[:2], "Phase 0")
            owner_scope = spaces.create_workspace(
                *scope, "user:owner", "FIFO", visibility=WorkspaceVisibility.SHARED,
            )
            spaces.upsert_membership("user:owner", owner_scope, Role.DEVELOPER)
            host = "v2retire-phase0-host"
            QuotaStore(db).register_host(host, capacity_cpus=2, capacity_memory_mib=3072)

            controller = HostSandboxController(ProcessExecutor())
            image = controller.resolve_image("cda-eda:unified-scratch-yaml603", pull=False).image_id
            frozen_image = controller.resolve_image("cda-eda:unified-frozen-fifo-v6", pull=False).image_id
            settings = EnterpriseSettings(
                artifacts_root=work,
                storage=StorageSettings(MINIO_MYSQL, remote.settings, index.settings),
                session_ttl_s=1800,
                unified_scratch_image_id=image,
                unified_scratch_frozen_image_id=frozen_image,
                unified_scratch_advanced_image_id=image,
            )
            scoped_env = {
                "CDA_MYSQL_PROFILE": "scratch",
                "CDA_JOB_LOG_ROOT": str(work / "logs"),
                "EDA_DOCKER_DIGEST": "",
                **{f"CDA_MYSQL_SCRATCH_{key.upper()}": str(value) for key, value in cfg.items()},
            }
            frontend = "http://127.0.0.1:8001"
            oidc = OidcClient(OidcSettings(
                issuer=frontend + "/_no_idp", client_id="v2retire-phase0",
                redirect_uri=frontend + "/api/v3/auth/callback",
            ), attempts=MemoryLoginAttemptStore())
            with patch.dict(os.environ, scoped_env):
                worker = build_unified_worker(
                    workspace=scope, worker_id="v2retire-phase0-worker", host_id=host,
                    capacity_cpus=2, capacity_memory_mib=3072, image=image, settings=settings,
                )
                api = create_v3_app(
                    settings=settings, database=db, artifacts=artifacts, oidc=oidc, bind_host="127.0.0.1",
                )

            worker_stop = threading.Event()

            def run_worker() -> None:
                while not worker_stop.is_set():
                    try:
                        if worker.run_once() is None:
                            worker_stop.wait(0.3)
                    except BaseException:
                        worker_errors.append(traceback.format_exc())
                        worker_stop.wait(1.0)

            worker_thread = threading.Thread(target=run_worker, daemon=True)
            worker_thread.start()

            def stop_worker() -> None:
                worker_stop.set()
                worker.stop()
                worker_thread.join(30)
                assert not worker_thread.is_alive(), "隔离 Worker 未退出"

            stack.callback(stop_worker)
            context = getattr(api.state, CONTEXT_ATTR)
            session = context.sessions.issue(context.authz.principal("user:owner", kind=PrincipalKind.USER))
            source = (ROOT / "examples" / "fifo" / "rtl" / "fifo.sv").read_text(encoding="utf-8")

            with _api_loopback(api) as origin, httpx.Client(
                base_url=origin, headers=_session_headers(session), timeout=60.0,
            ) as client:
                health = _checked(client.get("/api/v3/health"))
                assert health["legacy_api"] is False
                base = "/api/v3/workspaces/v2retire/phase0/fifo"
                profiles = _checked(client.get(f"{base}/workflow-profiles"))
                assert any(item["workflow_id"] == "managed-simulation" and item["version"] == 1
                           for item in profiles["items"])
                design_id = _checked(client.post(f"{base}/designs", json={
                    "design_key": "fifo", "top_module": "fifo",
                }, headers=client.headers), 201)["design_id"]
                design_url = f"{base}/designs/{design_id}"
                draft = _draft_body(design_id, source).model_dump(mode="json")
                saved = _checked(client.put(
                    f"{design_url}/draft", json=draft,
                    headers={**client.headers, "If-Match": "0"},
                ))
                revision = _checked(client.post(f"{design_url}/revisions", json={
                    "expected_draft_version": saved["version"],
                    "message": "v2 retirement phase 0 runtime",
                }, headers=client.headers), 201)
                submitted = _checked(client.post(f"{design_url}/runs", json={
                    "design_revision_id": revision["design_revision_id"],
                    "profile": "managed-simulation",
                    "profile_version": 1,
                    "top_module": "fifo",
                    "resources": profiles["default_resources"],
                    "accept_clamp": False,
                }, headers={**client.headers, "Idempotency-Key": "v2retire-phase0-runtime"}), 202)
                run_id = submitted["run"]["run_id"]
                run_url = f"{base}/runs/{run_id}"
                deadline = time.monotonic() + 300
                while True:
                    assert not worker_errors, worker_errors[-1]
                    detail = _checked(client.get(run_url))
                    if detail["run"]["state"] in TERMINAL_STATES:
                        break
                    assert time.monotonic() < deadline, f"Run 未进入终态: {run_id}"
                    time.sleep(0.5)
                run = detail["run"]
                assert run["state"] == "PASSED", run
                ref = run["manifest"]
                assert ref is not None
                manifest_url = f"{run_url}/manifests/{ref['version']}"
                raw_manifest = client.get(manifest_url)
                manifest = _checked(raw_manifest)
                assert sha256_of(raw_manifest.content) == ref["checksum"] == raw_manifest.headers["X-Artifact-Checksum"]
                publication = manifest["stages"][0]["publication"]
                native = publication["simulation"]
                assert native is not None
                result_url = f"{manifest_url}/stages/simulation/artifacts/results"
                raw_result = client.get(result_url)
                assert raw_result.status_code == 200
                assert sha256_of(raw_result.content) == native["result"]["checksum"]
                assert raw_result.headers["X-Artifact-Checksum"] == native["result"]["checksum"]
                assessed = assess_results_bytes(raw_result.content, expected_tests=7)
                assert (assessed.counts.tests, assessed.counts.failures, assessed.counts.skipped) == (7, 0, 0)

                manifest_path = evidence / "run-manifest.json"
                result_path = evidence / "results.xml"
                with manifest_path.open("xb") as handle:
                    handle.write(raw_manifest.content)
                with result_path.open("xb") as handle:
                    handle.write(raw_result.content)

                execution_id = publication["container_execution_id"]
                tool_rows = _rows(
                    db,
                    "SELECT command_key,image_id,container_execution_id,trace_sha256 "
                    "FROM platform_unified_tool_executions WHERE run_id=%s ORDER BY ordinal",
                    (run_id,),
                )
                execution_rows = _rows(
                    db,
                    "SELECT execution_id,container_id,container_name,image_id,state,exit_code "
                    "FROM platform_executions WHERE execution_id=%s",
                    (execution_id,),
                )
                assert len(execution_rows) == 1
                execution = execution_rows[0]
                execution_name = str(execution["container_name"])
                assert execution["image_id"] == image, execution
                assert execution["state"] == "exited" and execution["exit_code"] == 0, execution
                assert tool_rows and all(row["image_id"] == image for row in tool_rows), tool_rows
                assert all(row["container_execution_id"] == execution_id for row in tool_rows), tool_rows
                assert all(row["trace_sha256"] == native["tool_trace"]["checksum"] for row in tool_rows), tool_rows
                report = {
                    "status": "PASS",
                    "scope": list(scope),
                    "schema": schema,
                    "bucket": bucket,
                    "infrastructure_containers": infra_names,
                    "execution_container": execution_name,
                    "images": {"managed": image, "frozen": frozen_image},
                    "health": health,
                    "run": {
                        "run_id": run_id,
                        "state": run["state"],
                        "design_revision_id": run["design_revision_id"],
                        "manifest": ref,
                        "container_execution_id": execution_id,
                        "container_state": execution["state"],
                        "container_exit_code": execution["exit_code"],
                        "tool_calls": [
                            {"command_key": row["command_key"], "image_id": row["image_id"]}
                            for row in tool_rows
                        ],
                    },
                    "results": {
                        "tests": assessed.counts.tests,
                        "failures": assessed.counts.failures,
                        "skipped": assessed.counts.skipped,
                        "checksum": native["result"]["checksum"],
                        "file": result_path.name,
                    },
                    "safety": {
                        "live_database_written": False,
                        "live_bucket_written": False,
                        "historical_bytes_rewritten": False,
                        "credentials_recorded": False,
                        "external_network_used": False,
                        "global_prune_used": False,
                    },
                }

        remaining = set(_docker("ps", "-a", "--format", "{{.Names}}").splitlines())
        cleanup_names = [*infra_names, *([execution_name] if execution_name else [])]
        assert not set(cleanup_names) & remaining, sorted(set(cleanup_names) & remaining)
        report["cleanup"] = {"containers_absent": cleanup_names, "global_prune_used": False}
        _write_json(report_path, report)
        print(json.dumps({"status": "PASS", "evidence": str(report_path), "run_id": report["run"]["run_id"]},
                         ensure_ascii=False))
    except BaseException as exc:
        remaining = set(_docker("ps", "-a", "--format", "{{.Names}}").splitlines())
        cleanup_names = [*infra_names, *([execution_name] if execution_name else [])]
        _write_json(failure_path, {
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "worker_errors": worker_errors,
            "cleanup": {
                "expected_absent": cleanup_names,
                "still_present": sorted(set(cleanup_names) & remaining),
            },
            "safety": {
                "live_database_written": False,
                "live_bucket_written": False,
                "historical_bytes_rewritten": False,
                "credentials_recorded": False,
                "external_network_used": False,
                "global_prune_used": False,
            },
        })
        raise


if __name__ == "__main__":
    try:
        os.chdir("/")
        os.chdir(ROOT)
        main()
    except BaseException:
        traceback.print_exc()
        raise SystemExit(1) from None
