"""模型提供方管理路由：鉴权、只读门与安全投影（不依赖数据库）。

存储层已由 ``test_settings_providers`` 覆盖；这里只验证 HTTP 边界：

* 鉴权关闭（``AuthMode.NONE``）时列表可读但写操作一律 403，且根本触不到存储；
* 非管理员的读写都被拒，不是"仅前端隐藏按钮"；
* 响应只有末四位提示，请求里的密钥明文不出现在任何响应文本中；
* 删除/默认切换委托给存储层，未命中按 404 返回。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.providers import register_provider_routes
from app.errors import ChipDesignError, ResourceNotFoundError
from app.security.auth_mode import AuthMode
from app.security.authorization import (
    Action,
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.settings.providers import ProviderRecord

TENANT = "acme"
SUBJECT = "user:providers"
SECRET = "sk-live-abcdefgh5678"


def _record(
    provider_id: str = "alpha", *, enabled: bool = True, is_default: bool = True
) -> ProviderRecord:
    return ProviderRecord(
        tenant_id=TENANT,
        provider_id=provider_id,
        display_name="Alpha",
        base_url="https://llm.example.internal",
        model="gpt-4o-mini",
        hint="••••5678",
        enabled=enabled,
        is_default=is_default,
        revision=1,
        updated_at=datetime(2026, 11, 24, 10, 0, tzinfo=UTC),
        updated_by=SUBJECT,
    )


class _Directory:
    """只回答绑定与存在性；审计留在内存，不写企业目录表。"""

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


class _Store:
    """``ProviderStore`` 的最小替身：记录调用，按需抛出 404。"""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.records: dict[str, ProviderRecord] = {"alpha": _record()}
        self.missing: set[str] = set()

    def list(self, tenant_id: str) -> tuple[ProviderRecord, ...]:
        self.calls.append(("list", tenant_id))
        return tuple(self.records.values())

    def put(self, tenant_id: str, provider_id: str, **kwargs: Any) -> ProviderRecord:
        self.calls.append(("put", tenant_id, provider_id, kwargs))
        record = _record(provider_id, is_default=bool(kwargs.get("make_default")))
        self.records[provider_id] = record
        return record

    def set_default(
        self, tenant_id: str, provider_id: str, *, updated_by: str = ""
    ) -> ProviderRecord:
        self.calls.append(("set_default", tenant_id, provider_id, updated_by))
        if provider_id in self.missing:
            raise ResourceNotFoundError("模型提供方不存在", provider=provider_id)
        record = self.records[provider_id]
        return ProviderRecord(**{**_fields(record), "is_default": True})

    def delete(self, tenant_id: str, provider_id: str) -> bool:
        self.calls.append(("delete", tenant_id, provider_id))
        return self.records.pop(provider_id, None) is not None


def _fields(record: ProviderRecord) -> dict[str, Any]:
    return {
        "tenant_id": record.tenant_id,
        "provider_id": record.provider_id,
        "display_name": record.display_name,
        "base_url": record.base_url,
        "model": record.model,
        "hint": record.hint,
        "enabled": record.enabled,
        "is_default": record.is_default,
        "revision": record.revision,
        "updated_at": record.updated_at,
        "updated_by": record.updated_by,
    }


def _principal(*roles: Role) -> Principal:
    bindings = tuple(
        RoleBinding(scope=ResourceScope.tenant_scope(TENANT), role=role) for role in roles
    )
    return Principal(
        subject=SUBJECT,
        kind=PrincipalKind.USER,
        issuer="https://idp",
        bindings=bindings,
    )


def _client(
    *, auth_mode: AuthMode, roles: tuple[Role, ...], store: _Store
) -> tuple[TestClient, _Directory]:
    principal = _principal(*roles)
    directory = _Directory({SUBJECT: principal.bindings})
    context = EnterpriseContext(
        settings=EnterpriseSettings(auth_mode=auth_mode),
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
    app = FastAPI()
    register_provider_routes(app, database=cast(Any, None), store=cast(Any, store))

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(
        principal=principal, via="session"
    )
    return TestClient(app), directory


def test_closed_auth_mode_is_read_only_and_never_touches_the_store() -> None:
    store = _Store()
    client, _ = _client(auth_mode=AuthMode.NONE, roles=(Role.TENANT_ADMIN,), store=store)

    listing = client.get(f"/api/v3/settings/{TENANT}/providers")
    assert listing.status_code == 200
    assert listing.json()["writable"] is False
    assert listing.json()["total"] == 1

    write = client.put(
        f"/api/v3/settings/{TENANT}/providers/alpha",
        json={"base_url": "https://llm.example.internal", "model": "gpt-4o-mini"},
    )
    assert write.status_code == 403
    assert "只读" in write.text
    assert client.delete(
        f"/api/v3/settings/{TENANT}/providers/alpha"
    ).status_code == 403
    assert client.post(
        f"/api/v3/settings/{TENANT}/providers/alpha/default"
    ).status_code == 403
    # 只有列表读过存储：被拒的写请求没有落地任何变更。
    assert [call[0] for call in store.calls] == ["list"]


def test_tenant_admin_roundtrip_never_returns_the_plaintext_key() -> None:
    store = _Store()
    client, directory = _client(
        auth_mode=AuthMode.OIDC, roles=(Role.TENANT_ADMIN,), store=store
    )

    written = client.put(
        f"/api/v3/settings/{TENANT}/providers/beta",
        json={
            "base_url": "https://llm.example.internal",
            "model": "gpt-4o-mini",
            "api_key": SECRET,
            "display_name": "Beta",
            "make_default": True,
        },
    )
    assert written.status_code == 200
    body = written.json()
    assert "api_key" not in body and body["api_key_hint"] == "••••5678"
    assert SECRET not in written.text
    assert body["is_default"] is True

    call = store.calls[-1]
    assert call[:3] == ("put", TENANT, "beta")
    assert call[3]["api_key"] == SECRET and call[3]["updated_by"] == SUBJECT
    assert directory.events and directory.events[-1].action is Action.MANAGE_SETTINGS

    switched = client.post(f"/api/v3/settings/{TENANT}/providers/alpha/default")
    assert switched.status_code == 200 and switched.json()["is_default"] is True

    removed = client.delete(f"/api/v3/settings/{TENANT}/providers/alpha")
    assert removed.status_code == 200 and removed.json()["detail"] == "deleted"
    again = client.delete(f"/api/v3/settings/{TENANT}/providers/alpha")
    assert again.status_code == 200 and again.json()["detail"] == "absent"


def test_developer_cannot_read_or_write_providers() -> None:
    store = _Store()
    client, _ = _client(auth_mode=AuthMode.OIDC, roles=(Role.DEVELOPER,), store=store)

    listing = client.get(f"/api/v3/settings/{TENANT}/providers")
    assert listing.status_code == 403
    write = client.put(
        f"/api/v3/settings/{TENANT}/providers/alpha",
        json={"base_url": "https://llm.example.internal", "model": "gpt-4o-mini"},
    )
    assert write.status_code == 403
    assert store.calls == []


def test_unknown_provider_on_default_switch_is_404() -> None:
    store = _Store()
    store.missing.add("ghost")
    client, _ = _client(
        auth_mode=AuthMode.OIDC, roles=(Role.TENANT_ADMIN,), store=store
    )
    response = client.post(f"/api/v3/settings/{TENANT}/providers/ghost/default")
    assert response.status_code == 404
