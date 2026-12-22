"""统一库存命令的离线和拒绝行为。"""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.errors import ArtifactIntegrityError, ArtifactNotFoundError, ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.persistence import migrate
from app.persistence import unified_backup as inventory
from app.persistence.artifact_index import artifacts_migration
from app.persistence.db_profiles import DatabaseProfile
from app.persistence.platform_db import PLATFORM_MIGRATIONS
from app.persistence.schema import Migration, verify_migration_checkpoint
from app.security.scope import ResourceScope
from app.storage.unified_artifacts import MANIFEST_FILENAME, MANIFEST_NAME, RunManifestObject


def _target(profile: DatabaseProfile = DatabaseProfile.SCRATCH):
    values = dict(profile=profile, host="127.0.0.1", port=3306,
                  database="cda_unified_scratch_0123456789ab")
    db = Mock(settings=SimpleNamespace(**values))
    index = Mock(settings=SimpleNamespace(**values, table="artifacts"))
    remote = Mock(settings=SimpleNamespace(profile=profile, endpoint="127.0.0.1:9000",
                                           bucket="cda-unified-scratch-0123456789ab"))
    return db, index, remote


@pytest.mark.parametrize("case", ["main", "shared_test", "different_pair", "remote_host"])
def test_restore_refuses_unsafe_targets_before_any_io(tmp_path: Path, case: str) -> None:
    profile = {"main": DatabaseProfile.MAIN, "shared_test": DatabaseProfile.TEST}.get(
        case, DatabaseProfile.SCRATCH,
    )
    db, index, remote = _target(profile)
    if case == "shared_test":
        db.settings.database = index.settings.database = "cda_test"
        remote.settings.bucket = "cda-artifacts-test"
    elif case == "different_pair":
        remote.settings.bucket = "cda-unified-scratch-bb23456789ab"
    elif case == "remote_host":
        remote.settings.endpoint = "storage.example.invalid:9000"
    with pytest.raises(ConfigurationError):
        inventory.restore_backup(db, index, remote, tmp_path, "0" * 64)
    db.connection.assert_not_called()
    assert not remote.mock_calls


def test_backup_inventory_covers_every_unified_evidence_table() -> None:
    # 备份面必须盖住整个执行/验证证据域：早期实现只看 ``platform_unified_`` 前缀，
    # unified_14/15/16b 的冻结输入、Provider、远程执行与回执表全部落在清单外，
    # 恢复会“看不见”这些证据而依旧报成功。
    applied = {m.name: m.checksum for m in (*PLATFORM_MIGRATIONS, artifacts_migration())}
    tables = inventory._table_set("artifacts", applied)
    for table in (
        "platform_unified_runs", "platform_run_input_pins",
        "platform_verification_workflow_versions", "platform_simulator_profile_versions",
        "platform_eda_provider_versions", "platform_eda_provider_probes",
        "platform_remote_executions", "platform_execution_receipts", "platform_execution_leases",
        # Provider 版本行外键绑定审批账本，不带它恢复就只能失败。
        "platform_registry_entries", "platform_registry_revisions",
    ):
        assert table in tables, table
    # 身份与凭据配置不在执行证据面里；迁移步骤簿记由目标库自己写。
    for table in ("platform_llm_providers", "platform_gateway_endpoints", "platform_sessions",
                  "platform_service_tokens", "platform_schema_steps"):
        assert table not in tables, table


def test_restore_order_follows_declared_foreign_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    # 字典序会把引用方排在主表之前，一旦有数据就是外键失败；恢复顺序必须跟声明的外键走。
    applied = {m.name: m.checksum for m in (*PLATFORM_MIGRATIONS, artifacts_migration())}
    order = inventory._restore_order(inventory._table_set("artifacts", applied))
    index = {table: position for position, table in enumerate(order)}
    for table, deps in inventory._DEPENDENCIES.items():
        if table not in index:
            continue
        for dep in deps:
            if dep in index:
                assert index[dep] < index[table], f"{dep} 必须先于 {table}"
    assert len(order) == len(set(order))
    # 无声明外键的表仍按字典序：改造后的顺序不得把无关表插到别人前面。
    independent = [table for table in order if table not in inventory._DEPENDENCIES]
    assert independent == sorted(independent)
    for parent, child in (
        ("platform_unified_runs", "platform_remote_executions"),
        ("platform_remote_executions", "platform_execution_receipts"),
        ("platform_remote_executions", "platform_execution_leases"),
        ("platform_registry_entries", "platform_eda_provider_versions"),
        ("platform_eda_provider_versions", "platform_eda_provider_probes"),
        ("platform_unified_runs", "platform_run_input_pins"),
    ):
        assert index[parent] < index[child], (parent, child)
    # 依赖环必须开口拒绝，不能让 MySQL 在恢复事务中途报 1452。
    monkeypatch.setattr(inventory, "_DEPENDENCIES", {"a": frozenset({"b"}), "b": frozenset({"a"})})
    with pytest.raises(ConfigurationError, match="定序"):
        inventory._restore_order(["a", "b"])


