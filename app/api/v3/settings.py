"""设置中心路由（阶段 7）：我的连接与管理员设置。

边界：

* 个人项（``connection.*``）只读写会话主体自己的行：owner 由服务端从身份取，
  请求里没有 owner 字段；管理员也读不到别人的个人连接；
* 管理员项（``llm.*`` / ``backend.*`` / ``resources.*`` / ``tokens.*``）的读写
  都走 ``Action.MANAGE_SETTINGS``（租户管理员）并留审计——列表里的端点地址与
  末四位提示同属敏感信息，不能靠"只读所以不用鉴权"放行；
* 鉴权关闭（``CDA_AUTH_MODE=none``）时设置页只读：写操作由服务端直接 403，
  不依赖前端隐藏按钮；响应里的 ``writable`` 供界面显示只读状态；
* 密文只在存储层解密；本模块只透传末四位提示，任何响应都不含明文；
* 主密钥就绪性在装配期检查：库里有密文而进程没有 ``CDA_SECRET_KEY`` 时启动
  失败，而不是把敏感项读成空。
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from fastapi import Depends, FastAPI, Request

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.schemas import (
    SettingsListV3,
    SettingSpecView,
    SettingView,
    SettingWriteRequest,
    SimpleOk,
)
from app.errors import AccessDeniedError, InvalidRequestError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.security.auth_mode import AuthMode
from app.security.authorization import Action
from app.security.identity import Principal
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope
from app.settings.catalog import (
    SettingScope,
    describe_spec,
    specs_for_scope,
)
from app.settings.crypto import SecretBox
from app.settings.store import SettingRecord, SettingsStore


def register_settings_routes(
    app: FastAPI,
    *,
    database: PlatformDatabase,
    env: Mapping[str, str] | None = None,
    store: SettingsStore | None = None,
) -> None:
    """挂载设置路由；``store`` 仅作为测试注入点，生产一律由数据库构造。"""

    if store is None:
        source = os.environ if env is None else env
        box = SecretBox.from_env(source)
        store = SettingsStore(database, box=box)
        # 库里有密文而进程没有主密钥：拒绝启动，避免把敏感项静默读成空。
        store.ensure_key_ready()
    writer = store

    # ------------------------------------------------------------------ 我的连接

    @app.get(
        "/api/v3/settings/{tenant}/personal", response_model=SettingsListV3
    )
    def list_personal_settings(
        tenant: str,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> SettingsListV3:
        tenant_id = _tenant(tenant)
        subject = identity.principal.subject
        _require_member(identity.principal, tenant_id)
        records = writer.list(tenant_id, owner=subject)
        return _list_view(
            tenant_id,
            SettingScope.PERSONAL,
            records,
            writable=_writable(context),
        )

    @app.put(
        "/api/v3/settings/{tenant}/personal/{key}", response_model=SettingView
    )
    def put_personal_setting(
        tenant: str,
        key: str,
        payload: SettingWriteRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SettingView:
        _reject_when_read_only(context)
        tenant_id = _tenant(tenant)
        subject = identity.principal.subject
        _require_member(identity.principal, tenant_id)
        if context.models is not None and key.strip().startswith("connection."):
            raise InvalidRequestError("旧个人模型项只读，请使用 My AI Connections")
        record = writer.put(
            tenant_id, key, payload.value, owner=subject, updated_by=subject
        )
        return SettingView.from_record(record)

    @app.delete(
        "/api/v3/settings/{tenant}/personal/{key}", response_model=SimpleOk
    )
    def delete_personal_setting(
        tenant: str,
        key: str,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        _reject_when_read_only(context)
        tenant_id = _tenant(tenant)
        subject = identity.principal.subject
        _require_member(identity.principal, tenant_id)
        if context.models is not None and key.strip().startswith("connection."):
            raise InvalidRequestError("旧个人模型项只读，请使用 My AI Connections")
        removed = writer.delete(tenant_id, key, owner=subject)
        return SimpleOk(detail="deleted" if removed else "absent")

    # ------------------------------------------------------------------ 管理员

    @app.get("/api/v3/settings/{tenant}/admin", response_model=SettingsListV3)
    def list_admin_settings(
        tenant: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> SettingsListV3:
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, "", request)
        records = writer.list(tenant_id)
        return _list_view(
            tenant_id,
            SettingScope.TENANT,
            records,
            writable=_writable(context),
        )

    @app.put("/api/v3/settings/{tenant}/admin/{key}", response_model=SettingView)
    def put_admin_setting(
        tenant: str,
        key: str,
        payload: SettingWriteRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SettingView:
        _reject_when_read_only(context)
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, key, request)
        if key.startswith("identity.oidc_"):
            raise InvalidRequestError("OIDC 已迁移到实例身份管理，不允许逐字段保存")
        record = writer.put(
            tenant_id, key, payload.value, updated_by=identity.principal.subject
        )
        return SettingView.from_record(record)

    @app.delete("/api/v3/settings/{tenant}/admin/{key}", response_model=SimpleOk)
    def delete_admin_setting(
        tenant: str,
        key: str,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        _reject_when_read_only(context)
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, key, request)
        if key.startswith("identity.oidc_"):
            raise InvalidRequestError("旧 OIDC 配置保留只读，请使用实例身份管理")
        removed = writer.delete(tenant_id, key)
        return SimpleOk(detail="deleted" if removed else "absent")


# --------------------------------------------------------------------------- 内部


def _tenant(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise InvalidRequestError("租户 ID 非法", value=value)
    return candidate


def _writable(context: EnterpriseContext) -> bool:
    """鉴权关闭时整页只读：隐式本地主体不该因为"没登录"就拥有管理员写权。"""

    return context.settings.auth_mode is not AuthMode.NONE


def _reject_when_read_only(context: EnterpriseContext) -> None:
    if not _writable(context):
        raise AccessDeniedError(
            "鉴权已关闭：设置页为只读，写操作由服务端拒绝",
            mode=context.settings.auth_mode.value,
        )


def _require_member(principal: Principal, tenant: str) -> None:
    """个人项只要求"属于该租户"；不需要租户级角色，更不需要管理员。"""

    if any(binding.scope.tenant == tenant for binding in principal.bindings):
        return
    # 与授权层一致：不属于的租户对外表现为不存在，避免探测租户是否创建过。
    raise ResourceNotFoundError("租户不存在或当前身份不属于该租户", level="tenant")


def _authorize_admin(
    context: EnterpriseContext,
    identity: Identity,
    tenant: str,
    key: str,
    request: Request,
) -> None:
    context.authz.authorize(
        identity.principal,
        ResourceScope.tenant_scope(tenant),
        Action.MANAGE_SETTINGS,
        target_type="setting",
        target_id=key or tenant,
        request_id=request_id(request),
    )


def _list_view(
    tenant: str,
    scope: SettingScope,
    records: tuple[SettingRecord, ...],
    *,
    writable: bool,
) -> SettingsListV3:
    items = [SettingView.from_record(record) for record in records]
    catalog = [
        SettingSpecView.model_validate(describe_spec(spec))
        for spec in specs_for_scope(scope)
    ]
    return SettingsListV3(
        tenant=tenant,
        scope="personal" if scope is SettingScope.PERSONAL else "tenant",
        writable=writable,
        items=items,
        catalog=catalog,
        total=len(items),
    )


__all__ = ["register_settings_routes"]
