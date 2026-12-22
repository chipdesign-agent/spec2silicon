"""BYOK 真实持久层验收：默认显式配置，另可显式复用既有本机测试存储。"""
from __future__ import annotations

import hashlib
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from minio import Minio
from pydantic import SecretStr

from app.errors import ConfigurationError, ConflictError, InvalidRequestError, LLMUnavailableError, ResourceNotFoundError
from app.persistence.db_profiles import DatabaseProfile, require_disposable_name
from app.persistence.identity_directory import IdentityTransaction, encode
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.runtime.env import load_env_file
from app.security.identity_config_service import IdentityConfigService
from app.settings import rotate as rotation
from app.settings.connections import ConnectionWrite, ModelConnectionStore, personal_purpose
from app.settings.crypto import SECRET_KEY_ENV, SecretBox
from app.settings.model_policy import ModelCatalog, ModelTarget
from app.settings.providers import ProviderStore
from app.settings.store import SettingsStore
from app.settings.store import purpose_for as setting_purpose
from app.storage.minio_backend import MinioArtifactBackend
from tests.support.mysql_env import load_test_env, settings_from_test_env

pytestmark = pytest.mark.storage_docker


@pytest.fixture(scope="module")
def database():
    raw = os.getenv("CDA_BYOK_IT_DB_ENV_FILE")
    local = os.getenv("CDA_BYOK_IT_LOCAL_STORAGE") == "1"
    if local and raw:
        pytest.fail("只允许选择一种 BYOK 集成测试配置来源")
    if local:
        env = load_test_env()
    elif raw:
        path = Path(raw).resolve(strict=True)
        if path.is_relative_to(Path(__file__).resolve().parents[2]):
            pytest.fail("显式 BYOK 配置文件必须位于仓库外")
        env = {}
        load_env_file(path, env=env)
    else:
        pytest.skip("未指定仓库外 test 配置，也未启用本机测试存储")
    config = PlatformSettings.from_env(env, profile=DatabaseProfile.TEST)
    if config is None or config.profile is not DatabaseProfile.TEST:
        pytest.fail("BYOK 集成只允许已授权的 test profile")
    require_disposable_name(config.database, profile=DatabaseProfile.TEST)
    if local and (config.host not in {"127.0.0.1", "::1", "localhost"} or config.port != 3306 or config.database != "cda_test"):
        pytest.fail("本机 BYOK 验收只允许回环 3306 上已存在的 cda_test")
    db = PlatformDatabase(config)
    with db.connection(autocommit=True) as connection:
        row = db.fetch_one(connection, "SELECT DATABASE() AS selected_database")
        assert row and row["selected_database"] == config.database
    db.apply_schema()
    assert "enterprise_model_connections_01" not in db.apply_schema()
    return db


@pytest.fixture
def stores(database):
    tenant = "byok-it-" + uuid4().hex[:10]
    alice, bob = "user:byok-alice", "user:byok-bob"
    targets = [ModelTarget(target_id=f"approved-{i}", base_url=f"https://target-{i}.example/v1",
                           protocol="openai", models=("fixture",)) for i in (1, 2)]
    catalog = ModelCatalog(targets, {})
    box = SecretBox(secrets.token_bytes(32))
    with database.transaction() as conn:
        database.execute(conn, "INSERT INTO platform_tenants (tenant_id,display_name,created_at) VALUES (%s,%s,UTC_TIMESTAMP(6))",
                         (tenant, "BYOK integration tenant"))
    try:
        yield tenant, alice, bob, ModelConnectionStore(database, box, catalog), ProviderStore(database, box=box, catalog=catalog)
    finally:
        with database.transaction() as conn:
            for table in ("platform_model_connection_defaults", "platform_model_connections", "platform_model_organization",
                          "platform_llm_providers", "platform_tenants"):
                database.execute(conn, f"DELETE FROM `{table}` WHERE tenant_id=%s", (tenant,))


