"""设置路由 → 真实 ``SettingsStore`` → MySQL 的集成链路（阶段 7）。

只触碰 ``platform_settings``：企业目录表与 MinIO 不参与，因此不需要伪造 OIDC
或本地引导租户。轮换用例与存储集成测试同样先清空本模块遗留租户行——轮换是全局
操作，旧随机密钥的残留行会让"先验证再写"按设计中止。
"""

from __future__ import annotations

import base64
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
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
)
from app.api.v3.settings import register_settings_routes
from app.errors import ChipDesignError, ConfigurationError
from app.security.auth_mode import AuthMode
from app.security.authorization import (
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.settings.crypto import SECRET_KEY_ENV, SecretBox
from app.settings.rotate import NEW_SECRET_KEY_ENV, rotate
from app.settings.store import SettingsStore
from tests.support.mysql_env import (
    OpenTestStorage,
    load_test_env,
    open_test_storage,
)

pytestmark = pytest.mark.storage_docker

#: 与存储集成测试共用前缀：轮换前清空同一批可丢弃租户，避免残留旧钥密文。
TENANT_PREFIX = "it-settings-"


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
    # 作用域 ID 上限 24 字符：前缀 12 + 10。
    return TENANT_PREFIX + uuid.uuid4().hex[:10]


def _key_text() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode()


def _purge(opened: OpenTestStorage, tenant: str) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn, "DELETE FROM platform_settings WHERE tenant_id = %s", (tenant,)
        )


def _purge_module_rows(opened: OpenTestStorage) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn,
            "DELETE FROM platform_settings WHERE tenant_id LIKE %s",
            (TENANT_PREFIX + "%",),
        )
        # 轮换同时覆盖 provider 表：先清掉集成测试遗留租户，避免旧钥密文阻断。
        opened.platform.execute(
            conn,
            "DELETE FROM platform_llm_providers WHERE tenant_id LIKE %s",
            ("it-%",),
        )


def _principal(subject: str, tenant: str) -> tuple[Principal, _Directory]:
    bindings = (
        RoleBinding(
            scope=ResourceScope.workspace_scope(tenant, "chip", "main", subject),
            role=Role.DEVELOPER,
        ),
        RoleBinding(scope=ResourceScope.tenant_scope(tenant), role=Role.TENANT_ADMIN),
    )
    directory = _Directory({subject: bindings})
    return (
        Principal(
            subject=subject,
            kind=PrincipalKind.USER,
            issuer="https://idp",
            bindings=bindings,
        ),
        directory,
    )


@contextmanager
def _client(
    principal: Principal, directory: _Directory, opened: OpenTestStorage, box: SecretBox
) -> Iterator[TestClient]:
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
    register_settings_routes(
        app,
        database=opened.platform,
        store=SettingsStore(opened.platform, box=box),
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


def test_http_roundtrip_then_key_rotation_on_real_mysql(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    tenant = _tenant()
    subject = "user:settings-it"
    principal, directory = _principal(subject, tenant)
    old_text, new_text = _key_text(), _key_text()
    old_box = SecretBox(base64.b64decode(old_text))
    plaintext = "sk-user-abcdefgh5678"
    try:
        _purge_module_rows(opened)
        with _client(principal, directory, opened, old_box) as client:
            written = client.put(
                f"/api/v3/settings/{tenant}/personal/connection.api_key",
                json={"value": plaintext},
            )
            assert written.status_code == 200
            body = written.json()
            assert body["value"] is None
            assert body["hint"] == "••••5678"
            assert plaintext not in written.text

            listing = client.get(f"/api/v3/settings/{tenant}/personal")
            assert listing.status_code == 200
            payload = listing.json()
            assert payload["writable"] is True
            assert payload["items"][0]["hint"] == "••••5678"

            admin = client.put(
                f"/api/v3/settings/{tenant}/admin/llm.base_url",
                json={"value": "https://llm.example.internal"},
            )
            assert admin.status_code == 200
            stored = client.get(f"/api/v3/settings/{tenant}/admin").json()
            assert [item["key"] for item in stored["items"]] == ["llm.base_url"]

        # 密文真的落库：明文只能通过存储层按用途解密拿到。
        assert SettingsStore(opened.platform, box=old_box).read(
            tenant, "connection.api_key", owner=subject
        ) == plaintext

        env = dict(load_test_env())
        env[SECRET_KEY_ENV] = old_text
        env[NEW_SECRET_KEY_ENV] = new_text
        profile, rotated, providers, from_id, to_id = rotate("test", env=env)
        assert profile.value == "test"
        assert rotated == 1
        assert providers >= 0
        assert from_id == old_box.key_id and to_id != from_id

        reloaded = SettingsStore(opened.platform, box=SecretBox(base64.b64decode(new_text)))
        assert reloaded.read(tenant, "connection.api_key", owner=subject) == plaintext
        with pytest.raises(ConfigurationError, match="主密钥"):
            SettingsStore(opened.platform, box=old_box).read(
                tenant, "connection.api_key", owner=subject
            )
    finally:
        _purge(opened, tenant)
