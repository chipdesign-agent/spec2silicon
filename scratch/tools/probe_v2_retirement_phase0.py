"""只读探测旧 v2 退役阶段 0 的实时环境；不写库、不打印凭据。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v3.config import EnterpriseSettings
from app.api.v3.serve import load_service_environment
from app.persistence.platform_db import PlatformDatabase, PlatformSettings


def _rows(database: PlatformDatabase, sql: str, params: tuple[object, ...] = ()) -> list[dict[str, Any]]:
    with database.connection() as conn:
        return list(database.fetch_all(conn, sql, params))


def _count(database: PlatformDatabase, table: str) -> int | None:
    try:
        return int(_rows(database, f"SELECT COUNT(*) AS total FROM `{table}`")[0]["total"])
    except Exception as exc:  # noqa: BLE001 - 探测必须记录真实不可用原因
        return {"error_type": type(exc).__name__}


def main() -> int:
    env: dict[str, str] = dict(os.environ)
    sources = load_service_environment(env=env)
    settings = EnterpriseSettings.from_env(env)
    platform = PlatformSettings.from_env(env)
    if platform is None:
        print(json.dumps({"status": "BLOCKED", "reason": "平台数据库未配置"}, ensure_ascii=False))
        return 2

    database = PlatformDatabase(platform)
    schema_inventory = _rows(
        database,
        "SELECT table_schema,table_name FROM information_schema.tables "
        "WHERE LEFT(table_schema,3)='cda' AND table_name IN "
        "('platform_runs','platform_unified_history','platform_unified_runs','platform_legacy_runs',"
        "'platform_workspaces','platform_memberships','platform_sessions') "
        "ORDER BY table_schema,table_name",
    )
    tables = (
        "platform_runs",
        "platform_unified_history",
        "platform_unified_runs",
        "platform_legacy_runs",
        "platform_workspaces",
        "platform_memberships",
        "platform_sessions",
    )
    workspaces = _rows(
        database,
        "SELECT tenant_id,project_id,workspace_id,owner_subject,visibility,created_at "
        "FROM platform_workspaces ORDER BY created_at DESC LIMIT 20",
    )
    mappings = _rows(
        database,
        "SELECT legacy_run_id,tenant_id,project_id,workspace_id,owner_subject,mapped_by,note,mapped_at "
        "FROM platform_legacy_runs ORDER BY mapped_at DESC LIMIT 20",
    )
    recent_runs = _rows(
        database,
        "SELECT run_id,design,status,submitted_at,finished_at,counts_text,"
        "report_ref_json IS NOT NULL AS has_report FROM platform_runs "
        "ORDER BY submitted_at DESC LIMIT 20",
    )
    try:
        history_candidates: list[dict[str, Any]] | dict[str, str] = _rows(
            database,
            "SELECT h.legacy_id,h.classification,h.legacy_state,r.design,r.status,r.submitted_at,"
            "h.report_ref_json IS NOT NULL AS has_report,"
            "JSON_UNQUOTE(JSON_EXTRACT(h.evidence_json,'$.evidence_invalid')) AS evidence_invalid "
            "FROM platform_unified_history h JOIN platform_runs r ON BINARY r.run_id=BINARY h.legacy_id "
            "WHERE h.source='v2_mysql' ORDER BY r.submitted_at DESC LIMIT 20",
        )
    except Exception as exc:  # noqa: BLE001 - 缺表必须作为真实探测结果记录
        history_candidates = {"error_type": type(exc).__name__}
    payload = {
        "status": "PASS",
        "configuration": {
            "sources": [{"label": label, "keys": keys} for label, keys in sources],
            "auth_mode": settings.auth_mode.value,
            "legacy_api": settings.legacy_api,
            "storage_backend": settings.storage.backend,
            "mysql_profile": platform.profile.value,
            "unified_scratch_image_id": settings.unified_scratch_image_id,
            "unified_scratch_frozen_image_id": settings.unified_scratch_frozen_image_id,
            "unified_scratch_advanced_image_id": settings.unified_scratch_advanced_image_id,
            "local_dev_username_configured": bool(settings.local_dev_username),
            "local_dev_password_hash_configured": bool(settings.local_dev_password_hash),
        },
        "table_counts": {table: _count(database, table) for table in tables},
        "schema_inventory": schema_inventory,
        "workspaces": workspaces,
        "legacy_mappings": mappings,
        "recent_runs": recent_runs,
        "history_candidates": history_candidates,
        "safety": {
            "database_written": False,
            "credentials_recorded": False,
            "executor_started": False,
            "historical_bytes_rewritten": False,
        },
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
