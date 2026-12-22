#!/usr/bin/env python3
"""只读取证：P15 隔离栈里那个 Run 为什么没被 Worker 派发。

凭据从 `docker inspect` 读回一次性 MySQL 容器自己的环境（不落盘、不打印），
仅用于查询 scratch 隔离库的状态表，绝不触碰实时库。
"""
from __future__ import annotations

import subprocess
import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = ROOT / "scratch"


def instance_state() -> dict[str, object]:
    """Select the single currently configured isolated instance, never a stale suffix hint."""
    candidates = []
    for path in STATE_DIR.glob("unified-live-*/instance.json"):
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (state.get("suffix") == path.parent.name.removeprefix("unified-live-")
                and state.get("schema") == f"cda_unified_scratch_{state.get('suffix')}"
                and isinstance(state.get("containers"), dict)):
            candidates.append(state)
    active = []
    for state in candidates:
        mysql = state["containers"].get("mysql")
        if not isinstance(mysql, str):
            continue
        result = subprocess.run(["docker", "inspect", "--format", "{{.State.Running}}", mysql],
                                capture_output=True, text=True, check=False, timeout=10)
        if result.returncode == 0 and result.stdout.strip() == "true":
            active.append(state)
    if len(active) != 1:
        raise SystemExit(f"需要唯一运行中的隔离实例，当前找到 {len(active)} 个")
    return active[0]


def database_connection():
    import pymysql

    state = instance_state()
    mysql = state["containers"]["mysql"]
    schema = state["schema"]
    return pymysql.connect(host="127.0.0.1", port=published(mysql, "3306/tcp"), user="root",
                           password=env_of(mysql, "MYSQL_ROOT_PASSWORD"), database=schema,
                           cursorclass=pymysql.cursors.DictCursor)


def env_of(name: str, key: str) -> str:
    out = subprocess.run(  # noqa: S603, PLW1510
        ["docker", "inspect", "--type", "container", "--format",
         "{{range .Config.Env}}{{println .}}{{end}}", name],
        capture_output=True, text=True, check=True,
    ).stdout
    for line in out.splitlines():
        head, _, value = line.partition("=")
        if head == key:
            return value
    raise SystemExit(f"{name} 的环境里没有 {key}")


def published(name: str, private: str) -> int:
    out = subprocess.run(  # noqa: S603, PLW1510
        ["docker", "port", name, private], capture_output=True, text=True, check=True
    ).stdout
    for line in out.splitlines():
        tail = line.rsplit(":", 1)[-1].strip()
        if tail.isdigit():
            return int(tail)
    raise SystemExit(f"{name} 没有 {private} 映射")


def main() -> int:
    conn = database_connection()
    schema = conn.db.decode() if isinstance(conn.db, bytes) else conn.db
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES")
        tables = [list(row.values())[0] for row in cur.fetchall()]
        unified = [t for t in tables if "unified" in t or "job" in t or "host" in t or "quota" in t]
        print(f"schema={schema} 相关表: {unified}")

        cur.execute("SELECT run_id, state, workflow_id, created_at FROM platform_unified_runs "
                    "ORDER BY created_at DESC LIMIT 5")
        runs = cur.fetchall()
        for row in runs:
            print(f"RUN {row['run_id']} state={row['state']} wf={row['workflow_id']} "
                  f"created={row['created_at']}")

        for table in unified:
            if table == "platform_unified_runs":
                continue
            with conn.cursor() as desc:
                desc.execute(f"DESCRIBE `{table}`")  # noqa: S608
                cols = [row["Field"] for row in desc.fetchall()]
            cur.execute(f"SELECT COUNT(*) AS c FROM `{table}`")  # noqa: S608 - 表名来自 SHOW TABLES
            count = cur.fetchone()["c"]
            print(f"TABLE {table}: rows={count} cols={cols[:12]}")
            if count and any(k in cols for k in ("state", "status", "phase")):
                key = next(k for k in ("state", "status", "phase") if k in cols)
                cur.execute(f"SELECT `{key}` AS k, COUNT(*) AS c FROM `{table}` GROUP BY `{key}`")  # noqa: S608
                print(f"   分组 by {key}: {cur.fetchall()}")
                if "run_id" in cols and runs:
                    cur.execute(f"SELECT * FROM `{table}` WHERE run_id=%s LIMIT 3", (runs[0]["run_id"],))  # noqa: S608
                    for row in cur.fetchall():
                        print("   行:", {k: str(v)[:60] for k, v in row.items()})
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