def _fixture_snapshot(monkeypatch: pytest.MonkeyPatch):
    data = b"module fifo; endmodule\n"
    ref = ArtifactRef(run_id="design-synthetic", name="rtl", version=1, filename="fifo.sv",
                      kind=ArtifactKind.RTL, media_type="text/x-systemverilog",
                      checksum=inventory._sha(data), size_bytes=len(data))
    applied = {m.name: m.checksum for m in (*PLATFORM_MIGRATIONS, artifacts_migration())}
    tables = {table: [] for table in inventory._table_set("artifacts", applied)}
    row = ref.to_manifest()
    row.pop("uri")
    row["object_key"] = ref.relative_path
    tables["artifacts"] = [row]
    monkeypatch.setattr(inventory, "_snapshot", lambda *_args: (applied, tables))
    objects = {ref.relative_path: data, inventory._meta_key(ref.relative_path):
               inventory._encode(ref.to_manifest())}
    return ref, objects, tables


def test_backup_round_trip_and_manifest_or_blob_tamper(tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    db, index, remote = _target()
    ref, objects, _ = _fixture_snapshot(monkeypatch)
    remote.get.side_effect = objects.__getitem__
    path = tmp_path / "archive"
    summary = inventory.backup(db, index, remote, path)
    assert summary.object_count == 2
    assert summary.counts["artifacts"] == 1
    assert inventory.verify_backup(path, summary.manifest_sha256) == summary
    assert migrate.cli(["unified-verify", str(path), "--manifest-sha256", summary.manifest_sha256]) == 0
    with pytest.raises(ArtifactIntegrityError, match="manifest"):
        inventory.verify_backup(path, "0" * 64)
    (path / "blobs" / ref.checksum[7:]).write_bytes(b"altered")
    assert migrate.cli(["unified-verify", str(path), "--manifest-sha256", summary.manifest_sha256]) == 2


@pytest.mark.parametrize("defect", ["missing", "bytes", "sidecar", "reference"])
def test_invalid_source_does_not_publish_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               defect: str) -> None:
    db, index, remote = _target()
    ref, objects, tables = _fixture_snapshot(monkeypatch)
    if defect == "bytes":
        objects[ref.relative_path] = b"wrong bytes"
    elif defect == "sidecar":
        changed = ref.model_copy(update={"media_type": "text/plain"})
        objects[inventory._meta_key(ref.relative_path)] = inventory._encode(changed.to_manifest())
    elif defect == "reference":
        tables["platform_design_files"] = [{"artifact_json": ref.model_copy(
            update={"version": 2},
        ).model_dump_json()}]

    def get(key: str) -> bytes:
        if defect == "missing" and key == ref.relative_path:
            raise ArtifactNotFoundError("missing test fixture")
        return objects[key]

    remote.get.side_effect = get
    output = tmp_path / "archive"
    with pytest.raises(ArtifactIntegrityError):
        inventory.backup(db, index, remote, output)
    assert not (output / "manifest.json").exists()


