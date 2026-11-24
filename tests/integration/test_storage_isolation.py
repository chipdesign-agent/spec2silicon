"""真实存储集成：确认测试只连接 cda_test 与 test MinIO 桶。"""

from __future__ import annotations

import pytest

from app.persistence.db_profiles import DatabaseProfile
from tests.support.mysql_env import open_test_storage

pytestmark = pytest.mark.storage_docker


def test_open_test_storage_uses_guarded_test_targets(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    mysql = opened.settings.mysql
    minio = opened.settings.minio
    assert mysql is not None and minio is not None
    assert mysql.profile is DatabaseProfile.TEST
    assert "test" in mysql.database.casefold()
    assert minio.profile is DatabaseProfile.TEST
    assert "test" in minio.bucket.casefold()

    with opened.platform.connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT DATABASE() AS database_name")
        row = cursor.fetchone()
    assert row is not None and row["database_name"] == mysql.database

    index = opened.store.index
    assert index is not None
    with index.connection() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT DATABASE() AS database_name")
        row = cursor.fetchone()
    assert row is not None and row["database_name"] == mysql.database