def test_connection_owner_default_cas_and_revoke(stores, database):
    tenant, alice, bob, source, _ = stores
    # 固定同一个记录 ID，证明隔离来自组合键而不是猜不到 URL。
    store = ModelConnectionStore(database, source.box, source.catalog, id_factory=lambda: "a" * 32)
    keys = {alice: "synthetic-alice-key", bob: "synthetic-bob-key"}

    def create(owner):
        payload = ConnectionWrite(display_name="Fixture", target_id="approved-1", model="fixture",
                                  key_action="replace", api_key=SecretStr(keys[owner]))
        return store.save(tenant, owner, payload)

    first = create(alice)
    cid = first["connection_id"]
    with pytest.raises(ResourceNotFoundError):
        store.get(tenant, bob, cid)
    with pytest.raises(ConfigurationError):
        store.snapshot(tenant, alice, cid)
    assert create(bob)["connection_id"] == cid
    for owner in (alice, bob):
        snapshot = store.snapshot(tenant, owner, cid, verified=False)
        assert snapshot.api_key == keys[owner]
        store.verified(tenant, owner, snapshot)
        store.set_default(tenant, owner, cid, expected_revision=1)
        assert store.snapshot(tenant, owner).api_key == keys[owner]

    def edit(name):
        payload = ConnectionWrite(display_name=name, target_id="approved-1", model="fixture")
        try:
            store.save(tenant, alice, payload, connection_id=cid, expected_revision=1)
            return "saved"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ("first", "second"))) == ["conflict", "saved"]
    assert store.get(tenant, alice, cid)["verified"] is False
    store.delete(tenant, alice, cid, 2)
    with pytest.raises(ResourceNotFoundError):
        store.get(tenant, alice, cid)
    assert store.snapshot(tenant, bob).api_key == keys[bob]


def test_organization_cas_adoption_and_no_credential_reuse(stores, database):
    tenant, _, _, personal, store = stores
    legacy = ProviderStore(database, box=personal.box).put(
        tenant, "legacy", base_url="https://target-1.example/v1", model="fixture", api_key="synthetic-legacy-key",
    )
    with pytest.raises(ResourceNotFoundError):
        store.resolve_snapshot(tenant, "legacy")
    with pytest.raises(InvalidRequestError):
        store.put(tenant, "legacy", base_url=None, model="fixture", target_id="approved-2",
                  expected_revision=legacy.revision, adopt_legacy=True)
    adopted = store.put(tenant, "legacy", base_url=None, model="fixture", target_id="approved-1",
                        expected_revision=legacy.revision, adopt_legacy=True)
    assert adopted.revision == legacy.revision + 1
    assert store.resolve_snapshot(tenant, "legacy", verified=False)[1] == "synthetic-legacy-key"
    with pytest.raises(LLMUnavailableError):
        store.resolve_snapshot(tenant, "legacy")
    options = {"base_url": None, "model": "fixture", "target_id": "approved-1"}
    first = store.put(tenant, "corp", api_key="synthetic-org-key", expected_revision=0, **options)
    with pytest.raises(LLMUnavailableError):
        store.resolve_snapshot(tenant, "corp")
    store.mark_verified(first)
    assert store.resolve_snapshot(tenant, "corp")[1] == "synthetic-org-key"
    with pytest.raises(ConflictError):
        store.put(tenant, "corp", expected_revision=0, **options)
    with pytest.raises(InvalidRequestError):
        store.put(tenant, "corp", expected_revision=1, **(options | {"target_id": "approved-2"}))
    switched = store.set_default(tenant, "corp", expected_revision=1)
    assert switched.revision == 2 and switched.is_default
    assert store.delete(tenant, "corp", expected_revision=2)
    second = store.put(tenant, "corp", api_key="synthetic-org-other", expected_revision=0, **options)
    assert first.revision == second.revision and first.binding_id != second.binding_id


@pytest.fixture
def isolated_tables(database):
    """真实 MySQL 的会话级空表遮蔽共享表；任何轮换都没有现有记录可读写。"""
    with database.connection() as conn:
        for table in (
            "platform_tenants", "platform_memberships", "platform_identity_users", "platform_settings",
            "platform_llm_providers", "platform_model_organization", "platform_model_connections",
            "platform_model_connection_defaults", "platform_oidc_config_versions",
        ):
            # 同名 CREATE ... LIKE 在 MySQL 会报 1066；只复制定义，不复制任何记录。
            row = database.fetch_one(conn, f"SHOW CREATE TABLE `{table}`")
            lines = row["Create Table"].splitlines()
            columns = [line for line in lines[1:-1] if " FOREIGN KEY " not in line]
            columns[-1] = columns[-1].rstrip(",")
            ddl = "\n".join([lines[0].replace("CREATE TABLE ", "CREATE TEMPORARY TABLE ", 1), *columns, lines[-1]])
            database.execute(conn, ddl)

        class IsolatedDatabase(PlatformDatabase):
            @contextmanager
            def connection(self, *, autocommit=False):
                yield conn

            @contextmanager
            def transaction(self):
                self.execute(conn, "SAVEPOINT byok_operation")
                try:
                    yield conn
                except BaseException:
                    self.execute(conn, "ROLLBACK TO SAVEPOINT byok_operation")
                    raise
                finally:
                    self.execute(conn, "RELEASE SAVEPOINT byok_operation")

        yield IsolatedDatabase(database.settings), conn


