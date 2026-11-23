"""只读探测：MySQL 平台库与 MinIO 桶是否可用（不建表、不写对象、不打印凭据）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.runtime.env import load_env_file  # noqa: E402


def main() -> int:
    load_env_file(ROOT / ".env")
    env = os.environ
    status = 0
    try:
        import pymysql

        conn = pymysql.connect(
            host=env["CDA_MYSQL_HOST"],
            port=int(env.get("CDA_MYSQL_PORT", "3306")),
            user=env["CDA_MYSQL_USER"],
            password=env.get("CDA_MYSQL_PASSWORD", ""),
            database=env["CDA_MYSQL_DATABASE"],
            connect_timeout=5,
        )
        cursor = conn.cursor()
        cursor.execute(
            "SELECT VERSION(), DATABASE(), (SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = DATABASE())"
        )
        version, database, tables = cursor.fetchone()
        print(f"MYSQL OK version={version} database={database} tables={tables}")
        conn.close()
    except Exception as exc:  # noqa: BLE001 - 探测只报告可用性
        print(f"MYSQL NOT_AVAILABLE {type(exc).__name__}")
        status = 1
    try:
        from minio import Minio

        client = Minio(
            env["CDA_MINIO_ENDPOINT"],
            access_key=env["CDA_MINIO_ACCESS_KEY"],
            secret_key=env["CDA_MINIO_SECRET_KEY"],
            secure=(env.get("CDA_MINIO_SECURE", "false").strip().lower() == "true"),
        )
        bucket = env["CDA_MINIO_BUCKET"]
        print(f"MINIO OK bucket={bucket} exists={client.bucket_exists(bucket)}")
    except Exception as exc:  # noqa: BLE001 - 探测只报告可用性
        print(f"MINIO NOT_AVAILABLE {type(exc).__name__}")
        status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
