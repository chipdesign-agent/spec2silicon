"""模型提供方管理路由 → 真实 ``ProviderStore`` → MySQL 的集成链路（阶段 7）。

只触碰 ``platform_llm_providers``；企业目录表与 MinIO 不参与。每个用例使用唯一
租户，结束时只删自己的行。
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.providers import register_provider_routes
from app.errors import ChipDesignError
from app.security.auth_mode import AuthMode
from app.security.authorization import (
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.settings.crypto import SecretBox
from app.settings.providers import ProviderStore
from tests.support.mysql_env import OpenTestStorage, open_test_storage

pytestmark = pytest.mark.storage_docker

TENANT_PREFIX = "it-provapi-"  # 11 + 10 = 21，小于作用域 ID 上限 24。
KEY = "sk-live-abcdefgh9012"
SUBJECT = "user:provapi"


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


def _tenant() -> str:
    return TENANT_PREFIX + uuid.uuid4().hex[:10]


def _purge(opened: OpenTestStorage, tenant: str) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn,
            "DELETE FROM platform_llm_providers WHERE tenant_id = %s",
            (tenant,),
        )


@contextmanager
def _client(
    opened: OpenTestStorage, tenant: str, box: SecretBox
) -> Iterator[TestClient]:
    bindings = (RoleBinding(scope=ResourceScope.tenant_scope(tenant), role=Role.TENANT_ADMIN),)
    principal = Principal(
        subject=SUBJECT,
        kind=PrincipalKind.USER,
        issuer="https://idp",
        bindings=bindings,
    )
    directory = _Directory({SUBJECT: bindings})
    context = EnterpriseContext(
        settings=EnterpriseSettings(auth_mode=AuthMode.OIDC),
        database=opened.platform,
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
    register_provider_routes(
        app,
        database=opened.platform,
        store=ProviderStore(opened.platform, box=box),
    )

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(
        principal=principal, via="session"
    )
    with TestClient(app) as client:
        yield client


def test_http_roundtrip_encrypts_key_and_switches_default(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    box = SecretBox(secrets.token_bytes(32))
    try:
        with _client(opened, tenant, box) as client:
            created = client.put(
                f"/api/v3/settings/{tenant}/providers/qwen",
                json={
                    "base_url": "https://api.example.com/v1",
                    "model": "model-a",
                    "api_key": KEY,
                    "display_name": "主模型",
                    "make_default": True,
                },
            )
            assert created.status_code == 200, created.text
            body = created.json()
            assert body["is_default"] is True and body["enabled"] is True
            assert body["api_key_hint"] == "••••9012"
            assert KEY not in created.text

            second = client.put(
                f"/api/v3/settings/{tenant}/providers/backup",
                json={
                    "base_url": "https://backup.example.com/v1",
                    "model": "model-b",
                    "api_key": KEY,
                },
            )
            assert second.status_code == 200 and second.json()["is_default"] is False

            switched = client.post(
                f"/api/v3/settings/{tenant}/providers/backup/default"
            )
            assert switched.status_code == 200
            assert switched.json()["is_default"] is True

            listing = client.get(f"/api/v3/settings/{tenant}/providers").json()
            assert listing["writable"] is True and listing["total"] == 2
            assert [item["provider_id"] for item in listing["items"]] == [
                "backup",
                "qwen",
            ]
            assert {item["is_default"] for item in listing["items"]} == {True, False}
            assert all("api_key" not in item for item in listing["items"])

            removed = client.delete(
                f"/api/v3/settings/{tenant}/providers/backup"
            )
            assert removed.json()["detail"] == "deleted"
            again = client.delete(f"/api/v3/settings/{tenant}/providers/backup")
            assert again.json()["detail"] == "absent"

        # 明文只在存储层可解：路由响应从未携带过。
        assert ProviderStore(opened.platform, box=box).read_api_key(tenant, "qwen") == KEY
        records = ProviderStore(opened.platform, box=box).list(tenant)
        assert [record.provider_id for record in records] == ["qwen"]
        # 删掉默认项不自动改选：剩下的 qwen 不是默认，解析回落到 .env。
        assert records[0].is_default is False
    finally:
        _purge(opened, tenant)


def test_private_endpoint_is_rejected_before_it_reaches_the_database(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    try:
        with _client(opened, tenant, SecretBox(secrets.token_bytes(32))) as client:
            denied = client.put(
                f"/api/v3/settings/{tenant}/providers/qwen",
                json={
                    "base_url": "https://10.1.2.3/v1",
                    "model": "model-a",
                    "api_key": KEY,
                },
            )
            assert denied.status_code == 422
            assert "出站安全策略" in denied.text
        assert ProviderStore(opened.platform).list(tenant) == ()
    finally:
        _purge(opened, tenant)
