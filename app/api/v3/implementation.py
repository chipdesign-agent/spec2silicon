"""Implementation Flow 与 Capability Registry 的只读 API。

薄控制器：不做 EDA 执行，只暴露已登记的工具能力和 Flow 定义。
前端 Implementation Canvas 通过这些端点获取数据。
"""
from __future__ import annotations

import os
import uuid
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.v3.model_connections import web_selection
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.design.asset_revision_service import AssetRevisionService
from app.errors import ArtifactNotFoundError, ChipDesignError, ConflictError, InvalidRequestError
from app.models.artifacts import NAME_PATTERN, ArtifactRef
from app.persistence.implementation_preferences import project_default
from app.persistence.orfs_run_store import OrfsRunRecord
from app.sandbox.environment import ExecutionEnvironment
from app.security.authorization import Action
from app.security.execution_authorization import delegation
from app.security.scope import ResourceScope
from app.tools.eda.builtin_flows import (
    ASIC_ORFS_FLOW,
    RUN_CONFIGURABLE_FLOWS,
    FlowDomain,
    find_flow,
    list_flows,
    list_flows_by_domain,
)
from app.tools.eda.capability import (
    EDATarget,
    ToolCategory,
    ToolRegistration,
    get_registry,
)
from app.tools.eda.orfs_manager import OrfsRunManager, build_orfs_manager
from app.storage.artifact_store import sha256_of
from app.tools.eda.physical_changes import Change, Confirmation, validate_trial
from app.tools.eda.orfs_exploration import OrfsExplorePreview, OrfsExploreRequest, explore_orfs
from app.tools.eda.tool_registrations import register_builtin_tools

# ---------------------------------------------------------------------------
# Response DTOs
# ---------------------------------------------------------------------------


class ToolCapabilityDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    stage: str
    targets: list[str]
    input_names: list[str]
    output_names: list[str]
    constraint_names: list[str]


class ToolDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tool: str
    vendor: str
    display_name: str
    category: str
    is_open_source: bool
    supported_stages: list[str]
    supported_targets: list[str]
    license_env_vars: list[str]
    binaries: list[str]
    capabilities: list[ToolCapabilityDTO]
    notes: str = ""


class ToolCatalogueView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tools: list[ToolDTO]
    total: int


class FlowStageDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    stage_id: str
    kind: str
    tool_category: str | None
    tool_target: str | None
    description: str
    input_names: list[str]
    output_names: list[str]


class FlowEdgeDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    upstream: str
    downstream: str
    output_port: str
    input_port: str