@pytest.mark.parametrize("defect", [None, "wrong_scope", "wrong_ref", "future", "missing_ledger"])
def test_manifest_backup_keeps_terminal_history_after_retry(defect: str | None) -> None:
    scope = ResourceScope.workspace_scope("t", "p", "w", "user:a")
    old = ArtifactRef(run_id="1" * 32, name=MANIFEST_NAME, filename=MANIFEST_FILENAME, version=3,
                      kind=ArtifactKind.REPORT, media_type="application/json", checksum="a" * 64, size_bytes=1)
    current = old.model_copy(update={"version": 7, "checksum": "sha256:" + "b" * 64})
    run = dict(run_id=old.run_id, scope_key=scope.scope_key, scope_json=scope.model_dump_json(),
               state="TIMEOUT", generation=7, finished_at="2025-01-01", manifest_ref_json=current.model_dump_json())
    historical = dict(run_id=old.run_id, generation=old.version, scope_key=scope.scope_key, state="BLOCKED",
                      ref_json=old.model_dump_json(), published_at="2025-01-01")
    last = dict(historical, generation=current.version, state="TIMEOUT", ref_json=current.model_dump_json())
    if defect == "wrong_scope":
        historical["scope_key"] = "t/other/w"
    elif defect == "wrong_ref":
        last["ref_json"] = current.model_copy(update={"checksum": old.checksum}).model_dump_json()
    elif defect == "future":
        run["generation"] = 6
    tables = {"platform_unified_runs": [run],
              "platform_unified_run_manifests": [historical] if defect == "missing_ledger" else [historical, last]}
    if defect is not None:
        with pytest.raises(ArtifactIntegrityError, match="Run Manifest"):
            inventory._isolated_entries(tables)
    else:
        expected = [RunManifestObject(scope=scope, ref=ref) for ref in (old, current)]
        assert inventory._isolated_entries(tables) == {item.object_key: item for item in expected}
        # 迁移前的成功指针可原样备份；不会为它回填或重写对象。
        run["state"] = "PASSED"
        assert inventory._isolated_entries({"platform_unified_runs": [run]}) == {
            expected[1].object_key: expected[1],
        }


def test_migration_checkpoints_cannot_skip_or_change_applied_ddl() -> None:
    first = Migration("first", ("CREATE TABLE first (id INT)",))
    second = Migration("second", ("CREATE TABLE second (id INT)",))
    third = Migration("third", ("CREATE TABLE third (id INT)",))
    args = {"required": (first,), "optional": (second, third)}
    assert verify_migration_checkpoint({first.name: first.checksum}, **args) == (first,)
    with pytest.raises(ConfigurationError, match="不连续"):
        verify_migration_checkpoint({first.name: first.checksum, third.name: third.checksum}, **args)
    with pytest.raises(ConfigurationError, match="checksum"):
        verify_migration_checkpoint({first.name: replace(first, statements=("SELECT 1",)).checksum}, **args)
    with pytest.raises(ConfigurationError, match="未知"):
        verify_migration_checkpoint({first.name: first.checksum, "other": third.checksum}, **args)


def test_unified_schema_apply_parser_requires_test_and_confirmation() -> None:
    parser = migrate._parser()
    args = parser.parse_args([
        "unified-schema-apply", "--profile", "test", "--confirm-cda-test",
    ])
    assert args.profile == "test" and args.confirm_cda_test is True
    with pytest.raises(SystemExit):
        parser.parse_args(["unified-schema-apply", "--profile", "test"])
    with pytest.raises(SystemExit):
        parser.parse_args([
            "unified-schema-apply", "--profile", "main", "--confirm-cda-test",
        ])


def test_unified_schema_apply_uses_explicit_test_opt_in(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    settings = SimpleNamespace(database="cda_test")
    calls: list[tuple[str, bool | None]] = []

    class Database:
        def __init__(self, value: object) -> None:
            assert value is settings

        def apply_unified_schema(self, *, allow_test: bool = False) -> tuple[str, ...]:
            calls.append(("apply", allow_test))
            return ("unified_01_revision_ledger",)

        def ensure_unified_schema(self) -> None:
            # 刻意不声明 allow_test：只读复核没有授权开关，调用方再传就 TypeError。
            calls.append(("ensure", None))

    monkeypatch.setattr(
        migrate,
        "_database_settings",
        lambda *_args, **_kwargs: (DatabaseProfile.TEST, settings, SimpleNamespace()),
    )
    monkeypatch.setattr(migrate, "PlatformDatabase", Database)
    monkeypatch.setattr(
        migrate,
        "_minio_settings",
        lambda *_args, **_kwargs: pytest.fail("schema 迁移不应访问 MinIO"),
    )

    assert migrate._unified_schema_apply("test", True) == 0
    # 授权只用于写侧 apply；随后的一次 ensure 是无开关的只读复核
    assert calls == [("apply", True), ("ensure", None)]
    assert "database=cda_test" in capsys.readouterr().out


def test_unified_schema_apply_rejects_non_exact_test_target_before_io(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = SimpleNamespace(database="cda_test_other")
    monkeypatch.setattr(
        migrate,
        "_database_settings",
        lambda *_args, **_kwargs: (DatabaseProfile.TEST, settings, SimpleNamespace()),
    )
    monkeypatch.setattr(
        migrate,
        "PlatformDatabase",
        lambda *_args, **_kwargs: pytest.fail("非精确目标不应构造数据库客户端"),
    )
    with pytest.raises(ConfigurationError, match="精确"):
        migrate._unified_schema_apply("test", True)