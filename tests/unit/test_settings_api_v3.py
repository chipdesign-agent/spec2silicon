"""设置中心 v3 路由（阶段 7）：自助连接、管理员设置与只读模式。

存储语义由 ``tests/unit/test_settings_store.py`` 与 MySQL 集成测试覆盖；这里用
内存替身只验证路由层的三件事：谁归属哪一行、谁能进管理员分区、鉴权关闭时写
操作是否真的被服务端拒绝。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
)
from app.api.v3.settings import register_settings_routes
from app.errors import ChipDesignError
from app.security.auth_mode import AuthMode
from app.security.authorization import (
    AuditEvent,
    AuditOutcome,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.settings.catalog import require_scope, spec_for
from app.settings.crypto import mask_secret
from app.settings.store import SettingRecord


class _Directory:
    """目录替身：只回答绑定与存在性，审计追加到内存。"""

    def __init__(self, bindings: dict[str, tuple[RoleBinding, ...]]) -> None:
        self._bindings = bindings
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return tuple(self._bindings.get(subject, ()))

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return WorkspaceVisibility.PRIVATE

    def scope_exists(self, scope: ResourceScope) -> bool:
        return True

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


class _MemorySettings:
    """路由测试用的存储替身：键校验复用真实目录，语义细节由存储测试覆盖。"""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], SettingRecord] = {}
        self.put_calls: list[tuple[str, str, str, str]] = []

    def ensure_key_ready(self) -> None:
        return None

    def list(self, tenant_id: str, *, owner: str = "") -> tuple[SettingRecord, ...]:
        return tuple(
            record
            for (tenant, subject, _), record in sorted(self._rows.items())
            if tenant == tenant_id and subject == owner
        )

    def get(self, tenant_id: str, key: str, *, owner: str = "") -> SettingRecord | None:
        return self._rows.get((tenant_id, owner, key))

    def put(
        self,
        tenant_id: str,
        key: str,
        value: object,
        *,
        owner: str = "",
        updated_by: str = "",
    ) -> SettingRecord:
        spec = spec_for(key)
        require_scope(spec, owner)
        normalized = spec.normalize(value)
        self.put_calls.append((tenant_id, owner, key, updated_by))
        current = self._rows.get((tenant_id, owner, key))
        record = SettingRecord(
            tenant_id=tenant_id,
            owner=owner,
            key=key,
            is_secret=spec.secret,
            value=None if spec.secret else normalized,
            hint=mask_secret(str(normalized)) if spec.secret else "",
            revision=1 if current is None else current.revision + 1,
            updated_at=datetime(2026, 11, 25, 12, 0, tzinfo=UTC),
            updated_by=updated_by,
        )
        self._rows[(tenant_id, owner, key)] = record
        return record

    def delete(self, tenant_id: str, key: str, *, owner: str = "") -> bool:
        spec_for(key)
        return self._rows.pop((tenant_id, owner, key), None) is not None


def _member(subject: str, *, tenant: str = "acme", role: Role = Role.DEVELOPER) -> RoleBinding:
    scope = ResourceScope.workspace_scope(tenant, "chip", "main", subject)
    return RoleBinding(scope=scope, role=role)


def _tenant_admin(subject: str, *, tenant: str = "acme") -> RoleBinding:
    return RoleBinding(scope=ResourceScope.tenant_scope(tenant), role=Role.TENANT_ADMIN)


def _principal(subject: str, bindings: tuple[RoleBinding, ...]) -> Principal:
    return Principal(
        subject=subject,
        kind=PrincipalKind.USER,
        issuer="https://idp",
        bindings=bindings,
    )


@contextmanager
def _client(
    principal: Principal,
    *,
    mode: AuthMode = AuthMode.OIDC,
    store: _MemorySettings | None = None,
) -> Iterator[tuple[TestClient, _MemorySettings, _Directory]]:
    directory = _Directory({principal.subject: principal.bindings})
    context = EnterpriseContext(
        settings=EnterpriseSettings(auth_mode=mode),
        database=cast(Any, None),
        directory=cast(Any, directory),
        spaces=cast(Any, None),
        sessions=cast(Any, None),
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=cast(Any, None),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )
    memory = store or _MemorySettings()
    app = FastAPI()
    register_settings_routes(app, database=cast(Any, None), store=cast(Any, memory))

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(
        principal=principal, via="session"
    )
    with TestClient(app) as client:
        yield client, memory, directory


# --------------------------------------------------------------------------- 我的连接


def test_personal_list_only_shows_own_rows_and_personal_catalog() -> None:
    principal = _principal("user:alice", (_member("user:alice"),))
    with _client(principal) as (client, store, _):
        store.put("acme", "connection.model", "alice-model", owner="user:alice")
        store.put("acme", "connection.model", "bob-model", owner="user:bob")

        response = client.get("/api/v3/settings/acme/personal")
        assert response.status_code == 200
        payload = response.json()
        assert payload["tenant"] == "acme"
        assert payload["scope"] == "personal"
        assert payload["writable"] is True
        assert [item["key"] for item in payload["items"]] == ["connection.model"]
        assert payload["items"][0]["value"] == "alice-model"
        # 个人页看不到租户级键。
        keys = {spec["key"] for spec in payload["catalog"]}
        assert keys == {"connection.base_url", "connection.model", "connection.api_key"}


def test_personal_write_is_bound_to_the_authenticated_subject() -> None:
    principal = _principal("user:alice", (_member("user:alice"),))
    with _client(principal) as (client, store, _):
        response = client.put(
            "/api/v3/settings/acme/personal/connection.model",
            json={"value": "gpt-4o-mini"},
        )
        assert response.status_code == 200
        assert response.json()["value"] == "gpt-4o-mini"
        assert store.put_calls == [
            ("acme", "user:alice", "connection.model", "user:alice")
        ]
        # 别人的个人作用域里没有这一行。
        assert store.get("acme", "connection.model", owner="user:bob") is None


def test_personal_secret_is_masked_and_value_is_null() -> None:
    principal = _principal("user:alice", (_member("user:alice"),))
    with _client(principal) as (client, _, __):
        response = client.put(
            "/api/v3/settings/acme/personal/connection.api_key",
            json={"value": "sk-user-abcdefgh5678"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["is_secret"] is True
        assert payload["value"] is None
        assert payload["hint"] == "••••5678"
        assert "sk-user-abcdefgh5678" not in response.text


def test_personal_path_rejects_tenant_level_keys() -> None:
    principal = _principal("user:alice", (_member("user:alice"),))
    with _client(principal) as (client, store, _):
        response = client.put(
            "/api/v3/settings/acme/personal/llm.api_key", json={"value": "sk-x-12345678"}
        )
        assert response.status_code == 422
        assert response.json()["code"] == "INVALID_REQUEST"
        assert store.put_calls == []


def test_personal_endpoints_hide_tenants_the_user_does_not_belong_to() -> None:
    principal = _principal("user:alice", (_member("user:alice"),))
    with _client(principal) as (client, _, __):
        assert client.get("/api/v3/settings/other/personal").status_code == 404
        assert (
            client.put(
                "/api/v3/settings/other/personal/connection.model",
                json={"value": "m"},
            ).status_code
            == 404
        )
        assert (
            client.delete("/api/v3/settings/other/personal/connection.model").status_code
            == 404
        )


# --------------------------------------------------------------------------- 管理员


def test_admin_section_is_denied_for_non_admin_and_audited() -> None:
    principal = _principal("user:alice", (_member("user:alice"),))
    with _client(principal) as (client, _, directory):
        response = client.get("/api/v3/settings/acme/admin")
        assert response.status_code == 403
        assert response.json()["code"] == "ACCESS_DENIED"
        denied = [event for event in directory.events if event.outcome is AuditOutcome.DENIED]
        assert denied and denied[0].target_type == "setting"


def test_admin_section_lists_tenant_catalog_and_writes_tenant_rows() -> None:
    principal = _principal("user:alice", (_tenant_admin("user:alice"),))
    with _client(principal) as (client, store, directory):
        listing = client.get("/api/v3/settings/acme/admin")
        assert listing.status_code == 200
        payload = listing.json()
        assert payload["scope"] == "tenant"
        assert payload["items"] == []
        keys = {spec["key"] for spec in payload["catalog"]}
        assert "llm.api_key" in keys
        assert "connection.model" not in keys

        written = client.put(
            "/api/v3/settings/acme/admin/resources.max_cpus", json={"value": 4}
        )
        assert written.status_code == 200
        assert written.json()["value"] == 4
        # 租户级行 owner 必须为空：管理员没有"别人的个人版本"可写。
        assert store.put_calls == [("acme", "", "resources.max_cpus", "user:alice")]
        allowed = [event for event in directory.events if event.outcome is AuditOutcome.ALLOWED]
        assert len(allowed) == 2  # 一次读取 + 一次写入

        removed = client.delete("/api/v3/settings/acme/admin/resources.max_cpus")
        assert removed.status_code == 200
        assert removed.json()["detail"] == "deleted"
        assert client.delete("/api/v3/settings/acme/admin/resources.max_cpus").json()[
            "detail"
        ] == "absent"


def test_admin_write_validates_value_and_key() -> None:
    principal = _principal("user:alice", (_tenant_admin("user:alice"),))
    with _client(principal) as (client, store, _):
        too_many = client.put(
            "/api/v3/settings/acme/admin/resources.max_cpus", json={"value": 99}
        )
        assert too_many.status_code == 422
        as_bool = client.put(
            "/api/v3/settings/acme/admin/resources.max_cpus", json={"value": True}
        )
        assert as_bool.status_code == 422
        unknown = client.put(
            "/api/v3/settings/acme/admin/llm.api_kye", json={"value": "x"}
        )
        assert unknown.status_code == 422
        assert store.put_calls == []


# --------------------------------------------------------------------------- 只读模式


@pytest.mark.parametrize("path", ["acme/personal", "acme/admin"])
def test_auth_disabled_is_read_only_for_both_sections(path: str) -> None:
    bindings = (_member("user:local"), _tenant_admin("user:local"))
    principal = _principal("user:local", bindings)
    with _client(principal, mode=AuthMode.NONE) as (client, store, _):
        listing = client.get(f"/api/v3/settings/{path}")
        assert listing.status_code == 200
        assert listing.json()["writable"] is False

        key = "connection.model" if path.endswith("personal") else "llm.model"
        write = client.put(f"/api/v3/settings/{path}/{key}", json={"value": "m"})
        assert write.status_code == 403
        assert write.json()["code"] == "ACCESS_DENIED"
        assert write.json()["context"]["mode"] == "none"

        delete = client.delete(f"/api/v3/settings/{path}/{key}")
        assert delete.status_code == 403
        assert store.put_calls == []
