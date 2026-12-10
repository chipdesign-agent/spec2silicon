"""只读核对当前 MySQL test profile 的库表状态，不输出凭据。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v3.serve import load_service_environment
from app.persistence.platform_db import PlatformSettings


def main() -> int:
    env = dict(os.environ)
    load_service_environment(env=env)
    settings = PlatformSettings.from_env(env, profile="test")
    if settings is None:
        raise SystemExit("test profile 未配置")
    print(f"target host={settings.host} port={settings.port} database={settings.database}")
    connection = pymysql.connect(
        host=settings.host,
        port=settings.port,
        user=settings.user,
        password=settings.password,
        database=settings.database,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT table_schema,COUNT(*) AS n FROM information_schema.tables "
                "WHERE table_schema IN ('cda_test','cda_main','cda_scratch') "
                "GROUP BY table_schema ORDER BY table_schema"
            )
            print("schema_table_counts", cursor.fetchall())
            cursor.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='cda_test' ORDER BY table_name"
            )
            print("cda_test_tables", [row[0] for row in cursor.fetchall()])
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
