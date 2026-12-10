"""用真实 test 库存执行一次完整备份 + 校验，确认 fail-closed 已解除。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.v3.serve import load_service_environment
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.unified_backup import backup, verify_backup
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

OUTPUT = ROOT / "scratch" / os.environ.get("CDA_BACKUP_OUT", "backup-check-test-final")


def main() -> int:
    env = dict(os.environ)
    load_service_environment(env=env)
    env["CDA_MYSQL_PROFILE"] = "test"
    platform = PlatformSettings.from_env(env, profile="test")
    mysql = MySQLSettings.from_env(env, profile="test")
    minio = MinioSettings.from_env(env, profile="test")
    if platform is None or mysql is None or minio is None:
        raise SystemExit("test storage profile 未配置")
    if "test" not in platform.database or "test" not in minio.bucket:
        raise SystemExit("目标不是 test 库或 test 桶，拒绝执行")
    if OUTPUT.exists():
        raise SystemExit(f"{OUTPUT} 已存在，不覆盖历史备份")

    db = PlatformDatabase(platform)
    index = MySQLArtifactIndex(mysql)
    remote = MinioArtifactBackend(minio)
    summary = backup(db, index, remote, OUTPUT)
    verified = verify_backup(OUTPUT, summary.manifest_sha256)
    payload = {
        "status": "PASS",
        "database": platform.database,
        "bucket": minio.bucket,
        "output": str(OUTPUT.relative_to(ROOT)),
        "manifest_sha256": summary.manifest_sha256,
        "object_count": summary.object_count,
        "table_counts": dict(summary.counts),
        "verify_matches": verified == summary,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
