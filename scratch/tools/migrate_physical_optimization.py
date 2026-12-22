"""仅对已授权且已备份的当前隔离开发库追加物理优化表。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.persistence.db_profiles import DatabaseProfile
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.schema import verify_migrations
from app.persistence.unified_backup import verify_backup
from app.persistence.unified_schema import UNIFIED_MIGRATIONS
from scratch.tools.reload_isolated_api import STATE, SUFFIX, inspect_database
from scratch.tools.serve_unified_isolated import _container_env

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    state = json.loads(STATE.read_text())
    if state["schema"] != f"cda_unified_scratch_{SUFFIX}":
        raise RuntimeError("只允许当前授权的隔离开发库")
    backup = ROOT / "scratch/access-settings-backup-403fec0ddaf8491f9cc22fc6d6bc7f0a"
    verify_backup(backup, "947c11d633faeeaade183955065724dd10c89c1d1222ee9aea95fd0b235b3075")
    before = inspect_database(state)
    if any(before[key] for key in ("active_jobs", "active_leases", "active_orfs")):
        raise RuntimeError("存在活动任务，延期迁移与重启")
    database = PlatformDatabase(PlatformSettings(host="127.0.0.1", port=state["mysql_port"],
        user="root", database=state["schema"], profile=DatabaseProfile.SCRATCH,
        password=_container_env(state["containers"]["mysql"], "MYSQL_ROOT_PASSWORD")))
    with database.connection(autocommit=True) as conn:
        verify_migrations(conn, UNIFIED_MIGRATIONS[:-1], scope="开发库原有迁移")
    if args.apply:
        performed = database.apply_unified_schema()
        if set(performed) - {"unified_22_physical_optimization"}:
            raise RuntimeError("出现非预期的迁移步骤")
        with database.connection() as conn:
            verify_migrations(conn, UNIFIED_MIGRATIONS[-1:], scope="物理优化")
        after = inspect_database(state)
        if after["orfs_records"] != before["orfs_records"]:
            raise RuntimeError("历史运行数量变化，需核对并发操作")
        print(json.dumps({"performed": performed, "before": before, "after": after}))
    else:
        print(json.dumps({"backup_verified": True, "active": before, "pending": "unified_22_physical_optimization"}))


if __name__ == "__main__":
    main()
