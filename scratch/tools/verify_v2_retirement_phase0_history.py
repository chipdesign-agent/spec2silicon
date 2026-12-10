"""旧 v2 退役阶段 0：真实历史 Run 的隔离映射与 v3 原生读取验收。"""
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
from app.api.v3.serve import load_service_environment
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.workflow_report_v2 import WorkflowReportV2
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
from app.persistence.db_profiles import DatabaseProfile
from app.persistence.legacy_store import LegacyRunMap
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.space_store import SpaceAdminStore
from app.persistence.unified_backfill import prepare_unified_inventory
from app.persistence.unified_backup import _check_sidecar, _meta_key, backup
from app.security.authorization import WorkspaceVisibility
from app.security.identity import PrincipalKind
from app.security.oidc import MemoryLoginAttemptStore, OidcClient, OidcSettings
from app.security.scope import Role
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.storage.factory import MINIO_MYSQL, StorageSettings
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

MAX_COPY_BYTES = 64 * 1024 * 1024


def _docker(*argv: str, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(
        ["docker", *argv], cwd="/", env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60, check=False,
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


def _write_json(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _fetch_rows(db: PlatformDatabase, sql: str, params: tuple[object, ...] = ()) -> list[dict]:
    with db.connection() as conn:
        return list(db.fetch_all(conn, sql, params))


def _insert_row(db: PlatformDatabase, table: str, row: dict) -> None:
    columns = list(row)
    names = ",".join(f"`{name}`" for name in columns)
    markers = ",".join(["%s"] * len(columns))
    with db.transaction() as conn:
        db.execute(conn, f"INSERT INTO `{table}` ({names}) VALUES ({markers})", tuple(row[name] for name in columns))


def _source_candidate(source_db: PlatformDatabase, source_index: MySQLArtifactIndex, source_remote: MinioArtifactBackend):
    runs = _fetch_rows(
        source_db,
        "SELECT * FROM platform_runs WHERE status='PASSED' AND report_ref_json IS NOT NULL "
        "ORDER BY submitted_at DESC LIMIT 50",
    )
    for run in runs:
        rows = _fetch_rows(
            source_db,
            f"SELECT * FROM `{source_index.settings.table}` WHERE run_id=%s ORDER BY name,version",
            (run["run_id"],),
        )
        if not rows or sum(int(row["size_bytes"]) for row in rows) > MAX_COPY_BYTES:
            continue
        objects: dict[str, bytes] = {}
        valid = True
        for row in rows:
            try:
                ref = ArtifactRef.from_manifest({k: v for k, v in row.items() if k != "object_key"})
                raw = source_remote.get(row["object_key"])
                sidecar = source_remote.get(_meta_key(row["object_key"]))
                if len(raw) != int(row["size_bytes"]) or sha256_of(raw) != row["checksum"]:
                    valid = False
                    break
                _check_sidecar(sidecar, ref)
                objects[row["object_key"]] = raw
                objects[_meta_key(row["object_key"])] = sidecar
            except Exception:
                valid = False
                break
        if not valid:
            continue
        report_ref = ArtifactRef.model_validate_json(run["report_ref_json"])
        report_row = next((row for row in rows if row["name"] == report_ref.name
                           and int(row["version"]) == report_ref.version), None)
        if report_row is None or report_row["checksum"] != report_ref.checksum:
            continue
        if report_ref.kind is not ArtifactKind.REPORT:
            continue
        try:
            report = WorkflowReportV2.model_validate_json(objects[report_ref.relative_path])
        except ValueError:
            continue
        if report.run_id != run["run_id"] or report.design != run["design"]:
            continue
        return run, rows, objects, report_ref
    raise RuntimeError("实时 test 库中未找到字节完整可复制的 PASSED 历史 Run")


def main() -> None:
    env: dict[str, str] = dict(os.environ)
    env["CDA_MYSQL_PROFILE"] = "test"
    load_service_environment(env=env)
    source_settings = EnterpriseSettings.from_env(env)
    source_platform = PlatformSettings.from_env(env)
    assert source_platform is not None
    assert source_settings.storage.mysql is not None and source_settings.storage.minio is not None
    source_db = PlatformDatabase(source_platform)
    source_index = MySQLArtifactIndex(source_settings.storage.mysql)
    source_remote = MinioArtifactBackend(source_settings.storage.minio)
    source_run, artifact_rows, objects, report_ref = _source_candidate(source_db, source_index, source_remote)

    suffix = uuid4().hex[:12]
    evidence = ROOT / "scratch" / f"v2-retirement-phase0-history-{suffix}"
    evidence.mkdir(mode=0o700)
    work = Path("/tmp") / f"v2-retirement-phase0-history-{suffix}"
    work.mkdir(mode=0o700)
    schema, bucket = f"cda_unified_scratch_{suffix}", f"cda-unified-scratch-{suffix}"
    mysql, minio = f"cda-v2hist-mysql-{suffix}", f"cda-v2hist-minio-{suffix}"
    password, minio_secret = secrets.token_urlsafe(30), secrets.token_urlsafe(30)
    minio_user = "scratch-" + suffix
    profile = DatabaseProfile.SCRATCH
    report_path = evidence / "verification.json"
    failure_path = evidence / "failure.json"
    infra_names = [mysql, minio]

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

            spaces = SpaceAdminStore(db)
            scope = ("v2hist", "phase0", "fifo")
            spaces.create_tenant(scope[0], "v2 history phase 0")
            spaces.create_project(*scope[:2], "Phase 0")
            owner_scope = spaces.create_workspace(
                *scope, "user:owner", "FIFO", visibility=WorkspaceVisibility.SHARED,
            )
            spaces.upsert_membership("user:owner", owner_scope, Role.DEVELOPER)
            other_scope = spaces.create_workspace(
                *scope[:2], "other", "user:owner", "Other", visibility=WorkspaceVisibility.SHARED,
            )
            spaces.upsert_membership("user:owner", other_scope, Role.DEVELOPER)
            assert LegacyRunMap(db).map_run(
                scope=owner_scope, legacy_run_id=source_run["run_id"], mapped_by="user:owner",
                note="phase 0 isolated real-history verification",
            )
            _insert_row(db, "platform_runs", source_run)
            for row in artifact_rows:
                _insert_row(db, index.settings.table, row)
            for key, raw in objects.items():
                remote.put(key, raw, media_type="application/json" if key.endswith("meta.json") else "application/octet-stream")

            before = backup(db, index, remote, work / "before")
            prepare_unified_inventory(
                db, index, remote, work / "before", before.manifest_sha256, artifacts=artifacts,
            )
            history = _fetch_rows(
                db,
                "SELECT source,legacy_id,scope_key,classification,legacy_state,report_ref_json,evidence_json "
                "FROM platform_unified_history WHERE legacy_id=%s",
                (source_run["run_id"],),
            )
            assert len(history) == 1
            assert history[0]["classification"] == "legacy/unbound"
            assert history[0]["legacy_state"] == "PASSED"

            settings = EnterpriseSettings(
                artifacts_root=work,
                storage=StorageSettings(MINIO_MYSQL, remote.settings, index.settings),
                session_ttl_s=1800,
            )
            frontend = "http://127.0.0.1:8001"
            oidc = OidcClient(OidcSettings(
                issuer=frontend + "/_no_idp", client_id="v2hist-phase0",
                redirect_uri=frontend + "/api/v3/auth/callback",
            ), attempts=MemoryLoginAttemptStore())
            api = create_v3_app(
                settings=settings, database=db, artifacts=artifacts, oidc=oidc, bind_host="127.0.0.1",
            )
            context = getattr(api.state, CONTEXT_ATTR)
            session = context.sessions.issue(context.authz.principal("user:owner", kind=PrincipalKind.USER))
            with _api_loopback(api) as origin, httpx.Client(
                base_url=origin, headers=_session_headers(session), timeout=60.0,
            ) as client:
                base = "/api/v3/workspaces/v2hist/phase0/fifo"
                run_url = f"{base}/legacy-runs/{source_run['run_id']}"
                detail = _checked(client.get(run_url))
                assert detail["run_id"] == source_run["run_id"]
                assert detail["status"] == "PASSED"
                assert detail["provenance_status"] == history[0]["classification"]
                report = _checked(client.get(f"{run_url}/report"))
                assert isinstance(report, dict) and report
                listing = _checked(client.get(f"{run_url}/artifacts"))
                assert listing["total"] == len(artifact_rows)
                summary = detail["report_artifact"]
                assert summary is not None
                downloaded = client.get(
                    f"{run_url}/artifacts/{summary['name']}",
                    params={"version": summary["version"]},
                )
                assert downloaded.status_code == 200
                assert downloaded.content == objects[report_ref.relative_path]
                assert sha256_of(downloaded.content) == report_ref.checksum
                assert downloaded.headers["X-Artifact-Checksum"] == report_ref.checksum
                assert downloaded.headers["X-Artifact-Version"] == str(report_ref.version)
                other = client.get(f"/api/v3/workspaces/v2hist/phase0/other/legacy-runs/{source_run['run_id']}")
                assert other.status_code == 404
                report_data = {
                    "status": "PASS",
                    "source": {
                        "run_id": source_run["run_id"],
                        "status": source_run["status"],
                        "design": source_run["design"],
                        "submitted_at": source_run["submitted_at"].isoformat(),
                        "counts_text": source_run.get("counts_text"),
                        "report": report_ref.model_dump(mode="json"),
                        "artifact_count": len(artifact_rows),
                        "artifact_bytes": sum(int(row["size_bytes"]) for row in artifact_rows),
                    },
                    "isolated_copy": {
                        "schema": schema,
                        "bucket": bucket,
                        "infrastructure_containers": infra_names,
                        "classification": history[0]["classification"],
                        "legacy_state": history[0]["legacy_state"],
                    },
                    "native_v3": {
                        "detail_status": 200,
                        "report_status": 200,
                        "artifact_list_status": 200,
                        "artifact_download_status": downloaded.status_code,
                        "downloaded_bytes": len(downloaded.content),
                        "downloaded_checksum": sha256_of(downloaded.content),
                        "unmapped_workspace_status": other.status_code,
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
        assert not set(infra_names) & remaining, sorted(set(infra_names) & remaining)
        report_data["cleanup"] = {"containers_absent": infra_names, "global_prune_used": False}
        _write_json(report_path, report_data)
        print(json.dumps({"status": "PASS", "evidence": str(report_path), "run_id": source_run["run_id"]},
                         ensure_ascii=False))
    except BaseException as exc:
        remaining = set(_docker("ps", "-a", "--format", "{{.Names}}").splitlines())
        _write_json(failure_path, {
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "source_run_id": source_run["run_id"],
            "cleanup": {
                "expected_absent": infra_names,
                "still_present": sorted(set(infra_names) & remaining),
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
