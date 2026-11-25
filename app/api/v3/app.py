"""企业 v3 FastAPI 应用（A 批）：薄控制器 + 统一授权 + 错误映射。

范围（本批）：

* 鉴权入口由 ``CDA_AUTH_MODE`` 切换（``oidc`` / ``local_token`` / ``none``），
  装配逻辑只有这一处，不因模式分叉授权链；
* OIDC 登录/回调/登出与会话；
* 空间（团队/项目/工作区）、成员、可见性、服务令牌；
* 审计读取、旧历史只读映射、按作用域隔离的 Artifact 读取；
* 企业模式不挂载 v2 的无 Scope 入口（由部署装配保证；本应用只声明
  ``legacy_api`` 状态，不提供旁路）。

不在这里做：持久队列、Worker 领取、Docker 生命周期与 SSE（B–C 批，分别见
``app.scheduling`` / ``app.sandbox`` / ``app.api.v3.execution``）、工具注册与阶段路由
（D 批，见 ``app.api.v3.registry``）、协议网关与插件审批（E 批，见
``app.api.v3.protocols``）、Canvas 投影（F 批）。EDA 逻辑仍在 ``app.tools.eda``，
本文件只依赖服务层。
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Mapping

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v3.canvas import register_canvas_routes
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import (
    CONTEXT_ATTR,
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.execution import register_execution_routes
from app.api.v3.protocols import register_protocol_routes
from app.api.v3.providers import register_provider_routes
from app.api.v3.registry import register_registry_routes
from app.api.v3.schemas import (
    ArtifactListView,
    AuditListV3,
    HealthViewV3,
    LegacyMappingList,
    LegacyMappingRequest,
    LegacyMappingView,
    MembershipListV3,
    MembershipRequest,
    MembershipViewV3,
    ProjectCreateRequest,
    RoleView,
    ServiceTokenCreatedV3,
    ServiceTokenRequest,
    SessionViewV3,
    SimpleOk,
    SpaceListV3,
    SpaceViewV3,
    VisibilityRequest,
    WorkspaceCreateRequest,
)
from app.api.v3.settings import register_settings_routes
from app.errors import (
    AccessDeniedError,
    ChipDesignError,
    ConfigurationError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.models.artifacts import ArtifactRef
from app.observability.logging import get_logger
from app.persistence.db_profiles import require_same_mysql_target
from app.persistence.identity_store import (
    MySQLDirectory,
    MySQLLoginAttemptStore,
    MySQLServiceTokenStore,
    MySQLSessionStore,
)
from app.persistence.legacy_store import LegacyRunMap
from app.persistence.local_token_store import MySQLLocalTokenStore
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.space_store import (
    MEMBERSHIP_SOURCE_IDP,
    MembershipView,
    SpaceAdminStore,
    SpaceView,
)
from app.security.auth_mode import AuthMode, enforce_bind_host
from app.security.authorization import Action, AuthorizationService
from app.security.identity import Principal, PrincipalKind
from app.security.local_access import LocalAccess, ensure_local_access
from app.security.local_token import LocalTokenService
from app.security.oidc import (
    ROLE_MAP_FILE_ENV,
    GroupRoleMapping,
    OidcClient,
    OidcSettings,
    subject_for_claims,
)
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope, Role, role_at_least
from app.security.session import (
    LOGIN_STATE_COOKIE,
    SESSION_COOKIE,
    SessionService,
    clear_csrf_cookie_kwargs,
    clear_login_state_cookie_kwargs,
    clear_session_cookie_kwargs,
    csrf_cookie_kwargs,
    login_state_cookie_kwargs,
    session_cookie_kwargs,
)
from app.settings.store import SettingsStore
from app.settings.token_quota import resolve_token_limits
from app.storage.artifact_store import ArtifactStore
from app.storage.scoped import ScopedArtifactRef, ScopedArtifactStore

logger = get_logger("api.v3.app")

API_V3_VERSION = "0.3.0"

LEGACY_NOT_MAPPED = "旧历史未映射到该工作区，保持 legacy 隔离"


# --------------------------------------------------------------------------- 装配


def _build_oidc(
    database: PlatformDatabase, env: Mapping[str, str] | None = None
) -> OidcClient:
    """构造 OIDC 客户端；未配置即抛 :class:`ConfigurationError`（fail closed）。"""

    source = os.environ if env is None else env
    settings = OidcSettings.from_env(source)
    mapping = GroupRoleMapping.empty()
    raw = (source.get(ROLE_MAP_FILE_ENV) or "").strip()
    if raw:
        mapping = GroupRoleMapping.from_file(raw)
    return OidcClient(
        settings,
        attempts=MySQLLoginAttemptStore(database),
        role_mapping=mapping,
    )


def create_v3_app(
    *,
    settings: EnterpriseSettings | None = None,
    oidc: OidcClient | None = None,
    database: PlatformDatabase | None = None,
    artifacts: ArtifactStore | None = None,
    bind_host: str | None = None,
) -> FastAPI:
    """构造 v3 应用；参数可注入（测试用假 OIDC / 内存会话），默认全部来自环境。

    ``bind_host`` 只有传了才校验：``local_token`` 模式必须绑定回环地址，由
    :mod:`app.api.v3.serve` 把真实监听地址传进来。
    """

    cfg = settings or EnterpriseSettings.from_env()
    if bind_host is not None:
        enforce_bind_host(cfg.auth_mode, bind_host)
    if database is None:
        platform_settings = PlatformSettings.from_env()
        if platform_settings is None:
            raise ConfigurationError(
                "企业模式需要 MySQL 平台库配置；请设置 CDA_MYSQL_PROFILE 与"
                " CDA_MYSQL_<PROFILE>_HOST/USER/PASSWORD/DATABASE",
                mode="enterprise",
            )
        database = PlatformDatabase(platform_settings)
    if artifacts is None:
        if not cfg.storage.remote:
            raise ConfigurationError(
                "企业 v3 运行服务要求 CDA_STORAGE_BACKEND=minio+mysql；"
                "local 仅用于显式注入依赖的单元测试",
                mode="enterprise",
            )
        if cfg.storage.mysql is None:
            raise ConfigurationError("企业 v3 远程存储缺少 Artifact 索引配置", mode="enterprise")
        if isinstance(database, PlatformDatabase):
            require_same_mysql_target(
                database.settings, cfg.storage.mysql, mode="企业 v3"
            )
    database.ensure_schema()
    directory = MySQLDirectory(database)
    spaces = SpaceAdminStore(database)
    sessions = SessionService(MySQLSessionStore(database), ttl_s=cfg.session_ttl_s)
    tokens = MySQLServiceTokenStore(database)
    legacy = LegacyRunMap(database)
    authz = AuthorizationService(
        directory, allow_private_break_glass=cfg.allow_private_break_glass
    )
    store = artifacts or cfg.storage.build_store(cfg.artifacts_root)
    local_tokens = LocalTokenService(MySQLLocalTokenStore(database))
    if cfg.auth_mode is AuthMode.OIDC:
        client = oidc if oidc is not None else _build_oidc(database)
    elif oidc is not None:
        raise ConfigurationError(
            "注入的 OIDC 客户端与 CDA_AUTH_MODE 不一致",
            mode=cfg.auth_mode.value,
        )
    else:
        client = None
    # 本地模式没有 IdP 组成员：先幂等创建隐式主体的默认工作区，授权链才有依据。
    local_access: LocalAccess | None = None
    if cfg.auth_mode is not AuthMode.OIDC:
        local_access = ensure_local_access(database, cfg.auth_mode)
    context = EnterpriseContext(
        settings=cfg,
        database=database,
        directory=directory,
        spaces=spaces,
        sessions=sessions,
        authz=authz,
        tokens=tokens,
        artifacts=store,
        legacy=legacy,
        oidc=client,
        local_tokens=local_tokens,
    )

    app = FastAPI(
        title="ChipDesign Agent v3 API",
        version=API_V3_VERSION,
        description="企业模式：OIDC 会话 + 三级空间授权 + 审计与作用域化产物。",
    )
    setattr(app.state, CONTEXT_ATTR, context)
    app.state.artifacts = store
    app.state.platform_database = database
    app.state.local_access = local_access

    # 作业/事件/执行观测挂在工作区路径下；服务在注册时构造一次。
    register_execution_routes(app, database=database, settings=cfg)
    # 动态注册与阶段路由：只做登记/路由/绑定，不执行探测或容器操作。
    register_registry_routes(app, database=database)
    # 协议端点/插件/私有发布：只做审批与校验，不发起外部调用。
    register_protocol_routes(app, database=database)
    # Canvas 双视图与局部改进：只读归档报告，提案/计划不启动执行。
    register_canvas_routes(app, database=database)
    # 设置中心：装配期检查主密钥就绪性；写操作鉴权关闭时一律 403。
    register_settings_routes(app, database=database)
    # 模型提供方管理：数据库优先于 .env；写入先过出站端点策略。
    register_provider_routes(app, database=database)

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    # ------------------------------------------------------------------ 健康

    @app.get("/api/v3/health", response_model=HealthViewV3)
    def health(context: EnterpriseContext = Depends(get_context)) -> HealthViewV3:
        return HealthViewV3(
            version=API_V3_VERSION,
            auth=context.settings.auth_mode.value,
            oidc_configured=context.oidc is not None,
            storage_backend=context.settings.storage.backend,
            session_ttl_s=context.settings.session_ttl_s,
            private_break_glass=context.settings.allow_private_break_glass,
            legacy_api=context.settings.legacy_api,
        )

    # ------------------------------------------------------------------ 登录

    @app.get("/api/v3/auth/login")
    def login(
        return_to: str = Query(default="/", max_length=512),
        context: EnterpriseContext = Depends(get_context),
    ) -> RedirectResponse:
        client = _require_oidc(context)
        authorization = client.begin_login(return_to)
        response = RedirectResponse(authorization.url, status_code=302)
        response.set_cookie(value=authorization.state, **login_state_cookie_kwargs())
        return response

    @app.get("/api/v3/auth/callback")
    def callback(
        request: Request,
        code: str = Query(min_length=1, max_length=4096),
        state: str = Query(min_length=1, max_length=512),
        context: EnterpriseContext = Depends(get_context),
    ) -> RedirectResponse:
        # login CSRF：授权跳转时写入的 state Cookie 必须与回调 state 一致。
        cookie_state = request.cookies.get(LOGIN_STATE_COOKIE) or ""
        if not cookie_state or not secrets.compare_digest(cookie_state, state):
            raise InvalidRequestError("登录 state Cookie 缺失或不匹配")
        result = _require_oidc(context).complete_login(code, state)
        subject = subject_for_claims(result.claims.iss, result.claims.sub)
        # IdP 组映射整批刷新：组被移除后下一次登录立即失去权限，人工绑定不受影响。
        context.spaces.replace_idp_bindings(subject, result.bindings)
        principal = context.authz.principal(
            subject,
            kind=PrincipalKind.USER,
            issuer=result.claims.iss,
            display_name=result.claims.display_name,
        )
        issued = context.sessions.issue(principal)
        response = RedirectResponse(result.return_to or "/", status_code=303)
        _expire_cookie(response, clear_login_state_cookie_kwargs())
        response.set_cookie(
            value=issued.token,
            **session_cookie_kwargs(max_age=context.settings.session_ttl_s),
        )
        response.set_cookie(
            value=issued.csrf_token,
            **csrf_cookie_kwargs(max_age=context.settings.session_ttl_s),
        )
        logger.info("enterprise login completed", extra={"subject": subject})
        return response

    @app.post("/api/v3/auth/logout", response_model=SimpleOk)
    def logout(
        request: Request,
        response: Response,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        # 服务令牌没有 Cookie 会话：登出不撤销令牌（撤销走 service-tokens 接口）。
        context.sessions.revoke(request.cookies.get(SESSION_COOKIE))
        _expire_cookie(response, clear_session_cookie_kwargs())
        _expire_cookie(response, clear_csrf_cookie_kwargs())
        return SimpleOk(detail="session_revoked" if identity.session is not None else "no_session")

    @app.get("/api/v3/auth/session", response_model=SessionViewV3)
    def session_view(
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> SessionViewV3:
        principal = identity.principal
        return SessionViewV3(
            subject=principal.subject,
            kind=principal.kind,
            display_name=principal.display_name,
            issuer=principal.issuer,
            via=identity.via,
            expires_at=identity.expires_at,
            csrf_token=None if identity.session is None else identity.session.csrf_token,
            roles=[RoleView.from_scope(item.scope, item.role) for item in principal.bindings],
            spaces=_spaces(principal, context),
        )

    # ------------------------------------------------------------------ 空间

    @app.get("/api/v3/spaces", response_model=SpaceListV3)
    def list_spaces(
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> SpaceListV3:
        items = _spaces(identity.principal, context)
        return SpaceListV3(items=items, total=len(items))

    @app.post("/api/v3/projects", response_model=SimpleOk, status_code=201)
    def create_project(
        payload: ProjectCreateRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        scope = ResourceScope.tenant_scope(payload.tenant)
        context.authz.authorize(
            identity.principal,
            scope,
            Action.CREATE_PROJECT,
            target_type="project",
            target_id=payload.project,
            request_id=request_id(request),
        )
        context.spaces.create_project(payload.tenant, payload.project, payload.display_name)
        return SimpleOk(detail="project_created")

    @app.post("/api/v3/workspaces", response_model=SimpleOk, status_code=201)
    def create_workspace(
        payload: WorkspaceCreateRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        project_scope = ResourceScope.project_scope(payload.tenant, payload.project)
        rid = request_id(request)
        context.authz.authorize(
            identity.principal,
            project_scope,
            Action.CREATE_WORKSPACE,
            target_type="workspace",
            target_id=payload.workspace,
            request_id=rid,
        )
        owner = payload.owner or identity.principal.subject
        if owner != identity.principal.subject:
            context.authz.authorize(
                identity.principal,
                project_scope,
                Action.MANAGE_MEMBERS,
                target_type="workspace",
                target_id=payload.workspace,
                request_id=rid,
            )
        scope = context.spaces.create_workspace(
            payload.tenant,
            payload.project,
            payload.workspace,
            owner,
            payload.display_name,
            payload.visibility,
        )
        # 所有者需要一条 developer 绑定才能提交 run（可见性本身不含角色）。
        context.spaces.upsert_membership(owner, scope, Role.DEVELOPER)
        return SimpleOk(detail="workspace_created")

    @app.post("/api/v3/workspaces/visibility", response_model=SimpleOk)
    def set_visibility(
        payload: VisibilityRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        scope = context.spaces.resolve_workspace(
            payload.tenant, payload.project, payload.workspace
        )
        # 个人空间是否公开只能由所有者决定；管理角色不能替用户公开源码。
        context.authz.require_owner(identity.principal, scope)
        context.authz.authorize(
            identity.principal,
            scope,
            Action.PUBLISH_WORKSPACE,
            target_type="workspace",
            target_id=payload.workspace,
            request_id=request_id(request),
        )
        context.spaces.set_workspace_visibility(scope, payload.visibility)
        return SimpleOk(detail=payload.visibility.value)

    # ------------------------------------------------------------------ 成员

    @app.post("/api/v3/memberships", response_model=SimpleOk, status_code=201)
    def grant_membership(
        payload: MembershipRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        scope = _resolve_scope(context, payload.tenant, payload.project, payload.workspace)
        context.authz.require_can_grant(
            identity.principal, scope, payload.role, request_id=request_id(request)
        )
        created = context.spaces.upsert_membership(
            payload.subject, scope, payload.role
        )
        return SimpleOk(detail="created" if created else "updated")

    @app.delete("/api/v3/memberships", response_model=SimpleOk)
    def revoke_membership(
        request: Request,
        subject: str = Query(min_length=4, max_length=128),
        tenant: str = Query(min_length=1, max_length=24),
        project: str | None = Query(default=None, max_length=24),
        workspace: str | None = Query(default=None, max_length=24),
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        scope = _resolve_scope(context, tenant, project, workspace)
        existing = context.spaces.membership(subject, scope)
        if existing is None:
            raise ResourceNotFoundError("成员关系不存在")
        if existing.source == MEMBERSHIP_SOURCE_IDP:
            raise ConflictError("IdP 组映射在登录时刷新，不能手工删除", subject=subject)
        context.authz.require_can_grant(
            identity.principal, scope, existing.role, request_id=request_id(request)
        )
        context.spaces.remove_membership(subject, scope)
        return SimpleOk(detail="removed")

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/members",
        response_model=MembershipListV3,
    )
    def list_members(
        tenant: str,
        project: str,
        workspace: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> MembershipListV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(
            identity.principal,
            scope,
            Action.READ,
            target_type="membership",
            target_id=scope.workspace or "",
            request_id=request_id(request),
        )
        items = [_membership_view(item) for item in context.spaces.list_members(scope)]
        return MembershipListV3(items=items, total=len(items))

    # ------------------------------------------------------------------ 服务令牌

    @app.post("/api/v3/service-tokens", response_model=ServiceTokenCreatedV3, status_code=201)
    def issue_service_token(
        payload: ServiceTokenRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> ServiceTokenCreatedV3:
        scope = _workspace_scope(
            context, payload.tenant, payload.project, payload.workspace
        )
        context.authz.authorize(
            identity.principal,
            scope,
            Action.CREATE_RUN,
            target_type="service_token",
            target_id=payload.subject,
            request_id=request_id(request),
        )
        _require_workspace_admin(identity.principal, scope)
        # 配额与回收时间来自租户设置；未配置时用保守默认值，不因缺设置而无限签发。
        limits = resolve_token_limits(SettingsStore(context.database), scope.tenant)
        issued = context.tokens.issue(
            subject=payload.subject,
            scope=scope,
            role=payload.role,
            ttl_s=payload.ttl_s,
            quota_per_user=limits.quota_per_user,
            recovery_minutes=limits.recovery_minutes,
        )
        return ServiceTokenCreatedV3(
            token_id=issued.record.token_id,
            token=issued.token,
            subject=issued.record.subject,
            scope_key=issued.record.scope_key,
            role=issued.record.role,
            expires_at=issued.record.expires_at,
        )

    @app.delete("/api/v3/service-tokens/{token_id}", response_model=SimpleOk)
    def revoke_service_token(
        token_id: str,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        found = context.tokens.get_with_scope(token_id)
        if found is None:
            raise ResourceNotFoundError("服务令牌不存在")
        _, scope = found
        # 撤销同样需要作用域授权：不能凭令牌 ID 跨空间撤销。
        context.authz.authorize(
            identity.principal,
            scope,
            Action.CREATE_RUN,
            target_type="service_token",
            target_id=token_id,
            request_id=request_id(request),
        )
        _require_workspace_admin(identity.principal, scope)
        context.tokens.revoke(token_id)
        return SimpleOk(detail="revoked")

    # ------------------------------------------------------------------ 审计

    @app.get("/api/v3/audit/{tenant}", response_model=AuditListV3)
    def read_audit(
        tenant: str,
        request: Request,
        limit: int = Query(default=100, ge=1, le=500),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> AuditListV3:
        scope = ResourceScope.tenant_scope(_scope_id(tenant))
        context.authz.authorize(
            identity.principal,
            scope,
            Action.READ_AUDIT,
            target_type="audit",
            target_id=scope.tenant,
            request_id=request_id(request),
        )
        events = context.directory.list_audit(scope.tenant, limit=limit)
        return AuditListV3(items=list(events), total=len(events))

    # ------------------------------------------------------------------ 旧历史映射

    @app.post("/api/v3/legacy-runs/mappings", response_model=SimpleOk, status_code=201)
    def map_legacy_run(
        payload: LegacyMappingRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        scope = _workspace_scope(
            context, payload.tenant, payload.project, payload.workspace
        )
        context.authz.authorize(
            identity.principal,
            scope,
            Action.MANAGE_ASSETS,
            target_type="legacy_run",
            target_id=payload.legacy_run_id,
            request_id=request_id(request),
        )
        if not context.artifacts.manifest(payload.legacy_run_id):
            raise ResourceNotFoundError("旧 run 不存在或没有可读 Artifact")
        created = context.legacy.map_run(
            scope=scope,
            legacy_run_id=payload.legacy_run_id,
            mapped_by=identity.principal.subject,
            note=payload.note,
        )
        return SimpleOk(detail="created" if created else "already_mapped")

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/legacy-runs",
        response_model=LegacyMappingList,
    )
    def list_legacy_runs(
        tenant: str,
        project: str,
        workspace: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> LegacyMappingList:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(
            identity.principal,
            scope,
            Action.READ,
            target_type="legacy_run",
            target_id=scope.workspace or "",
            request_id=request_id(request),
        )
        items = [
            LegacyMappingView(
                legacy_run_id=item.legacy_run_id,
                tenant=item.scope.tenant,
                project=item.scope.project or "",
                workspace=item.scope.workspace or "",
                owner=item.scope.owner or "",
                mapped_by=item.mapped_by,
                note=item.note,
                mapped_at=item.mapped_at,
            )
            for item in context.legacy.list_for_scope(scope)
        ]
        return LegacyMappingList(items=items, total=len(items))

    # ------------------------------------------------------------------ 产物

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{base_run_id}/artifacts",
        response_model=ArtifactListView,
    )
    def list_scoped_artifacts(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        request: Request,
        attempt: int = Query(default=1, ge=1, le=999),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> ArtifactListView:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(
            identity.principal,
            scope,
            Action.READ,
            target_type="run",
            target_id=base_run_id,
            request_id=request_id(request),
        )
        scoped = ScopedArtifactStore(
            context.artifacts, scope=scope, base_run_id=base_run_id, attempt=attempt
        )
        refs = [item.inner for item in scoped.manifest()]
        return ArtifactListView(
            run_id=scoped.run_id, attempt=attempt, items=refs, total=len(refs)
        )

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{base_run_id}"
        "/artifacts/{name}"
    )
    def download_scoped_artifact(
        tenant: str,
        project: str,
        workspace: str,
        base_run_id: str,
        name: str,
        request: Request,
        attempt: int = Query(default=1, ge=1, le=999),
        version: int | None = Query(default=None, ge=1),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> Response:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(
            identity.principal,
            scope,
            Action.DOWNLOAD_ARTIFACT,
            target_type="artifact",
            target_id=f"{base_run_id}:{name}",
            request_id=request_id(request),
        )
        scoped = ScopedArtifactStore(
            context.artifacts, scope=scope, base_run_id=base_run_id, attempt=attempt
        )
        ref = _select_scoped(scoped, name, version)
        return _artifact_response(ref.inner, scoped.read_authoritative_bytes(ref))

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/legacy-runs/{legacy_run_id}"
        "/artifacts/{name}"
    )
    def download_legacy_artifact(
        tenant: str,
        project: str,
        workspace: str,
        legacy_run_id: str,
        name: str,
        request: Request,
        version: int | None = Query(default=None, ge=1),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> Response:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(
            identity.principal,
            scope,
            Action.DOWNLOAD_ARTIFACT,
            target_type="legacy_artifact",
            target_id=f"{legacy_run_id}:{name}",
            request_id=request_id(request),
        )
        mapped = context.legacy.scope_for(legacy_run_id)
        if mapped is None or mapped.scope_key != scope.scope_key:
            raise ResourceNotFoundError(LEGACY_NOT_MAPPED)
        ref = _select_plain(context.artifacts, legacy_run_id, name, version)
        return _artifact_response(
            ref, context.artifacts.read_authoritative_bytes(ref)
        )

    # ------------------------------------------------------------------ 错误映射

    @app.exception_handler(ChipDesignError)
    async def _on_chipdesign_error(_: Request, exc: ChipDesignError) -> JSONResponse:
        # 内部语义保留在 to_dict()；HTTP 只输出脱敏后的公开投影。
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    @app.exception_handler(RequestValidationError)
    async def _on_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": str(error.get("msg", "")),
                "type": str(error.get("type", "")),
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "code": "INVALID_REQUEST",
                "message": "请求校验失败",
                "context": {"errors": details},
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def _on_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": "HTTP_ERROR", "message": str(exc.detail)},
        )

    return app


# --------------------------------------------------------------------------- 内部工具


def issue_local_bootstrap_token(app: FastAPI) -> str | None:
    """``local_token`` 模式首启签发一次性管理员令牌，返回明文交给终端打印一次。

    明文不写日志、不写数据库：本函数只把值返回给调用方（``app.api.v3.serve``），
    数据库里只有哈希。
    """

    context = getattr(app.state, CONTEXT_ATTR, None)
    if not isinstance(context, EnterpriseContext):
        return None
    if context.settings.auth_mode is not AuthMode.LOCAL_TOKEN:
        return None
    access = getattr(app.state, "local_access", None)
    if not isinstance(access, LocalAccess):
        return None
    issued = context.local_tokens.ensure_bootstrap(access.subject)
    return None if issued is None else issued.token


def _require_oidc(context: EnterpriseContext) -> OidcClient:
    if context.oidc is not None:
        return context.oidc
    if context.settings.auth_mode is not AuthMode.OIDC:
        raise ConflictError(
            "当前鉴权模式不使用 SSO 登录",
            mode=context.settings.auth_mode.value,
        )
    raise ConfigurationError("企业 OIDC 未配置")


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
    """由请求里的 ID 解析作用域；工作区所有者取自数据库，不接受客户端 owner。"""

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


def _spaces(principal: Principal, context: EnterpriseContext) -> list[SpaceViewV3]:
    """成员关系 + 拥有 + 角色绑定合并；同一 scope 取最高角色。"""

    merged: dict[str, SpaceViewV3] = {}
    for view in context.spaces.list_spaces(principal.subject):
        merged[view.scope_key] = _space_view(view)
    for binding in principal.bindings:
        key = binding.scope.scope_key
        current = merged.get(key)
        if current is None:
            merged[key] = SpaceViewV3(
                tenant=binding.scope.tenant,
                project=binding.scope.project,
                workspace=binding.scope.workspace,
                owner=binding.scope.owner,
                role=binding.role,
            )
        elif role_at_least(binding.role, current.role):
            merged[key] = current.model_copy(update={"role": binding.role})
    return [merged[key] for key in sorted(merged)]


def _space_view(view: SpaceView) -> SpaceViewV3:
    return SpaceViewV3(
        tenant=view.tenant,
        tenant_name=view.tenant_name,
        project=view.project,
        project_name=view.project_name,
        workspace=view.workspace,
        workspace_name=view.workspace_name,
        owner=view.owner,
        visibility=view.visibility,
        role=view.role,
    )


def _membership_view(view: MembershipView) -> MembershipViewV3:
    return MembershipViewV3(
        subject=view.subject,
        role=view.role,
        source=view.source,
        scope_key=view.scope_key,
    )


def _require_workspace_admin(principal: Principal, scope: ResourceScope) -> None:
    """服务令牌只允许工作区所有者或项目管理员管理。"""

    if scope.owner == principal.subject:
        return
    project_scope = ResourceScope.project_scope(scope.tenant, scope.project or "")
    if principal.has_role(project_scope, Role.PROJECT_ADMIN):
        return
    raise AccessDeniedError("只有工作区所有者或项目管理员可以管理服务令牌")


def _select_scoped(
    scoped: ScopedArtifactStore, name: str, version: int | None
) -> ScopedArtifactRef:
    if version is None:
        ref = scoped.latest(name)
        if ref is None:
            raise ResourceNotFoundError("Artifact 不存在", name=name)
        return ref
    for item in scoped.versions(name):
        if item.inner.version == version:
            return item
    raise ResourceNotFoundError("Artifact 版本不存在", name=name, version=version)


def _select_plain(
    store: ArtifactStore, run_id: str, name: str, version: int | None
) -> ArtifactRef:
    if version is None:
        ref = store.latest(run_id, name)
        if ref is None:
            raise ResourceNotFoundError("Artifact 不存在", name=name)
        return ref
    for item in store.versions(run_id, name):
        if item.version == version:
            return item
    raise ResourceNotFoundError("Artifact 版本不存在", name=name, version=version)


def _artifact_response(ref: ArtifactRef, data: bytes) -> Response:
    return Response(
        content=data,
        media_type=ref.media_type,
        headers={
            "X-Artifact-Checksum": ref.checksum,
            "X-Artifact-Version": str(ref.version),
            "ETag": f'"{ref.checksum}"',
            "Content-Disposition": f'inline; filename="{ref.filename}"',
        },
    )


def _expire_cookie(response: Response, kwargs: dict[str, object]) -> None:
    params = {key: value for key, value in kwargs.items() if key != "max_age"}
    response.delete_cookie(**params)  # type: ignore[arg-type]


__all__ = ["API_V3_VERSION", "create_v3_app", "issue_local_bootstrap_token"]
