#!/usr/bin/env python3
"""回答「工作台里为什么只有 FIFO / r1」：直接读当前隔离库的设计与版本行。

只读，凭据从一次性 MySQL 容器环境取，不打印。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p15_probe_run import database_connection  # noqa: E402


def main() -> int:
    conn = database_connection()
    print(f"实例库 = {conn.db.decode() if isinstance(conn.db, bytes) else conn.db}")
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'platform_%design%'")
        tables = [list(r.values())[0] for r in cur.fetchall()]
        print(f"设计相关表 = {tables}")

        for tbl in tables:
            cur.execute(f"SELECT COUNT(*) AS n FROM `{tbl}`")  # noqa: S608 —— 表名来自 SHOW TABLES
            print(f"  {tbl}: {cur.fetchone()['n']} 行")

        if "platform_designs" in tables:
            cur.execute("SELECT design_id, design_key, display_name, head_revision_id, "
                        "created_at FROM platform_designs ORDER BY created_at")
            for row in cur.fetchall():
                print(f"  DESIGN {row['design_id']} key={row['design_key']!r} "
                      f"name={row['display_name']!r} head={row['head_revision_id']} "
                      f"created={row['created_at']}")

        if "platform_unified_design_heads" in tables:
            cur.execute("SELECT design_id, scope_key, head_revision_id, head_seq "
                        "FROM platform_unified_design_heads ORDER BY design_id")
            for row in cur.fetchall():
                print(f"  HEAD {row['design_id']} rev={row['head_revision_id']} "
                      f"seq={row['head_seq']} scope={row['scope_key']}")
        if "platform_unified_revisions" in tables:
            cur.execute("SELECT design_revision_id, design_id, seq, entry_file, top_module, "
                        "file_count, message, created_at FROM platform_unified_revisions "
                        "ORDER BY created_at")
            for row in cur.fetchall():
                print(f"  UNIFIED REV {row['design_revision_id']} design={row['design_id']} "
                      f"seq={row['seq']} top={row['top_module']} entry={row['entry_file']} "
                      f"files={row['file_count']} message={row['message']!r}")
        if "platform_unified_design_files" in tables:
            cur.execute("SELECT design_revision_id, design_id, path, role, file_digest, size_bytes "
                        "FROM platform_unified_design_files ORDER BY design_id, path")
            for row in cur.fetchall():
                print(f"  RTL {row['design_id']} rev={row['design_revision_id']} "
                      f"{row['role']} {row['path']} bytes={row['size_bytes']} {row['file_digest']}")

        rev = next((t for t in tables if "revision" in t), None)
        if rev:
            cols = describe(cur, rev)
            id_col = next((c for c in cols if "revision_id" in c), cols[0])
            name_col = next((c for c in cols if c in ("label", "revision_label", "top_module")), None)
            sel = f"{id_col}" + (f", {name_col}" if name_col else "")
            cur.execute(f"SELECT {sel}, design_id FROM `{rev}` ORDER BY created_at")  # noqa: S608
            for row in cur.fetchall():
                print(f"  REV {row[id_col]} design={str(row['design_id'])[:12]} "
                      + (f"{name_col}={row.get(name_col)!r}" if name_col else ""))
    conn.close()
    return 0


def describe(cur, table: str) -> list[str]:
    cur.execute(f"DESCRIBE `{table}`")  # noqa: S608 —— 表名来自 SHOW TABLES
    return [row["Field"] for row in cur.fetchall()]


if __name__ == "__main__":
    raise SystemExit(main())
