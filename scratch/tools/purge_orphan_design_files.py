"""清理测试残留的孤儿 ``platform_design_files`` 行。

只删同时满足以下条件的行，``--apply`` 才真正落库，默认 dry-run：

1. ``platform_designs`` 与 ``platform_design_revisions`` 中都不存在对应行；
2. ``scope_key`` 前缀属于集成测试作用域（``it-dm/``、``it-api-*``、``it-diff-*``）。

不触碰 ``platform_designs`` / ``platform_design_revisions`` / ``artifacts`` 索引。
"""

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

EVIDENCE = ROOT / "scratch" / "design-files-orphan-purge-result.json"
WHERE = (
    "d.design_id IS NULL AND r.design_revision_id IS NULL AND "
    "(f.scope_key LIKE 'it-dm/%%' OR f.scope_key LIKE 'it-api-%%' OR f.scope_key LIKE 'it-diff-%%')"
)
FROM = (
    " FROM platform_design_files f "
    "LEFT JOIN platform_designs d ON d.design_id = f.design_id "
    "LEFT JOIN platform_design_revisions r ON r.design_revision_id = f.design_revision_id "
    f"WHERE {WHERE}"
)


def main(argv: list[str]) -> int:
    apply = "--apply" in argv
    env = dict(os.environ)
    load_service_environment(env=env)
    env["CDA_MYSQL_PROFILE"] = "test"
    platform = PlatformSettings.from_env(env, profile="test")
    if platform is None or "test" not in platform.database:
        raise SystemExit("test storage profile 未配置")
    db = PlatformDatabase(platform)

    with db.connection() as conn:
        total_before = int(db.fetch_all(conn, "SELECT COUNT(*) AS n FROM platform_design_files")[0]["n"])
        matched = int(db.fetch_all(conn, f"SELECT COUNT(*) AS n{ FROM }")[0]["n"])

    deleted = 0
    if apply and matched:
        with db.transaction() as conn:
            deleted = db.execute(conn, f"DELETE f{ FROM }")

    with db.connection() as conn:
        total_after = int(db.fetch_all(conn, "SELECT COUNT(*) AS n FROM platform_design_files")[0]["n"])

    payload = {
        "database": platform.database,
        "mode": "apply" if apply else "dry-run",
        "total_before": total_before,
        "matched_orphans": matched,
        "deleted": deleted,
        "total_after": total_after,
        "criteria": WHERE,
    }
    EVIDENCE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
