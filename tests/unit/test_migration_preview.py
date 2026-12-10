"""迁移 dry-run 只读边界；不把 marker/表检查冒充列/索引恢复验收。"""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.errors import ConfigurationError
from app.persistence import migrate
from app.persistence.db_profiles import DatabaseProfile
from app.persistence.schema import MIGRATIONS_TABLE, Migration, preview_migrations

FIRST = Migration("first", ("CREATE TABLE IF NOT EXISTS one (id INT)",))
SECOND = Migration("second", ("CREATE TABLE two (id INT)",))


class ReadOnlyConnection:
    def __init__(self, tables: set[str], markers: dict[str, str]) -> None:
        self.tables = tables
        self.markers = markers
        self.queries: list[str] = []

    @contextmanager
    def cursor(self):
        connection = self

        class Cursor:
            query: str = ""

            def execute(self, query: str) -> None:
                assert query in ("SHOW TABLES", f"SELECT migration, checksum FROM `{MIGRATIONS_TABLE}`")
                connection.queries.append(query)
                self.query = query

            def fetchall(self) -> list[dict[str, str]]:
                if self.query == "SHOW TABLES":
                    return [{"table": name} for name in sorted(connection.tables)]
                return [{"migration": name, "checksum": digest} for name, digest in connection.markers.items()]

        yield Cursor()


def test_uninitialized_database_preview_does_not_create_even_marker_table() -> None:
    conn = ReadOnlyConnection(set(), {})
    preview = preview_migrations(conn, (FIRST, SECOND))
    assert preview.consistent and preview.read_only
    assert [item.state for item in preview.migrations] == ["pending", "pending"]
    assert conn.queries == ["SHOW TABLES"]
    assert not conn.tables and not conn.markers


def test_existing_prefix_and_pending_tail_are_reported_in_order() -> None:
    conn = ReadOnlyConnection({MIGRATIONS_TABLE, "one"}, {FIRST.name: FIRST.checksum})
    preview = preview_migrations(conn, (FIRST, SECOND))
    assert preview.consistent
    assert [item.state for item in preview.migrations] == ["applied", "pending"]
    assert preview.migrations[0].existing_tables == ("one",)
    assert preview.migrations[1].missing_tables == ("two",)


@pytest.mark.parametrize("tables,markers,state,error", [
    ({"one"}, {}, "partial", "unmarked_tables:first"),
    (set(), {FIRST.name: FIRST.checksum}, "drift", "missing_tables:first"),
    ({"one"}, {FIRST.name: "0" * 64}, "checksum_mismatch", "checksum:first"),
])
def test_partial_and_tampered_migrations_fail_closed(
    tables: set[str], markers: dict[str, str], state: str, error: str,
) -> None:
    conn = ReadOnlyConnection(tables | {MIGRATIONS_TABLE}, markers)
    preview = preview_migrations(conn, (FIRST, SECOND))
    assert not preview.consistent
    assert preview.migrations[0].state == state
    assert error in preview.errors
    assert conn.markers == markers


def test_unknown_and_noncontiguous_markers_are_not_accepted() -> None:
    conn = ReadOnlyConnection({MIGRATIONS_TABLE, "two"}, {"unknown": "x", SECOND.name: SECOND.checksum})
    preview = preview_migrations(conn, (FIRST, SECOND))
    assert not preview.consistent and preview.unknown_markers == ("unknown",)
    assert preview.migrations[1].state == "gap"
    assert "non_contiguous:second" in preview.errors


def test_independently_managed_artifact_schema_still_checks_checksum() -> None:
    index = Migration("index", ("CREATE TABLE artifacts (id INT)",))
    conn = ReadOnlyConnection({MIGRATIONS_TABLE, "artifacts"}, {index.name: index.checksum})
    assert preview_migrations(conn, (FIRST,), recognized=(index,)).consistent
    conn.markers[index.name] = "tampered"
    assert not preview_migrations(conn, (FIRST,), recognized=(index,)).consistent
    with pytest.raises(ConfigurationError):
        preview_migrations(conn, (FIRST,), recognized=(FIRST,))


def test_alter_or_data_migration_explicitly_needs_schema_review() -> None:
    alter = Migration("alter", ("ALTER TABLE one ADD COLUMN next_id INT",))
    result = preview_migrations(ReadOnlyConnection(set(), {}), (FIRST, alter))
    assert not result.migrations[0].requires_schema_review
    assert result.migrations[1].requires_schema_review
    assert result.inspection == "migration_checksums_and_table_presence"


def test_dry_run_cli_requires_explicit_profile() -> None:
    with pytest.raises(SystemExit, match="2"):
        migrate._parser().parse_args(["schema-dry-run"])
    assert migrate._parser().parse_args(["schema-dry-run", "--profile", "scratch"]).profile == "scratch"


def test_dry_run_cli_uses_runtime_credentials_and_never_calls_apply(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    conn = ReadOnlyConnection(set(), {})
    settings = SimpleNamespace(database="cda_unified_scratch_0123456789ab")
    requests = []

    def resolve(profile, *, migration=False):
        requests.append((profile, migration))
        return DatabaseProfile.SCRATCH, settings, SimpleNamespace(table="artifacts")

    class Database:
        def __init__(self, actual):
            assert actual is settings

        @contextmanager
        def connection(self):
            yield conn

    monkeypatch.setattr(migrate, "_database_settings", resolve)
    monkeypatch.setattr(migrate, "PlatformDatabase", Database)
    assert migrate._schema_dry_run("scratch") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["read_only"] is True and data["consistent"] is True
    assert data["profile"] == "scratch"
    assert requests == [("scratch", False)]
    assert "password" not in json.dumps(data)
    conn.tables.add(MIGRATIONS_TABLE)
    conn.markers["unknown"] = "x"
    assert migrate._schema_dry_run("scratch") == 2
