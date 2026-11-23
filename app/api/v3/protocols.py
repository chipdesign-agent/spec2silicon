"""企业 v3 协议网关、端点审批与插件发布（E 批）。

边界：

* 本模块只做授权、参数校验与视图转换；SSRF 守卫在
  :mod:`app.protocols.security`，调用编排在 :mod:`app.protocols.gateway`，
  持久化在 :mod:`app.protocols.store`；
* 端点登记一律为 draft；批准时再做一次完整 SSRF 校验（DNS 解析、私网例外、
  主机白名单、端口固定），已撤销的端点不能复活，换目标必须登记新 ID；
* 插件接口只接受声明（能力、镜像 digest、受限命令名、许可证），不接受源码；
  批准必须显式声明已完成构建审核；
* 本模块**不执行**任何外部调用：真实 HTTP/MCP 客户端由部署层注入 ``Transport``
  后走 ``ProtocolGateway``。协议 success 也不构成 PASS。
"""

from __future__ import annotations

import uuid

from fastapi import Depends, FastAPI, Query, Request

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.schemas import (
    ComponentReleaseListV3,
    ComponentReleaseRequest,
    ComponentReleaseView,
    EndpointCheckRequest,
    EndpointCheckView,
    EndpointCreateRequest,
    EndpointDecisionRequest,
    EndpointListV3,
    EndpointView,
    PluginDecisionRequest,
    PluginListV3,
    PluginManifestRequest,
    PluginView,
    ReleaseApproveRequest,
    SchemaBudgetView,
    SchemaValidateRequest,
)
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.protocols.models import (
    ENDPOINT_ID_PATTERN,
    RECORD_ID_PATTERN,
    VERSION_PATTERN,
    EndpointApproval,
    EndpointState,
    PluginManifest,
    PluginStatus,
    utcnow,
)
from app.protocols.plugins import (
    approve_manifest,
    approve_release,
    create_release,
    reject_manifest,
    revoke_manifest,
    submit_manifest,
)
from app.protocols.security import EndpointGuard, validate_external_schema
from app.protocols.store import ProtocolStore
from app.security.authorization import Action
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope


def register_protocol_routes(
    app: FastAPI,
    *,
    database: PlatformDatabase,
    guard: EndpointGuard | None = None,
) -> None:
    """挂载协议端点/插件/发布路由（不发起任何外部调用）。"""

    store = ProtocolStore(database)
    endpoint_guard = guard or EndpointGuard()

    # ------------------------------------------------------------------ 端点

    @app.get("/api/v3/protocols/endpoints", response_model=EndpointListV3)
    def list_endpoints(
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str | None = Query(default=None, max_length=24),
        include_revoked: bool = Query(default=False),
        limit: int = Query(default=200, ge=1, le=200),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> EndpointListV3:
        scope = _scope(tenant, project)
        _authorize(
            identity,
            context,
            scope,
            Action.READ,
            "gateway_endpoint",
            scope.scope_key,
            request,
        )
        now = utcnow()
        items = [
            EndpointView.from_approval(item, now=now)
            for item in store.list_endpoints(
                scope=scope, include_revoked=include_revoked, limit=limit
            )
        ]
        return EndpointListV3(items=items, total=len(items))

    @app.get(
        "/api/v3/protocols/endpoints/{endpoint_id}", response_model=EndpointView
    )
    def get_endpoint(
        endpoint_id: str,
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str | None = Query(default=None, max_length=24),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> EndpointView:
        scope = _scope(tenant, project)
        _authorize(
            identity,
            context,
            scope,
            Action.READ,
            "gateway_endpoint",
            endpoint_id,
            request,
        )
        approval = _endpoint_or_404(store, scope, endpoint_id)
        return EndpointView.from_approval(approval)

    @app.post(
        "/api/v3/protocols/endpoints",
        response_model=EndpointView,
        status_code=201,
    )
    def create_endpoint(
        payload: EndpointCreateRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> EndpointView:
        """登记 draft；批准是独立动作，目标与白名单从此不可修改。"""

        scope = payload.scope()
        _authorize(
            identity,
            context,
            scope,
            Action.MANAGE_REGISTRY,
            "gateway_endpoint",
            payload.endpoint_id,
            request,
        )
        approval = payload.to_approval(
            actor=identity.principal.subject, now=utcnow()
        )
        stored = store.create_endpoint(approval)
        return EndpointView.from_approval(stored)

    @app.post(
        "/api/v3/protocols/endpoints/{endpoint_id}/decision",
        response_model=EndpointView,
    )
    def decide_endpoint(
        endpoint_id: str,
        payload: EndpointDecisionRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> EndpointView:
        """批准前重新校验目标：私网、环回与元数据地址不会因为"审批过"而放行。"""

        _endpoint_id(endpoint_id)
        approval = _endpoint_or_404(store, payload.scope(), endpoint_id)
        _authorize(
            identity,
            context,
            approval.scope,
            Action.MANAGE_REGISTRY,
            "gateway_endpoint",
            endpoint_id,
            request,
        )
        moment = utcnow()
        if payload.state is EndpointState.APPROVED:
            if approval.state is EndpointState.REVOKED:
                raise ConflictError(
                    "已撤销的 endpoint 不能复活；目标变更必须登记新的 endpoint",
                    endpoint_id=endpoint_id,
                )
            updated = approval.approve(
                actor=identity.principal.subject,
                now=moment,
                expires_at=payload.expires_at,
            )
            endpoint_guard.require(updated, now=moment)
        else:
            updated = approval.revoke(
                actor=identity.principal.subject, now=moment
            )
        if payload.note:
            updated = updated.model_copy(update={"note": payload.note})
        stored = store.save_endpoint(updated)
        return EndpointView.from_approval(stored, now=moment)

    @app.post(
        "/api/v3/protocols/endpoints/{endpoint_id}/check",
        response_model=EndpointCheckView,
    )
    def check_endpoint(
        endpoint_id: str,
        payload: EndpointCheckRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> EndpointCheckView:
        """连接前校验（含 DNS 重绑定与重定向次数）；只读，不修改审批。"""

        _endpoint_id(endpoint_id)
        approval = _endpoint_or_404(store, payload.scope(), endpoint_id)
        _authorize(
            identity,
            context,
            approval.scope,
            Action.READ,
            "gateway_endpoint",
            endpoint_id,
            request,
        )
        decision = endpoint_guard.check(
            approval,
            redirect_count=payload.redirect_count,
            connected_ip=payload.connected_ip,
            pinned_ips=tuple(payload.pinned_ips) or None,
        )
        return EndpointCheckView.from_decision(decision)

    # ------------------------------------------------------------------ Schema

    @app.post(
        "/api/v3/protocols/schemas/validate", response_model=SchemaBudgetView
    )
    def validate_schema(
        payload: SchemaValidateRequest,
        identity: Identity = Depends(require_csrf),
    ) -> SchemaBudgetView:
        """外部 Schema 预算校验：超限/超深/外部 ``$ref`` 一律判不通过。"""

        return SchemaBudgetView.from_result(
            validate_external_schema(payload.schema_text)
        )

    # ------------------------------------------------------------------ 插件

    @app.get("/api/v3/protocols/plugins", response_model=PluginListV3)
    def list_plugins(
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str | None = Query(default=None, max_length=24),
        status: str | None = Query(default=None, max_length=16),
        limit: int = Query(default=200, ge=1, le=200),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> PluginListV3:
        scope = _scope(tenant, project)
        _authorize(
            identity,
            context,
            scope,
            Action.READ,
            "plugin_manifest",
            scope.scope_key,
            request,
        )
        items = [
            PluginView.from_manifest(item)
            for item in store.list_manifests(
                scope=scope, status=_plugin_status(status), limit=limit
            )
        ]
        return PluginListV3(items=items, total=len(items))

    @app.post(
        "/api/v3/protocols/plugins", response_model=PluginView, status_code=201
    )
    def submit_plugin(
        payload: PluginManifestRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> PluginView:
        """提交插件草稿；同一版本只能提交一次，内容变化必须发新版本。"""

        scope = payload.scope()
        _authorize(
            identity,
            context,
            scope,
            Action.MANAGE_REGISTRY,
            "plugin_manifest",
            payload.plugin_id,
            request,
        )
        moment = utcnow()
        manifest = submit_manifest(
            payload.to_manifest(actor=identity.principal.subject, now=moment),
            actor=identity.principal.subject,
            now=moment,
        )
        stored = store.create_manifest(manifest, scope=scope)
        return PluginView.from_manifest(stored)

    @app.post(
        "/api/v3/protocols/plugins/{plugin_id}/{version}/decision",
        response_model=PluginView,
    )
    def decide_plugin(
        plugin_id: str,
        version: str,
        payload: PluginDecisionRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> PluginView:
        """批准/驳回/撤销；批准必须显式声明 ``reviewed_build``。"""

        _plugin_id(plugin_id)
        _version(version)
        scope = payload.scope()
        manifest = _manifest_or_404(store, scope, plugin_id, version)
        actual = store.scope_of_manifest(
            scope=scope, plugin_id=plugin_id, version=version
        )
        if actual is None:  # pragma: no cover - 刚查到
            raise ResourceNotFoundError("插件不存在", plugin_id=plugin_id)
        _authorize(
            identity,
            context,
            actual,
            Action.MANAGE_REGISTRY,
            "plugin_manifest",
            plugin_id,
            request,
        )
        moment = utcnow()
        reviewer = identity.principal.subject
        if payload.action == "approve":
            updated = approve_manifest(
                manifest,
                reviewer=reviewer,
                reviewed_build=payload.reviewed_build,
                now=moment,
                note=payload.note,
            )
        elif payload.action == "reject":
            updated = reject_manifest(
                manifest, reviewer=reviewer, note=payload.note, now=moment
            )
        else:
            updated = revoke_manifest(
                manifest, actor=reviewer, note=payload.note, now=moment
            )
        stored = store.save_manifest(updated, scope=actual)
        return PluginView.from_manifest(stored)

    # ------------------------------------------------------------------ 发布

    @app.get(
        "/api/v3/protocols/releases", response_model=ComponentReleaseListV3
    )
    def list_releases(
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str | None = Query(default=None, max_length=24),
        plugin_id: str | None = Query(default=None, max_length=64),
        limit: int = Query(default=200, ge=1, le=200),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> ComponentReleaseListV3:
        scope = _scope(tenant, project)
        _authorize(
            identity,
            context,
            scope,
            Action.READ,
            "component_release",
            scope.scope_key,
            request,
        )
        items = [
            ComponentReleaseView.from_release(item)
            for item in store.list_releases(
                scope=scope, plugin_id=plugin_id, limit=limit
            )
        ]
        return ComponentReleaseListV3(items=items, total=len(items))

    @app.post(
        "/api/v3/protocols/releases",
        response_model=ComponentReleaseView,
        status_code=201,
    )
    def create_component_release(
        payload: ComponentReleaseRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> ComponentReleaseView:
        """按已批准 manifest 登记发布；镜像、Profile 与许可证必须一致。"""

        _plugin_id(payload.plugin_id)
        _version(payload.version)
        scope = payload.scope()
        manifest = _manifest_or_404(
            store, scope, payload.plugin_id, payload.version
        )
        actual = store.scope_of_manifest(
            scope=scope,
            plugin_id=payload.plugin_id,
            version=payload.version,
        )
        if actual is None:  # pragma: no cover - 刚查到
            raise ResourceNotFoundError("插件不存在", plugin_id=payload.plugin_id)
        _authorize(
            identity,
            context,
            actual,
            Action.MANAGE_REGISTRY,
            "component_release",
            payload.plugin_id,
            request,
        )
        release = create_release(
            manifest,
            release_id=uuid.uuid4().hex,
            kind=payload.kind,
            created_by=identity.principal.subject,
            image_digest=payload.image_digest,
            artifact_checksum=payload.artifact_checksum,
            profiles=tuple(payload.profiles),
            source_license=payload.source_license,
            note=payload.note,
        )
        stored = store.create_release(release, scope=actual)
        return ComponentReleaseView.from_release(stored)

    @app.post(
        "/api/v3/protocols/releases/{release_id}/approve",
        response_model=ComponentReleaseView,
    )
    def approve_component_release(
        release_id: str,
        payload: ReleaseApproveRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> ComponentReleaseView:
        """批准发布只翻转 ``approved``；发布内容与批准人一起归档。"""

        _release_id(release_id)
        scope = payload.scope()
        release = store.get_release(scope=scope, release_id=release_id)
        if release is None:
            raise ResourceNotFoundError("发布不存在", release_id=release_id)
        actual = store.scope_of_release(scope=scope, release_id=release_id)
        if actual is None:  # pragma: no cover - 刚查到
            raise ResourceNotFoundError("发布不存在", release_id=release_id)
        _authorize(
            identity,
            context,
            actual,
            Action.MANAGE_REGISTRY,
            "component_release",
            release_id,
            request,
        )
        stored = store.save_release(
            approve_release(release, reviewer=identity.principal.subject),
            scope=actual,
        )
        return ComponentReleaseView.from_release(stored)


# --------------------------------------------------------------------------- 内部工具


def _scope_id(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise InvalidRequestError("作用域 ID 非法", value=value)
    return candidate


def _scope(tenant: str, project: str | None) -> ResourceScope:
    """协议资源只允许团队级/项目级：个人工作区不接外部连接。"""

    tenant_id = _scope_id(tenant)
    if project is None:
        return ResourceScope.tenant_scope(tenant_id)
    return ResourceScope.project_scope(tenant_id, _scope_id(project))


def _endpoint_id(value: str) -> str:
    candidate = (value or "").strip()
    if not ENDPOINT_ID_PATTERN.match(candidate):
        raise InvalidRequestError("endpoint_id 非法", value=value)
    return candidate


def _plugin_id(value: str) -> str:
    candidate = (value or "").strip()
    if not ENDPOINT_ID_PATTERN.match(candidate):
        raise InvalidRequestError("plugin_id 非法", value=value)
    return candidate


def _version(value: str) -> str:
    candidate = (value or "").strip()
    if not VERSION_PATTERN.match(candidate):
        raise InvalidRequestError("version 必须是语义化版本", value=value)
    return candidate


def _release_id(value: str) -> str:
    candidate = (value or "").strip()
    if not RECORD_ID_PATTERN.match(candidate):
        raise InvalidRequestError("release_id 非法", value=value)
    return candidate


def _plugin_status(value: str | None) -> PluginStatus | None:
    if value is None:
        return None
    try:
        return PluginStatus(value)
    except ValueError as exc:
        raise InvalidRequestError("status 非法", value=value) from exc


def _endpoint_or_404(
    store: ProtocolStore, scope: ResourceScope, endpoint_id: str
) -> EndpointApproval:
    _endpoint_id(endpoint_id)
    approval = store.get_endpoint(scope=scope, endpoint_id=endpoint_id)
    if approval is None:
        raise ResourceNotFoundError("endpoint 不存在", endpoint_id=endpoint_id)
    return approval


def _manifest_or_404(
    store: ProtocolStore,
    scope: ResourceScope,
    plugin_id: str,
    version: str,
) -> PluginManifest:
    manifest = store.get_manifest(
        scope=scope, plugin_id=plugin_id, version=version
    )
    if manifest is None:
        raise ResourceNotFoundError(
            "插件不存在", plugin_id=plugin_id, version=version
        )
    return manifest


def _authorize(
    identity: Identity,
    context: EnterpriseContext,
    scope: ResourceScope,
    action: Action,
    target_type: str,
    target_id: str,
    request: Request,
) -> None:
    context.authz.authorize(
        identity.principal,
        scope,
        action,
        target_type=target_type,
        target_id=target_id,
        request_id=request_id(request),
    )


__all__ = ["register_protocol_routes"]