def test_legacy_personal_migration_preflight_apply_and_replay(isolated_tables):
    db, conn = isolated_tables
    tenant = "byok-migration"
    alice, bob, orphan = "user:fixture-a", "user:fixture-b", "user:fixture-unconfirmed"
    box = SecretBox(secrets.token_bytes(32))
    target = ModelTarget(target_id="approved", base_url="https://migration.example/v1", protocol="openai", models=("fixture",))
    store = ModelConnectionStore(db, box, ModelCatalog([target], {}))
    settings = SettingsStore(db, box=box)
    for owner in (alice, bob):
        IdentityTransaction(db, conn).put("users", owner, {"subject": owner, "enabled": True}, new=True)
        db.execute(conn, "INSERT INTO platform_memberships (subject,scope_key,scope_level,tenant_id,role,created_at,updated_at) "
                   "VALUES (%s,%s,'tenant',%s,'developer',UTC_TIMESTAMP(6),UTC_TIMESTAMP(6))", (owner, tenant, tenant))
    for owner in (alice, bob, orphan):
        settings.put(tenant, "connection.base_url", target.base_url, owner=owner, updated_by=owner)
        settings.put(tenant, "connection.model", "fixture", owner=owner, updated_by=owner)
        if owner != bob:
            settings.put(tenant, "connection.api_key", "synthetic-migration-key", owner=owner, updated_by=owner)
    before = db.fetch_one(conn, "SELECT secret_token FROM platform_settings WHERE tenant_id=%s AND owner=%s AND setting_key=%s",
                          (tenant, alice, "connection.api_key"))
    assert store.migrate_legacy(apply=False) == {"eligible": 1, "incomplete": 1, "unconfirmed_owner": 1}
    assert not db.fetch_all(conn, "SELECT connection_id FROM platform_model_connection_defaults")
    assert not store.list(tenant, alice)
    assert store.migrate_legacy(apply=True) == {"migrated": 1, "incomplete": 1, "unconfirmed_owner": 1}
    entry, = store.list(tenant, alice)
    assert entry["secret_present"] and not entry["verified"] and not entry["is_default"]
    cid = entry["connection_id"]
    assert store.snapshot(tenant, alice, cid, verified=False).api_key == "synthetic-migration-key"
    assert not store.list(tenant, bob) and not store.list(tenant, orphan)
    saved = db.fetch_one(conn, "SELECT secret_token,target_digest FROM platform_model_connections WHERE connection_id=%s", (cid,))
    assert saved["secret_token"] != before["secret_token"]
    with pytest.raises(ConfigurationError):
        box.decrypt(saved["secret_token"], purpose=setting_purpose(tenant, alice, "connection.api_key"))
    assert settings.read(tenant, "connection.api_key", owner=alice) == "synthetic-migration-key"
    assert store.migrate_legacy(apply=True)["already_migrated"] == 1
    store.delete(tenant, alice, cid, entry["revision"])
    assert store.migrate_legacy(apply=True)["already_migrated"] == 1 and not store.list(tenant, alice)


