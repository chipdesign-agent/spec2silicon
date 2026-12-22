"""模型提供方管理路由（阶段 7）：租户级 ``llm_providers`` 的读写与默认切换。

边界：

* 全部端点（含列表）都走 ``Action.MANAGE_SETTINGS``（租户管理员）并留审计：
  端点地址与末四位提示同属敏感信息，不能靠"只读所以不用鉴权"放行；
* 端点地址在写入时先过 :class:`~app.security.llm_endpoint.EndpointPolicy`
  （``https``/私网/白名单），坏地址当场 400，而不是等第一次真调用才暴露；
* 鉴权关闭（``CDA_AUTH_MODE=none``）时只读：写操作由服务端直接 403，
  响应里的 ``writable`` 供界面显示只读状态；
* 响应只透传末四位提示（``api_key_hint``），密钥明文只在服务端装配客户端时
  由存储层解密，任何端点都不返回；
* 删除默认项不自动改选：解析回落到 ``.env``，避免"删一个却开始调另一个"；
* 主密钥就绪性在装配期检查：库里有密文而进程没有 ``CDA_SECRET_KEY`` 时启动
  失败，而不是把密钥读成空串。
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from fastapi import Depends, FastAPI, Header, Request

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.schemas import (
    ProviderListV3,
    ProviderView,
    ProviderWriteRequest,
    SimpleOk,
)
from app.errors import AccessDeniedError, InvalidRequestError
from app.persistence.platform_db import PlatformDatabase
from app.security.auth_mode import AuthMode
from app.security.authorization import Action
from app.security.llm_endpoint import EndpointPolicy
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope
from app.settings.crypto import SecretBox
from app.settings.providers import ProviderStore


def register_provider_routes(
    app: FastAPI,
    *,
    database: PlatformDatabase,
    env: Mapping[str, str] | None = None,
    store: ProviderStore | None = None,
) -> None:
    """挂载提供方管理路由；``store`` 仅作为测试注入点，生产一律由数据库构造。"""

    if store is None:
        source = os.environ if env is None else env
        box = SecretBox.from_env(source)
        store = ProviderStore(
            database, box=box, policy=EndpointPolicy.from_env(source)
        )
        # 库里有密文而进程没有主密钥：拒绝启动，避免把密钥静默读成空。
        store.ensure_key_ready()
    writer = store
    catalog = getattr(writer, "catalog", None)

    def require_catalog() -> None:
        if catalog is not None and not catalog.targets:
            raise AccessDeniedError("未配置公司模型批准目录")

    @app.post("/api/v3/settings/{tenant}/providers/{provider_id}/tests")
    def test_provider(tenant: str, provider_id: str, request: Request,
                      revision: int = Header(alias="If-Match", ge=1),
                      identity: Identity = Depends(require_csrf),
                      context: EnterpriseContext = Depends(get_context)) -> dict:
        _reject_when_read_only(context)
        tenant_id = _tenant(tenant)
        require_catalog()
        if context.models is None or identity.session is None or identity.restricted:
            raise AccessDeniedError("公司模型测试需要正式管理员会话")
        _authorize_admin(context, identity, tenant_id, provider_id, request)

        def authorize() -> None:
            current = get_identity(request, context)
            if current.principal.subject != identity.principal.subject or current.restricted:
                raise AccessDeniedError("管理员会话已改变")
            _authorize_admin(context, current, tenant_id, provider_id, request)

        return context.models.probe_organization(tenant_id, provider_id, identity.principal.subject, revision,
                                                 authorize=authorize)

    # ------------------------------------------------------------------ 列表

    @app.get(
        "/api/v3/settings/{tenant}/providers", response_model=ProviderListV3
    )
    def list_providers(
        tenant: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> ProviderListV3:
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, "", request)
        records = writer.list(tenant_id)
        items = [ProviderView.from_record(record) for record in records]
        return ProviderListV3(
            tenant=tenant_id,
            writable=_writable(context) and (catalog is None or bool(catalog.targets)),
            items=items,
            total=len(items),
            managed=catalog is not None,
            targets=[target.public() for target in catalog.targets.values()] if catalog else [],
        )

    # ------------------------------------------------------------------ 写入

    @app.put(
        "/api/v3/settings/{tenant}/providers/{provider_id}",
        response_model=ProviderView,
    )
    def put_provider(
        tenant: str,
        provider_id: str,
        payload: ProviderWriteRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> ProviderView:
        _reject_when_read_only(context)
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, provider_id, request)
        require_catalog()
        record = writer.put(
            tenant_id,
            provider_id,
            base_url=payload.base_url,
            model=payload.model,
            api_key=payload.api_key.get_secret_value() if payload.api_key is not None else None,
            target_id=payload.target_id,
            expected_revision=payload.expected_revision,
            display_name=payload.display_name,
            enabled=payload.enabled,
            make_default=payload.make_default,
            updated_by=identity.principal.subject,
        )
        return ProviderView.from_record(record)

    @app.post(
        "/api/v3/settings/{tenant}/providers/{provider_id}/default",
        response_model=ProviderView,
    )
    def make_default_provider(
        tenant: str,
        provider_id: str,
        request: Request,
        revision: int | None = Header(default=None, alias="If-Match", ge=1),
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> ProviderView:
        _reject_when_read_only(context)
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, provider_id, request)
        require_catalog()
        options = {} if revision is None else {"expected_revision": revision}
        record = writer.set_default(tenant_id, provider_id, updated_by=identity.principal.subject, **options)
        return ProviderView.from_record(record)

    @app.delete(
        "/api/v3/settings/{tenant}/providers/{provider_id}",
        response_model=SimpleOk,
    )
    def delete_provider(
        tenant: str,
        provider_id: str,
        request: Request,
        revision: int | None = Header(default=None, alias="If-Match", ge=1),
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        _reject_when_read_only(context)
        tenant_id = _tenant(tenant)
        _authorize_admin(context, identity, tenant_id, provider_id, request)
        require_catalog()
        options = {} if revision is None else {"expected_revision": revision}
        removed = writer.delete(tenant_id, provider_id, **options)
        return SimpleOk(detail="deleted" if removed else "absent")


# --------------------------------------------------------------------------- 内部


def _tenant(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise InvalidRequestError("租户 ID 非法", value=value)
    return candidate


def _writable(context: EnterpriseContext) -> bool:
    """鉴权关闭时只读：隐式本地主体不该因为"没登录"就拥有管理员写权。"""

    return context.settings.auth_mode is not AuthMode.NONE


def _reject_when_read_only(context: EnterpriseContext) -> None:
    if not _writable(context):
        raise AccessDeniedError(
            "鉴权已关闭：模型提供方管理为只读，写操作由服务端拒绝",
            mode=context.settings.auth_mode.value,
        )


def _authorize_admin(
    context: EnterpriseContext,
    identity: Identity,
    tenant: str,
    provider_id: str,
    request: Request,
) -> None:
    context.authz.authorize(
        identity.principal,
        ResourceScope.tenant_scope(tenant),
        Action.MANAGE_SETTINGS,
        target_type="llm_provider",
        target_id=provider_id or tenant,
        request_id=request_id(request),
    )


__all__ = ["register_provider_routes"]
