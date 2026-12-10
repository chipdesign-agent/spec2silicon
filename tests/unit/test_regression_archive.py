"""旧 SQLite 回归只读清点，不让历史行成为新的权威基线。"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from app.errors import ConfigurationError
from app.persistence.regression_store import SCHEMA, read_historical_inventory


def _snapshot(path: Path, *, schema: int = 1) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        db.execute(f"PRAGMA user_version={schema}")
        db.executemany("INSERT INTO batch VALUES(?, '[]', 3, ?, 'ts')", [("b2", 0), ("b1", 1)])
        db.executemany(
            "INSERT INTO run (run_id,batch_id,design,test_id,seed,repetition,checksum_test,checksum_rtl,"
            "status,signature,artifacts,ts) VALUES (?,?,'fifo','visible',1,0,'test','rtl','PASS','sig','{}','ts')",
            [("r2", "missing"), ("r1", "b1")],
        )
        db.executemany("INSERT INTO baseline VALUES(?,?, '{}', 'ts')", [(13, "missing"), (4, "b1")])


def test_inventory_preserves_original_bytes_ids_and_baseline_versions(tmp_path: Path) -> None:
    archive = tmp_path / "legacy # 回归.db"
    _snapshot(archive)
    original = archive.read_bytes()
    report = read_historical_inventory(archive)
    assert report == read_historical_inventory(archive)
    assert report.source_sha256 == f"sha256:{hashlib.sha256(original).hexdigest()}"
    assert report.classification == "historical/incomparable"
    assert report.batch_ids == ("b1", "b2") and report.unsealed_batch_ids == ("b2",)
    assert report.run_links == (("r1", "b1"), ("r2", "missing")) and report.orphan_run_ids == ("r2",)
    assert report.baseline_links == ((4, "b1"), (13, "missing")) and report.orphan_baseline_versions == (13,)
    assert archive.read_bytes() == original and list(tmp_path.iterdir()) == [archive]


def test_missing_or_unsupported_archive_is_not_created_or_migrated(tmp_path: Path) -> None:
    archive = tmp_path / "legacy.db"
    with pytest.raises(ConfigurationError):
        read_historical_inventory(archive)
    assert not archive.exists()
    _snapshot(archive, schema=0)
    original = archive.read_bytes()
    with pytest.raises(ConfigurationError, match="schema"):
        read_historical_inventory(archive)
    assert archive.read_bytes() == original


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_archive_with_sidecar_is_never_opened_as_a_complete_snapshot(tmp_path: Path, suffix: str) -> None:
    archive = tmp_path / "legacy.db"
    _snapshot(archive)
    sidecar = tmp_path / f"legacy.db{suffix}"
    sidecar.write_bytes(b"fixture")
    with pytest.raises(ConfigurationError, match="无活动日志"):
        read_historical_inventory(archive)
    assert sidecar.read_bytes() == b"fixture"


def test_wal_archive_without_sidecar_still_requires_standalone_snapshot(tmp_path: Path) -> None:
    archive = tmp_path / "legacy.db"
    _snapshot(archive)
    with closing(sqlite3.connect(archive)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    with pytest.raises(ConfigurationError, match="非 WAL"):
        read_historical_inventory(archive)
