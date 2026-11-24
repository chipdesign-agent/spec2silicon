"""真实容器集成：MySQL（元信息）+ MinIO（字节）的分层验收。

默认不收集：只有 ``CDA_STORAGE_IT=1``（或 ``-m storage_docker``）才跑，
因为 CI 机器上不一定有这两个容器。显式开启后基础设施缺失按
:class:`InfrastructureFault` 失败（退出码 69），不会静默跳过。

前置（只初始化 test profile）：
    make storage-env && make storage-up
    make db-init PROFILE=test
    CDA_STORAGE_IT=1 make storage-it   # 或 pytest -m storage_docker
"""

from __future__ import annotations

import dataclasses
import uuid
from pathlib import Path

import pytest

from app.errors import ArtifactIntegrityError, StorageBackendError
from app.models.enums import ArtifactKind
from app.storage.factory import StorageSettings
from tests.support.infra_fault import InfrastructureFault
from tests.support.mysql_env import (
    load_test_env,
    open_test_storage,
    settings_from_test_env,
)

pytestmark = pytest.mark.storage_docker

def _settings() -> StorageSettings:
    return settings_from_test_env(load_test_env()).storage


def _open(tmp_path: Path):
    return open_test_storage(tmp_path / "artifacts")


def test_write_through_to_minio_and_mysql(tmp_path: Path):
    store = _open(tmp_path).store

    backend, index = store.backend, store.index
    assert backend is not None and index is not None

    # run_id 每次唯一：避免与历史 run 混在同一次列举里（索引本身已可幂等重放）
    run_id = "it-storage-" + uuid.uuid4().hex[:12]
    payload = b"// it storage\nmodule it; endmodule\n"
    ref = store.put_bytes(
        run_id=run_id, name="it_rtl", data=payload, kind=ArtifactKind.RTL, filename="it.sv"
    )

    assert ref.version == 1
    assert backend.exists(ref.relative_path)
    assert backend.get(ref.relative_path) == payload
    rows = index.versions(run_id, "it_rtl")
    assert [(row.version, row.checksum) for row in rows] == [(1, ref.checksum)]

    # 本地缓存丢失 → 从 MinIO 物化，内容与 checksum 必须一致
    local = store.path_of(ref)
    local.unlink()
    assert store.read_bytes(ref) == payload
    assert local.is_file()

    # 同版本同内容重复登记是幂等的（索引要能从 MinIO 重建）；异内容必须被拒
    index.record(ref)
    with pytest.raises(ArtifactIntegrityError):
        index.record(ref.model_copy(update={"checksum": "sha256:" + "f" * 64}))


def test_second_version_keeps_history_in_both_stores(tmp_path: Path):
    store = _open(tmp_path).store

    run_id = "it-storage-history-" + uuid.uuid4().hex[:12]
    first = store.put_bytes(run_id=run_id, name="rtl", data=b"v1\n", kind=ArtifactKind.RTL)
    second = store.put_bytes(run_id=run_id, name="rtl", data=b"v2\n", kind=ArtifactKind.RTL)

    assert (first.version, second.version) == (1, 2)
    assert store.backend is not None
    assert store.backend.exists(first.relative_path)
    assert store.backend.exists(second.relative_path)
    assert [ref.version for ref in store.manifest(run_id)] == [1, 2]
    assert store.read_bytes(first) == b"v1\n"
    assert store.read_bytes(second) == b"v2\n"


def test_wrong_mysql_password_fails_closed(tmp_path: Path):
    """连接失败必须是硬错误，不回退本地（fail-closed）。"""
    settings = _settings()
    assert settings.mysql is not None
    broken = dataclasses.replace(
        settings, mysql=dataclasses.replace(settings.mysql, password="definitely-wrong")
    )
    with pytest.raises(StorageBackendError):
        broken.build_store(tmp_path / "artifacts")
    assert broken.mysql is not None and broken.mysql.profile.value == "test"
