"""旧 v2 退役阶段 0：把本地真实归档复制到独立 scratch 并验收 v3 原生读取。"""
# ruff: noqa: E402 - 直接执行脚本时需要先注入仓库根，再导入 app 模块。
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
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
from app.design.ledger import LEDGER_CHECKPOINT
from app.models.artifacts import ArtifactRef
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
from app.tools.eda.results_xml import assess_results_bytes

MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
RUN_ID_RE = re.compile(r"^v2-(\d{8}T\d{6}Z)-[0-9a-f]{8}$")
REF_KEYS = {
    "run_id", "name", "version", "filename", "checksum", "size_bytes",
    "media_type", "kind",
}


def _docker(*argv: str, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(
        ["docker", *argv], cwd="/", env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60, check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"docker {argv[0]} 失败（退出码 {completed.returncode}）：{completed.stderr.strip()}")
    return completed.stdout.strip()


def _running_names() -> list[str]:
    output = _docker("ps", "--format", "{{.Names}}")
    return [line for line in output.splitlines() if line]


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


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _iter_refs(value: Any, location: str = "$"):
    if isinstance(value, dict):
        if set(value) >= REF_KEYS:
            yield location, ArtifactRef.model_validate(value)
            return
        for key, child in value.items():
            yield from _iter_refs(child, f"{location}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _iter_refs(child, f"{location}[{index}]")


def _load_local_archive(run_id: str, artifact_root: Path, candidate_path: Path) -> dict[str, Any]:
    candidate_raw = candidate_path.read_bytes()
    candidate = json.loads(candidate_raw)
    if candidate.get("status") != "ELIGIBLE" or candidate.get("run_id") != run_id:
        raise ValueError("候选证据不是该 Run 的 ELIGIBLE 结果")
    run_dir = (artifact_root / run_id).resolve()
    if not run_dir.is_dir() or artifact_root.resolve() not in run_dir.parents:
        raise ValueError("历史 Run 目录缺失或不在 Artifact 根内")
    report_rel = Path(candidate["report"]["path"])
    report_path = (artifact_root / report_rel).resolve()
    if artifact_root.resolve() not in report_path.parents or report_path.is_symlink():
        raise ValueError("报告路径不安全")
    report_raw = report_path.read_bytes()
    report_digest = sha256_of(report_raw)
    if report_digest != candidate["report"]["sha256"] or len(report_raw) != candidate["report"]["size_bytes"]:
        raise ValueError("报告字节与候选证据不一致")
    report = WorkflowReportV2.model_validate_json(report_raw)
    if report.run_id != run_id or report.design != candidate["report"]["design"]:
        raise ValueError("报告身份与候选证据不一致")

    refs: dict[str, ArtifactRef] = {}
    objects: dict[str, bytes] = {}
    for meta_path in sorted(run_dir.glob("*/v*/meta.json")):
        if meta_path.is_symlink():
            raise ValueError("历史 sidecar 不允许是符号链接")
        meta_raw = meta_path.read_bytes()
        payload = json.loads(meta_raw)
        ref = ArtifactRef.from_manifest(payload)
        if payload.get("uri") != ref.uri or "created_at" not in payload:
            raise ValueError("历史 sidecar 缺少版本身份")
        raw_path = meta_path.parent / ref.filename
        if raw_path.is_symlink() or not raw_path.is_file():
            raise ValueError("历史 Artifact 缺失或是不安全路径")
        expected_path = (artifact_root / ref.relative_path).resolve()
        if raw_path.resolve() != expected_path or run_dir not in expected_path.parents:
            raise ValueError("历史 Artifact 路径与 sidecar 不一致")
        raw = raw_path.read_bytes()
        if len(raw) != ref.size_bytes or sha256_of(raw) != ref.checksum:
            raise ValueError("历史 Artifact 字节或 checksum 不匹配")
        _check_sidecar(meta_raw, ref)
        if ref.run_id != run_id or ref.uri in refs:
            raise ValueError("历史 Artifact 身份重复或属于其他 Run")
        refs[ref.uri] = ref
        objects[ref.relative_path] = raw
        objects[_meta_key(ref.relative_path)] = meta_raw

    inventory = tuple(refs.values())
    if len(inventory) != candidate["artifact_count"]:
        raise ValueError("本地 Artifact 数量与候选证据不一致")
    if sum(ref.size_bytes for ref in inventory) != candidate["artifact_bytes"]:
        raise ValueError("本地 Artifact 字节数与候选证据不一致")
    report_ref = next((ref for ref in inventory if ref.name == f"{report.design}_v2_report"), None)
    if report_ref is None or report_ref.checksum != report_digest:
        raise ValueError("报告 Artifact 不在完整 inventory 中")
    for _, ref in _iter_refs(report.model_dump(mode="json")):
        if ref.run_id != run_id or refs.get(ref.uri) != ref:
            raise ValueError("报告引用的 Artifact 与本地 inventory 不一致")

    xml_evidence: list[dict[str, Any]] = []
    for stage in report.stages:
        simulation = stage.simulation
        if simulation is None:
            continue
        raw = objects[simulation.results_xml.relative_path]
        assessment = assess_results_bytes(raw, expected_tests=simulation.expected_tests)
        counts = assessment.counts
        matches = (
            counts.tests == simulation.tests
            and counts.failures == simulation.failures
            and counts.skipped == simulation.skipped
        )
        if not matches or (report.status == "PASSED" and assessment.verdict.value != "PASS"):
            raise ValueError("历史 results.xml 与报告计数或结论不一致")
        xml_evidence.append({
            "stage": stage.stage,
            "status": stage.status,
            "tests": counts.tests,
            "failures": counts.failures,
            "skipped": counts.skipped,
            "verdict": assessment.verdict.value,
            "checksum": simulation.results_xml.checksum,
        })

    request_ref = report.request
    request_payload = json.loads(objects[request_ref.relative_path])
    if not isinstance(request_payload, dict) or request_payload.get("design") != report.design:
        raise ValueError("历史请求 Artifact 身份不合法")
    return {
        "run_id": run_id,
        "run_dir": run_dir,
        "report_path": report_path,
        "report_raw": report_raw,
        "report_ref": report_ref,
        "report": report,
        "request_payload": request_payload,
        "inventory": inventory,
        "objects": objects,
        "xml_evidence": xml_evidence,
        "candidate_path": candidate_path,
        "candidate_sha256": sha256_of(candidate_raw),
    }


def _run_row(source: dict[str, Any]) -> dict[str, Any]:
    report: WorkflowReportV2 = source["report"]
    report_ref: ArtifactRef = source["report_ref"]
    inventory: tuple[ArtifactRef, ...] = source["inventory"]
    match = RUN_ID_RE.fullmatch(source["run_id"])
    if match is None:
        raise ValueError("Run ID 不是可解析的 v2 时间戳格式")
    submitted = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    started = min(ref.created_at for ref in inventory)
    finished = report_ref.created_at
    if started < submitted or finished < started:
        raise ValueError("历史 Artifact 时间顺序不合法")
    counts = "; ".join(
        f"{item['stage']}={item['tests']}/{item['failures']}/{item['skipped']}"
        for item in source["xml_evidence"]
    )
    return {
        "run_id": report.run_id,
        "design": report.design,
        "status": report.status,
        "request_json": _canonical(source["request_payload"]),
        "submitted_at": _naive(submitted),
        "started_at": _naive(started),
        "finished_at": _naive(finished),
        "attempt": 1,
        "report_ref_json": _canonical(report_ref.model_dump(mode="json")),
        "errors_json": "[]",
        "history_json": "[]",
        "isolation_json": "{}",
        "environment_json": None,
        "counts_text": counts[:512],
        "created_at": _naive(submitted),
        "updated_at": _naive(finished),
    }


def _public_report_checks(payload: dict[str, Any]) -> dict[str, Any]:
    hidden = [stage for stage in payload.get("stages", []) if stage.get("stage") == "hidden"]
    assert len(hidden) == 1, "公开报告应保留 hidden 阶段的最小状态"
    assert set(hidden[0]) <= {"stage", "status", "attempt"}, hidden[0]
    assert "artifacts" not in hidden[0] and "simulation" not in hidden[0]
    return {"hidden_stage_keys": sorted(hidden[0])}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--artifact-root", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()

    if os.name != "nt":
        os.chdir("/")
    os.chdir(ROOT)
    if RUN_ID_RE.fullmatch(args.run_id) is None:
        raise ValueError("--run-id 必须是 v2-YYYYMMDDTHHMMSSZ-<8hex> 格式")

    suffix = uuid4().hex[:12]
    evidence = ROOT / "scratch" / f"v2-retirement-phase0-archive-import-{suffix}"
    evidence.mkdir(mode=0o700)
    work = Path("/tmp") / f"v2-retirement-phase0-archive-import-{suffix}"
    work.mkdir(mode=0o700)
    schema, bucket = f"cda_unified_scratch_{suffix}", f"cda-unified-scratch-{suffix}"
    mysql, minio = f"cda-v2archive-mysql-{suffix}", f"cda-v2archive-minio-{suffix}"
    password, minio_secret = secrets.token_urlsafe(30), secrets.token_urlsafe(30)
    minio_user = "scratch-" + suffix
    profile = DatabaseProfile.SCRATCH
    report_path = evidence / "verification.json"
    failure_path = evidence / "failure.json"
    infra_names = [mysql, minio]
    source: dict[str, Any] = {}
    report_data: dict[str, Any] = {}

    try:
        candidate_path = ROOT / "scratch" / f"v2-retirement-phase0-archive-candidate-{args.run_id}.json"
        source = _load_local_archive(args.run_id, args.artifact_root.resolve(), candidate_path)
        source_run = _run_row(source)
        running_before = _running_names()
        if len(running_before) > 1:
            raise RuntimeError("当前运行容器超过 1 个；为遵守默认上限 3，不再新增两个隔离容器")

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
            scope = ("v2archive", "phase0", "fifo")
            spaces.create_tenant(scope[0], "v2 archive phase 0")
            spaces.create_project(*scope[:2], "Phase 0")
            owner_scope = spaces.create_workspace(
                *scope, "user:owner", "FIFO", visibility=WorkspaceVisibility.SHARED,
            )
            spaces.upsert_membership("user:owner", owner_scope, Role.DEVELOPER)
            spaces.upsert_membership("user:viewer", owner_scope, Role.VIEWER)
            other_scope = spaces.create_workspace(
                *scope[:2], "other", "user:owner", "Other", visibility=WorkspaceVisibility.PRIVATE,
            )
            spaces.upsert_membership("user:owner", other_scope, Role.DEVELOPER)
            assert LegacyRunMap(db).map_run(
                scope=owner_scope, legacy_run_id=source["run_id"], mapped_by="user:owner",
                note="phase 0 isolated local-archive verification",
            )
            _insert_row(db, "platform_runs", source_run)
            for ref in source["inventory"]:
                index.record(ref)
                remote.put(ref.relative_path, source["objects"][ref.relative_path], media_type=ref.media_type)
                remote.put(
                    _meta_key(ref.relative_path), source["objects"][_meta_key(ref.relative_path)],
                    media_type="application/json; charset=utf-8",
                )

            source_row_before = _fetch_rows(db, "SELECT * FROM platform_runs WHERE run_id=%s", (source["run_id"],))
            index_count = index.count()
            object_count = len(list(remote.list_prefix("")))
            assert len(source_row_before) == 1 and index_count == len(source["inventory"])
            assert object_count == len(source["objects"])

            before = backup(db, index, remote, work / "before")
            prepare_unified_inventory(
                db, index, remote, work / "before", before.manifest_sha256, artifacts=artifacts,
            )
            source_row_after = _fetch_rows(db, "SELECT * FROM platform_runs WHERE run_id=%s", (source["run_id"],))
            assert _canonical(source_row_before) == _canonical(source_row_after), "回填改写了旧 Run 行"
            history = _fetch_rows(
                db,
                "SELECT source,legacy_id,scope_key,classification,legacy_state,report_ref_json,evidence_json,"
                "source_sha256 FROM platform_unified_history WHERE legacy_id=%s",
                (source["run_id"],),
            )
            assert len(history) == 1
            assert history[0]["classification"] == "legacy/unbound"
            assert history[0]["legacy_state"] == "PASSED"
            assert json.loads(history[0]["evidence_json"])["evidence_invalid"] is False
            checkpoint = _fetch_rows(
                db, "SELECT checkpoint,inventory_sha256 FROM platform_unified_checkpoints WHERE checkpoint=%s",
                (LEDGER_CHECKPOINT,),
            )
            assert len(checkpoint) == 1 and checkpoint[0]["inventory_sha256"] == before.manifest_sha256, (
                len(checkpoint), checkpoint, before.manifest_sha256,
            )

            settings = EnterpriseSettings(
                artifacts_root=work,
                storage=StorageSettings(MINIO_MYSQL, remote.settings, index.settings),
                session_ttl_s=1800,
            )
            frontend = "http://127.0.0.1:8001"
            oidc = OidcClient(OidcSettings(
                issuer=frontend + "/_no_idp", client_id="v2archive-phase0",
                redirect_uri=frontend + "/api/v3/auth/callback",
            ), attempts=MemoryLoginAttemptStore())
            api = create_v3_app(
                settings=settings, database=db, artifacts=artifacts, oidc=oidc, bind_host="127.0.0.1",
            )
            context = getattr(api.state, CONTEXT_ATTR)
            owner = context.sessions.issue(context.authz.principal("user:owner", kind=PrincipalKind.USER))
            viewer = context.sessions.issue(context.authz.principal("user:viewer", kind=PrincipalKind.USER))
            stranger = context.sessions.issue(context.authz.principal("user:stranger", kind=PrincipalKind.USER))
            with _api_loopback(api) as origin, httpx.Client(
                base_url=origin, headers=_session_headers(owner), timeout=60.0,
            ) as client, httpx.Client(
                base_url=origin, headers=_session_headers(viewer), timeout=60.0,
            ) as viewer_client, httpx.Client(
                base_url=origin, headers=_session_headers(stranger), timeout=60.0,
            ) as stranger_client, httpx.Client(base_url=origin, timeout=60.0) as anonymous:
                base = "/api/v3/workspaces/v2archive/phase0/fifo"
                run_url = f"{base}/legacy-runs/{source['run_id']}"
                mapping = _checked(client.get(f"{base}/legacy-runs"))
                assert mapping["total"] == 1 and mapping["items"][0]["legacy_run_id"] == source["run_id"]
                detail = _checked(client.get(run_url))
                assert detail["run_id"] == source["run_id"] and detail["status"] == "PASSED"
                assert detail["provenance_status"] == "legacy/unbound"
                assert detail["archive_classification"] == "legacy/unbound"
                assert detail["report_artifact"] is None
                report = _checked(client.get(f"{run_url}/report"))
                public_report = _public_report_checks(report)
                listing = _checked(client.get(f"{run_url}/artifacts"))
                public_names = {item["name"] for item in listing["items"]}
                assert listing["total"] == len(public_names) == detail["artifact_count"]
                visible = next(stage for stage in source["report"].stages if stage.stage == "visible")
                visible_xml = visible.simulation.results_xml
                assert visible_xml.name in public_names
                assert "fifo_v2_hidden_execution" not in public_names
                assert "fifo_v2_hidden_stage" not in public_names
                assert "fifo_v2_report" not in public_names

                downloaded = client.get(
                    f"{run_url}/artifacts/{visible_xml.name}", params={"version": visible_xml.version},
                )
                assert downloaded.status_code == 200
                assert downloaded.content == source["objects"][visible_xml.relative_path]
                assert sha256_of(downloaded.content) == visible_xml.checksum
                assert downloaded.headers["X-Artifact-Checksum"] == visible_xml.checksum
                assert downloaded.headers["X-Artifact-Version"] == str(visible_xml.version)
                viewer_download = viewer_client.get(
                    f"{run_url}/artifacts/{visible_xml.name}", params={"version": visible_xml.version},
                )
                assert viewer_download.status_code == 200, (
                    viewer_download.status_code, viewer_download.text,
                )
                assert viewer_download.content == downloaded.content

                hidden_execution = client.get(f"{run_url}/artifacts/fifo_v2_hidden_execution")
                hidden_stage = client.get(f"{run_url}/artifacts/fifo_v2_hidden_stage")
                private_report = client.get(f"{run_url}/artifacts/fifo_v2_report")
                export = client.get(f"{run_url}/export")
                wrong_version = client.get(
                    f"{run_url}/artifacts/{visible_xml.name}", params={"version": visible_xml.version + 1},
                )
                other = client.get(
                    f"/api/v3/workspaces/v2archive/phase0/other/legacy-runs/{source['run_id']}",
                )
                stranger_read = stranger_client.get(run_url)
                stranger_private = stranger_client.get(
                    f"/api/v3/workspaces/v2archive/phase0/other/legacy-runs/{source['run_id']}",
                )
                anonymous_read = anonymous.get(run_url)
                assert hidden_execution.status_code == private_report.status_code == 404
                assert hidden_stage.status_code == export.status_code == 404
                assert wrong_version.status_code == other.status_code == stranger_private.status_code == 404
                assert stranger_read.status_code == 403
                assert anonymous_read.status_code == 401

                report_data = {
                    "status": "PASS",
                    "generated_at": datetime.now(UTC).isoformat(),
                    "source": {
                        "run_id": source["run_id"],
                        "artifact_root": str(source["run_dir"].parent),
                        "report_path": str(source["report_path"].relative_to(ROOT)),
                        "report_sha256": sha256_of(source["report_raw"]),
                        "report_size_bytes": len(source["report_raw"]),
                        "artifact_count": len(source["inventory"]),
                        "artifact_bytes": sum(ref.size_bytes for ref in source["inventory"]),
                        "object_count_including_sidecars": len(source["objects"]),
                        "candidate_evidence": str(candidate_path.relative_to(ROOT)),
                        "candidate_sha256": source["candidate_sha256"],
                        "results_xml": source["xml_evidence"],
                    },
                    "metadata_provenance": {
                        "kind": "derived_from_original_artifacts_not_original_database_row",
                        "submitted_at": "parsed from v2 run_id timestamp",
                        "started_at": "earliest original Artifact created_at",
                        "finished_at": "original report Artifact created_at",
                        "request_json": "original request Artifact JSON",
                        "report_ref_json": "original report ArtifactRef",
                    },
                    "isolated_copy": {
                        "schema": schema,
                        "bucket": bucket,
                        "infrastructure_containers": infra_names,
                        "running_containers_before": running_before,
                        "max_running_containers_during_verification": len(running_before) + 2,
                        "source_run_row_preserved": True,
                        "source_artifact_index_count": index_count,
                        "source_object_count": object_count,
                        "backup_manifest_sha256": before.manifest_sha256,
                    },
                    "backfill": {
                        "history_rows": len(history),
                        "classification": history[0]["classification"],
                        "legacy_state": history[0]["legacy_state"],
                        "evidence_invalid": False,
                        "checkpoint": checkpoint[0]["checkpoint"],
                        "checkpoint_inventory_sha256": checkpoint[0]["inventory_sha256"],
                    },
                    "native_v3": {
                        "mapping_status": 200,
                        "detail_status": 200,
                        "report_status": 200,
                        "artifact_list_status": 200,
                        "public_artifact_count": listing["total"],
                        "public_artifact_names": sorted(public_names),
                        "public_report": public_report,
                        "artifact_download_status": downloaded.status_code,
                        "downloaded_artifact": visible_xml.name,
                        "downloaded_version": visible_xml.version,
                        "downloaded_bytes": len(downloaded.content),
                        "downloaded_checksum": sha256_of(downloaded.content),
                        "viewer_download_status": viewer_download.status_code,
                        "hidden_execution_status": hidden_execution.status_code,
                        "hidden_stage_status": hidden_stage.status_code,
                        "private_report_status": private_report.status_code,
                        "export_status": export.status_code,
                        "wrong_version_status": wrong_version.status_code,
                        "unmapped_workspace_status": other.status_code,
                        "non_member_shared_workspace_status": stranger_read.status_code,
                        "non_owner_private_workspace_status": stranger_private.status_code,
                        "anonymous_status": anonymous_read.status_code,
                    },
                    "safety": {
                        "live_database_written": False,
                        "live_bucket_written": False,
                        "historical_bytes_rewritten": False,
                        "tests_or_reference_model_modified": False,
                        "executor_started": False,
                        "external_network_used": False,
                        "real_model_key_used": False,
                        "global_prune_used": False,
                        "credentials_recorded": False,
                    },
                }

        remaining = set(_docker("ps", "-a", "--format", "{{.Names}}").splitlines())
        assert not set(infra_names) & remaining, sorted(set(infra_names) & remaining)
        report_data["cleanup"] = {"containers_absent": infra_names, "global_prune_used": False}
        _write_json(report_path, report_data)
        print(json.dumps({
            "status": "PASS",
            "evidence": str(report_path),
            "run_id": source["run_id"],
            "public_artifact_count": report_data["native_v3"]["public_artifact_count"],
        }, ensure_ascii=False))
    except BaseException as exc:
        remaining = set(_docker("ps", "-a", "--format", "{{.Names}}").splitlines())
        message = str(exc).replace(password, "***").replace(minio_secret, "***")
        _write_json(failure_path, {
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "error": message,
            "source_run_id": args.run_id,
            "cleanup": {
                "expected_absent": infra_names,
                "still_present": sorted(set(infra_names) & remaining),
            },
            "safety": {
                "live_database_written": False,
                "live_bucket_written": False,
                "historical_bytes_rewritten": False,
                "external_network_used": False,
                "real_model_key_used": False,
                "global_prune_used": False,
                "credentials_recorded": False,
            },
        })
        raise


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        traceback.print_exc()
        raise SystemExit(1) from None
