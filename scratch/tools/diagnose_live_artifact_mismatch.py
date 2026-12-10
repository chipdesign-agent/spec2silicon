"""只读诊断实时 test 备份发现的对象与索引摘要不一致。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v3.serve import load_service_environment
from app.models.artifacts import ArtifactRef
from app.persistence.artifact_index import MySQLSettings
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

REFERENCE_FIELDS = (
    ("platform_design_files", "artifact_json"),
    ("platform_design_revisions", "manifest_ref_json"),
    ("platform_run_design_bindings", "manifest_ref_json"),
    ("platform_run_design_bindings", "inputs_json"),
    ("platform_canvas_proposals", "patch_ref_json"),
    ("platform_runs", "report_ref_json"),
)


def _sha(raw: bytes) -> str:
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


def _rows(db: PlatformDatabase, sql: str, params: tuple[object, ...] = ()) -> list[dict[str, Any]]:
    with db.connection() as conn:
        return list(db.fetch_all(conn, sql, params))


def _table_names(db: PlatformDatabase) -> set[str]:
    return {
        str(row["TABLE_NAME"])
        for row in _rows(
            db,
            "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()",
        )
    }


def _refs(value: Any) -> Iterator[ArtifactRef]:
    if isinstance(value, dict):
        required = {
            "run_id", "name", "version", "filename", "checksum", "size_bytes",
            "media_type", "kind",
        }
        if required.issubset(value):
            try:
                yield ArtifactRef.from_manifest(value)
                return
            except (ValueError, KeyError, TypeError):
                pass
        for nested in value.values():
            yield from _refs(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _refs(nested)


def _row_identity(row: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id", "design_id", "design_revision_id", "run_id", "scope_key", "path",
        "attempt_id", "job_id",
    )
    return {key: row[key] for key in keys if key in row}


def _references(
    db: PlatformDatabase,
    remote: MinioArtifactBackend,
    entries: dict[str, ArtifactRef],
    targets: set[str],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    found: dict[str, list[dict[str, Any]]] = {key: [] for key in targets}
    counts: Counter[str] = Counter()
    tables = _table_names(db)
    for table, field in REFERENCE_FIELDS:
        if table not in tables:
            continue
        for row in _rows(db, f"SELECT * FROM `{table}`"):
            raw_field = row.get(field)
            if raw_field is None:
                continue
            value = json.loads(raw_field) if isinstance(raw_field, (str, bytes)) else raw_field
            for ref in _refs(value):
                counts["direct_refs"] += 1
                indexed = entries.get(ref.relative_path)
                if indexed is not None and (
                    indexed.checksum != ref.checksum or indexed.size_bytes != ref.size_bytes
                ):
                    counts["reference_index_mismatch"] += 1
                if ref.relative_path in targets:
                    found[ref.relative_path].append({
                        "table": table,
                        "field": field,
                        "row": _row_identity(row),
                        "reference_uri": ref.uri,
                    })
                if field in {"manifest_ref_json", "report_ref_json", "patch_ref_json"}:
                    try:
                        payload = json.loads(remote.get(ref.relative_path))
                    except (OSError, ValueError):
                        counts["unreadable_referenced_object"] += 1
                        continue
                    for nested in _refs(payload):
                        counts["nested_refs"] += 1
                        if nested.relative_path in targets:
                            found[nested.relative_path].append({
                                "table": table,
                                "field": field,
                                "row": _row_identity(row),
                                "via": ref.uri,
                                "reference_uri": nested.uri,
                            })
    return found, dict(counts)


def main() -> int:
    env = dict(os.environ)
    load_service_environment(env=env)
    env["CDA_MYSQL_PROFILE"] = "test"
    platform = PlatformSettings.from_env(env, profile="test")
    mysql = MySQLSettings.from_env(env, profile="test")
    minio = MinioSettings.from_env(env, profile="test")
    if platform is None or mysql is None or minio is None:
        raise SystemExit("test storage profile 未配置")
    db = PlatformDatabase(platform)
    remote = MinioArtifactBackend(minio)
    try:
        bucket_versioning = remote._client.get_bucket_versioning(minio.bucket).status
    except Exception as exc:  # noqa: BLE001 - 只读诊断记录真实不可用原因
        bucket_versioning = f"unavailable:{type(exc).__name__}"
    rows = _rows(db, f"SELECT * FROM `{mysql.table}` ORDER BY object_key")
    entries = {
        str(row["object_key"]): ArtifactRef.from_manifest(
            {key: value for key, value in row.items() if key != "object_key"}
        )
        for row in rows
    }
    from app.persistence.unified_backup import _check_sidecar, _meta_key
    from tests.integration import test_design_api_mysql, test_design_diff_mysql

    candidates = {
        (_sha(raw), len(raw)): raw
        for fixture in (test_design_api_mysql, test_design_diff_mysql)
        for raw in (fixture.ENTRY.encode(), fixture.UPDATED.encode())
    }
    injected = _sha(b"module fifo; tampered endmodule\n")
    retained = {
        str(row["design_id"])
        for row in _rows(db, "SELECT design_id FROM platform_designs")
    }
    checks: Counter[str] = Counter()
    errors: list[dict[str, Any]] = []
    for key, ref in entries.items():
        try:
            raw = remote.get(key)
        except Exception as exc:
            checks["missing_or_unreadable_object"] += 1
            errors.append({
                "key": key, "issue": "missing_or_unreadable_object",
                "exception": type(exc).__name__,
            })
        else:
            actual = _sha(raw)
            if len(raw) == ref.size_bytes and actual == ref.checksum:
                checks["valid_object"] += 1
            else:
                checks["object_mismatch"] += 1
                errors.append({
                    "key": key,
                    "issue": "object_mismatch",
                    "expected_bytes": ref.size_bytes,
                    "actual_bytes": len(raw),
                    "expected_sha256": ref.checksum.removeprefix("sha256:"),
                    "actual_sha256": actual.removeprefix("sha256:"),
                    "matches_test_tamper_bytes": actual == injected,
                    "exact_test_fixture": (ref.checksum, ref.size_bytes) in candidates,
                    "has_retained_design": ref.run_id.removeprefix("design-") in retained,
                })
        try:
            _check_sidecar(remote.get(_meta_key(key)), ref)
        except Exception as exc:
            checks["invalid_sidecar"] += 1
            errors.append({
                "key": key, "issue": "invalid_sidecar", "exception": type(exc).__name__,
            })
        else:
            checks["valid_sidecar"] += 1
    targets = {item["key"] for item in errors if item["issue"] == "object_mismatch"}
    references, reference_counts = _references(db, remote, entries, targets)
    for item in errors:
        if item["issue"] == "object_mismatch":
            item["references"] = references[item["key"]]
    historical_run_ids = {
        str(row["run_id"]) for row in _rows(db, "SELECT run_id FROM platform_runs")
    }
    historical_refs = [ref for ref in entries.values() if ref.run_id in historical_run_ids]
    mismatch_categories = Counter(
        (
            bool(item.get("matches_test_tamper_bytes")),
            bool(item.get("exact_test_fixture")),
            bool(item.get("has_retained_design")),
        )
        for item in errors
        if item["issue"] == "object_mismatch"
    )
    payload = {
        "profile": "test",
        "database": platform.database,
        "bucket": minio.bucket,
        "bucket_versioning": bucket_versioning,
        "artifact_count": len(entries),
        "historical_run_artifact_count": len(historical_refs),
        "historical_run_artifact_bytes": sum(ref.size_bytes for ref in historical_refs),
        "historical_run_mismatch_count": sum(
            ref.relative_path in targets for ref in historical_refs
        ),
        "object_checks": dict(checks),
        "reference_checks": reference_counts,
        "mismatch_count": len(targets),
        "referenced_mismatch_count": sum(bool(items) for items in references.values()),
        "mismatch_categories": [
            {
                "matches_test_tamper_bytes": key[0],
                "exact_test_fixture": key[1],
                "has_retained_design": key[2],
                "count": count,
            }
            for key, count in sorted(mismatch_categories.items())
        ],
        "errors": errors,
    }
    evidence = ROOT / "scratch" / "v2-retirement-phase0-live-artifact-diagnosis.json"
    evidence.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    summary = {key: value for key, value in payload.items() if key != "errors"}
    summary["evidence"] = str(evidence.relative_to(ROOT))
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
