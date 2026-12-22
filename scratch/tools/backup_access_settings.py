"""只读备份既有开发栈；凭据只在内存中使用，生产目标拒绝。"""
from pathlib import Path
import json
from uuid import uuid4

from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
from app.persistence.db_profiles import DatabaseProfile
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.unified_backup import backup, verify_backup
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings
from scratch.tools.reload_isolated_api import STATE, SUFFIX, inspect_database
from scratch.tools.serve_unified_isolated import _container_env


def main() -> None:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    if state["schema"] != f"cda_unified_scratch_{SUFFIX}" or state["bucket"] != f"cda-unified-scratch-{SUFFIX}":
        raise RuntimeError("只允许既有的开发隔离目标")
    counts = inspect_database(state)
    if any(counts[k] for k in ("active_jobs", "active_leases", "active_orfs")):
        raise RuntimeError("存在活跃任务，备份与重载延期")
    values = dict(host="127.0.0.1", port=state["mysql_port"], user="root", database=state["schema"],
        password=_container_env(state["containers"]["mysql"], "MYSQL_ROOT_PASSWORD"), profile=DatabaseProfile.SCRATCH)
    db = PlatformDatabase(PlatformSettings(**values))
    index = MySQLArtifactIndex(MySQLSettings(**values))
    remote = MinioArtifactBackend(MinioSettings(endpoint=state["minio_endpoint"], bucket=state["bucket"],
        access_key=_container_env(state["containers"]["minio"], "MINIO_ROOT_USER"),
        secret_key=_container_env(state["containers"]["minio"], "MINIO_ROOT_PASSWORD"), profile=DatabaseProfile.SCRATCH))
    output = Path(__file__).resolve().parents[2] / "scratch" / ("access-settings-backup-" + uuid4().hex)
    result = backup(db, index, remote, output)
    verify_backup(output, result.manifest_sha256)
    print(f"Verified backup: {output.name}; manifest {result.manifest_sha256}; objects {result.object_count}; {counts}")


if __name__ == "__main__":
    main()
