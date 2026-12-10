"""只读统计 ``platform_design_files`` 的孤儿行（design / revision 已不存在）。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v3.serve import load_service_environment
from app.persistence.platform_db import PlatformDatabase, PlatformSettings

EVIDENCE = ROOT / "scratch" / "design-files-orphan-probe.json"


def main() -> int:
    env = dict(os.environ)
    load_service_environment(env=env)
    env["CDA_MYSQL_PROFILE"] = "test"
    platform = PlatformSettings.from_env(env, profile="test")
    if platform is None or "test" not in platform.database:
        raise SystemExit("test storage profile 未配置")
    db = PlatformDatabase(platform)

    queries = {
        "total": "SELECT COUNT(*) AS n FROM platform_design_files",
        "orphan_of_designs": (
            "SELECT COUNT(*) AS n FROM platform_design_files f "
            "LEFT JOIN platform_designs d ON d.design_id = f.design_id "
            "WHERE d.design_id IS NULL"
        ),
        "orphan_of_revisions": (
            "SELECT COUNT(*) AS n FROM platform_design_files f "
            "LEFT JOIN platform_design_revisions r ON r.design_revision_id = f.design_revision_id "
            "WHERE r.design_revision_id IS NULL"
        ),
        "distinct_design_ids": "SELECT COUNT(DISTINCT design_id) AS n FROM platform_design_files",
        "distinct_scope_prefixes": (
            "SELECT SUBSTRING_INDEX(scope_key, '/', 1) AS prefix, COUNT(*) AS n "
            "FROM platform_design_files GROUP BY prefix ORDER BY n DESC"
        ),
    }
    payload: dict[str, object] = {"database": platform.database}
    with db.connection() as conn:
        for name, sql in queries.items():
            rows = [dict(row) for row in db.fetch_all(conn, sql)]
            payload[name] = rows[0]["n"] if len(rows) == 1 and "n" in rows[0] and name != "distinct_scope_prefixes" else rows
    EVIDENCE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
