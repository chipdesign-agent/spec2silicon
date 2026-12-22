"""企业 v3 FastAPI 应用（A 批）：薄控制器 + 统一授权 + 错误映射。

范围（本批）：

* 鉴权入口由 ``CDA_AUTH_MODE`` 切换（``oidc`` / ``local_token`` / ``none``），
  装配逻辑只有这一处，不因模式分叉授权链；
* OIDC 登录/回调/登出与会话；
* 空间（团队/项目/工作区）、成员、可见性、服务令牌；
* 审计读取、旧历史只读映射、按作用域隔离的 Artifact 读取；
* 企业模式不挂载 v2 的无作用域入口；隔离演练只挂载复用企业授权的 V2 适配。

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
from app.api.v3.design_index import register_design_index_routes
from app.api.v3.designs import register_design_routes
from app.api.v3.diffs import register_diff_routes
from app.api.v3.execution import register_execution_routes
from app.api.v3.retention import register_retention_routes
from app.api.v3.ide_designs import register_ide_design_routes
from app.api.v3.ide_previews import register_ide_preview_routes
from app.api.v3.ide_profiles import register_ide_profile_routes
from app.api.v3.ide_projects import register_ide_project_routes
from app.api.v3.ide_providers import BoundedProbeDispatcher, register_ide_provider_routes
from app.api.v3.ide_workflows import register_ide_workflow_routes
from app.api.v3.legacy_history import ArchivedV2Read
from app.api.v3.legacy_runs import register_legacy_history_routes
from app.api.v3.local_auth import local_cookie_secure, register_local_login_routes
from app.api.v3.oidc_admin import register_oidc_admin_routes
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
    MemberAccount,
    MemberLookupRequest,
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
from app.api.v3.unified_notifications import register_notification_routes
from app.api.v3.unified_patches import register_unified_patch_routes
from app.api.v3.unified_reports import register_unified_report_routes
from app.api.v3.unified_runs import register_unified_run_routes
from app.api.v3.remote_execution_ledger import register_remote_execution_ledger_routes
from app.api.v3.verification_tasks import register_verification_task_routes
from app.design.asset_revision_service import AssetRevisionService
from app.design.binding import BindingStore, RunBindingService
from app.design.file_index import DesignFileIndexStore
from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.errors import (
    AccessDeniedError,
    ChipDesignError,
    ConfigurationError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.events.store import EventStore
from app.models.artifacts import ArtifactRef
from app.observability.logging import get_logger
from app.persistence.db_profiles import require_same_mysql_target
from app.persistence.design_run_timeline import DesignRunTimelineStore
from app.persistence.ide_operations import IdeOperationStore
from app.persistence.identity_store import (
    MySQLDirectory,
    MySQLLoginAttemptStore,
    MySQLServiceTokenStore,
    MySQLSessionStore,
)
from app.persistence.legacy_store import LegacyRunMap
from app.persistence.local_token_store import MySQLLocalTokenStore
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.run_store import ArchivedV2RunStore
from app.persistence.space_store import (
    MembershipView,
    SpaceAdminStore,
    SpaceView,
)
from app.persistence.unified_backup import require_unified_scratch_configuration, require_unified_scratch_storage
from app.protocols.store import ProtocolStore
from app.registry.store import RegistryStore
from app.sandbox.storage import ExecutionStore
from app.scheduling.queue import JobQueue
from app.scheduling.quota import QuotaStore
from app.scheduling.stage_scheduler import StageScheduler
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.scheduling.unified_sessions import WorkerSessionStore
from app.security.auth_mode import AuthMode, enforce_bind_host
from app.security.authorization import Action, AuthorizationService, WorkspaceVisibility
from app.security.identity import Principal, PrincipalKind
from app.security.membership_service import MembershipService, authorize_member_directory, resolve_member_account
from app.security.local_access import LocalAccess, ensure_local_access
from app.security.local_account import LocalDeveloperAccount
from app.security.local_token import LocalTokenService
from app.security.oidc import (
    ROLE_MAP_FILE_ENV,
    GroupRoleMapping,
    OidcClient,
    OidcSettings,
    subject_for_claims,
)
from app.security.scope import (
    SCOPE_ID_PATTERN,
    ResourceLevel,
    ResourceScope,
    Role,
    role_at_least,
)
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
from app.storage.unified_artifacts import UnifiedArtifactBytes
from app.tools.eda.simulators import host_simulators, managed_stages
from app.verification.patch_service import PatchService
from app.verification.patch_store import PatchStore
from app.verification.preflight_service import AssetProbe, VerificationPreflightService
from app.verification.profile_service import SimulatorProfileService
from app.verification.profile_store import SimulatorProfileStore
from app.verification.provider_service import EdaProviderService
from app.verification.provider_store import EdaProviderStore
from app.verification.task_service import VerificationTaskService
from app.verification.task_store import VerificationTaskStore
from app.verification.workflow_service import VerificationWorkflowService
from app.verification.workflow_evolution import WorkflowEvolution
from app.verification.workflow_store import VerificationWorkflowStore
from app.workflow.unified.input_pin_store import RunInputPinStore
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.orchestrator import Orchestrator
from app.workflow.unified.profiles import ManagedRunSubmission, SingleStageJobSubmission, managed_workflow_keys
from app.workflow.unified.published_service import PublishedPlanService
from app.workflow.unified.reports import UnifiedReportService
from app.workflow.unified.runs import LogicalRunStore, RunService

logger = get_logger("api.v3.app")

API_V3_VERSION = "0.3.0"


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


def _revision_asset_index(assets: AssetRevisionService) -> AssetProbe:
    """预检用的 Revision 资产探针：path → (checksum, size_bytes)。

    只读已权威验证的快照正文，不重算摘要；读不到就抛异常，
    由预检服务写成 blockers（而不是「资产没问题」）。
    """

    def probe(scope: ResourceScope, design_id: str, revision_id: str) -> dict[str, tuple[str, int]]:
        source, _structure = assets.documents(
            assets.read(scope=scope, design_id=design_id, revision_id=revision_id)
        )
        known = {item.path: (item.file_digest, item.size_bytes) for item in source.files}
        known.update({item.path: (item.checksum, item.size_bytes) for item in source.assets})
        return known

    return probe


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
    if bind_host is None and cfg.auth_mode in {AuthMode.NONE, AuthMode.LOCAL_TOKEN} and (database is None or isinstance(database, PlatformDatabase)):
        raise ConfigurationError("开发认证模式要求装配时传入明确的回环 bind_host")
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
    unified_enabled = cfg.unified_scratch_image_id is not None
    if unified_enabled:
        if cfg.auth_mode is AuthMode.NONE or cfg.legacy_api:
            raise ConfigurationError("统一 API 演练要求显式身份，且不得启用旧执行入口")
        if artifacts is None:
            require_unified_scratch_configuration(database.settings, cfg.storage)
        else:
            require_unified_scratch_storage(database, artifacts)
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
    # 历史只读能力不依赖统一执行镜像；旧 Run 仍只能经显式 scope 映射读取。
    archives = ArchivedV2RunStore(database)
    archive_read = ArchivedV2Read(store)
    ledger = None
    ledger_service = None
    # 版本账本只依赖 unified schema 存在，不依赖执行镜像。
    # 执行镜像（unified_scratch_image_id）只门禁 EDA 作业执行，不该门禁数据管理：
    # 项目元数据、设计草稿、版本历史在没配执行镜像的部署里也必须可读可写。
    try:
        ledger = RevisionLedgerStore(database)
        ledger_service = RevisionLedgerService(ledger, store)
    except ConfigurationError:
        # unified schema 未就绪（未跑迁移）：IDE 路由不注册，前端按能力不可用降级。
        pass
    if unified_enabled:
        if artifacts is None:
            require_unified_scratch_storage(database, store)
        if ledger is None:
            raise ConfigurationError("统一执行要求版本账本就绪；请先跑 unified 迁移")
    local_tokens = LocalTokenService(MySQLLocalTokenStore(database))
    local_account: LocalDeveloperAccount | None = None
    if cfg.auth_mode is AuthMode.LOCAL_TOKEN:
        if (cfg.local_dev_username is None) != (cfg.local_dev_password_hash is None):
            raise ConfigurationError(
                "本地开发者用户名与密码哈希必须同时配置",
                env="CDA_LOCAL_DEV_USERNAME / CDA_LOCAL_DEV_PASSWORD_HASH",
            )
        if cfg.local_dev_username is not None and cfg.local_dev_password_hash is not None:
            local_account = LocalDeveloperAccount(cfg.local_dev_username, cfg.local_dev_password_hash)
    identities = None
    identity_config = None
    if cfg.auth_mode in {AuthMode.OIDC, AuthMode.LOCAL} and oidc is None:
        from app.persistence.identity_directory import IdentityRepository
        from app.security.identity_config_service import IdentityConfigService
        from app.security.identity_service import IdentityService
        from app.security.oidc_network import OidcNetwork
        from app.settings.crypto import SecretBox
        source = dict(os.environ)
        identities = IdentityService(IdentityRepository(database), authz, sessions, env=source, spaces=spaces)
        identity_config = IdentityConfigService(identities, SecretBox.from_env(source), OidcNetwork(source),
                                               public_base_url=source.get("CDA_PUBLIC_BASE_URL", ""))
    if cfg.auth_mode is AuthMode.OIDC:
        client = oidc
    elif oidc is not None:
        raise ConfigurationError(
            "注入的 OIDC 客户端与 CDA_AUTH_MODE 不一致",
            mode=cfg.auth_mode.value,
        )
    else:
        client = None
    # 本地模式没有 IdP 组成员：先幂等创建隐式主体的默认工作区，授权链才有依据。
    local_access: LocalAccess | None = None
    if cfg.auth_mode in {AuthMode.NONE, AuthMode.LOCAL_TOKEN}:
        local_access = ensure_local_access(database, cfg.auth_mode)
    models = None
    model_schema_ready = False
    if identities is not None:
        from app.persistence.model_connection_schema import MODEL_MIGRATIONS
        from app.persistence.schema import verify_migrations
        from app.settings.connections import ModelConnectionStore
        from app.settings.crypto import SecretBox
        from app.settings.model_execution import ModelExecutionService
        from app.settings.model_policy import ModelCatalog
        from app.settings.providers import ProviderStore
        source = dict(os.environ)
        personal_enabled = source.get("CDA_BYOK_ENABLED", "") == "1"
        catalog = ModelCatalog.from_env(source)
        if personal_enabled or catalog.targets or catalog.projects:
            with database.connection(autocommit=True) as conn:
                verify_migrations(conn, MODEL_MIGRATIONS, scope="企业模型连接")
            model_schema_ready = True
        box = SecretBox.from_env(source)
        personal_models = ModelConnectionStore(database, box, catalog)
        if model_schema_ready:
            personal_models.ensure_key_ready()
        models = ModelExecutionService(personal_models,
            ProviderStore(database, box=box, catalog=catalog), personal_enabled=personal_enabled,
            live=source.get("LLM_MODE", "").strip().lower() == "live")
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
        local_account=local_account,
        identities=identities,
        identity_config=identity_config,
        models=models,
    )

    app = FastAPI(
        title="ChipDesign Agent v3 API",
        version=API_V3_VERSION,
        description="企业模式：OIDC 会话 + 三级空间授权 + 审计与作用域化产物。",
        **({"docs_url": None, "redoc_url": None, "openapi_url": None}
           if cfg.auth_mode in {AuthMode.LOCAL, AuthMode.OIDC} else {}),
    )
    setattr(app.state, CONTEXT_ATTR, context)
    app.state.artifacts = store
    app.state.platform_database = database
    app.state.local_access = local_access
    register_local_login_routes(app)
    register_legacy_history_routes(app, archives=archives, archive_read=archive_read)

    # 作业/事件/执行观测挂在工作区路径下；服务在注册时构造一次。
    # 动态注册与阶段路由：只做登记/路由/绑定，不执行探测或容器操作。
    register_registry_routes(app, database=database)
    # 协议端点/插件/私有发布：只做审批与校验，不发起外部调用。
    register_protocol_routes(app, database=database)
    # Canvas 双视图与局部改进：只读归档报告，提案/计划不启动执行。
    register_canvas_routes(app, database=database)
    # 设计管理：服务端草稿与 revision 提交；只落输入，不执行任何 EDA。
    register_design_routes(app, database=database, artifacts=store, store=ledger, service=ledger_service)
    # 两个 Diff：输入比较只读 revision，结果比较只读 run 证据，互不复用。
    register_diff_routes(app, database=database, artifacts=store, store=ledger, service=ledger_service)
    # 派生文件索引与提案关联：索引可重建，不提供任何改 revision 的路径。
    # 统一模式注入双草稿读取器：rebuild 按 manifest schema 分派，identity2 走权威双草稿校验。
    from app.api.v3.collaboration import register_collaboration
    register_collaboration(app)
    assets = None if ledger is None else AssetRevisionService(database, store)
    register_design_index_routes(
        app, database=database, artifacts=store, store=ledger, service=ledger_service,
        index=None if ledger is None else DesignFileIndexStore(database, unified=True), assets=assets,
    )
    # IDE 数据管理路由：只要账本就绪就注册，不依赖执行镜像。
    # 设计草稿/版本/项目元数据是纯数据管理，没配执行镜像的部署也必须可用。
    # 游标签名密钥缺失时 fail-closed：不注册分页路由，前端得到 404（能力不可用）
    # 而不是 500；单设计读写不依赖游标，仍按账本可用性注册。
    # submissions 在账本缺失时保持 None，执行链注册块据此判断。
    submissions = None
    if ledger is not None and ledger_service is not None:
        register_ide_project_routes(app, database=database)
        if cfg.ide_cursor_key is not None:
            register_ide_design_routes(app, revisions=assets, cursor_key=cfg.ide_cursor_key,
                                       rtl_index_image=cfg.unified_scratch_advanced_image_id)
    # 执行链与验证侧 IDE 路由：需要执行镜像（受管容器调度）。
    # 验证侧的数据管理（工作流草稿/Profile/报告/Provider 登记）只依赖账本与平台库，
    # 没配执行镜像的部署也必须可用；只有提交执行的那部分才门禁镜像。
    if ledger is not None and ledger_service is not None:
        from app.api.v3.compat_v2 import register_unified_v2_routes
        from app.api.v3.unified_regression import register_unified_regression_routes
        from app.persistence.unified_regression import RegressionLedger
        from app.regression.unified_evidence import RegressionEvidenceReader
        from app.regression.unified_service import RegressionService

        verification_store = VerificationTaskStore(database)
        verification_tasks = VerificationTaskService(
            verification_store, ledger,
            workflow_keys=managed_workflow_keys(
                image_id=cfg.unified_scratch_image_id,
                frozen_image_id=cfg.unified_scratch_frozen_image_id,
                advanced_image_id=cfg.unified_scratch_advanced_image_id,
            ),
        )
        runs = LogicalRunStore(database, verification_tasks=verification_store)
        objects = UnifiedArtifactBytes(store)
        # Plan 完整输入（schema 2）的权威读口：Run 提交时必须冻结它，
        # 所以这里直接给执行侧同一个 store 实例，不再维护第二套解析路径。
        workflow_store = VerificationWorkflowStore(database)
        profile_store = SimulatorProfileStore(database)
        # 已发布画布 DAG → 可调度阶段图的编译入口：提交时用它建图，发布时用 Run
        # 自己的冻结输入把同一张图算回来；装配缺失时提交直接 ConfigurationError，
        # 绝不静默退回服务端写死的阶段模板。
        published_plans = PublishedPlanService(
            workflows=workflow_store, profiles=profile_store, pins=RunInputPinStore(database),
        )
        manifests = RunManifestStore(database, objects=objects)
        bindings = RunBindingService(designs=ledger_service, bindings=BindingStore(database))
        stages = StageScheduler(database, bindings=bindings, objects=objects)
        # 受管提交需要完整镜像 ID；没配时保持 None，提交类路由不注册。
        submissions = None
        if cfg.unified_scratch_image_id is not None:
            submissions = ManagedRunSubmission(
                RunService(ledger_service, runs), QuotaStore(database),
                image_id=cfg.unified_scratch_image_id,
                frozen_image_id=cfg.unified_scratch_frozen_image_id,
                advanced_image_id=cfg.unified_scratch_advanced_image_id,
                verification_tasks=verification_tasks, plan_pins=workflow_store,
                published=published_plans,
            )
        # 同一份探测函数同时喂给 Profile 服务与预检服务，否则两边会给出
        # 互相矛盾的能力结论；没配执行镜像时没有受管阶段可列，返回空而不是
        # 假装就绪（探测失败一律降级为 unknown）。
        def probes() -> list[str]:
            if submissions is None:
                return []
            return managed_stages(submissions)

        def simulators() -> list[str] | None:
            # 惰性探测：装配期不碰 PATH，也不把一次结论缓存到进程终身。
            return host_simulators()

        workflow_service = VerificationWorkflowService(workflow_store, readiness=probes)
        profile_service = SimulatorProfileService(profile_store, readiness=simulators)
        from app.verification.provider_models import LicenseState, ProviderStatus

        def provider_license(
            scope: ResourceScope, provider_id: str, provider_version_id: str,
        ) -> str | None:
            # Resolve only the immutable version pinned into the Plan and only
            # inside the authorized workspace's owning project. EDA Providers
            # are project-scoped in the registry, while Verify designs are
            # workspace-scoped; the enclosing preview route already authorizes
            # the user against the workspace before this lookup.
            provider_scope = ResourceScope.project_scope(scope.tenant, scope.project)
            record = eda_provider_store.find_version(
                scope=provider_scope, provider_version_id=provider_version_id,
            )
            if (record is None or record.provider_id != provider_id
                    or record.status is not ProviderStatus.ACTIVE):
                return None
            raw_state = record.capabilities.get("license_state")
            try:
                return LicenseState(str(raw_state)).value
            except ValueError:
                return None

        # 验证侧数据管理路由：账本 + 游标密钥就绪即可用。
        if cfg.ide_cursor_key is not None:
            register_ide_workflow_routes(
                app, workflows=workflow_service, tasks=verification_tasks,
                cursor_key=cfg.ide_cursor_key,
                evolution=(WorkflowEvolution(workflow_service, runs, manifests, published_plans)
                           if os.environ.get("CDA_WORKFLOW_EVOLUTION") == "1" else None),
            )
            register_ide_profile_routes(
                app, profiles=profile_service, operations=IdeOperationStore(database),
                cursor_key=cfg.ide_cursor_key,
            )
            # 报告只读侧：列表分页/过滤在数据库里做，子资源只重算已登记的原生字节。
            register_unified_report_routes(
                app, cursor_key=cfg.ide_cursor_key,
                service=UnifiedReportService(runs=runs, manifests=manifests),
            )
        # P4 Remote EDA Provider：登记/探测/批准是三个互不顶替的事实（方案 §5.4）。
        # 真实探测放有界后台线程池：一次探测是网络往返，最坏占线 PROBE_DEADLINE_S
        # 秒，队列满就直接 429，而不是跟着客户端点击把线程堆到不可控。
        # 没配置 CDA_MCP_ENDPOINT_* 时服务层自动降级为宿主检查，结论仍如实。
        probe_dispatcher = BoundedProbeDispatcher()
        eda_provider_store = EdaProviderStore(database)
        register_ide_provider_routes(
            app,
            providers=EdaProviderService(
                eda_provider_store,
                protocols=ProtocolStore(database), registry=RegistryStore(database),
                dispatcher=probe_dispatcher.submit,
            ),
            operations=IdeOperationStore(database),
            dispatcher=probe_dispatcher,
        )
    if ledger is not None and ledger_service is not None:
        # 只读 Run 路由（列表/详情/manifest/产物下载）只依赖账本与平台库，
        # 没配执行镜像也必须能看历史 Run；提交路由由 submissions 门禁。
        register_verification_task_routes(
            app, service=verification_tasks, runs=runs, cursor_key=cfg.ide_cursor_key,
        )
        register_unified_run_routes(
            app, runs=runs, orchestrator=Orchestrator(database),
            attempts=UnifiedAttemptStore(database, sessions=WorkerSessionStore(database)),
            manifests=manifests, executions=ExecutionStore(database), submissions=submissions,
            cursor_key=cfg.ide_cursor_key,
            timeline=DesignRunTimelineStore(database),
        )
        register_remote_execution_ledger_routes(app, database=database, runs=runs)
        from app.api.v3.run_advice import register_run_advice_routes
        from app.design.store import DesignStore
        from app.persistence.orfs_run_store import OrfsRunStore
        from app.api.v3.physical_risk import register_physical_risk_routes
        register_physical_risk_routes(app, runs=OrfsRunStore(database), database=database, artifacts=store)
        register_run_advice_routes(
            app, runs=runs, reports=UnifiedReportService(runs=runs, manifests=manifests),
            orfs_runs=OrfsRunStore(database), designs=DesignStore(database),
        )
        # 持久通知：读的是与状态同事务落库的 ``platform_run_events``，
        # 前端不再靠 SSE + 事件页拼接才能回答“这段时间工作区发生了什么”。
        register_notification_routes(
            app, events=EventStore(database), cursor_key=cfg.ide_cursor_key,
        )
    if submissions is not None:
        register_execution_routes(
            app, database=database, settings=cfg, artifacts=store, logical_runs=runs,
            single_stage=SingleStageJobSubmission(ledger=ledger, runs=submissions, stages=stages,
                                                 queue=JobQueue(database)),
        )
        # P5b 补丁审批与子 Run 派生：登记/审批/reverify 的事实链在服务层，
        # 控制器只做授权与响应映射；子 Run 复用同一条受管提交链路。
        from app.agent.llm_factory import selected_llm
        from app.api.v3.unified_debug import install_debug_worker, register_unified_debug_routes
        from app.models.rtl_bundle import text_bundle_digest
        from app.settings.providers import BUDGET_KEY
        from app.verification.debug_models import DebugModelPin
        from app.verification.debug_service import DebugModel, DebugService
        from app.verification.debug_store import DebugExecutionStore

        patch_store = PatchStore(database)
        patch_service = PatchService(
            database=database, store=patch_store, runs=runs, ledger=ledger,
            designs=ledger_service, tasks=verification_tasks, pins=workflow_store,
            submissions=submissions, artifacts=store,
        )
        debug_store = DebugExecutionStore(database)

        def debug_principal(scope: ResourceScope, run_id: str, delegation: dict) -> Principal:
            if models is None:
                raise ConfigurationError("Debug 企业模型未配置", reason="MODEL_NOT_CONFIGURED")
            principal = models.verify_actor(context, scope, delegation, Action.REVIEW_PATCH)
            authz.require_executable_workspace(
                principal, scope, Action.REVIEW_PATCH, target_type="debug_execution", target_id=run_id,
            )
            authz.authorize(principal, scope, Action.DOWNLOAD_ARTIFACT,
                            target_type="debug_evidence", target_id=run_id)
            return principal

        def debug_model(scope: ResourceScope, run_id: str, model_ref: str | None, delegation: dict) -> DebugModel:
            if models is None:
                raise ConfigurationError("Debug 企业模型未配置", reason="MODEL_NOT_CONFIGURED")
            if model_ref is not None and (delegation.get("source") != "organization" or delegation.get("connection_id") != model_ref):
                raise ConflictError("冻结 Plan 要求显式选择同一公司模型", reason="MODEL_PLAN_CONFLICT")
            selected = models.bound(scope, delegation, lambda: debug_principal(scope, run_id, delegation))
            selection = selected_llm(selected)
            max_calls = min(64, int(SettingsStore(database).read(scope.tenant, BUDGET_KEY) or 64))
            return DebugModel(selection, DebugModelPin(
                mode="live", model=selected.model, provider_id=delegation["connection_id"] if delegation["source"] == "organization" else None,
                provider_revision=delegation["revision"], config_digest=text_bundle_digest({"scope": scope.scope_key, **delegation}),
                max_calls=max_calls,
            ), lease_seconds=int(selected.timeout_s) + 120)

        debug_service = DebugService(
            store=debug_store, runs=runs, manifests=manifests, designs=ledger_service,
            patches=patch_service, proposals=patch_store, artifacts=store,
            delegated_models=debug_model if model_schema_ready else None,
        )
        register_unified_patch_routes(app, runs=runs, store=patch_store, service=patch_service, debug=debug_store)
        register_unified_debug_routes(app, runs=runs, service=debug_service)

        def authorize_debug(scope: ResourceScope, actor: str, run_id: str) -> None:
            if not model_schema_ready:
                raise ConfigurationError("Debug 企业模型未配置", reason="MODEL_NOT_CONFIGURED")
            delegation = debug_store.delegation(scope=scope, run_id=run_id)
            if delegation is None or delegation.get("subject") != actor:
                raise ConflictError("旧 Debug 没有可靠的模型委托，请显式重新提交", reason="MODEL_DELEGATION_REQUIRED")
            debug_principal(scope, run_id, delegation)

        install_debug_worker(app, service=debug_service, authorize=authorize_debug)
        regression = RegressionLedger(database)
        register_unified_regression_routes(app, ledger=regression, revisions=ledger, service=RegressionService(
            ledger=regression, submissions=submissions, runs=runs,
            evidence=RegressionEvidenceReader(database, runs=runs, bindings=bindings, manifests=manifests,
                                              objects=objects),
        ))
        register_unified_v2_routes(
            app, runs=runs, ledger=ledger, submissions=submissions, manifests=manifests,
            archives=archives, archive_read=archive_read,
        )
        register_ide_preview_routes(
            app,
            preflight=VerificationPreflightService(
                tasks=verification_tasks, workflows=workflow_service, profiles=profile_service,
                simulators=simulators, stages=probes,
                assets=None if assets is None else _revision_asset_index(assets),
                licenses=provider_license,
            ),
        )
    else:
        # 没配执行镜像（或账本未就绪）：只注册不提交执行的旧单阶段入口。
        register_execution_routes(app, database=database, settings=cfg, artifacts=store)
    # 设置中心：装配期检查主密钥就绪性；写操作鉴权关闭时一律 403。
    register_settings_routes(app, database=database)
    # OIDC 身份提供方管理：连接测试与配置投影；复用设置中心的主密钥。
    register_oidc_admin_routes(app)
    if identity_config is not None:
        from app.api.v3.identity_admin import register_identity_routes
        register_identity_routes(app)
    # 模型提供方管理：数据库优先于 .env；写入先过出站端点策略。
    register_provider_routes(app, database=database, store=models.organization if models else None)
    if models is not None:
        from app.api.v3.model_connections import register_model_connection_routes
        models.organization.ensure_key_ready()
        register_model_connection_routes(app)
    # Implementation Flow 与 Capability Registry：只读 API + ORFS 提交（需 context）。
    from app.api.v3.implementation import register_implementation_routes
    register_implementation_routes(app, context=context, assets=assets)
    if ledger is not None and ledger_service is not None and os.environ.get("CDA_WORKFLOW_EVOLUTION") == "1":
        from app.api.v3.orfs_experiments import register_orfs_experiments
        register_orfs_experiments(
            app, context=context, manager=app.state.orfs_run_manager, runs=runs, manifests=manifests,
        )
    if ledger is not None and ledger_service is not None:
        from app.api.v3.physical_optimization import register_physical_optimization
        register_physical_optimization(app, context=context, manager=app.state.orfs_run_manager,
            runs=runs, manifests=manifests, submissions=submissions, tasks=verification_tasks, pins=workflow_store)
    from app.api.v3.task_resources import register_task_resource_routes
    register_task_resource_routes(app, database)

    if os.environ.get("CDA_HTTP_CLI_RUNNER_ENABLED") == "1":
        runner_token = (os.environ.get("CDA_HTTP_CLI_RUNNER_TOKEN") or "").strip()
        if len(runner_token) < 32:
            raise ConfigurationError(
                "HTTP CLI runner is enabled but CDA_HTTP_CLI_RUNNER_TOKEN is missing or too short"
            )
        from app.api.v3.http_cli_runner import register_http_cli_runner_routes
        from app.tools.eda.http_cli_runner import HTTPCLIRunner

        if cfg.unified_scratch_image_id is None:
            raise ConfigurationError(
                "HTTP CLI Runner requires the configured unified Docker EDA image"
            )
        runner_env = dict(os.environ)
        runner_env["EDA_ISOLATION"] = "docker"
        runner_env["EDA_DOCKER_IMAGE"] = cfg.unified_scratch_image_id
        runner_env["EDA_REQUIRE_DOCKER"] = "1"
        cli_runner = HTTPCLIRunner(env=runner_env)
        from datetime import datetime
        previous_until = os.environ.get("CDA_HTTP_CLI_RUNNER_PREVIOUS_UNTIL", "")
        register_http_cli_runner_routes(app, runner=cli_runner, token=runner_token,
            previous_token=os.environ.get("CDA_HTTP_CLI_RUNNER_PREVIOUS_TOKEN", ""),
            previous_expires_at=datetime.fromisoformat(previous_until) if previous_until else None,
            allowed_cidrs=os.environ.get("CDA_HTTP_CLI_RUNNER_ALLOWED_CIDRS", "127.0.0.1/32,::1/128"))
        from contextlib import asynccontextmanager

        inner_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def _http_cli_runner_lifespan(application):
            async with inner_lifespan(application):
                try:
                    yield
                finally:
                    cli_runner.close()

        app.router.lifespan_context = _http_cli_runner_lifespan

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if response.status_code < 300:
            from app.api.v3.model_connections import model_receipt
            receipt = model_receipt(request)
            if receipt is not None:
                response.headers["X-CDA-Model-Used"] = receipt
        return response

    # ------------------------------------------------------------------ 健康

    @app.get("/api/v3/health", response_model=HealthViewV3)
    def health(context: EnterpriseContext = Depends(get_context)) -> HealthViewV3:
        return HealthViewV3(
            version=API_V3_VERSION,
            auth=context.settings.auth_mode.value,
            oidc_configured=(context.identities.available()[1] if context.identities else context.oidc is not None),
            local_login_available=(context.identities.available()[0] if context.identities else context.local_account is not None),
            storage_backend=context.settings.storage.backend,
            session_ttl_s=context.settings.session_ttl_s,
            private_break_glass=context.settings.allow_private_break_glass,
            legacy_api=context.settings.legacy_api,
        )

    # 交互式认证保持分域注册，工程路由不承担身份业务。
    from app.api.v3.auth import register_auth_routes
    register_auth_routes(app)
    from app.api.v3.access_settings import register_access_settings_routes
    register_access_settings_routes(app)

    # ------------------------------------------------------------------ 空间

    @app.get("/api/v3/spaces", response_model=SpaceListV3)
    def list_spaces(
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> SpaceListV3:
        items = _spaces(identity.principal, context)
        return SpaceListV3(items=items, total=len(items))

    register_retention_routes(app)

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
        if identity.principal.kind is not PrincipalKind.USER:
            raise AccessDeniedError("只有用户可以创建工作区")
        context.spaces.create_workspace(
            payload.tenant,
            payload.project,
            payload.workspace,
            owner,
            payload.display_name,
            payload.visibility, bind_owner=True,
        )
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

    @app.get("/api/v3/memberships", response_model=MembershipListV3)
    def managed_members(
        request: Request, tenant: str, project: str | None = None,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> MembershipListV3:
        scope = _resolve_scope(context, tenant, project, None)
        authorize_member_directory(context.authz, identity.principal, scope, request_id(request))
        return _membership_list(context, scope, include_names=True)

    @app.post("/api/v3/memberships/resolve", response_model=MemberAccount)
    def resolve_member(
        payload: MemberLookupRequest, request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> MemberAccount:
        scope = _resolve_scope(context, payload.tenant, payload.project, payload.workspace)
        subject, username = resolve_member_account(
            context.authz, identity.principal, scope, request_id(request), payload.username.strip(),
            context.identities, context.local_account,
        )
        return MemberAccount(subject=subject, username=username)

    @app.post("/api/v3/memberships", response_model=SimpleOk, status_code=201)
    def grant_membership(
        payload: MembershipRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        scope = _resolve_scope(context, payload.tenant, payload.project, payload.workspace)
        created = MembershipService(
            context.database, context.settings.auth_mode, enterprise=context.identities is not None,
        ).change(
            identity.principal, scope, payload.subject, payload.role, request_id(request),
            expected_role=payload.expected_role,
        )
        return SimpleOk(detail="created" if created else "updated")

    @app.delete("/api/v3/memberships", response_model=SimpleOk)
    def revoke_membership(
        request: Request,
        expected_role: Role | None = None,
        subject: str = Query(min_length=4, max_length=128),
        tenant: str = Query(min_length=1, max_length=24),
        project: str | None = Query(default=None, max_length=24),
        workspace: str | None = Query(default=None, max_length=24),
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> SimpleOk:
        scope = _resolve_scope(context, tenant, project, workspace)
        MembershipService(
            context.database, context.settings.auth_mode, enterprise=context.identities is not None,
        ).change(
            identity.principal, scope, subject, None, request_id(request), expected_role=expected_role,
        )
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
        return _membership_list(context, scope, include_names=identity.principal.subject == scope.owner)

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
        if payload.ttl_s > 90 * 24 * 3600:
            raise InvalidRequestError("新服务令牌最长 90 天；历史令牌有效期不变")
        issued = context.tokens.issue(
            subject=payload.subject,
            scope=scope,
            role=payload.role,
            ttl_s=payload.ttl_s,
            issued_by=identity.principal.subject,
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
        created = context.legacy.map_run(
            manifest=context.artifacts.manifest,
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
    """成员关系 + 拥有 + 角色绑定合并；同一 scope 取最高角色。

    工作区级条目只能来自 :meth:`SpaceAdminStore.list_spaces`：那里的可见性过滤与读取授权
    同源。这里的角色绑定只用来把已列出条目的角色提到应有高度，不能凭一条绑定无中
    生有地造出一个读不动的工作区条目——否则刚被可见性过滤掉的私有空间会从这里重新
    回到列表，而且 `visibility` 只能缺省为 null。

    租户/项目级绑定仍直接入账：它们不是工作区边界，没有可见性概念，
    :data:`ProjectsPage` 要靠它们判断“能不能新建项目”。
    """

    if principal.kind is PrincipalKind.SERVICE:
        # A service name may have several independent credentials.
        if len(principal.bindings) != 1:
            return []
        binding = principal.bindings[0]
        if binding.scope.project and (binding.scope.tenant, binding.scope.project) in context.spaces.inactive_projects(
            {binding.scope.tenant}
        ):
            return []
        if not binding.scope.executable:
            if not context.directory.scope_exists(binding.scope):
                return []
            return [SpaceViewV3(tenant=binding.scope.tenant, project=binding.scope.project, role=binding.role)]
        view = context.spaces.get_workspace(binding.scope)
        if view is None or (view.visibility is not WorkspaceVisibility.SHARED and view.owner != principal.subject):
            return []
        return [_space_view(view).model_copy(update={"role": binding.role})]

    merged: dict[str, SpaceViewV3] = {}
    for view in context.spaces.list_spaces(principal.subject):
        merged[view.scope_key] = _space_view(view)
    for binding in principal.bindings:
        key = binding.scope.scope_key
        current = merged.get(key)
        if current is None:
            if binding.scope.level is ResourceLevel.WORKSPACE:
                continue
            merged[key] = SpaceViewV3(
                tenant=binding.scope.tenant,
                project=binding.scope.project,
                workspace=binding.scope.workspace,
                owner=binding.scope.owner,
                role=binding.role,
            )
        elif role_at_least(binding.role, current.role):
            merged[key] = current.model_copy(update={"role": binding.role})
    inactive = context.spaces.inactive_projects({v.tenant for v in merged.values() if v.project})
    return [v for _, v in sorted(merged.items()) if (v.tenant, v.project) not in inactive]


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


def _membership_list(context: EnterpriseContext, scope: ResourceScope, *, include_names: bool) -> MembershipListV3:
    rows = context.spaces.list_members(scope)
    names: dict[str, str] = {}
    if include_names and context.identities:
        with context.identities.repository.transaction() as tx:
            names = tx.member_names([row.subject for row in rows if row.subject.startswith("user:")])
    items = [_membership_view(row, names.get(row.subject)) for row in rows]
    return MembershipListV3(items=items, total=len(items))


def _membership_view(view: MembershipView, account_name: str | None = None) -> MembershipViewV3:
    return MembershipViewV3(
        subject=view.subject,
        account_name=account_name,
        role=view.role,
        source=view.source,
        scope_key=view.scope_key,
    )


def _require_workspace_admin(principal: Principal, scope: ResourceScope) -> None:
    """服务令牌只允许工作区所有者或项目管理员管理。"""

    if principal.kind is not PrincipalKind.USER:
        raise AccessDeniedError("只有用户可以管理服务令牌")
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
