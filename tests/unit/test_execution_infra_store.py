"""Execution Infra 的 Environment 读取口（Workspace Phase 2b-1）。

这里只钉接线后的口径，不重复 :mod:`test_environment` 对模型与内存注册表的断言：

* ``EnvironmentStore`` 校验统一迁移集，而不是 legacy ``ensure_schema``；
* 有库以库为准，空表才回退内置示例，且**来源必须标出来**；
* 存储故障抛 :class:`StorageBackendError` / 端点返 503，绝不降级成"就是内置那几个"。
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v3 import implementation as implementation_module
from app.api.v3.implementation import register_implementation_routes
from app.errors import ConfigurationError, StorageBackendError
from app.persistence.execution_infra_store import (
    EnvironmentStore,
    resolve_environment,
    resolve_environments,
)
from app.sandbox.environment import ExecutionEnvironment, create_builtin_environments

#: 库里的行刻意用一个不存在于内置示例的 id，便于区分"读到了库"与"兜底了内置"
_DB_ID = "org-asic-flow"
_BUILTIN_IDS = {e.environment_id for e in create_builtin_environments()}


def _row(env: ExecutionEnvironment) -> dict[str, Any]:
    """按 :meth:`EnvironmentStore.register` 的列形状造行。

    列名写死在这里：若持久化字段与模型字段脱节，``_to_env`` 会 KeyError 而不是
    悄悄丢字段。
    """
    return {
        "environment_id": env.environment_id,
        "name": env.name,
        "description": env.description,
        "runtime_type": env.runtime_type,
        "image_reference": env.image_reference,
        "image_digest": env.image_digest,
        "toolchain_json": json.dumps(
            {"tools": [t.model_dump(mode="json") for t in env.toolchain.tools]},
            ensure_ascii=False,
        ),
        "capability_bindings_json": json.dumps(list(env.capability_bindings)),
        "resource_profile_id": env.resource_profile_id,
        "security_profile_id": env.security_profile_id,
        "version": env.version,
        "status": env.status.value,
        # 驱动返回的是 naive datetime，桩保持同一形状
        "created_at": env.created_at.replace(tzinfo=None),
        "updated_at": env.updated_at.replace(tzinfo=None),
    }


def _db_row(environment_id: str = _DB_ID) -> dict[str, Any]:
    row = _row(create_builtin_environments()[0])
    row["environment_id"] = environment_id
    row["image_digest"] = "sha256:" + "a" * 64
    row["image_reference"] = "registry.internal/cda-eda"
    return row


class FakeDb:
    """只实现 EnvironmentStore 读侧用到的四个动作。"""

    def __init__(
        self,
        *,
        listing: list[dict[str, Any]] | None = None,
        single: dict[str, Any] | None = None,
        query_error: Exception | None = None,
        gate_error: Exception | None = None,
    ) -> None:
        self.listing = [] if listing is None else listing
        self.single = single
        self.query_error = query_error
        self.gate_error = gate_error
        self.gates: list[str] = []
        self.queries: list[str] = []

    def ensure_schema(self) -> None:
        self.gates.append("ensure_schema")

    def ensure_unified_schema(self) -> None:
        self.gates.append("ensure_unified_schema")
        if self.gate_error is not None:
            raise self.gate_error

    @contextmanager
    def connection(self) -> Iterator[str]:
        yield "conn"

    def _guard(self, sql: str) -> None:
        self.queries.append(sql.split()[0].upper())
        if self.query_error is not None:
            raise self.query_error

    def fetch_all(self, _conn: str, _sql: str, _params: Any = None) -> list[dict[str, Any]]:
        self._guard(_sql)
        return list(self.listing)

    def fetch_one(self, _conn: str, _sql: str, _params: Any = None) -> dict[str, Any] | None:
        self._guard(_sql)
        return self.single


# ---------------------------------------------------------------------------
# 校验口径：统一迁移，不是 legacy
# ---------------------------------------------------------------------------


def test_store_validates_unified_schema_not_legacy() -> None:
    db = FakeDb()
    EnvironmentStore(cast(Any, db))
    assert db.gates == ["ensure_unified_schema"]


# ---------------------------------------------------------------------------
# 清单口径
# ---------------------------------------------------------------------------


def test_resolve_environments_prefers_mysql_over_builtin() -> None:
    db = FakeDb(listing=[_db_row()])
    source, envs = resolve_environments(cast(Any, db))
    assert source == "mysql"
    assert [e.environment_id for e in envs] == [_DB_ID]
    assert not ({e.environment_id for e in envs} & _BUILTIN_IDS)


def test_resolve_environments_without_database_is_labelled_no_db() -> None:
    source, envs = resolve_environments(None)
    assert source == "builtin_no_db"
    assert {e.environment_id for e in envs} == _BUILTIN_IDS


def test_resolve_environments_empty_table_falls_back_and_labels_source() -> None:
    source, envs = resolve_environments(cast(Any, FakeDb(listing=[])))
    assert source == "builtin_empty"
    assert {e.environment_id for e in envs} == _BUILTIN_IDS


def test_storage_failure_does_not_degrade_to_builtin_list() -> None:
    """驱动报错时必须抛，不能把故障读成"内置示例就是全部环境"。"""
    db = FakeDb(query_error=RuntimeError("Lost connection to MySQL server"))
    with pytest.raises(StorageBackendError, match="Lost connection"):
        resolve_environments(cast(Any, db))


def test_project_errors_keep_their_own_code_through_the_gate() -> None:
    """迁移未就绪这类项目异常原样上抛，不得被包成存储故障后又被降级。"""
    db = FakeDb(gate_error=ConfigurationError("统一迁移版本与代码不一致"))
    with pytest.raises(ConfigurationError) as excinfo:
        resolve_environments(cast(Any, db))
    assert excinfo.value.code == "CONFIGURATION_ERROR"


# ---------------------------------------------------------------------------
# 单条口径
# ---------------------------------------------------------------------------


def test_resolve_environment_hit_is_attributed_to_mysql() -> None:
    db = FakeDb(single=_db_row(), listing=[_db_row()])
    source, env = resolve_environment(cast(Any, db), _DB_ID)
    assert source == "mysql"
    assert env is not None and env.environment_id == _DB_ID


def test_resolve_environment_unknown_id_with_peers_is_not_a_fallback() -> None:
    """库里已经有别的行：这个 id 确实没登记，应让调用方 404 而不是捞内置。"""
    db = FakeDb(single=None, listing=[_db_row()])
    source, env = resolve_environment(cast(Any, db), "nope", version=3)
    assert (source, env) == ("mysql", None)


def test_resolve_environment_falls_back_only_on_empty_table() -> None:
    db = FakeDb(single=None, listing=[])
    source, env = resolve_environment(cast(Any, db), "cda-eda-simulation")
    assert source == "builtin_empty"
    assert env is not None and env.status.value == "active"


def test_resolve_environment_without_database_matches_builtin_by_version() -> None:
    source, env = resolve_environment(None, "cda-eda-simulation", version=1)
    assert (source, env is not None) == ("builtin_no_db", True)
    assert resolve_environment(None, "cda-eda-simulation", version=99)[1] is None
    assert resolve_environment(None, "not-registered")[1] is None


def test_storage_failure_does_not_degrade_to_builtin_single() -> None:
    db = FakeDb(query_error=RuntimeError("read timeout"))
    with pytest.raises(StorageBackendError, match="read timeout"):
        resolve_environment(cast(Any, db), _DB_ID)


# ---------------------------------------------------------------------------
# 往返保真
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("index", range(len(create_builtin_environments())))
def test_mysql_round_trip_preserves_every_persisted_field(index: int) -> None:
    """MySQL 回读必须与写入前的模型等价，含派生的 ``pinned_reference``。"""
    original = create_builtin_environments()[index]
    db = FakeDb(single=_row(original), listing=[_row(original)])
    source, back = resolve_environment(cast(Any, db), original.environment_id, version=original.version)
    assert source == "mysql"
    assert back == original
    assert back is not None and back.pinned_reference == original.pinned_reference


# ---------------------------------------------------------------------------
# 端点：来源透出 + 故障 503
# ---------------------------------------------------------------------------


@contextmanager
def _client(context: Any) -> Iterator[TestClient]:  # noqa: ANN401
    app = FastAPI()
    register_implementation_routes(app, context=context)
    with TestClient(app) as client:
        yield client


def _context(db: Any) -> Any:  # noqa: ANN401
    """只填控制器实际读取的两个字段；ORFS 装配已被下方 fixture 替换。"""
    return SimpleNamespace(database=db, artifacts=None)


@pytest.fixture
def _no_orfs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        implementation_module, "build_orfs_manager", lambda **_kw: None
    )


@pytest.mark.usefixtures("_no_orfs")
def test_list_endpoint_reports_mysql_source() -> None:
    with _client(_context(FakeDb(listing=[_db_row()]))) as client:
        body = client.get("/api/v3/implementation/environments").json()
    assert body["source"] == "mysql"
    assert body["total"] == 1
    assert body["environments"][0]["environment_id"] == _DB_ID


@pytest.mark.usefixtures("_no_orfs")
def test_list_endpoint_without_context_still_serves_builtin_and_labels_it() -> None:
    """接线前：生产路径没人调用 ``register_builtin_environments``，端点恒返空。

    接线后无上下文直接给内置示例，并用 ``source`` 说明它不是库里的事实。
    """
    with _client(None) as client:
        body = client.get("/api/v3/implementation/environments").json()
    assert body["source"] == "builtin_no_db"
    assert {e["environment_id"] for e in body["environments"]} == _BUILTIN_IDS


@pytest.mark.usefixtures("_no_orfs")
def test_list_endpoint_returns_503_when_storage_fails() -> None:
    with _client(_context(FakeDb(query_error=RuntimeError("down")))) as client:
        resp = client.get("/api/v3/implementation/environments")
    assert resp.status_code == 503
    assert "注册表不可用" in resp.json()["detail"]


@pytest.mark.usefixtures("_no_orfs")
def test_detail_endpoint_404_when_registry_has_peers() -> None:
    with _client(_context(FakeDb(single=None, listing=[_db_row()]))) as client:
        resp = client.get("/api/v3/implementation/environments/ghost-env")
    assert resp.status_code == 404


@pytest.mark.usefixtures("_no_orfs")
def test_detail_endpoint_returns_503_when_storage_fails() -> None:
    with _client(_context(FakeDb(gate_error=ConfigurationError("迁移未就绪")))) as client:
        resp = client.get("/api/v3/implementation/environments/cda-eda-simulation")
    assert resp.status_code == 503
