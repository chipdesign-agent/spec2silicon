"""企业 v3 工具注册与阶段路由（D 批）。

边界：

* 本模块只做授权、参数校验与视图转换；登记/健康/绑定的持久化在
  :mod:`app.registry.store`，路由裁决在 :mod:`app.registry.resolver`；
* 管理动作（登记、追加 revision、启停、健康回报、默认条目初始化）需要
  ``Action.MANAGE_REGISTRY``；运行绑定需要 ``Action.CREATE_RUN``；
* 路由结论必须连同淘汰原因一起返回；没有可用工具时由 ``require_selected``
  抛 ``UNSUPPORTED``（503），绝不静默降级；
* 证据 checksum 只能通过独立入口登记到仍有效的绑定上，不接受客户端在绑定
  请求里自带；
* 本模块不执行探测、不启动容器、不读取原生报告内容。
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
    RegistryEntryCreateRequest,
    RegistryEntryListV3,
    RegistryEntryView,
    RegistryHealthRequest,
    RegistryHealthView,
    RegistryRevisionAppendRequest,
    RegistrySeedRequest,
    RegistrySeedResultV3,
    RegistryStatusRequest,
    RouteDecisionView,
    SimpleOk,
    ToolBindingCreatedV3,
    ToolBindingInvalidateRequest,
    ToolBindingListV3,
    ToolBindingRequest,
    ToolBindingView,
    ToolEvidenceRequest,
    ToolRouteRequest,
)
from app.errors import InvalidRequestError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.registry.models import (
    BINDING_ID_PATTERN,
    ENTRY_ID_PATTERN,
    EntryKind,
    RegistryCandidate,
    Stage,
    binding_from_decision,
    utcnow,
)
from app.registry.resolver import require_selected, resolve
from app.registry.seed import seed_defaults
from app.registry.store import RegistryStore
from app.scheduling.models import JOB_ID_PATTERN
from app.security.authorization import Action
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope


def register_registry_routes(app: FastAPI, *, database: PlatformDatabase) -> None:
    """挂载注册表管理与运行绑定路由（不执行任何探测或容器操作）。"""

    store = RegistryStore(database)

    # ------------------------------------------------------------------ 目录

    @app.get("/api/v3/registry/entries", response_model=RegistryEntryListV3)
    def list_entries(
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str | None = Query(default=None, max_length=24),
        kind: str | None = Query(default=None, max_length=32),
        stage: str | None = Query(default=None, max_length=16),
        include_disabled: bool = Query(default=True),
        limit: int = Query(default=200, ge=1, le=200),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> RegistryEntryListV3:
        scope = _resolve_scope(context, tenant, project, None)
        _authorize(identity, context, scope, Action.READ, "registry", scope.scope_key, request)
        kind_value = _kind(kind)
        stage_value = _stage(stage)
        candidates = store.list(
            scope=scope,
            kind=kind_value,
            stage=stage_value,
            include_disabled=include_disabled,
            limit=limit,
        )
        items = [RegistryEntryView.from_candidate(item) for item in candidates]
        return RegistryEntryListV3(items=items, total=len(items))

    @app.get(
        "/api/v3/registry/entries/{entry_id}", response_model=RegistryEntryView
    )
    def get_entry(
        entry_id: str,
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str | None = Query(default=None, max_length=24),
        revision: int | None = Query(default=None, ge=1, le=10_000),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> RegistryEntryView:
        _entry_id(entry_id)
        scope = _resolve_scope(context, tenant, project, None)
        _authorize(identity, context, scope, Action.READ, "registry", entry_id, request)
        candidate = store.get(
            tenant=scope.tenant, entry_id=entry_id, scope=scope, revision=revision
        )
        if candidate is None:
            raise ResourceNotFoundError("注册表条目不存在", entry_id=entry_id)
        return RegistryEntryView.from_candidate(candidate)

    # ------------------------------------------------------------------ 管理

    @app.post(
        "/api/v3/registry/entries", response_model=RegistryEntryView, status_code=201
    )
    def create_entry(
        payload: RegistryEntryCreateRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> RegistryEntryView:
        scope = payload.scope()
        _authorize(
            identity,
            context,
            scope,
            Action.MANAGE_REGISTRY,
            "registry_entry",
            payload.entry_id,
            request,
        )
        moment = utcnow()
        entry = payload.to_entry(created_by=identity.principal.subject, now=moment)
        revision = payload.revision.to_revision(
            number=1, created_by=identity.principal.subject, now=moment
        )
        return RegistryEntryView.from_candidate(store.create(entry=entry, revision=revision))

    @app.post(
        "/api/v3/registry/entries/{entry_id}/revisions",
        response_model=RegistryEntryView,
        status_code=201,
    )
    def add_revision(
        entry_id: str,
        payload: RegistryRevisionAppendRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> RegistryEntryView:
        _entry_id(entry_id)
        existing = _entry_or_404(store, payload.tenant, entry_id)
        _authorize(
            identity,
            context,
            existing.entry.scope,
            Action.MANAGE_REGISTRY,
            "registry_entry",
            entry_id,
            request,
        )
        revision = payload.revision.to_revision(
            number=existing.entry.current_revision + 1,
            created_by=identity.principal.subject,
            now=utcnow(),
        )
        return RegistryEntryView.from_candidate(
            store.add_revision(
                tenant=existing.entry.tenant, entry_id=entry_id, revision=revision
            )
        )

    @app.post(
        "/api/v3/registry/entries/{entry_id}/status",
        response_model=RegistryEntryView,
    )
    def set_status(
        entry_id: str,
        payload: RegistryStatusRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> RegistryEntryView:
        _entry_id(entry_id)
        existing = _entry_or_404(store, payload.tenant, entry_id)
        _authorize(
            identity,
            context,
            existing.entry.scope,
            Action.MANAGE_REGISTRY,
            "registry_entry",
            entry_id,
            request,
        )
        status = payload.status
        updated = store.set_status(
            tenant=existing.entry.tenant,
            entry_id=entry_id,
            status=status,
            now=utcnow(),
        )
        return RegistryEntryView.from_candidate(updated)

    @app.post("/api/v3/registry/health", response_model=RegistryHealthView)
    def report_health(
        payload: RegistryHealthRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> RegistryHealthView:
        existing = _entry_or_404(store, payload.tenant, payload.entry_id)
        _authorize(
            identity,
            context,
            existing.entry.scope,
            Action.MANAGE_REGISTRY,
            "registry_health",
            payload.entry_id,
            request,
        )
        record = store.record_health(
            tenant=existing.entry.tenant,
            entry_id=payload.entry_id,
            revision=payload.revision,
            state=payload.state,
            detail=payload.detail,
            source=payload.source,
            ttl_s=payload.ttl_s,
        )
        return RegistryHealthView.from_record(record)

    @app.post("/api/v3/registry/seed", response_model=RegistrySeedResultV3)
    def seed_default_entries(
        payload: RegistrySeedRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> RegistrySeedResultV3:
        """幂等补齐默认开源条目；已存在的条目（含健康）原样保留。"""

        scope = _resolve_scope(context, payload.tenant, payload.project, None)
        _authorize(
            identity,
            context,
            scope,
            Action.MANAGE_REGISTRY,
            "registry_seed",
            scope.scope_key,
            request,
        )
        created = seed_defaults(
            store,
            tenant=scope.tenant,
            project=scope.project,
            created_by=identity.principal.subject,
        )
        items = [RegistryEntryView.from_candidate(item) for item in created]
        return RegistrySeedResultV3(items=items, total=len(items))

    # ------------------------------------------------------------------ 路由

    @app.post("/api/v3/registry/candidates", response_model=RouteDecisionView)
    def resolve_candidates(
        payload: ToolRouteRequest,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> RouteDecisionView:
        """只做路由计算：不写绑定、不执行任何工具。"""

        scope = _resolve_scope(context, payload.tenant, payload.project, payload.workspace)
        _authorize(
            identity,
            context,
            scope,
            Action.READ,
            "registry_route",
            payload.stage.value,
            request,
        )
        candidates = store.list(scope=scope, stage=payload.stage)
        decision = resolve(candidates, payload.to_route_request(scope))
        return RouteDecisionView.from_decision(decision)

    # ------------------------------------------------------------------ 运行绑定

    @app.post(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{run_id}/tool-bindings",
        response_model=ToolBindingCreatedV3,
        status_code=201,
    )
    def bind_tool(
        tenant: str,
        project: str,
        workspace: str,
        run_id: str,
        payload: ToolBindingRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> ToolBindingCreatedV3:
        """把本阶段的路由结论固化为不可变绑定；没有可用工具时 503。"""

        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(run_id)
        _authorize(
            identity, context, scope, Action.CREATE_RUN, "tool_binding", run_id, request
        )
        candidates = store.list(scope=scope, stage=payload.stage)
        decision = resolve(candidates, payload.to_route_request(scope))
        require_selected(decision)
        binding = binding_from_decision(
            decision,
            binding_id=uuid.uuid4().hex,
            scope=scope,
            run_id=run_id,
            created_by=identity.principal.subject,
            now=utcnow(),
        )
        stored = store.bind(binding)
        return ToolBindingCreatedV3(
            binding=ToolBindingView.from_binding(stored),
            decision=RouteDecisionView.from_decision(decision),
        )

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{run_id}/tool-bindings",
        response_model=ToolBindingListV3,
    )
    def list_bindings(
        tenant: str,
        project: str,
        workspace: str,
        run_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> ToolBindingListV3:
        """返回含失效历史；是否可复用由 ``invalidated_at`` 决定。"""

        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(run_id)
        _authorize(
            identity, context, scope, Action.READ, "tool_binding", run_id, request
        )
        items = [
            ToolBindingView.from_binding(item)
            for item in store.run_bindings(scope=scope, run_id=run_id)
        ]
        return ToolBindingListV3(items=items, total=len(items))

    @app.post(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{run_id}"
        "/tool-bindings/{binding_id}/evidence",
        response_model=ToolBindingView,
    )
    def attach_evidence(
        tenant: str,
        project: str,
        workspace: str,
        run_id: str,
        binding_id: str,
        payload: ToolEvidenceRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> ToolBindingView:
        """把原生报告 checksum 绑到仍有效的绑定；已失效绑定拒绝新证据。"""

        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(run_id)
        _binding_id(binding_id)
        _authorize(
            identity, context, scope, Action.MODIFY_RUN, "tool_binding", binding_id, request
        )
        owned = next(
            (
                item
                for item in store.run_bindings(scope=scope, run_id=run_id)
                if item.binding_id == binding_id
            ),
            None,
        )
        if owned is None:
            raise ResourceNotFoundError("绑定不属于该 run", binding_id=binding_id)
        updated = store.attach_evidence(
            scope=scope, binding_id=binding_id, checksum=payload.checksum
        )
        return ToolBindingView.from_binding(updated)

    @app.post(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{run_id}"
        "/tool-bindings/invalidate",
        response_model=SimpleOk,
    )
    def invalidate_bindings(
        tenant: str,
        project: str,
        workspace: str,
        run_id: str,
        payload: ToolBindingInvalidateRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        """工具切换/重跑前显式失效：只标记，历史记录保留。"""

        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(run_id)
        _authorize(
            identity, context, scope, Action.MODIFY_RUN, "tool_binding", run_id, request
        )
        changed = store.invalidate_run_bindings(
            scope=scope, run_id=run_id, reason=payload.reason, now=utcnow()
        )
        return SimpleOk(detail=f"invalidated:{changed}")


# --------------------------------------------------------------------------- 内部工具


def _scope_id(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise InvalidRequestError("作用域 ID 非法", value=value)
    return candidate


def _resolve_scope(
    context: EnterpriseContext,
    tenant: str,
    project: str | None,
    workspace: str | None,
) -> ResourceScope:
    tenant_id = _scope_id(tenant)
    if workspace is not None:
        if project is None:
            raise InvalidRequestError("提供 workspace 时必须同时提供 project")
        return context.spaces.resolve_workspace(
            tenant_id, _scope_id(project), _scope_id(workspace)
        )
    if project is not None:
        return ResourceScope.project_scope(tenant_id, _scope_id(project))
    return ResourceScope.tenant_scope(tenant_id)


def _workspace_scope(
    context: EnterpriseContext, tenant: str, project: str, workspace: str
) -> ResourceScope:
    return context.spaces.resolve_workspace(
        _scope_id(tenant), _scope_id(project), _scope_id(workspace)
    )


def _entry_id(value: str) -> str:
    candidate = (value or "").strip()
    if not ENTRY_ID_PATTERN.match(candidate):
        raise InvalidRequestError("entry_id 非法", value=value)
    return candidate


def _binding_id(value: str) -> str:
    candidate = (value or "").strip()
    if not BINDING_ID_PATTERN.match(candidate):
        raise InvalidRequestError("binding_id 非法", value=value)
    return candidate


def _run_id(value: str) -> str:
    candidate = (value or "").strip()
    if not JOB_ID_PATTERN.match(candidate):
        raise InvalidRequestError("run_id 非法", value=value)
    return candidate


def _kind(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return EntryKind(value).value
    except ValueError as exc:
        raise InvalidRequestError("kind 非法", value=value) from exc


def _stage(value: str | None) -> Stage | None:
    if value is None:
        return None
    try:
        return Stage(value)
    except ValueError as exc:
        raise InvalidRequestError("stage 非法", value=value) from exc


def _entry_or_404(store: RegistryStore, tenant: str, entry_id: str) -> RegistryCandidate:
    """管理动作先取条目再按其自身作用域授权；不存在与不可见都按 404 处理。"""

    candidate = store.get(tenant=_scope_id(tenant), entry_id=entry_id)
    if candidate is None:
        raise ResourceNotFoundError("注册表条目不存在", entry_id=entry_id)
    return candidate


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


__all__ = ["register_registry_routes"]