class FlowDTO(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    flow_id: str
    display_name: str
    domain: str
    version: int
    description: str
    stages: list[FlowStageDTO]
    edges: list[FlowEdgeDTO]
    stage_order: list[str]


class FlowListView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    flows: list[FlowDTO]
    total: int


class RunSetupView(BaseModel):
    flow_id: str
    version: int | None
    source: Literal["project", "compatibility"]
    form: Literal["orfs"] | None
    available: bool


# ---------------------------------------------------------------------------
# ORFS run DTOs（Phase 12，演示级）
# ---------------------------------------------------------------------------


class OrfsRunRequest(BaseModel):
    """提交一次 ORFS 后端运行。服务端从选定版本读取 RTL。

    ``core_utilization`` 上界与 :func:`app.tools.eda.orfs.render_config_mk` 的
    ``1..95`` 保持一致；越界在入口就 422，不拖到后台线程才失败。
    """

    model_config = ConfigDict(extra="forbid")

    tenant: str = Field(min_length=1, max_length=24)
    project: str = Field(min_length=1, max_length=24)
    workspace: str | None = Field(default=None, max_length=24)
    design_id: str = Field(min_length=8, max_length=64)
    revision_id: str = Field(min_length=8, max_length=64)
    rtl_path: str = Field(min_length=1, max_length=512)
    top: str = Field(min_length=1, max_length=64)
    platform: str = Field(default="sky130hd", min_length=1, max_length=32)
    clock_port: str = Field(default="clk", min_length=1, max_length=64)
    clock_period_ns: float = Field(default=10.0, gt=0, le=1e6)
    core_utilization: int = Field(default=40, ge=1, le=95)
    change: Confirmation | None = None
    flow_version: int | None = Field(default=None, ge=1, strict=True)


class OrfsRunConfiguration(BaseModel):
    flow_id: Literal["asic-orfs"] = "asic-orfs"
    flow_version: int | None
    rtl_path: str | None
    clock_port: str | None
    clock_period_ns: float | None
    core_utilization: int | None


class OrfsRunView(BaseModel):
    """ORFS 运行的对外视图；``report`` 仅在工具产出时非空，原样透传不重算。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    status: Literal["pending", "running", "succeeded", "failed"]
    design_id: str
    revision_id: str
    top_module: str
    platform: str
    requested_by: str
    reason: str
    created_at: str | None
    started_at: str | None
    finished_at: str | None
    change: Change | None = None
    configuration: OrfsRunConfiguration
    report: dict[str, Any] | None


class OrfsRunList(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    runs: list[OrfsRunView]
    total: int


def _record_to_view(record: OrfsRunRecord) -> OrfsRunView:
    report = None if record.report is None else record.report.model_dump(mode="json")
    return OrfsRunView(
        run_id=record.run_id,
        status=record.status,  # type: ignore[arg-type]
        design_id=record.design_id,
        revision_id=record.revision_id,
        top_module=record.top_module,
        platform=record.platform,
        requested_by=record.requested_by,
        reason=record.reason,
        created_at=None if record.created_at is None else record.created_at.isoformat(),
        started_at=None if record.started_at is None else record.started_at.isoformat(),
        finished_at=None if record.finished_at is None else record.finished_at.isoformat(),
        change=record.params.get("physical_change"),
        configuration=OrfsRunConfiguration(
            flow_version=record.params.get("flow_version"),
            rtl_path=record.params.get("rtl_path"),
            clock_port=record.params.get("clock_port"),
            clock_period_ns=record.params.get("clock_period_ns"),
            core_utilization=record.params.get("core_utilization"),
        ),
        report=report,
    )


# ---------------------------------------------------------------------------
# Converters
# ---------------------------------------------------------------------------


def _tool_to_dto(tool: ToolRegistration) -> ToolDTO:
    return ToolDTO(
        tool=tool.tool,
        vendor=tool.vendor,
        display_name=tool.display_name,
        category=tool.category.value,
        is_open_source=tool.is_open_source,
        supported_stages=[s.value for s in tool.supported_stages],
        supported_targets=[t.value for t in tool.supported_targets],
        license_env_vars=list(tool.license_env_vars),
        binaries=list(tool.binaries),
        capabilities=[
            ToolCapabilityDTO(
                stage=cap.stage.value,
                targets=[t.value for t in cap.targets],
                input_names=[inp.name for inp in cap.inputs],
                output_names=[out.name for out in cap.outputs],
                constraint_names=[con.name for con in cap.constraints],
            )
            for cap in tool.capabilities
        ],
        notes=tool.notes,
    )


def _flow_to_dto(flow) -> FlowDTO:
    return FlowDTO(
        flow_id=flow.flow_id,
        display_name=flow.display_name,
        domain=flow.domain.value,
        version=flow.version,
        description=flow.description,
        stages=[
            FlowStageDTO(
                stage_id=s.stage_id,
                kind=s.kind.value,
                tool_category=s.tool_category.value if s.tool_category else None,
                tool_target=s.tool_target.value if s.tool_target else None,
                description=s.description,
                input_names=[p.name for p in s.inputs],
                output_names=[p.name for p in s.outputs],
            )
            for s in flow.stages
        ],
        edges=[
            FlowEdgeDTO(
                upstream=e.upstream,
                downstream=e.downstream,
                output_port=e.output_port,
                input_port=e.input_port,
            )
            for e in flow.edges
        ],
        stage_order=list(flow.topological_order()),
    )


# ---------------------------------------------------------------------------
# Route registration
# ---------------------------------------------------------------------------


def register_implementation_routes(
    app: FastAPI, *, context: EnterpriseContext | None = None,
    assets: AssetRevisionService | None = None,
) -> None:
    """注册 Implementation Flow 和 Capability 的 API。

    只读部分（tools/flows/environments）无需上下文；ORFS 提交需要数据库与
    ArtifactStore，故只在传入 ``context`` 时才装配后台管理器并注册写端点；
    未配置时写端点统返 503（降级为"未配置"，绝不假装已接受提交）。
    """

    # 确保内置工具已注册
    register_builtin_tools()

    manager: OrfsRunManager | None = None
    if context is not None:
        manager = build_orfs_manager(
            database=context.database, artifacts=context.artifacts, mode=context.settings.auth_mode
        )
        app.state.orfs_run_manager = manager

    @app.get("/api/v3/implementation/tools", response_model=ToolCatalogueView, tags=["Implementation"])
    def list_tools(
        category: str | None = Query(None, description="按工具类别筛选"),
        target: str | None = Query(None, description="按目标筛选: asic/fpga"),
        stage: str | None = Query(None, description="按阶段筛选"),
    ) -> ToolCatalogueView:
        """列出所有已登记的 EDA 工具及其能力。"""
        registry = get_registry()
        tools = registry.list_tools()

        if category:
            try:
                cat = ToolCategory(category)
                tools = [t for t in tools if t.category == cat]
            except ValueError as exc:
                raise HTTPException(400, f"未知工具类别: {category}") from exc

        if target:
            try:
                tgt = EDATarget(target)
                tools = registry.list_by_target(tgt)
            except ValueError as exc:
                raise HTTPException(400, f"未知目标: {target}") from exc

        if stage:
            try:
                from app.workflow.unified.models import StageKind
                sk = StageKind(stage)
                tools = registry.list_by_stage(sk)
            except ValueError as exc:
                raise HTTPException(400, f"未知阶段: {stage}") from exc

        return ToolCatalogueView(
            tools=[_tool_to_dto(t) for t in tools],
            total=len(tools),
        )

    @app.get("/api/v3/implementation/tools/{tool_name}", response_model=ToolDTO, tags=["Implementation"])
    def get_tool(tool_name: str) -> ToolDTO:
        """获取单个工具的详细信息。"""
        registry = get_registry()
        tool = registry.get(tool_name)
        if tool is None:
            raise HTTPException(404, f"工具未登记: {tool_name}")
        return _tool_to_dto(tool)

    @app.get("/api/v3/implementation/flows", response_model=FlowListView, tags=["Implementation"])
    def list_flows_api(
        domain: str | None = Query(None, description="按域筛选: fpga/asic"),
    ) -> FlowListView:
        """列出所有可用的实现流程。"""
        if domain:
            try:
                d = FlowDomain(domain)
                flows = list_flows_by_domain(d)
            except ValueError as exc:
                raise HTTPException(400, f"未知域: {domain}") from exc
        else:
            flows = list_flows()
        return FlowListView(
            flows=[_flow_to_dto(f) for f in flows],
            total=len(flows),
        )

    @app.get("/api/v3/implementation/flows/{flow_id}", response_model=FlowDTO, tags=["Implementation"])
    def get_flow(flow_id: str) -> FlowDTO:
        """获取单个流程的详细定义。"""
        try:
            flow = find_flow(flow_id)
        except KeyError as exc:
            raise HTTPException(404, f"流程未登记: {flow_id}") from exc
        return _flow_to_dto(flow)

    @app.get("/api/v3/implementation/stages", tags=["Implementation"])
    def list_stages() -> dict:
        """列出所有已知的阶段类型。"""
        from app.workflow.unified.models import StageKind
        return {
            "stages": [sk.value for sk in StageKind],
            "total": len(StageKind),
        }

    @app.get("/api/v3/implementation/configurable-flows", response_model=FlowListView, tags=["Implementation"])
    def configurable_flows() -> FlowListView:
        return FlowListView(
            flows=[_flow_to_dto(flow) for flow in RUN_CONFIGURABLE_FLOWS],
            total=len(RUN_CONFIGURABLE_FLOWS),
        )

    @app.get("/api/v3/implementation/categories", tags=["Implementation"])
    def list_categories() -> dict:
        """列出所有工具类别。"""
        return {
            "categories": [c.value for c in ToolCategory],
            "total": len(ToolCategory),
        }

    @app.get("/api/v3/implementation/targets", tags=["Implementation"])
    def list_targets() -> dict:
        """列出所有实现目标。"""
        return {
            "targets": [t.value for t in EDATarget],
            "total": len(EDATarget),
        }

    # ------------------------------------------------------------------
    # Environment 端点
    # ------------------------------------------------------------------

    def load_environments() -> tuple[str, list[ExecutionEnvironment]]:
        """环境清单读取收口：有企业上下文走 MySQL，没上下文才是内置示例。

        存储不可用统一返 503——不得静默退回内置定义，否则故障会被读成
        “环境就这几个”（与 ORFS 写端点同一降级口径）。返回值第一项是来源标识。
        """
        from app.persistence.execution_infra_store import resolve_environments

        try:
            return resolve_environments(None if context is None else context.database)
        except ChipDesignError as exc:
            raise HTTPException(503, f"执行环境注册表不可用（{exc.code}）") from exc

    def load_environment(
        environment_id: str, version: int | None
    ) -> tuple[str, ExecutionEnvironment | None]:
        """单条读取，降级与来源口径与 :func:`load_environments` 一致。"""
        from app.persistence.execution_infra_store import resolve_environment

        try:
            return resolve_environment(
                None if context is None else context.database,
                environment_id,
                version=version,
            )
        except ChipDesignError as exc:
            raise HTTPException(503, f"执行环境注册表不可用（{exc.code}）") from exc

    @app.get("/api/v3/implementation/environments", tags=["Implementation"])
    def list_environments(
        status: str | None = Query(None, description="按状态筛选: active/deprecated/draft/archived"),
    ) -> dict:
        """列出已登记的执行环境。

        ``source`` 告知调用方这份清单到底来自平台库还是内置示例，
        避免“能读到东西”被误读成“注册表已持久化”。
        """
        from app.sandbox.environment import EnvironmentStatus

        source, envs = load_environments()
        if status:
            try:
                s = EnvironmentStatus(status)
                envs = [e for e in envs if e.status == s]
            except ValueError as exc:
                raise HTTPException(400, f"未知状态: {status}") from exc
        return {
            "environments": [
                {
                    "environment_id": e.environment_id,
                    "name": e.name,
                    "description": e.description,
                    "runtime_type": e.runtime_type,
                    "image_reference": e.image_reference,
                    "image_digest": e.image_digest,
                    "toolchain": {
                        "tools": [
                            {"name": t.name, "version": t.version, "binary": t.binary}
                            for t in e.toolchain.tools
                        ],
                    },
                    "capability_bindings": list(e.capability_bindings),
                    "resource_profile_id": e.resource_profile_id,
                    "security_profile_id": e.security_profile_id,
                    "version": e.version,
                    "status": e.status.value,
                }
                for e in envs
            ],
            "total": len(envs),
            "source": source,
        }

    @app.get("/api/v3/implementation/environments/{environment_id}", tags=["Implementation"])
    def get_environment(environment_id: str, version: int | None = Query(None)) -> dict:
        """获取单个环境的详细信息（同样带 ``source``）。"""
        source, env = load_environment(environment_id, version)
        if env is None:
            raise HTTPException(404, f"环境未登记: {environment_id}")
        return {
            "environment_id": env.environment_id,
            "name": env.name,
            "description": env.description,
            "runtime_type": env.runtime_type,
            "image_reference": env.image_reference,
            "image_digest": env.image_digest,
            "pinned_reference": env.pinned_reference,
            "source": source,
            "toolchain": {
                "tools": [
                    {"name": t.name, "version": t.version, "binary": t.binary, "probe_command": t.probe_command}
                    for t in env.toolchain.tools
                ],
            },
            "capability_bindings": list(env.capability_bindings),
            "resource_profile_id": env.resource_profile_id,
            "security_profile_id": env.security_profile_id,
            "version": env.version,
            "status": env.status.value,
            "created_at": env.created_at.isoformat(),
            "updated_at": env.updated_at.isoformat(),
        }

    @app.get("/api/v3/implementation/resource-profiles", tags=["Implementation"])
    def list_resource_profiles() -> dict:
        """列出所有资源配置档案。"""
        from app.sandbox.environment import BUILTIN_RESOURCE_PROFILES
        return {
            "profiles": [
                {
                    "profile_id": p.profile_id,
                    "display_name": p.display_name,
                    "description": p.description,
                    "cpus": p.cpus,
                    "memory_mib": p.memory_mib,
                    "memory_swap_mib": p.memory_swap_mib,
                    "pids_limit": p.pids_limit,
                    "timeout_s": p.timeout_s,
                    "tmpfs_size_mib": p.tmpfs_size_mib,
                }
                for p in BUILTIN_RESOURCE_PROFILES.values()
            ],
            "total": len(BUILTIN_RESOURCE_PROFILES),
        }

    @app.get("/api/v3/implementation/security-profiles", tags=["Implementation"])
    def list_security_profiles() -> dict:
        """列出所有安全策略档案。"""
        from app.sandbox.environment import BUILTIN_SECURITY_PROFILES
        return {
            "profiles": [
                {
                    "profile_id": p.profile_id,
                    "display_name": p.display_name,
                    "description": p.description,
                    "read_only_rootfs": p.read_only_rootfs,
                    "network_policy": p.network_policy.value,
                    "cap_drop_all": p.cap_drop_all,
                    "no_new_privileges": p.no_new_privileges,
                    "run_as_non_root": p.run_as_non_root,
                    "device_access": p.device_access,
                }
                for p in BUILTIN_SECURITY_PROFILES.values()
            ],
            "total": len(BUILTIN_SECURITY_PROFILES),
        }

    # ------------------------------------------------------------------
    # ORFS 提交与轮询（Phase 12，演示级；提交即落库，后台有界执行）
    # ------------------------------------------------------------------

    def _orfs_scope(
        ctx: EnterpriseContext, *, tenant: str, project: str, workspace: str | None
    ) -> ResourceScope:
        """解析写/读共用的作用域；工作区存在则用带 owner 的完整范围。

        必须保证同一组 ``tenant/project/workspace`` 在提交与轮询时算出同一个
        ``scope_key``，否则跨请求读回会被当作“不存在”。
        """
        if workspace:
            return ctx.spaces.resolve_workspace(tenant, project, workspace)
        return ResourceScope.project_scope(tenant, project)

    def _require_manager() -> OrfsRunManager:
        mgr = getattr(app.state, "orfs_run_manager", None)
        if not isinstance(mgr, OrfsRunManager):
            raise HTTPException(503, "ORFS 后端执行未配置（缺少企业上下文）")
        return mgr

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/implementation/run-setup",
        response_model=RunSetupView,
        tags=["Implementation"],
    )
    def run_setup(
        tenant: str, project: str, workspace: str, request: Request, response: Response,
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> RunSetupView:
        scope = _orfs_scope(context, tenant=tenant, project=project, workspace=workspace)
        context.authz.authorize(
            identity.principal, scope, Action.READ, target_type="implementation_setup",
            request_id=request_id(request),
        )
        response.headers["Cache-Control"] = "no-store"
        saved = project_default(context.database, scope)
        flow_id = saved or ASIC_ORFS_FLOW.flow_id
        is_orfs = flow_id == ASIC_ORFS_FLOW.flow_id
        return RunSetupView(
            flow_id=flow_id, version=ASIC_ORFS_FLOW.version if is_orfs else None,
            source="project" if saved else "compatibility",
            form="orfs" if is_orfs else None,
            available=is_orfs and isinstance(getattr(app.state, "orfs_run_manager", None), OrfsRunManager)
            and assets is not None,
        )

    if os.environ.get("CDA_WORKFLOW_EVOLUTION") == "1":
        @app.post(
            "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/physical-exploration/preview",
            response_model=OrfsExplorePreview, tags=["Implementation"],
        )
        def preview_orfs_exploration(
            tenant: str, project: str, workspace: str, design_id: str,
            payload: OrfsExploreRequest, request: Request,
            identity: Identity = Depends(require_csrf),
            context: EnterpriseContext = Depends(get_context),
        ) -> OrfsExplorePreview:
            scope = _orfs_scope(context, tenant=tenant, project=project, workspace=workspace)
            context.authz.authorize(
                identity.principal, scope, Action.CREATE_RUN, target_type="orfs_run",
                target_id=design_id, request_id=request_id(request),
            )
            manager = _require_manager()
            return explore_orfs(
                payload, design_id=design_id,
                load=lambda run_id: manager.get_run(scope=scope, run_id=run_id),
                read=context.artifacts.authoritative_view().read_bytes,
                client=web_selection(request, context, identity, scope, Action.CREATE_RUN,
                                     categories=("reports",)).client,
            )

    @app.post(
        "/api/v3/implementation/orfs-runs",
        response_model=OrfsRunView,
        status_code=202,
        tags=["Implementation"],
    )
    def submit_orfs_run(
        payload: OrfsRunRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> OrfsRunView:
        """提交一次 ORFS 后端运行：落一行 ``pending`` 后立即返回，不等 flow 跑完。"""
        mgr = _require_manager()
        scope = _orfs_scope(
            context,
            tenant=payload.tenant,
            project=payload.project,
            workspace=payload.workspace,
        )
        run_id = uuid.uuid4().hex
        context.authz.require_executable_workspace(
            identity.principal,
            scope,
            Action.CREATE_RUN,
            target_type="orfs_run",
            target_id=run_id,
            request_id=request_id(request),
        )
        if payload.flow_version is not None and payload.flow_version != ASIC_ORFS_FLOW.version:
            raise ConflictError("ORFS 流程版本已更新，请刷新运行配置", version=ASIC_ORFS_FLOW.version)
        if assets is None:
            raise HTTPException(503, "ORFS submission requires the immutable design revision service")
        # Load the source from the pinned revision on the server. Never trust browser-supplied RTL
        # bytes alongside a revision ID: those bytes could otherwise diverge from the recorded input.
        snapshot = assets.read(scope=scope, design_id=payload.design_id, revision_id=payload.revision_id)
        source, _structure = assets.documents(snapshot)
        if source.top_module != payload.top:
            raise ConflictError("ORFS top module must match the selected immutable revision")
        selected_file = next((item for item in source.files if item.path == payload.rtl_path), None)
        if selected_file is None or selected_file.role != "source":
            raise InvalidRequestError("RTL path is not a source file in the selected revision", path=payload.rtl_path)
        rtl_source = assets.objects.read_ref(selected_file.artifact)
        if not rtl_source.strip():
            raise ConflictError("The selected immutable RTL source file is empty", path=payload.rtl_path)
        proposal = payload.change.proposal if payload.change else None
        if proposal:
            for action in (Action.VIEW_EXECUTION, Action.DOWNLOAD_ARTIFACT):
                context.authz.authorize(identity.principal, scope, action, target_type="orfs_run",
                                        target_id=proposal.baseline_run_id, request_id=request_id(request))
            validate_trial(mgr.get_run(scope=scope, run_id=proposal.baseline_run_id), proposal,
                           inputs=payload.model_dump(exclude={"tenant", "project", "workspace", "change", "flow_version"}),
                           rtl_checksum=sha256_of(rtl_source), artifacts=assets.objects.artifacts if proposal.placement else None)
        try:
            submission = mgr.submit(
                physical_change=proposal.model_dump(mode="json") if proposal else None,
                scope=scope,
                run_id=run_id,
                design_id=payload.design_id,
                revision_id=payload.revision_id,
                rtl_path=payload.rtl_path,
                requested_by=identity.principal.subject,
                authorization=delegation(identity, scope),
                rtl_source=rtl_source,
                top=payload.top,
                platform=payload.platform,
                clock_port=payload.clock_port,
                clock_period_ns=payload.clock_period_ns,
                core_utilization=payload.core_utilization,
            )
        except ConflictError as exc:
            # 在飞已满 / RTL 为空或超界：属“当前不能接受”，409 而非 500。
            raise HTTPException(409, str(exc)) from exc
        return _record_to_view(submission.record)

    @app.get(
        "/api/v3/implementation/orfs-runs",
        response_model=OrfsRunList,
        tags=["Implementation"],
    )
    def list_orfs_runs(
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str = Query(min_length=1, max_length=24),
        workspace: str | None = Query(default=None, max_length=24),
        design_id: str | None = Query(default=None, min_length=8, max_length=64),
        limit: int = Query(default=20, ge=1, le=200),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> OrfsRunList:
        """列出当前作用域内最近的 ORFS 提交（含失败历史，不覆盖）。"""
        mgr = _require_manager()
        scope = _orfs_scope(
            context, tenant=tenant, project=project, workspace=workspace
        )
        context.authz.authorize(
            identity.principal,
            scope,
            Action.READ,
            target_type="orfs_run",
            request_id=request_id(request),
        )
        records = mgr.list_runs(scope=scope, limit=limit, design_id=design_id)
        return OrfsRunList(runs=[_record_to_view(r) for r in records], total=len(records))

    @app.get(
        "/api/v3/implementation/orfs-runs/{run_id}",
        response_model=OrfsRunView,
        tags=["Implementation"],
    )
    def get_orfs_run(
        run_id: str,
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str = Query(min_length=1, max_length=24),
        workspace: str | None = Query(default=None, max_length=24),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> OrfsRunView:
        """按 ``run_id`` 取一次提交的当前状态（客户端轮询至终态）。"""
        mgr = _require_manager()
        scope = _orfs_scope(
            context, tenant=tenant, project=project, workspace=workspace
        )
        context.authz.authorize(
            identity.principal,
            scope,
            Action.READ,
            target_type="orfs_run",
            target_id=run_id,
            request_id=request_id(request),
        )
        try:
            record = mgr.get_run(scope=scope, run_id=run_id)
        except ChipDesignError as exc:
            raise HTTPException(500, f"ORFS 运行读取失败: {exc}") from exc
        if record is None:
            raise HTTPException(404, f"ORFS 运行不存在或不属于当前作用域: {run_id}")
        return _record_to_view(record)

    @app.get(
        "/api/v3/implementation/orfs-runs/{run_id}/artifacts/{name}",
        response_class=Response,
        tags=["Implementation"],
    )
    def download_orfs_artifact(
        run_id: str,
        name: str,
        request: Request,
        tenant: str = Query(min_length=1, max_length=24),
        project: str = Query(min_length=1, max_length=24),
        workspace: str | None = Query(default=None, max_length=24),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> Response:
        """读取一次 ORFS 运行中已归档的产物正文（按作用域与下载权限隔离）。"""
        if not NAME_PATTERN.match(name or "") or ".." in name:
            raise InvalidRequestError("Artifact name 非法", name=name)
        mgr = _require_manager()
        scope = _orfs_scope(
            context, tenant=tenant, project=project, workspace=workspace
        )
        context.authz.authorize(
            identity.principal,
            scope,
            Action.DOWNLOAD_ARTIFACT,
            target_type="orfs_artifact",
            target_id=f"{run_id}:{name}",
            request_id=request_id(request),
        )
        try:
            record = mgr.get_run(scope=scope, run_id=run_id)
        except ChipDesignError as exc:
            raise HTTPException(500, f"ORFS 运行读取失败: {exc}") from exc
        if record is None:
            raise HTTPException(404, f"ORFS 运行不存在或不属于当前作用域: {run_id}")
        if record.report is None or name not in record.report.artifacts:
            raise ArtifactNotFoundError("ORFS 产物不存在", run_id=run_id, name=name)
        ref: ArtifactRef = record.report.artifacts[name]
        read_bytes = getattr(context.artifacts, "read_authoritative_bytes", context.artifacts.read_bytes)
        data = read_bytes(ref)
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