def test_master_key_rotation_preflight_is_atomic_and_keeps_revisions(isolated_tables, monkeypatch):
    db, conn = isolated_tables
    tenant, owner = "byok-rotation", "user:rotation-fixture"
    old_key, new_key = secrets.token_bytes(32), secrets.token_bytes(32)
    old, new = SecretBox(old_key), SecretBox(new_key)
    value = "synthetic-rotation-material"
    target = ModelTarget(target_id="approved", base_url="https://rotation.example/v1", protocol="openai", models=("fixture",))
    catalog = ModelCatalog([target], {})
    db.execute(conn, "INSERT INTO platform_tenants (tenant_id,display_name,created_at) VALUES (%s,%s,UTC_TIMESTAMP(6))", (tenant, tenant))
    SettingsStore(db, box=old).put(tenant, "connection.api_key", value, owner=owner, updated_by=owner)
    personal = ModelConnectionStore(db, old, catalog)
    entry = personal.save(tenant, owner, ConnectionWrite(display_name="Rotation", target_id="approved", model="fixture",
                                                         key_action="replace", api_key=SecretStr(value)))
    personal.verified(tenant, owner, personal.snapshot(tenant, owner, entry["connection_id"], verified=False))
    personal.set_default(tenant, owner, entry["connection_id"], expected_revision=entry["revision"])
    legacy = ProviderStore(db, box=old)
    legacy.put(tenant, "legacy", base_url=target.base_url, model="fixture", api_key=value)
    managed = ProviderStore(db, box=old, catalog=catalog)
    provider = managed.put(tenant, "managed", base_url=None, target_id="approved", model="fixture", api_key=value)
    managed.mark_verified(provider)
    version = uuid4().hex
    oidc_purpose = IdentityConfigService.purpose(version)
    before_oidc = old.encrypt(value, purpose=oidc_purpose)
    tx = IdentityTransaction(db, conn)
    tx.put("versions", version, {"version": version, "secret_token": "fixture-invalid-envelope"}, new=True)
    env = {"CDA_MYSQL_TEST_HOST": "127.0.0.1", "CDA_MYSQL_TEST_USER": "test-fixture",
           "CDA_MYSQL_TEST_DATABASE": db.settings.database, SECRET_KEY_ENV: old_key.hex(),
           rotation.NEW_SECRET_KEY_ENV: new_key.hex()}
    monkeypatch.setattr(rotation, "PlatformDatabase", lambda _settings: db)

    def ciphertexts():
        return (
            db.fetch_all(conn, "SELECT secret_token,revision FROM platform_settings"),
            db.fetch_all(conn, "SELECT api_key_token,revision FROM platform_llm_providers ORDER BY provider_id"),
            db.fetch_all(conn, "SELECT secret_token,revision,verified_at FROM platform_model_connections"),
        )

    original = ciphertexts()
    with pytest.raises(ConfigurationError, match="密文格式"):
        rotation.rotate("test", env=env)
    assert ciphertexts() == original
    assert tx.get("versions", version)["secret_token"] == "fixture-invalid-envelope"
    # OIDC 快照不可用仓储覆盖；只修正当前会话中的合成坏记录再验证成功路径。
    document = encode({"version": version, "secret_token": before_oidc})
    db.execute(conn, "UPDATE platform_oidc_config_versions SET document_json=%s,document_checksum=%s WHERE record_id=%s",
               (document, hashlib.sha256(document.encode()).hexdigest(), version))
    assert rotation.rotate("test", env=env) == (DatabaseProfile.TEST, 1, 3, old.key_id, new.key_id)
    updated = ciphertexts()
    for group_before, group_after in zip(original, updated, strict=True):
        for old_row, new_row in zip(group_before, group_after, strict=True):
            column = "api_key_token" if "api_key_token" in old_row else "secret_token"
            assert old_row[column] != new_row[column] and new_row[column].split(".")[1] == new.key_id
            assert {k: v for k, v in old_row.items() if k != column} == {k: v for k, v in new_row.items() if k != column}
    assert SettingsStore(db, box=new).read(tenant, "connection.api_key", owner=owner) == value
    assert ProviderStore(db, box=new).resolve_snapshot(tenant, "legacy")[1] == value
    assert ProviderStore(db, box=new, catalog=catalog).resolve_snapshot(tenant, "managed")[1] == value
    assert ModelConnectionStore(db, new, catalog).snapshot(tenant, owner).api_key == value
    snapshot = tx.get("versions", version)
    assert snapshot["version"] == version and new.decrypt(snapshot["secret_token"], purpose=oidc_purpose) == value
    with pytest.raises(ConfigurationError):
        old.decrypt(updated[-1][0]["secret_token"], purpose=personal_purpose(tenant, owner, entry["connection_id"], catalog.get("approved").digest))


def test_existing_minio_test_bucket_roundtrip():
    if os.getenv("CDA_BYOK_IT_LOCAL_STORAGE") != "1":
        pytest.skip("未启用本机 MinIO 测试桶")
    settings = settings_from_test_env(load_test_env()).storage.minio
    assert settings is not None
    if settings.endpoint not in {"127.0.0.1:9000", "localhost:9000"} or settings.bucket != "cda-artifacts-test":
        pytest.fail("MinIO 验收只允许回环地址上的现有测试桶")
    client = Minio(settings.endpoint, access_key=settings.access_key, secret_key=settings.secret_key,
                   secure=settings.secure, region=settings.region)
    backend = MinioArtifactBackend(settings, client=client)
    backend.require_bucket()
    key = f"byok-it/{uuid4().hex}/storage-probe.txt"
    payload = b"BYOK storage integration probe (no credentials)\n"
    assert backend.put_if_absent(key, payload, media_type="text/plain"), "测试对象键已存在"
    try:
        assert backend.get(key) == payload
    finally:
        client.remove_object(settings.bucket, key)
    assert not backend.exists(key)
