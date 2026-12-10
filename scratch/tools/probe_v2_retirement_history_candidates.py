"""只读诊断旧 v2 退役阶段 0 的全部历史候选质量。"""
# ruff: noqa: E402 - 直接执行脚本时需要先注入仓库根，再导入 app 模块。
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pydantic import ValidationError

from app.api.v3.config import EnterpriseSettings
from app.api.v3.serve import load_service_environment
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.workflow_report_v2 import WorkflowReportV2
from app.persistence.artifact_index import MySQLArtifactIndex
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.unified_backup import _check_sidecar, _meta_key
from app.storage.artifact_store import sha256_of
from app.storage.minio_backend import MinioArtifactBackend

MAX_VERIFY_BYTES = 64 * 1024 * 1024


def _rows(database: PlatformDatabase, sql: str, params: tuple[object, ...] = ()) -> list[dict[str, Any]]:
    with database.connection() as conn:
        return list(database.fetch_all(conn, sql, params))


def _validation_summary(exc: ValidationError) -> dict[str, Any]:
    errors = exc.errors(include_url=False)
    return {
        "error_count": len(errors),
        "errors": [
            {"location": list(error.get("loc", ())), "type": error.get("type")}
            for error in errors[:8]
        ],
    }


def _inspect_candidate(
    run: dict[str, Any],
    database: PlatformDatabase,
    index: MySQLArtifactIndex,
    remote: MinioArtifactBackend,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "run_id": run["run_id"],
        "design": run["design"],
        "status": run["status"],
        "submitted_at": str(run["submitted_at"]),
        "has_report_ref": run["report_ref_json"] is not None,
    }
    if run["report_ref_json"] is None:
        item["reason"] = "missing_report_ref"
        return item
    rows = _rows(
        database,
        f"SELECT * FROM `{index.settings.table}` WHERE run_id=%s ORDER BY name,version",
        (run["run_id"],),
    )
    item["artifact_rows"] = len(rows)
    item["artifact_bytes"] = sum(int(row["size_bytes"]) for row in rows)
    if not rows:
        item["reason"] = "missing_artifact_index"
        return item
    try:
        ref = ArtifactRef.model_validate_json(run["report_ref_json"])
        item["report_ref"] = {
            "name": ref.name,
            "version": ref.version,
            "kind": ref.kind.value,
            "checksum": ref.checksum,
            "size_bytes": ref.size_bytes,
        }
    except Exception as exc:  # noqa: BLE001 - 诊断必须记录真实不可用原因
        item["reason"] = "invalid_report_ref"
        item["error_type"] = type(exc).__name__
        return item
    row = next(
        (entry for entry in rows if entry["name"] == ref.name and int(entry["version"]) == ref.version),
        None,
    )
    if row is None or row["checksum"] != ref.checksum:
        item["reason"] = "report_not_indexed"
        return item
    try:
        raw = remote.get(ref.relative_path)
        sidecar = remote.get(_meta_key(ref.relative_path))
        item["report_bytes"] = len(raw)
        item["report_checksum_ok"] = sha256_of(raw) == ref.checksum
        item["report_size_ok"] = len(raw) == ref.size_bytes
        _check_sidecar(sidecar, ref)
        item["sidecar_ok"] = True
    except Exception as exc:  # noqa: BLE001 - 诊断必须记录真实不可用原因
        item["reason"] = "report_bytes_unavailable"
        item["error_type"] = type(exc).__name__
        return item
    if not item["report_checksum_ok"] or not item["report_size_ok"]:
        item["reason"] = "report_bytes_mismatch"
        return item
    try:
        decoded = json.loads(raw)
        item["report_json_type"] = type(decoded).__name__
        if isinstance(decoded, dict):
            item["report_top_level_keys"] = sorted(str(key) for key in decoded)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        item["reason"] = "invalid_report_json"
        item["error_type"] = type(exc).__name__
        return item
    try:
        report = WorkflowReportV2.model_validate_json(raw)
    except ValidationError as exc:
        item["reason"] = "invalid_workflow_report"
        item["error_type"] = type(exc).__name__
        item["validation"] = _validation_summary(exc)
        return item
    except ValueError as exc:
        item["reason"] = "invalid_workflow_report"
        item["error_type"] = type(exc).__name__
        return item
    item["report_identity_ok"] = report.run_id == run["run_id"] and report.design == run["design"]
    item["report_kind_ok"] = ref.kind is ArtifactKind.REPORT
    if not item["report_identity_ok"] or not item["report_kind_ok"]:
        item["reason"] = "report_identity_or_kind_mismatch"
        return item
    if item["artifact_bytes"] > MAX_VERIFY_BYTES:
        item["reason"] = "artifact_copy_budget_exceeded"
        return item
    bad: list[dict[str, Any]] = []
    for entry in rows:
        try:
            entry_ref = ArtifactRef.from_manifest({k: v for k, v in entry.items() if k != "object_key"})
            entry_raw = remote.get(entry["object_key"])
            entry_sidecar = remote.get(_meta_key(entry["object_key"]))
            if len(entry_raw) != int(entry["size_bytes"]) or sha256_of(entry_raw) != entry["checksum"]:
                bad.append({"name": entry["name"], "version": entry["version"], "reason": "bytes_mismatch"})
            _check_sidecar(entry_sidecar, entry_ref)
        except Exception as exc:  # noqa: BLE001 - 单个坏 Artifact 不能隐藏其它候选
            bad.append({
                "name": entry["name"],
                "version": entry["version"],
                "reason": type(exc).__name__,
            })
    item["bad_artifacts"] = bad
    item["eligible"] = not bad
    if bad:
        item["reason"] = "artifact_bytes_or_sidecar_invalid"
    return item


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="写入新的 JSON 证据文件；拒绝覆盖")
    args = parser.parse_args()

    env = dict(os.environ)
    env["CDA_MYSQL_PROFILE"] = "test"
    load_service_environment(env=env)
    settings = EnterpriseSettings.from_env(env)
    platform = PlatformSettings.from_env(env)
    assert platform is not None and settings.storage.mysql is not None and settings.storage.minio is not None
    db = PlatformDatabase(platform)
    index = MySQLArtifactIndex(settings.storage.mysql)
    remote = MinioArtifactBackend(settings.storage.minio)
    runs = _rows(
        db,
        "SELECT run_id,design,status,submitted_at,report_ref_json FROM platform_runs "
        "ORDER BY submitted_at DESC",
    )
    candidates = [
        _inspect_candidate(run, db, index, remote)
        for run in runs
        if run["report_ref_json"] is not None
    ]
    status_counts = Counter(str(run["status"]) for run in runs)
    report_ref_counts = Counter(str(run["status"]) for run in runs if run["report_ref_json"] is not None)
    missing = [str(run["run_id"]) for run in runs if run["report_ref_json"] is None]
    history_tables = _rows(
        db,
        "SELECT table_name AS table_name FROM information_schema.tables "
        "WHERE table_schema=DATABASE() AND table_name IN ('platform_unified_history','platform_legacy_runs')",
    )
    present = {str(row["table_name"]) for row in history_tables}
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "status": "PASS",
        "profile": "test",
        "run_count": len(runs),
        "status_counts": dict(sorted(status_counts.items())),
        "report_ref_counts": dict(sorted(report_ref_counts.items())),
        "missing_report_ref_count": len(missing),
        "missing_report_ref_run_ids": missing[:50],
        "tables": {
            "platform_unified_history": "platform_unified_history" in present,
            "platform_legacy_runs": "platform_legacy_runs" in present,
        },
        "candidate_count": len(candidates),
        "eligible_candidates": [item["run_id"] for item in candidates if item.get("eligible")],
        "candidates": candidates,
        "safety": {
            "database_written": False,
            "bucket_written": False,
            "credentials_recorded": False,
            "historical_bytes_rewritten": False,
            "executor_started": False,
        },
    }
    if args.output is not None:
        with args.output.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        print(json.dumps({
            "status": "PASS",
            "output": str(args.output),
            "run_count": len(runs),
            "status_counts": payload["status_counts"],
            "candidate_count": len(candidates),
            "eligible_candidates": payload["eligible_candidates"],
            "tables": payload["tables"],
        }, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
