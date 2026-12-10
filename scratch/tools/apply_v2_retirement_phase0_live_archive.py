"""将已验收的真实 v2 归档仅追加导入实时 test，不写 checkpoint、不启用统一执行。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import traceback
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v3.app import create_v3_app  # noqa: E402
from app.api.v3.config import EnterpriseSettings  # noqa: E402
from app.api.v3.deps import CONTEXT_ATTR  # noqa: E402
from app.api.v3.serve import load_service_environment  # noqa: E402
from app.errors import ConfigurationError  # noqa: E402
from app.models.design_snapshot import artifact_identity  # noqa: E402
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings  # noqa: E402
from app.persistence.db_profiles import (  # noqa: E402
    DatabaseProfile,
    require_same_mysql_target,
    require_unified_schema_target,
)
from app.persistence.legacy_store import LegacyRunMap  # noqa: E402
from app.persistence.platform_db import PlatformDatabase, PlatformSettings  # noqa: E402
from app.persistence.schema import applied_migrations  # noqa: E402
from app.persistence.space_store import SpaceAdminStore  # noqa: E402
from app.persistence.unified_backup import _encode, _meta_key  # noqa: E402
from app.persistence.unified_schema import UNIFIED_MIGRATIONS  # noqa: E402
from app.security.auth_mode import AuthMode  # noqa: E402
from app.security.authorization import WorkspaceVisibility  # noqa: E402
from app.security.identity import PrincipalKind  # noqa: E402
from app.security.oidc import MemoryLoginAttemptStore, OidcClient, OidcSettings  # noqa: E402
from app.security.scope import ResourceScope, Role  # noqa: E402
from app.security.session import MemorySessionStore, SessionService  # noqa: E402
from app.storage.artifact_store import ArtifactStore, sha256_of  # noqa: E402
from app.storage.factory import MINIO_MYSQL, StorageSettings  # noqa: E402
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings  # noqa: E402
from app.tools.eda.results_xml import assess_results_bytes  # noqa: E402
from scratch.tools.verify_v2_retirement_phase0_archive import (  # noqa: E402
    _api_loopback,
    _canonical,
    _checked,
    _fetch_rows,
    _insert_row,
    _load_local_archive,
    _public_report_checks,
    _run_row,
    _session_headers,
    _write_json,
)

DEFAULT_RUN_ID = "v2-20261125T062059Z-29d3a524"
DEFAULT_COLD_BACKUP = ROOT / "scratch" / "storage-cold-20261130T155639Z"
COLD_BACKUP_SHA256 = {
    "mysql-datadir.tar.gz": "504e069462c51c584b3bb7e6126905ce19be0c0b259e74dc80c1c6ab067b796b",
    "minio-datadir.tar.gz": "7c95fa36625a2f6613b4a25017ccb4140767992340b7e557094d5c2b5c61a41f",
}
SCOPE = ("v2archive", "phase0", "fifo")
OWNER = "user:owner"
VIEWER = "user:viewer"
STRANGER = "user:stranger"
PUBLIC_ARTIFACT_NAMES = {
    "fifo_fifo_f14bb4daaefaca3a_cocotb_log",
    "fifo_fifo_f14bb4daaefaca3a_results",
    "fifo_v2_input_rtl",
    "fifo_v2_spec",
    "fifo_v2_visible_execution",
    "verilator_lint",
}


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_cold_backup(directory: Path) -> dict[str, Any]:
    verified: dict[str, Any] = {}
    for filename, expected in COLD_BACKUP_SHA256.items():
        path = directory / filename
        if not path.is_file() or path.is_symlink():
            raise ConfigurationError("批准的字节级冷备份缺失或路径不安全", filename=filename)
        actual = _file_sha256(path)
        if actual != expected:
            raise ConfigurationError("字节级冷备份 SHA-256 不匹配", filename=filename)
        verified[filename] = {"sha256": actual, "size_bytes": path.stat().st_size}
    return {"directory": str(directory), "archives": verified, "status": "PASS"}


def _one(db: PlatformDatabase, sql: str, params: tuple[object, ...] = ()) -> dict[str, Any] | None:
    rows = _fetch_rows(db, sql, params)
    if len(rows) > 1:
        raise ConfigurationError("查询结果不唯一")
    return rows[0] if rows else None


def _count(db: PlatformDatabase, table: str) -> int:
    row = _one(db, f"SELECT COUNT(*) AS total FROM `{table}`")
    assert row is not None
    return int(row["total"])


def _assert_expected_row(actual: dict[str, Any] | None, expected: dict[str, Any], label: str) -> None:
    if actual is None:
        raise ConfigurationError(f"{label} 缺失")
    for key, value in expected.items():
        if actual.get(key) != value:
            raise ConfigurationError(
                f"{label} 与已批准归档不一致",
                column=key,
                expected=value,
                actual=actual.get(key),
            )


def _mapping_row(db: PlatformDatabase, run_id: str) -> dict[str, Any] | None:
    return _one(db, "SELECT * FROM platform_legacy_runs WHERE legacy_run_id=%s", (run_id,))


def _history_row(db: PlatformDatabase, run_id: str) -> dict[str, Any] | None:
    return _one(
        db,
        "SELECT * FROM platform_unified_history WHERE source='v2_mysql' AND legacy_id=%s",
        (run_id,),
    )


def _workspace_row(db: PlatformDatabase, scope: ResourceScope) -> dict[str, Any] | None:
    return _one(
        db,
        "SELECT * FROM platform_workspaces WHERE tenant_id=%s AND project_id=%s AND workspace_id=%s",
        (scope.tenant, scope.project, scope.workspace),
    )


def _ensure_scope(db: PlatformDatabase, spaces: SpaceAdminStore, writes: dict[str, int]) -> ResourceScope:
    scope = ResourceScope.workspace_scope(SCOPE[0], SCOPE[1], SCOPE[2], OWNER)
    if _one(db, "SELECT tenant_id FROM platform_tenants WHERE tenant_id=%s", (scope.tenant,)) is None:
        spaces.create_tenant(scope.tenant, "v2 archive phase 0")
        writes["database"] += 1
    if _one(
        db,
        "SELECT project_id FROM platform_projects WHERE tenant_id=%s AND project_id=%s",
        (scope.tenant, scope.project),
    ) is None:
        spaces.create_project(scope.tenant, scope.project, "Phase 0")
        writes["database"] += 1
    workspace = _workspace_row(db, scope)
    if workspace is None:
        spaces.create_workspace(
            scope.tenant,
            scope.project,
            scope.workspace,
            OWNER,
            "FIFO",
            visibility=WorkspaceVisibility.SHARED,
        )
        writes["database"] += 1
    else:
        if workspace["owner_subject"] != OWNER or workspace["visibility"] != WorkspaceVisibility.SHARED.value:
            raise ConfigurationError("目标工作区已存在但所有者或可见性不符合批准范围")
    for subject, role in ((OWNER, Role.DEVELOPER), (VIEWER, Role.VIEWER)):
        membership = spaces.membership(subject, scope)
        if membership is None:
            spaces.upsert_membership(subject, scope, role)
            writes["database"] += 1
        elif membership.role != role:
            raise ConfigurationError("目标工作区成员角色与批准范围不一致", subject=subject)
    return scope


def _verify_mapping(db: PlatformDatabase, run_id: str, scope: ResourceScope) -> dict[str, Any]:
    mapping = _mapping_row(db, run_id)
    if mapping is None:
        raise ConfigurationError("历史 Run 映射缺失")
    expected = {
        "legacy_run_id": run_id,
        "tenant_id": scope.tenant,
        "project_id": scope.project,
        "workspace_id": scope.workspace,
        "owner_subject": scope.owner,
    }
    _assert_expected_row(mapping, expected, "历史 Run 映射")
    return mapping


def _expected_history(
    source_run: dict[str, Any], scope: ResourceScope, mapping: dict[str, Any],
) -> dict[str, Any]:
    proof = {
        "source": "platform_legacy_runs",
        "scope": scope.model_dump(mode="json"),
        "mapped_by": mapping["mapped_by"],
    }
    evidence = {
        "binding_present": False,
        "evidence_invalid": False,
        "attempt_ids": [],
        "container_execution_ids": [],
        "simulation_evidence_ids": [],
    }
    return {
        "source": "v2_mysql",
        "legacy_id": source_run["run_id"],
        "scope_key": scope.scope_key,
        "scope_evidence_json": _canonical(proof),
        "classification": "legacy/unbound",
        "legacy_state": source_run["status"],
        "design_revision_id": None,
        "snapshot_hash": None,
        "report_ref_json": source_run["report_ref_json"],
        "evidence_json": _canonical(evidence),
        "source_sha256": sha256_of(_encode([source_run, None, {}, proof])),
    }


def _verify_objects(remote: MinioArtifactBackend, source: dict[str, Any]) -> None:
    for key, expected in source["objects"].items():
        if remote.get(key) != expected:
            raise ConfigurationError("实时 MinIO 对象与已批准归档字节不一致", key=key)


def _preflight(
    db: PlatformDatabase,
    index: MySQLArtifactIndex,
    remote: MinioArtifactBackend,
    source: dict[str, Any],
    source_run: dict[str, Any],
) -> dict[str, Any]:
    db.ensure_schema()
    db.ensure_unified_schema(allow_test=True)
    with db.connection(autocommit=True) as conn:
        migrations = applied_migrations(conn)
    unified = {name for name in migrations if name.startswith("unified_")}
    expected_unified = {migration.name for migration in UNIFIED_MIGRATIONS}
    if unified != expected_unified:
        raise ConfigurationError("实时 test 的统一迁移集合不完整", missing=sorted(expected_unified - unified))
    if _count(db, "platform_unified_checkpoints") != 0:
        raise ConfigurationError("实时 test 已存在统一 checkpoint，拒绝继续历史导入")
    runtime_counts = {
        table: _count(db, table)
        for table in (
            "platform_unified_runs",
            "platform_unified_dispatch",
            "platform_unified_worker_sessions",
        )
    }
    if any(runtime_counts.values()):
        raise ConfigurationError("实时 test 已存在统一执行运行时数据，拒绝继续", counts=runtime_counts)

    existing_run = _one(db, "SELECT * FROM platform_runs WHERE run_id=%s", (source["run_id"],))
    if existing_run is not None:
        _assert_expected_row(existing_run, source_run, "实时 Run 行")

    expected_refs = {ref.uri: ref for ref in source["inventory"]}
    existing_refs = index.list_run(source["run_id"])
    if existing_refs:
        if {ref.uri for ref in existing_refs} != set(expected_refs):
            raise ConfigurationError("实时 Artifact 索引已包含批准 inventory 之外的版本")
        for ref in existing_refs:
            if artifact_identity(ref) != artifact_identity(expected_refs[ref.uri]):
                raise ConfigurationError("实时 Artifact 索引与批准归档不一致", uri=ref.uri)

    for key, expected in source["objects"].items():
        if remote.exists(key) and remote.get(key) != expected:
            raise ConfigurationError("实时 MinIO 已存在同键但字节不同的对象，拒绝覆盖", key=key)

    scope = ResourceScope.workspace_scope(SCOPE[0], SCOPE[1], SCOPE[2], OWNER)
    mapping = _mapping_row(db, source["run_id"])
    if mapping is not None:
        _verify_mapping(db, source["run_id"], scope)
    history = _history_row(db, source["run_id"])
    if history is not None:
        if mapping is None:
            raise ConfigurationError("实时历史账本行存在但 Scope 映射缺失")
        _assert_expected_row(history, _expected_history(source_run, scope, mapping), "实时统一历史行")

    baseline = {
        "run_rows_sha256": sha256_of(
            _encode(
                _fetch_rows(
                    db,
                    "SELECT * FROM platform_runs WHERE run_id<>%s ORDER BY run_id",
                    (source["run_id"],),
                )
            )
        ),
        "artifact_rows_sha256": sha256_of(
            _encode(
                _fetch_rows(
                    db,
                    f"SELECT * FROM `{index.settings.table}` WHERE run_id<>%s ORDER BY object_key",
                    (source["run_id"],),
                )
            )
        ),
        "object_keys": sorted(key for key, _size in remote.list_prefix("")),
        "counts": {
            "platform_runs": _count(db, "platform_runs"),
            "artifacts": index.count(),
            "platform_unified_history": _count(db, "platform_unified_history"),
            "platform_legacy_runs": _count(db, "platform_legacy_runs"),
            "platform_unified_checkpoints": _count(db, "platform_unified_checkpoints"),
        },
    }
    return {
        "unified_migrations": sorted(unified),
        "runtime_counts": runtime_counts,
        "existing_run_present": existing_run is not None,
        "existing_artifact_count": len(existing_refs),
        "existing_mapping_present": mapping is not None,
        "existing_history_present": history is not None,
        "baseline": baseline,
    }


def _import_archive(
    db: PlatformDatabase,
    index: MySQLArtifactIndex,
    remote: MinioArtifactBackend,
    source: dict[str, Any],
    source_run: dict[str, Any],
    writes: dict[str, int],
) -> dict[str, Any]:
    spaces = SpaceAdminStore(db)
    scope = _ensure_scope(db, spaces, writes)
    mappings = LegacyRunMap(db)
    if mappings.map_run(
        scope=scope,
        legacy_run_id=source["run_id"],
        mapped_by=OWNER,
        note="phase 0 approved live test local-archive import",
    ):
        writes["database"] += 1
    mapping = _verify_mapping(db, source["run_id"], scope)

    if _one(db, "SELECT run_id FROM platform_runs WHERE run_id=%s", (source["run_id"],)) is None:
        _insert_row(db, "platform_runs", source_run)
        writes["database"] += 1

    for ref in source["inventory"]:
        for key, media_type in (
            (ref.relative_path, ref.media_type),
            (_meta_key(ref.relative_path), "application/json; charset=utf-8"),
        ):
            if remote.put_if_absent(key, source["objects"][key], media_type=media_type):
                writes["bucket"] += 1
            if remote.get(key) != source["objects"][key]:
                raise ValueError("实时 MinIO 条件写入后字节复核失败", key=key)
        if index.get(ref.run_id, ref.name, ref.version) is None:
            index.record(ref)
            writes["database"] += 1

    _verify_objects(remote, source)
    expected_refs = {ref.uri: ref for ref in source["inventory"]}
    actual_refs = index.list_run(source["run_id"])
    if {ref.uri for ref in actual_refs} != set(expected_refs) or any(
        artifact_identity(ref) != artifact_identity(expected_refs[ref.uri]) for ref in actual_refs
    ):
        raise ValueError("导入后的实时 Artifact 索引与批准 inventory 不一致")

    expected_history = _expected_history(source_run, scope, mapping)
    if _history_row(db, source["run_id"]) is None:
        _insert_row(db, "platform_unified_history", expected_history)
        writes["database"] += 1
    _assert_expected_row(_history_row(db, source["run_id"]), expected_history, "实时统一历史行")
    _assert_expected_row(
        _one(db, "SELECT * FROM platform_runs WHERE run_id=%s", (source["run_id"],)),
        source_run,
        "实时 Run 行",
    )
    if _count(db, "platform_unified_checkpoints") != 0:
        raise ValueError("历史导入过程中出现统一 checkpoint，拒绝继续")
    return {
        "scope": scope.model_dump(mode="json"),
        "mapping": {
            "legacy_run_id": mapping["legacy_run_id"],
            "mapped_by": mapping["mapped_by"],
            "note": mapping["note"],
        },
        "history": {
            "source": expected_history["source"],
            "legacy_id": expected_history["legacy_id"],
            "classification": expected_history["classification"],
            "legacy_state": expected_history["legacy_state"],
            "evidence_invalid": False,
            "source_sha256": expected_history["source_sha256"],
        },
        "artifact_count": len(source["inventory"]),
        "artifact_bytes": sum(ref.size_bytes for ref in source["inventory"]),
        "object_count_including_sidecars": len(source["objects"]),
    }


def _verify_baseline_preserved(
    db: PlatformDatabase,
    index: MySQLArtifactIndex,
    remote: MinioArtifactBackend,
    source_run_id: str,
    baseline: dict[str, Any],
) -> dict[str, bool]:
    after_run_rows = _fetch_rows(
        db, "SELECT * FROM platform_runs WHERE run_id<>%s ORDER BY run_id", (source_run_id,),
    )
    after_artifact_rows = _fetch_rows(
        db,
        f"SELECT * FROM `{index.settings.table}` WHERE run_id<>%s ORDER BY object_key",
        (source_run_id,),
    )
    after_keys = {key for key, _size in remote.list_prefix("")}
    result = {
        "existing_run_rows_preserved": sha256_of(_encode(after_run_rows))
        == baseline["run_rows_sha256"],
        "existing_artifact_index_rows_preserved": sha256_of(_encode(after_artifact_rows))
        == baseline["artifact_rows_sha256"],
        "existing_object_keys_preserved": set(baseline["object_keys"]).issubset(after_keys),
    }
    if not all(result.values()):
        raise ValueError("导入后既有历史数据发生非预期变化", checks=result)
    return result


def _native_v3_verification(
    db: PlatformDatabase,
    index: MySQLArtifactIndex,
    remote: MinioArtifactBackend,
    source: dict[str, Any],
    evidence_dir: Path,
) -> dict[str, Any]:
    work = evidence_dir / "cache"
    work.mkdir()
    settings = EnterpriseSettings(
        artifacts_root=work,
        storage=StorageSettings(MINIO_MYSQL, remote.settings, index.settings),
        session_ttl_s=1800,
        auth_mode=AuthMode.OIDC,
        unified_scratch_image_id=None,
        unified_scratch_frozen_image_id=None,
        unified_scratch_advanced_image_id=None,
    )
    frontend = "http://127.0.0.1:8001"
    oidc = OidcClient(
        OidcSettings(
            issuer=frontend + "/_no_idp",
            client_id="v2archive-phase0-live",
            redirect_uri=frontend + "/api/v3/auth/callback",
        ),
        attempts=MemoryLoginAttemptStore(),
    )
    api = create_v3_app(
        settings=settings,
        database=db,
        artifacts=ArtifactStore(work, index=index, backend=remote),
        oidc=oidc,
        bind_host="127.0.0.1",
    )
    context = getattr(api.state, CONTEXT_ATTR)
    memory_sessions = SessionService(MemorySessionStore(), ttl_s=1800)
    setattr(api.state, CONTEXT_ATTR, replace(context, sessions=memory_sessions))
    context = getattr(api.state, CONTEXT_ATTR)
    owner = context.sessions.issue(context.authz.principal(OWNER, kind=PrincipalKind.USER))
    viewer = context.sessions.issue(context.authz.principal(VIEWER, kind=PrincipalKind.USER))
    stranger = context.sessions.issue(context.authz.principal(STRANGER, kind=PrincipalKind.USER))
    audit_before = _count(db, "platform_audit")

    with _api_loopback(api) as origin, httpx.Client(
        base_url=origin, headers=_session_headers(owner), timeout=60.0, trust_env=False,
    ) as client, httpx.Client(
        base_url=origin, headers=_session_headers(viewer), timeout=60.0, trust_env=False,
    ) as viewer_client, httpx.Client(
        base_url=origin, headers=_session_headers(stranger), timeout=60.0, trust_env=False,
    ) as stranger_client, httpx.Client(base_url=origin, timeout=60.0, trust_env=False) as anonymous:
        base = "/api/v3/workspaces/v2archive/phase0/fifo"
        run_url = f"{base}/legacy-runs/{source['run_id']}"
        mapping = _checked(client.get(f"{base}/legacy-runs"))
        assert any(item["legacy_run_id"] == source["run_id"] for item in mapping["items"])
        detail = _checked(client.get(run_url))
        assert detail["run_id"] == source["run_id"] and detail["status"] == "PASSED"
        assert detail["provenance_status"] == "legacy/unbound"
        assert detail["archive_classification"] == "legacy/unbound"
        assert detail["report_artifact"] is None
        report = _checked(client.get(f"{run_url}/report"))
        public_report = _public_report_checks(report)
        listing = _checked(client.get(f"{run_url}/artifacts"))
        public_names = {item["name"] for item in listing["items"]}
        assert listing["total"] == len(public_names) == detail["artifact_count"] == 6
        assert public_names == PUBLIC_ARTIFACT_NAMES

        visible = next(stage for stage in source["report"].stages if stage.stage == "visible")
        visible_xml = visible.simulation.results_xml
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
        assert viewer_download.status_code == 200 and viewer_download.content == downloaded.content

        hidden_execution = client.get(f"{run_url}/artifacts/fifo_v2_hidden_execution")
        hidden_stage = client.get(f"{run_url}/artifacts/fifo_v2_hidden_stage")
        private_report = client.get(f"{run_url}/artifacts/fifo_v2_report")
        export = client.get(f"{run_url}/export")
        wrong_version = client.get(
            f"{run_url}/artifacts/{visible_xml.name}", params={"version": visible_xml.version + 1},
        )
        unmapped = client.get(
            f"/api/v3/workspaces/v2archive/phase0/unmapped/legacy-runs/{source['run_id']}",
        )
        stranger_read = stranger_client.get(run_url)
        anonymous_read = anonymous.get(run_url)
        assert hidden_execution.status_code == private_report.status_code == 404
        assert hidden_stage.status_code == export.status_code == 404
        assert wrong_version.status_code == unmapped.status_code == 404
        assert stranger_read.status_code == 403
        assert anonymous_read.status_code == 401

    visible_assessment = assess_results_bytes(
        downloaded.content, expected_tests=visible.simulation.expected_tests,
    )
    hidden = next(stage for stage in source["report"].stages if stage.stage == "hidden")
    hidden_assessment = assess_results_bytes(
        source["objects"][hidden.simulation.results_xml.relative_path],
        expected_tests=hidden.simulation.expected_tests,
    )
    assert visible_assessment.verdict.value == hidden_assessment.verdict.value == "PASS"
    audit_after = _count(db, "platform_audit")
    return {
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
        "unmapped_workspace_status": unmapped.status_code,
        "non_member_shared_workspace_status": stranger_read.status_code,
        "anonymous_status": anonymous_read.status_code,
        "visible_xml": {
            "tests": visible_assessment.counts.tests,
            "failures": visible_assessment.counts.failures,
            "skipped": visible_assessment.counts.skipped,
            "verdict": visible_assessment.verdict.value,
            "checksum": visible_xml.checksum,
        },
        "hidden_xml": {
            "tests": hidden_assessment.counts.tests,
            "failures": hidden_assessment.counts.failures,
            "skipped": hidden_assessment.counts.skipped,
            "verdict": hidden_assessment.verdict.value,
            "checksum": hidden.simulation.results_xml.checksum,
        },
        "audit_rows_written": audit_after - audit_before,
        "sessions": "memory_only",
    }


def _sanitized(exc: BaseException, secrets_to_hide: tuple[str, ...]) -> str:
    message = str(exc)
    for secret in secrets_to_hide:
        if secret:
            message = message.replace(secret, "***")
    return message


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", default=DEFAULT_RUN_ID)
    parser.add_argument("--artifact-root", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--cold-backup", type=Path, default=DEFAULT_COLD_BACKUP)
    parser.add_argument("--probe-only", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-cda-test", action="store_true")
    args = parser.parse_args()
    if args.probe_only == args.apply:
        parser.error("必须且只能选择 --probe-only 或 --apply")
    if args.apply and not args.confirm_cda_test:
        parser.error("实时写入必须同时提供 --confirm-cda-test")

    suffix = uuid4().hex[:12]
    evidence_dir = ROOT / "scratch" / f"v2-retirement-phase0-live-import-{suffix}"
    evidence_dir.mkdir(mode=0o700)
    writes = {"database": 0, "bucket": 0}
    state: dict[str, Any] = {
        "step": "startup",
        "live_database_written": False,
        "live_bucket_written": False,
        "historical_bytes_rewritten": False,
        "checkpoint_written": False,
        "unified_runtime_enabled": False,
        "stage4_executed": False,
        "executor_started": False,
        "external_network_used": False,
        "real_model_key_used": False,
        "tests_or_reference_model_modified": False,
        "global_prune_used": False,
        "credentials_recorded": False,
    }
    platform: PlatformSettings | None = None
    mysql: MySQLSettings | None = None
    minio: MinioSettings | None = None
    try:
        state["step"] = "cold_backup"
        cold_backup = _verify_cold_backup(args.cold_backup)
        env = dict(os.environ)
        env["CDA_MYSQL_PROFILE"] = "test"
        load_service_environment(env=env)
        platform = PlatformSettings.from_env(env, profile="test")
        mysql = MySQLSettings.from_env(env, profile="test")
        minio = MinioSettings.from_env(env, profile="test")
        if platform is None or mysql is None or minio is None:
            raise ValueError("test storage profile 未配置")
        require_unified_schema_target(platform.database, profile=platform.profile, allow_test=True)
        require_same_mysql_target(platform, mysql, mode="实时历史导入")
        if platform.database != "cda_test" or minio.bucket != "cda-artifacts-test":
            raise ValueError("实时历史导入只允许精确 cda_test / cda-artifacts-test")
        if platform.profile is not DatabaseProfile.TEST or mysql.profile is not DatabaseProfile.TEST:
            raise ValueError("实时历史导入只允许 test profile")
        if minio.profile is not DatabaseProfile.TEST:
            raise ValueError("MinIO profile 必须是 test")

        state["step"] = "load_archive"
        candidate_path = ROOT / "scratch" / f"v2-retirement-phase0-archive-candidate-{args.run_id}.json"
        source = _load_local_archive(args.run_id, args.artifact_root.resolve(), candidate_path)
        source_run = _run_row(source)
        db = PlatformDatabase(platform)
        index = MySQLArtifactIndex(mysql)
        remote = MinioArtifactBackend(minio)

        state["step"] = "preflight"
        preflight = _preflight(db, index, remote, source, source_run)
        if args.probe_only:
            report = {
                "status": "PASS",
                "mode": "probe_only",
                "generated_at": datetime.now(UTC).isoformat(),
                "target": {
                    "profile": "test",
                    "database": platform.database,
                    "bucket": minio.bucket,
                    "run_id": source["run_id"],
                },
                "cold_backup": cold_backup,
                "preflight": preflight,
                "safety": state,
            }
            _write_json(evidence_dir / "probe.json", report)
            print(json.dumps({
                "status": "PASS",
                "mode": "probe_only",
                "evidence": str(evidence_dir / "probe.json"),
                "counts": preflight["baseline"]["counts"],
            }, ensure_ascii=False))
            return 0

        state["step"] = "import"
        imported = _import_archive(db, index, remote, source, source_run, writes)
        state["live_database_written"] = writes["database"] > 0
        state["live_bucket_written"] = writes["bucket"] > 0

        state["step"] = "baseline_verification"
        preserved = _verify_baseline_preserved(
            db, index, remote, source["run_id"], preflight["baseline"],
        )

        state["step"] = "native_v3_verification"
        native = _native_v3_verification(db, index, remote, source, evidence_dir)
        writes["database"] += native["audit_rows_written"]
        state["live_database_written"] = writes["database"] > 0

        state["step"] = "final_verification"
        if _count(db, "platform_unified_checkpoints") != 0:
            raise ValueError("最终核验发现统一 checkpoint")
        final_counts = {
            "platform_runs": _count(db, "platform_runs"),
            "artifacts": index.count(),
            "platform_unified_history": _count(db, "platform_unified_history"),
            "platform_legacy_runs": _count(db, "platform_legacy_runs"),
            "platform_unified_checkpoints": _count(db, "platform_unified_checkpoints"),
        }
        report = {
            "status": "PASS",
            "mode": "live_test_apply",
            "generated_at": datetime.now(UTC).isoformat(),
            "target": {
                "profile": "test",
                "database": platform.database,
                "bucket": minio.bucket,
                "run_id": source["run_id"],
            },
            "cold_backup": cold_backup,
            "schema": {"unified_migrations": preflight["unified_migrations"]},
            "before": preflight["baseline"]["counts"],
            "after": final_counts,
            "write_operations": writes,
            "import": imported,
            "preservation": preserved,
            "native_v3": native,
            "safety": state,
        }
        _write_json(evidence_dir / "verification.json", report)
        print(json.dumps({
            "status": "PASS",
            "evidence": str(evidence_dir / "verification.json"),
            "run_id": source["run_id"],
            "before": report["before"],
            "after": report["after"],
            "public_artifact_count": native["public_artifact_count"],
        }, ensure_ascii=False))
        return 0
    except BaseException as exc:
        state["live_database_written"] = writes["database"] > 0
        state["live_bucket_written"] = writes["bucket"] > 0
        secrets_to_hide = tuple(
            value for value in (
                None if platform is None else platform.password,
                None if mysql is None else mysql.password,
                None if minio is None else minio.secret_key,
                None if minio is None else minio.access_key,
            ) if value
        )
        failure = {
            "status": "FAIL",
            "mode": "probe_only" if args.probe_only else "live_test_apply",
            "generated_at": datetime.now(UTC).isoformat(),
            "step": state["step"],
            "error_type": type(exc).__name__,
            "error": _sanitized(exc, secrets_to_hide),
            "write_operations": writes,
            "safety": state,
        }
        _write_json(evidence_dir / "failure.json", failure)
        print(json.dumps({
            "status": "FAIL",
            "evidence": str(evidence_dir / "failure.json"),
            "step": state["step"],
            "error_type": type(exc).__name__,
        }, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        raise SystemExit(1) from None
