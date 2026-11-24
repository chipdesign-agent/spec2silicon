"""旧 SQLite 只读归档的纯逻辑测试；不连接 MySQL/MinIO，也不删除源文件。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from app.errors import ConfigurationError
from app.persistence import run_archive
from app.persistence.run_archive import archive_sqlite, verify_archive


def _source(tmp_path: Path) -> Path:
    path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA user_version=1")
        conn.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, status TEXT, payload BLOB)")
        conn.execute("CREATE TABLE empty (value TEXT)")
        conn.executemany(
            "INSERT INTO runs (run_id, status, payload) VALUES (?, ?, ?)",
            [
                ("run-a", "PASSED", b"a"),
                ("run-b", "FAILED", b"b"),
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return path


@pytest.fixture
def archived(tmp_path: Path) -> tuple[Path, Path]:
    source = _source(tmp_path)
    output = tmp_path / "archive"
    archive_sqlite(source, output)
    return source, output


def _manifest(archive: Path) -> dict:
    return json.loads((archive / "manifest.json").read_text(encoding="utf-8"))


def _rewrite_manifest(archive: Path, mutate: Callable[[dict], None]) -> None:
    payload = _manifest(archive)
    mutate(payload)
    (archive / "manifest.json").write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


def test_archive_is_read_only_and_manifest_matches_every_line(tmp_path: Path) -> None:
    source = _source(tmp_path)
    before_bytes = source.read_bytes()
    before_mtime = source.stat().st_mtime_ns
    output = tmp_path / "archive"

    result = archive_sqlite(source, output)

    assert source.read_bytes() == before_bytes
    assert source.stat().st_mtime_ns == before_mtime
    assert result.row_count == 2
    assert result.database_sha256 == hashlib.sha256(before_bytes).hexdigest()
    assert verify_archive(output).row_count == 2

    manifest = _manifest(output)
    lines = result.jsonl_path.read_bytes().splitlines(keepends=True)
    assert manifest["row_count"] == len(lines) == 2
    assert manifest["database_sha256"] == result.database_sha256
    assert manifest["database_size_bytes"] == len(before_bytes)
    assert manifest["source"]["open_mode"] == "ro+immutable"
    assert [item["sha256"] for item in manifest["lines"]] == [
        hashlib.sha256(line).hexdigest() for line in lines
    ]
    assert {item["name"]: item["row_count"] for item in manifest["tables"]} == {
        "empty": 0,
        "runs": 2,
    }


def test_archive_refuses_existing_output(tmp_path: Path) -> None:
    source = _source(tmp_path)
    output = tmp_path / "archive"
    output.mkdir()
    marker = output / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="拒绝覆盖"):
        archive_sqlite(source, output)

    assert marker.read_text(encoding="utf-8") == "keep"


def test_archive_refuses_unmerged_wal(tmp_path: Path) -> None:
    source = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(source)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE runs (run_id TEXT)")
        conn.execute("INSERT INTO runs VALUES ('run-a')")
        conn.commit()
        wal = Path(f"{source}-wal")
        assert wal.is_file() and wal.stat().st_size > 0

        with pytest.raises(ConfigurationError, match="WAL"):
            archive_sqlite(source, tmp_path / "archive")
    finally:
        conn.close()


def test_archive_does_not_publish_output_when_verification_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _source(tmp_path)
    before = source.read_bytes()
    output = tmp_path / "archive"

    def fail_verify(*args, **kwargs) -> None:
        raise ConfigurationError("模拟归档复核失败")

    monkeypatch.setattr(run_archive, "verify_archive", fail_verify)
    with pytest.raises(ConfigurationError, match="模拟归档复核失败"):
        archive_sqlite(source, output)

    assert not output.exists()
    assert source.read_bytes() == before
    assert list(tmp_path.glob(".archive.staging-*"))


def _line_not_object(manifest: dict) -> None:
    manifest["lines"][0] = "bad"


def _table_not_object(manifest: dict) -> None:
    manifest["tables"][0] = "bad"


def _boolean_row_count(manifest: dict) -> None:
    manifest["row_count"] = True


def _negative_jsonl_size(manifest: dict) -> None:
    manifest["jsonl"]["size_bytes"] = -1


def _non_integer_database_size(manifest: dict) -> None:
    manifest["database_size_bytes"] = "2"


def _duplicate_table(manifest: dict) -> None:
    manifest["tables"].append(dict(manifest["tables"][0]))


def _invalid_sha256(manifest: dict) -> None:
    manifest["lines"][0]["sha256"] = "not-a-sha256"


def _source_checksum_disagrees(manifest: dict) -> None:
    manifest["source"]["sha256"] = "0" * 64


def _source_size_disagrees(manifest: dict) -> None:
    manifest["source"]["size_bytes"] += 1


def _wrong_open_mode(manifest: dict) -> None:
    manifest["source"]["open_mode"] = "rw"


def _line_number_gap(manifest: dict) -> None:
    manifest["lines"][1]["line"] = 3


def _row_index_gap(manifest: dict) -> None:
    manifest["lines"][1]["row_index"] = 3


@pytest.mark.parametrize(
    ("mutate", "case_id"),
    [
        (_line_not_object, "line-not-object"),
        (_table_not_object, "table-not-object"),
        (_boolean_row_count, "boolean-row-count"),
        (_negative_jsonl_size, "negative-jsonl-size"),
        (_non_integer_database_size, "non-integer-database-size"),
        (_duplicate_table, "duplicate-table"),
        (_invalid_sha256, "invalid-sha256"),
        (_source_checksum_disagrees, "source-checksum-disagrees"),
        (_source_size_disagrees, "source-size-disagrees"),
        (_wrong_open_mode, "wrong-open-mode"),
        (_line_number_gap, "line-number-gap"),
        (_row_index_gap, "row-index-gap"),
    ],
)
def test_verify_rejects_malformed_or_inconsistent_manifest(
    archived: tuple[Path, Path],
    mutate: Callable[[dict], None],
    case_id: str,
) -> None:
    _source_path, archive = archived
    _rewrite_manifest(archive, mutate)

    with pytest.raises(ConfigurationError):
        verify_archive(archive)


def test_verify_rejects_tampered_jsonl(archived: tuple[Path, Path]) -> None:
    _source_path, archive = archived
    path = archive / "runs.jsonl"
    data = bytearray(path.read_bytes())
    data[0] ^= 1
    path.write_bytes(data)

    with pytest.raises(ConfigurationError):
        verify_archive(archive)


def test_verify_rejects_source_changed_after_archive(archived: tuple[Path, Path]) -> None:
    source, archive = archived
    conn = sqlite3.connect(source)
    try:
        conn.execute(
            "INSERT INTO runs (run_id, status, payload) VALUES (?, ?, ?)",
            ("run-c", "PASSED", b"c"),
        )
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(ConfigurationError):
        verify_archive(archive)
