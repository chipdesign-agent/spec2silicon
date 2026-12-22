"""存储分层（MinIO + MySQL）的单元测试：只打桩，不连真实容器。

真实容器的验收在 ``tests/integration/test_storage_docker.py``（CDA_STORAGE_IT=1 才收集）
与 ``scripts/storage_selftest.py``（人工验收）。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from minio.error import S3Error

from app.errors import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ConfigurationError,
    StorageBackendError,
)
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, Phase
from app.persistence.artifact_index import MySQLSettings
from app.persistence.db_profiles import DatabaseProfile
from app.storage.artifact_store import ArtifactStore
from app.storage.factory import StorageSettings
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings


# --------------------------------------------------------------------------- 桩
class FakeBackend:
    """内存对象存储；接口与 :class:`ArtifactRemoteBackend` 一致。"""

    name = "fake-minio"

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_error: Exception | None = None
        self.get_error: Exception | None = None
        self.puts = 0
        self.gets = 0

    def put(self, key: str, data: bytes, *, media_type: str) -> None:
        if self.put_error is not None:
            raise self.put_error
        self.puts += 1
        self.objects[key] = data

    def get(self, key: str) -> bytes:
        if self.get_error is not None:
            raise self.get_error
        if key not in self.objects:
            raise ArtifactNotFoundError("对象不存在", key=key)
        self.gets += 1
        return self.objects[key]

    def exists(self, key: str) -> bool:
        return key in self.objects

    def list_prefix(self, prefix: str) -> list[tuple[str, int]]:
        return [
            (key, len(data)) for key, data in self.objects.items() if key.startswith(prefix)
        ]

    def probe(self) -> dict[str, object]:
        return {"available": True}


class FakeIndex:
    """内存元信息索引；``record`` 同版本同内容幂等（与 MySQL 实现同语义）。"""

    name = "fake-mysql"

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str, int], ArtifactRef] = {}

    def record(self, ref: ArtifactRef) -> None:
        key = (ref.run_id, ref.name, ref.version)
        existing = self.rows.get(key)
        if existing is not None:
            if existing.checksum == ref.checksum:
                return
            raise ArtifactIntegrityError("同一版本已存在且内容不同", uri=ref.uri)
        self.rows[key] = ref

    def get(self, run_id: str, name: str, version: int) -> ArtifactRef | None:
        return self.rows.get((run_id, name, version))

    def versions(self, run_id: str, name: str) -> list[ArtifactRef]:
        refs = [ref for (rid, nm, _), ref in self.rows.items() if rid == run_id and nm == name]
        return sorted(refs, key=lambda ref: ref.version)

    def latest(self, run_id: str, name: str) -> ArtifactRef | None:
        refs = self.versions(run_id, name)
        return refs[-1] if refs else None

    def list_run(self, run_id: str) -> list[ArtifactRef]:
        refs = [ref for (rid, _, _), ref in self.rows.items() if rid == run_id]
        return sorted(refs, key=lambda ref: (ref.name, ref.version))

    def count(self) -> int:
        return len(self.rows)

    def list_runs(self) -> list[str]:
        return sorted({run_id for (run_id, _, _) in self.rows})


def _remote_store(tmp_path: Path) -> tuple[ArtifactStore, FakeBackend, FakeIndex]:
    backend, index = FakeBackend(), FakeIndex()
    store = ArtifactStore(tmp_path / "artifacts", backend=backend, index=index)
    return store, backend, index


# ------------------------------------------------------------------- 环境变量解析
def test_minio_settings_absent_returns_none():
    assert MinioSettings.from_env({}) is None
    assert MinioSettings.from_env({"CDA_MINIO_BUCKET": "b"}) is None


def test_minio_settings_partial_raises():
    with pytest.raises(ConfigurationError) as excinfo:
        MinioSettings.from_env(
            {"CDA_MINIO_ENDPOINT": "127.0.0.1:9000", "CDA_MINIO_ACCESS_KEY": "k"}
        )
    assert "CDA_MINIO_SECRET_KEY" in str(excinfo.value.context["missing"])


def test_minio_settings_full_with_defaults():
    settings = MinioSettings.from_env(
        {
            "CDA_MINIO_ENDPOINT": "127.0.0.1:9000",
            "CDA_MINIO_ACCESS_KEY": "cda-access",
            "CDA_MINIO_SECRET_KEY": "top-secret-material",
        }
    )
    assert settings is not None
    assert settings.bucket == "cda-artifacts-main"
    assert settings.secure is False
    assert settings.describe()["secret_key_set"] is True
    # describe() 只暴露"是否配置"，任何密钥原文都不得出现
    rendered = str(settings.describe())
    assert "top-secret-material" not in rendered
    assert "cda-access" not in rendered


@pytest.mark.parametrize("value", ["2", "yesplease", ""])
def test_minio_settings_rejects_bad_secure(value: str):
    env = {
        "CDA_MINIO_ENDPOINT": "127.0.0.1:9000",
        "CDA_MINIO_ACCESS_KEY": "k",
        "CDA_MINIO_SECRET_KEY": "s",
        "CDA_MINIO_SECURE": value,
    }
    if not value:
        assert MinioSettings.from_env(env).secure is False
    else:
        with pytest.raises(ConfigurationError):
            MinioSettings.from_env(env)


def test_mysql_settings_absent_returns_none():
    assert MySQLSettings.from_env({}) is None


def test_mysql_settings_partial_raises():
    with pytest.raises(ConfigurationError) as excinfo:
        MySQLSettings.from_env({"CDA_MYSQL_HOST": "127.0.0.1"})
    assert "CDA_MYSQL_USER" in str(excinfo.value.context["missing"])


@pytest.mark.parametrize(
    "extra",
    [
        {"CDA_MYSQL_PORT": "abc"},
        {"CDA_MYSQL_PORT": "70000"},
        {"CDA_MYSQL_TABLE": "artifacts;drop"},
    ],
)
def test_mysql_settings_validation(extra: dict[str, str]):
    env = {
        "CDA_MYSQL_HOST": "127.0.0.1",
        "CDA_MYSQL_USER": "cda",
        "CDA_MYSQL_DATABASE": "chipdesign",
        **extra,
    }
    with pytest.raises(ConfigurationError):
        MySQLSettings.from_env(env)


def test_mysql_settings_describe_hides_password():
    settings = MySQLSettings.from_env(
        {
            "CDA_MYSQL_HOST": "127.0.0.1",
            "CDA_MYSQL_USER": "cda",
            "CDA_MYSQL_DATABASE": "chipdesign",
            "CDA_MYSQL_PASSWORD": "topsecret",
        }
    )
    assert settings is not None
    assert settings.port == 3306
    assert settings.table == "artifacts"
    assert "topsecret" not in str(settings.describe())


# --------------------------------------------------------------------- 存储装配
def test_storage_settings_defaults_to_local():
    settings = StorageSettings.from_env({})
    assert settings.backend == "local"
    assert settings.remote is False
    assert settings.describe()["configured"] is False


def test_storage_settings_rejects_unknown_backend():
    with pytest.raises(ConfigurationError):
        StorageSettings.from_env({"CDA_STORAGE_BACKEND": "s3"})


def test_storage_settings_local_with_remote_config_is_rejected():
    env = {
        "CDA_STORAGE_BACKEND": "local",
        "CDA_MINIO_ENDPOINT": "127.0.0.1:9000",
        "CDA_MINIO_ACCESS_KEY": "k",
        "CDA_MINIO_SECRET_KEY": "s",
    }
    with pytest.raises(ConfigurationError) as excinfo:
        StorageSettings.from_env(env)
    assert "minio" in excinfo.value.message


def test_storage_settings_remote_without_config_is_rejected():
    with pytest.raises(ConfigurationError):
        StorageSettings.from_env({"CDA_STORAGE_BACKEND": "minio+mysql"})


def _remote_env() -> dict[str, str]:
    return {
        "CDA_STORAGE_BACKEND": "minio+mysql",
        "CDA_MINIO_ENDPOINT": "127.0.0.1:9000",
        "CDA_MINIO_ACCESS_KEY": "k",
        "CDA_MINIO_SECRET_KEY": "s",
        "CDA_MYSQL_HOST": "127.0.0.1",
        "CDA_MYSQL_USER": "cda",
        "CDA_MYSQL_DATABASE": "chipdesign",
    }


def test_storage_settings_remote_describe_carries_no_secret():
    settings = StorageSettings.from_env(_remote_env())
    text = str(settings.describe())
    assert settings.remote is True
    assert "secret_key" in text and "access_key_set" in text
    assert "=s" not in text


def test_build_store_local_is_plain_filesystem(tmp_path: Path):
    store = StorageSettings.from_env({}).build_store(tmp_path / "artifacts")
    assert store.backend is None
    assert store.index is None
    assert store.storage_summary() == {
        "local_root": str((tmp_path / "artifacts").resolve()),
        "backend": "local",
        "index": "meta.json",
        # 本地模式下本地目录就是权威，必须显式说清楚，不让调用方误以为是缓存。
        "byte_authority": "local",
        "meta_authority": "meta.json",
        "local_role": "authority",
    }


def test_build_store_remote_does_not_probe_minio_at_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """MinIO 不可用不阻止启动；真实权威读取仍必须返回 503 类存储错误。"""
    from app.storage import factory as factory_module

    monkeypatch.setattr(factory_module.MySQLArtifactIndex, "ensure_schema", lambda self: None)

    def _unavailable(self: MinioArtifactBackend) -> None:
        raise StorageBackendError("MinIO 桶不可用", detail="connection refused")

    monkeypatch.setattr(factory_module.MinioArtifactBackend, "require_bucket", _unavailable)
    store = StorageSettings.from_env(_remote_env()).build_store(tmp_path / "artifacts")

    assert store.backend is not None
    assert store.backend.probe()["available"] is False
    ref = ArtifactRef(
        run_id="run-1",
        name="report",
        version=1,
        filename="report.json",
        checksum="sha256:" + "a" * 64,
        size_bytes=2,
        media_type="application/json",
        kind=ArtifactKind.REPORT,
    )
    with pytest.raises(StorageBackendError) as excinfo:
        store.read_authoritative_bytes(ref)
    assert excinfo.value.http_status == 503


def test_build_store_remote_fails_closed_when_mysql_schema_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from app.storage import factory as factory_module

    def _boom(self: object) -> None:
        raise StorageBackendError("连接 MySQL 失败")

    monkeypatch.setattr(factory_module.MySQLArtifactIndex, "ensure_schema", _boom)
    with pytest.raises(StorageBackendError):
        StorageSettings.from_env(_remote_env()).build_store(tmp_path / "artifacts")


# ---------------------------------------------------------------- 写透 / 物化
def test_put_bytes_writes_through_to_backend_and_index(tmp_path: Path):
    store, backend, index = _remote_store(tmp_path)
    ref = store.put_bytes(
        run_id="run-1", name="rtl", data=b"module m; endmodule", kind=ArtifactKind.RTL
    )

    assert backend.objects[ref.relative_path] == b"module m; endmodule"
    assert index.rows[("run-1", "rtl", 1)] == ref
    assert store.storage_summary()["backend"] == "fake-minio"
    assert store.storage_summary()["index"] == "fake-mysql"
    # 远程模式下字节权威是 MinIO、元信息权威是 MySQL，本地目录只是缓存。
    assert store.storage_summary()["byte_authority"] == "minio"
    assert store.storage_summary()["meta_authority"] == "mysql"
    assert store.storage_summary()["local_role"] == "cache"


def test_versions_and_manifest_come_from_index(tmp_path: Path):
    store, _, index = _remote_store(tmp_path)
    store.put_bytes(run_id="run-1", name="a", data=b"1", kind=ArtifactKind.RTL)
    store.put_bytes(run_id="run-1", name="b", data=b"2", kind=ArtifactKind.RTL)
    # 本地目录整个删掉，索引仍应能回答（索引是权威）
    leftovers = sorted(
        (tmp_path / "artifacts").rglob("*"), key=lambda p: len(p.parts), reverse=True
    )
    for path in leftovers:
        path.unlink() if path.is_file() else path.rmdir()

    assert [ref.version for ref in store.versions("run-1", "a")] == [1]
    assert [ref.name for ref in store.manifest("run-1")] == ["a", "b"]
    assert index.count() == 2


def test_put_fails_when_backend_write_fails(tmp_path: Path):
    store, backend, index = _remote_store(tmp_path)
    backend.put_error = StorageBackendError("MinIO 写入失败")

    with pytest.raises(StorageBackendError):
        store.put_bytes(run_id="run-1", name="rtl", data=b"x", kind=ArtifactKind.RTL)
    assert index.count() == 0  # 远端没写成功就不记元信息


def test_put_fails_when_index_write_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    store, backend, index = _remote_store(tmp_path)

    def _boom(ref: ArtifactRef) -> None:
        raise ArtifactIntegrityError("同一版本已存在")

    monkeypatch.setattr(index, "record", _boom)
    with pytest.raises(ArtifactIntegrityError):
        store.put_bytes(run_id="run-1", name="rtl", data=b"x", kind=ArtifactKind.RTL)
    assert backend.puts == 2  # 内容 + meta.json 都已落地；本次 put 仍视为失败（不返回 ref）


def test_path_of_materializes_from_backend(tmp_path: Path):
    store, backend, _ = _remote_store(tmp_path)
    ref = store.put_text(run_id="run-1", name="log", text="hello", kind=ArtifactKind.LOG)
    local = store.path_of(ref)
    local.unlink()

    resolved = store.path_of(ref)
    assert resolved.is_file()
    assert resolved.read_text("utf-8") == "hello"
    assert backend.objects[ref.relative_path] == b"hello"


def test_path_of_rejects_checksum_mismatch_and_leaves_no_partial(tmp_path: Path):
    store, backend, _ = _remote_store(tmp_path)
    ref = store.put_bytes(run_id="run-1", name="rtl", data=b"good", kind=ArtifactKind.RTL)
    local = store.path_of(ref)
    local.unlink()
    backend.objects[ref.relative_path] = b"tampered"

    with pytest.raises(ArtifactIntegrityError):
        store.read_bytes(ref)
    assert not (store.root / ref.relative_path).exists()


def test_path_of_propagates_missing_object(tmp_path: Path):
    store, backend, _ = _remote_store(tmp_path)
    ref = store.put_bytes(run_id="run-1", name="rtl", data=b"x", kind=ArtifactKind.RTL)
    store.path_of(ref).unlink()
    backend.objects.clear()

    with pytest.raises(ArtifactNotFoundError):
        store.path_of(ref)


def test_path_of_replaces_corrupt_local_cache_from_backend(tmp_path: Path):
    store, backend, _ = _remote_store(tmp_path)
    ref = store.put_bytes(run_id="run-1", name="rtl", data=b"good", kind=ArtifactKind.RTL)
    local = store.path_of(ref)
    local.write_bytes(b"evil")

    resolved = store.path_of(ref)

    assert resolved.read_bytes() == b"good"
    assert backend.gets == 1  # 损坏的缓存不算命中，必须回源一次


def test_authoritative_view_revalidates_remote_without_replacing_healthy_cache(tmp_path: Path, monkeypatch):
    store, backend, _ = _remote_store(tmp_path)
    ref = store.put_bytes(run_id="run-1", name="rtl", data=b"good", kind=ArtifactKind.RTL)
    path = store.root / ref.relative_path
    original_write = store._atomic_write
    replacements = []

    def record_write(target, data):
        replacements.append(target)
        original_write(target, data)

    monkeypatch.setattr(store, "_atomic_write", record_write)
    assert store.authoritative_view().read_bytes(ref) == b"good"
    assert backend.gets == 1 and not replacements
    path.write_bytes(b"evil")
    assert store.authoritative_view().read_bytes(ref) == path.read_bytes() == b"good"
    assert backend.gets == 2 and replacements == [path]
    backend.objects[ref.relative_path] = b"evil"
    with pytest.raises(ArtifactIntegrityError):
        store.authoritative_view().read_bytes(ref)
    assert path.read_bytes() == b"good"


def test_local_only_store_never_returns_corrupt_cache(tmp_path: Path):
    store = ArtifactStore(tmp_path / "artifacts")
    ref = store.put_bytes(run_id="run-1", name="rtl", data=b"good", kind=ArtifactKind.RTL)
    (store.root / ref.relative_path).write_bytes(b"evil")

    with pytest.raises(ArtifactIntegrityError):
        store.path_of(ref)
    # 损坏副本不能留在盘上被后续读取命中。
    assert not (store.root / ref.relative_path).exists()


def test_iter_runs_unions_local_directory_and_index(tmp_path: Path):
    store, _, _ = _remote_store(tmp_path)
    store.put_bytes(run_id="run-1", name="a", data=b"1", kind=ArtifactKind.RTL)
    store.put_bytes(run_id="run-2", name="a", data=b"2", kind=ArtifactKind.RTL)
    # run-2 的本地缓存被删掉：索引必须仍然枚举到它。
    for path in sorted((store.root / "run-2").rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    (store.root / "run-2").rmdir()

    assert store.iter_runs() == ["run-1", "run-2"]


def test_rebuild_all_indexes_restores_lost_index(tmp_path: Path):
    store, backend, _ = _remote_store(tmp_path)
    store.put_bytes(run_id="run-1", name="rtl", data=b"one", kind=ArtifactKind.RTL)
    store.put_bytes(run_id="run-2", name="log", data=b"two", kind=ArtifactKind.LOG)

    lost_index = FakeIndex()
    recovered = ArtifactStore(store.root, backend=backend, index=lost_index)
    for path in sorted(store.root.rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()

    counts = recovered.rebuild_all_indexes()

    assert counts == {"run-1": 1, "run-2": 1}
    assert [(ref.name, ref.checksum) for ref in lost_index.list_run("run-1")] == [
        ("rtl", store.latest("run-1", "rtl").checksum)  # type: ignore[union-attr]
    ]


def test_with_phase_keeps_remote_wiring(tmp_path: Path):
    store, _, _ = _remote_store(tmp_path)
    phased = store.with_phase(Phase.PHASE_7)
    ref = phased.put_bytes(run_id="run-1", name="rtl", data=b"x", kind=ArtifactKind.RTL)
    assert ref.phase is Phase.PHASE_7
    assert phased.backend is store.backend
    assert phased.index is store.index


# ------------------------------------------------------------- MinIO 错误映射
class FakeMinioClient:
    def __init__(self) -> None:
        self.buckets: set[str] = set()
        self.objects: dict[tuple[str, str], bytes] = {}
        self.raise_on_get: S3Error | None = None
        self.raise_on_put: Exception | None = None

    def bucket_exists(self, bucket: str) -> bool:
        return bucket in self.buckets

    def make_bucket(self, bucket: str) -> None:
        self.buckets.add(bucket)

    def put_object(self, bucket: str, key: str, stream: object, *, length: int, content_type: str):
        if self.raise_on_put is not None:
            raise self.raise_on_put
        self.objects[(bucket, key)] = stream.read()  # type: ignore[attr-defined]

    def get_object(self, bucket: str, key: str) -> object:
        if self.raise_on_get is not None:
            raise self.raise_on_get

        class _Response:
            def __init__(self, payload: bytes) -> None:
                self._payload = payload
                self.closed = False

            def read(self) -> bytes:
                return self._payload

            def close(self) -> None:
                self.closed = True

            def release_conn(self) -> None:
                return None

        return _Response(self.objects[(bucket, key)])

    def stat_object(self, bucket: str, key: str) -> object:
        if (bucket, key) not in self.objects:
            raise S3Error(None, "NoSuchKey", "missing", key, "rid", "hid", bucket_name=bucket)
        return object()

    def list_objects(self, bucket: str, *, prefix: str, recursive: bool):
        del recursive
        return [
            SimpleNamespace(object_name=key, size=len(data))
            for (candidate, key), data in self.objects.items()
            if candidate == bucket and key.startswith(prefix)
        ]

    def remove_object(self, bucket: str, key: str) -> None:
        self.objects.pop((bucket, key), None)


def _backend_with(fake: FakeMinioClient) -> MinioArtifactBackend:
    settings = MinioSettings(
        endpoint="127.0.0.1:9000", access_key="k", secret_key="s", bucket="b"
    )
    return MinioArtifactBackend(settings, client=fake)  # type: ignore[arg-type]


def test_minio_backend_requires_explicit_bucket_creation():
    fake = FakeMinioClient()
    backend = _backend_with(fake)

    with pytest.raises(StorageBackendError):
        backend.put("k1", b"data", media_type="text/plain")
    assert fake.buckets == set()

    backend.create_bucket()
    backend.create_bucket()
    backend.put("k1", b"data", media_type="text/plain")
    backend.put("k2", b"data2", media_type="text/plain")
    assert fake.buckets == {"b"}
    assert fake.objects[("b", "k1")] == b"data"


def test_minio_settings_resolves_profile_buckets_without_main_fallback():
    base = {
        "CDA_MINIO_ENDPOINT": "127.0.0.1:9000",
        "CDA_MINIO_ACCESS_KEY": "k",
        "CDA_MINIO_SECRET_KEY": "s",
        "CDA_MINIO_BUCKET": "legacy-main",
        "CDA_MINIO_TEST_BUCKET": "cda-artifacts-test",
        "CDA_MINIO_SCRATCH_BUCKET": "cda-artifacts-scratch",
    }
    assert MinioSettings.from_env(base).bucket == "legacy-main"
    assert MinioSettings.from_env(base, profile="test").bucket == "cda-artifacts-test"
    assert MinioSettings.from_env(base, profile="scratch").bucket == "cda-artifacts-scratch"
    assert MinioSettings.from_env(
        {key: value for key, value in base.items() if key != "CDA_MINIO_TEST_BUCKET"},
        profile="test",
    ).bucket == "cda-artifacts-test"


def test_minio_clear_rejects_main_and_non_disposable_names():
    main = MinioSettings(
        endpoint="127.0.0.1:9000", access_key="k", secret_key="s",
        bucket="cda-artifacts-main", profile=DatabaseProfile.MAIN,
    )
    with pytest.raises(ConfigurationError, match="不提供 force"):
        MinioArtifactBackend(main, client=FakeMinioClient()).clear_bucket()  # type: ignore[arg-type]

    invalid = MinioSettings(
        endpoint="127.0.0.1:9000", access_key="k", secret_key="s",
        bucket="cda-artifacts-prod", profile=DatabaseProfile.TEST,
    )
    with pytest.raises(ConfigurationError, match="必须包含 test"):
        MinioArtifactBackend(invalid, client=FakeMinioClient()).clear_bucket()  # type: ignore[arg-type]


def test_minio_clear_only_removes_objects_from_disposable_bucket():
    fake = FakeMinioClient()
    fake.buckets.add("cda-artifacts-test")
    backend = MinioArtifactBackend(
        MinioSettings(
            endpoint="127.0.0.1:9000", access_key="k", secret_key="s",
            bucket="cda-artifacts-test", profile=DatabaseProfile.TEST,
        ),
        client=fake,  # type: ignore[arg-type]
    )
    backend.put("run/a", b"a", media_type="text/plain")
    backend.put("run/b", b"b", media_type="text/plain")

    assert backend.clear_bucket() == 2
    assert fake.objects == {}
    assert fake.buckets == {"cda-artifacts-test"}


def test_minio_backend_maps_missing_object_to_not_found():
    fake = FakeMinioClient()
    fake.buckets.add("b")
    fake.raise_on_get = S3Error(
        None, "NoSuchKey", "missing", "k", "rid", "hid", bucket_name="b"
    )
    with pytest.raises(ArtifactNotFoundError):
        _backend_with(fake).get("k")


def test_minio_backend_wraps_put_failure():
    fake = FakeMinioClient()
    fake.buckets.add("b")
    fake.raise_on_put = OSError("network down")
    with pytest.raises(StorageBackendError):
        _backend_with(fake).put("k", b"x", media_type="text/plain")


def test_minio_backend_exists_is_boolean():
    fake = FakeMinioClient()
    fake.buckets.add("b")
    backend = _backend_with(fake)
    assert backend.exists("nope") is False
    backend.put("yes", b"x", media_type="text/plain")
    assert backend.exists("yes") is True
