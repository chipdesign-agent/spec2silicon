"""只读巡检主平台库的身份与工作区现状，用于浏览器验收前的环境确认。

用法（在已配好 env 的 v3 容器内执行，凭证全部来自容器环境，脚本不含任何密钥）：
    docker exec cda-v3 /opt/eda/env/bin/python /repo/scratch/tools/probe_platform_ids.py
"""

from __future__ import annotations

import os

import pymysql


def main() -> None:
    conn = pymysql.connect(
        host=os.environ.get("CDA_MYSQL_MAIN_HOST", "mysql"),
        port=int(os.environ.get("CDA_MYSQL_MAIN_PORT", "3306")),
        user=os.environ["CDA_MYSQL_MAIN_USER"],
        password=os.environ["CDA_MYSQL_MAIN_PASSWORD"],
        database=os.environ.get("CDA_MYSQL_MAIN_DATABASE", "cda_main"),
    )
    cur = conn.cursor()
    print("== tenants ==")
    cur.execute("SELECT tenant_id, display_name FROM platform_tenants ORDER BY tenant_id")
    for row in cur.fetchall():
        print("  ", row)
    print("== memberships ==")
    cur.execute(
        "SELECT subject, scope_key, scope_level, role, source"
        " FROM platform_memberships ORDER BY subject, scope_level, scope_key"
    )
    for row in cur.fetchall():
        print("  ", row)
    print("== workspaces (recent 15) ==")
    cur.execute(
        "SELECT tenant_id, project_id, workspace_id, owner_subject, visibility, display_name"
        " FROM platform_workspaces ORDER BY created_at DESC LIMIT 15"
    )
    for row in cur.fetchall():
        print("  ", row)
    print("== designs per workspace (recent 10) ==")
    cur.execute(
        "SELECT scope_key, design_id, design_key, top_module, updated_at"
        " FROM platform_designs ORDER BY updated_at DESC LIMIT 10"
    )
    for row in cur.fetchall():
        print("  ", row)
    print("== local tokens ==")
    cur.execute("SELECT subject, name, revoked_at IS NOT NULL AS revoked FROM platform_local_tokens ORDER BY subject")
    for row in cur.fetchall():
        print("  ", row)
    conn.close()


if __name__ == "__main__":
    main()
