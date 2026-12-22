"""Task 工作流、Task binding 与 Plan 完整输入的 IDE v1 路由。

薄控制器：鉴权、CAS 前置条件、DTO 投影都在这里，图语义与指针复核全在领域服务。
不得越过的边界（方案 §5.3）：

* 草稿与已发布版本是**两套独立存储**，改草稿永远不会改动已发布版本；
* 发布只接受服务端已存的草稿 head（配 ``If-Match``），客户端传不进 DAG；
* 校验把结构错误与环境不可用分栏返回，环境没接通不把用户的图判红；
* Plan 完整输入一经登记不可编辑——换内容只能新建 Plan 版本。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response

from app.api.v3.config import IDE_CURSOR_KEY_ENV
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.designs import _workspace_scope
from app.api.v3.ide_contract import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    CursorBinding,
    CursorCodec,
    CursorPosition,
    DraftPrecondition,
    EntityId,
    Page,
    require_if_match,
    resource_etag,
)
from app.api.v3.ide_designs import set_ide_headers
from app.api.v3.ide_routing import IdeJSONResponse, install_ide_routes
from app.api.v3.ide_verification_schemas import (
    BlockedNodeView,
    DiagnosticView,
    PlanFullInputCreatedView,
    PlanFullInputRequest,
    PlanFullInputView,
    TaskBindingUpdateRequest,
    TaskBindingView,
    WorkflowCapabilityEntry,
    WorkflowCapabilityListView,
    WorkflowDraftSaveRequest,
    WorkflowDraftView,
    WorkflowPublishRequest,
    WorkflowValidateRequest,
    WorkflowValidationView,
    WorkflowVersionCreatedView,
    WorkflowVersionSummaryView,
    WorkflowVersionView,
)
from app.api.v3.verification_tasks import PLANS, WORKSPACE_TASK
from app.errors import ConfigurationError, InvalidRequestError, ResourceNotFoundError
from app.models.rtl_bundle import text_bundle_digest
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanBindingRecord
from app.verification.task_service import VerificationTaskService
from app.verification.workflow_evolution import EvolutionRequest, EvolutionResult, WorkflowEvolution
from app.verification.workflow_models import (
    COMPILER_VERSION,
    TaskBindingRecord,
    WorkflowDraftRecord,
    WorkflowVersionRecord,
)
from app.verification.workflow_service import (
    VerificationWorkflowService,
    WorkflowValidationReport,
)

#: 旧 Plan 没有 schema 2 输入登记时的「空头」前置条件摘要：只用于算 ETag，
#: 永远不会被写进存储（真正的空 head 在 store 里是 ``checksum=""``）。
_ABSENT = text_bundle_digest({"ide_absent": 1})


def draft_etag(scope: ResourceScope, task_id: str, *, version: int, checksum: str) -> str:
    return resource_etag(
        resource=f"{scope.scope_key}/tasks/{task_id}/workflow/draft",
        precondition=DraftPrecondition(version=version, checksum=checksum),
    )


def binding_etag(scope: ResourceScope, task_id: str, record: TaskBindingRecord | None) -> str:
    if record is None:
        # 指针全部为空时的摘要：与 store 里 payload→checksum 的算法同源，
        # 因此「第一次 PUT」也能带上合法的 If-Match，不需要额外初始化端点。
        return resource_etag(
            resource=f"{scope.scope_key}/tasks/{task_id}/binding",
            precondition=DraftPrecondition(version=0, checksum=text_bundle_digest({
                "revision_id": None, "plan_version_id": None,
                "workflow_version_id": None, "simulator_profile_id": None,
            })),
        )
    return resource_etag(
        resource=f"{scope.scope_key}/tasks/{task_id}/binding",
        precondition=DraftPrecondition(version=record.binding_version, checksum=record.checksum),
    )


def validation_view(report: WorkflowValidationReport) -> WorkflowValidationView:
    return WorkflowValidationView(
        valid=report.valid,
        errors=tuple(DiagnosticView(**item.payload()) for item in report.errors),
        warnings=tuple(DiagnosticView(**item.payload()) for item in report.warnings),
        blocked=tuple(BlockedNodeView(**item) for item in report.blocked),
        node_count=report.node_count,
        edge_count=report.edge_count,
        dag_checksum=report.dag_checksum,
        batches=report.batches,
        compiler_version=COMPILER_VERSION,
    )


def summary_view(record: WorkflowVersionRecord) -> WorkflowVersionSummaryView:
    """版本列表行：只有索引信息，图正文留给详情接口（列表不搬 DAG）。"""

    graph = record.graph
    return WorkflowVersionSummaryView(
        workflow_version_id=record.workflow_version_id, task_id=record.task_id,
        design_id=record.design_id, version=record.version, checksum=record.checksum,
        dag_checksum=record.dag_checksum, compiler_version=record.compiler_version,
        message=record.message, created_by=record.created_by, created_at=record.created_at,
        node_count=len(graph.nodes), edge_count=len(graph.data_edges) + len(graph.control_edges),
    )


def version_view(record: WorkflowVersionRecord) -> WorkflowVersionView:
    graph = record.graph
    return WorkflowVersionView(
        workflow_version_id=record.workflow_version_id, task_id=record.task_id,
        design_id=record.design_id, version=record.version, checksum=record.checksum,
        dag_checksum=record.dag_checksum, compiler_version=record.compiler_version,
        message=record.message, created_by=record.created_by, created_at=record.created_at,
        node_count=len(graph.nodes), edge_count=len(graph.data_edges) + len(graph.control_edges),
        graph=graph, stages=record.stage_ids,
    )


def binding_view(record: TaskBindingRecord | None, *, task_id: str, design_id: str) -> TaskBindingView:
    if record is None:
        return TaskBindingView(task_id=task_id, design_id=design_id, binding_version=0,
                               checksum=text_bundle_digest({
                                   "revision_id": None, "plan_version_id": None,
                                   "workflow_version_id": None, "simulator_profile_id": None,
                               }))
    return TaskBindingView(
        task_id=record.task_id, design_id=record.design_id, revision_id=record.revision_id,
        plan_version_id=record.plan_version_id, workflow_version_id=record.workflow_version_id,
        simulator_profile_id=record.simulator_profile_id, binding_version=record.binding_version,
        checksum=record.checksum, updated_by=record.updated_by, updated_at=record.updated_at,
    )


def full_input_view(record: PlanBindingRecord) -> PlanFullInputView:
    return PlanFullInputView(
        plan_binding_id=record.plan_binding_id, task_id=record.task_id,
        design_id=record.design_id, plan_version_id=record.plan_version_id,
        pin=record.pin, checksum=record.checksum, created_by=record.created_by,
        created_at=record.created_at,
    )


def register_ide_workflow_routes(
    app: FastAPI,
    *,
    workflows: VerificationWorkflowService,
    tasks: VerificationTaskService,
    cursor_key: bytes | None = None,
    evolution: WorkflowEvolution | None = None,
) -> None:
    """工作流草稿/校验/发布 + Task binding + Plan 完整输入；本模块不执行 EDA。"""

    router = APIRouter(tags=["IDE Verification Workflow"], default_response_class=IdeJSONResponse)

    def codec() -> CursorCodec:
        # 未配置密钥时 fail-closed：不退化成无签名游标。
        if cursor_key is None:
            raise ConfigurationError("工作流版本分页需要配置游标签名密钥", env=IDE_CURSOR_KEY_ENV)
        return CursorCodec(cursor_key)

    def access(request: Request, identity: Identity, context: EnterpriseContext,
               action: Action) -> tuple[ResourceScope, str, str]:
        """鉴权后把 Task 归属的 Design 解析出来；跨 scope 的 Task 只说「不存在」。"""

        params = request.path_params
        task_id = str(params["task_id"])
        scope = _workspace_scope(context, params["tenant"], params["project"], params["workspace"])
        context.authz.authorize(
            identity.principal, scope, action,
            target_type="verification_task", target_id=task_id,
            request_id=request_id(request),
            require_workspace_member=action is Action.MANAGE_VERIFICATION_TASK,
        )
        task = tasks.get_for_scope(scope=scope, task_id=task_id)
        return scope, task.design_id, task_id

    def draft_head(scope: ResourceScope, design_id: str, task_id: str
                   ) -> tuple[int, str, WorkflowDraftRecord | None]:
        draft = workflows.get_draft(scope=scope, design_id=design_id, task_id=task_id)
        if draft is None:
            return 0, _ABSENT, None
        return draft.version, draft.checksum, draft

    def draft_view(scope: ResourceScope, task_id: str, design_id: str,
                   draft: WorkflowDraftRecord | None) -> WorkflowDraftView:
        if draft is None:
            return WorkflowDraftView(task_id=task_id, design_id=design_id, version=0,
                                     checksum=_ABSENT, base_version=0, graph=None)
        return WorkflowDraftView(
            task_id=task_id, design_id=design_id, version=draft.version,
            checksum=draft.checksum, semantic_checksum=draft.semantic_checksum,
            base_version=draft.base_version, graph=draft.graph, message=draft.message,
            updated_by=draft.created_by, updated_at=draft.created_at,
            validation=validation_view(workflows.validate(draft.graph)),
        )

    # ---------------------------------------------------------------- 草稿

    @router.get(f"{WORKSPACE_TASK}/workflow/draft", response_model=WorkflowDraftView)
    def get_draft(request: Request, response: Response, task_id: EntityId,
                  identity: Identity = Depends(get_identity),
                  context: EnterpriseContext = Depends(get_context)) -> WorkflowDraftView:
        scope, design_id, task_id = access(request, identity, context, Action.VIEW_DESIGN)
        version, checksum, draft = draft_head(scope, design_id, task_id)
        set_ide_headers(response, etag=draft_etag(scope, task_id, version=version, checksum=checksum))
        return draft_view(scope, task_id, design_id, draft)

    @router.put(f"{WORKSPACE_TASK}/workflow/draft", response_model=WorkflowDraftView)
    def put_draft(request: Request, response: Response, task_id: EntityId,
                  payload: WorkflowDraftSaveRequest,
                  identity: Identity = Depends(require_csrf),
                  context: EnterpriseContext = Depends(get_context)) -> WorkflowDraftView:
        scope, design_id, task_id = access(request, identity, context, Action.MANAGE_VERIFICATION_TASK)
        version, checksum, draft = draft_head(scope, design_id, task_id)
        require_if_match(request.headers.get("if-match"),
                         current_etag=draft_etag(scope, task_id, version=version, checksum=checksum))
        # 空 head 的 CAS 前置条件是存储里的空串，不是 DTO 用的占位摘要。
        saved, _created = workflows.save_draft(
            scope=scope, design_id=design_id, task_id=task_id, graph=payload.graph,
            expected_version=version,
            expected_checksum=checksum if draft is not None else "",
            actor=identity.principal.subject, now=datetime.now(UTC), message=payload.message,
        )
        set_ide_headers(response, etag=draft_etag(scope, task_id, version=saved.version,
                                                  checksum=saved.checksum))
        return draft_view(scope, task_id, design_id, saved)

    # ------------------------------------------------------------ 校验/发布

    if evolution is not None:
        @router.post(f"{WORKSPACE_TASK}/workflow/evolve", response_model=EvolutionResult)
        def evolve(request: Request, response: Response, task_id: EntityId,
                   payload: EvolutionRequest,
                   identity: Identity = Depends(require_csrf),
                   context: EnterpriseContext = Depends(get_context)) -> EvolutionResult:
            scope, design_id, task_id = access(request, identity, context, Action.MANAGE_VERIFICATION_TASK)
            version, checksum, draft = draft_head(scope, design_id, task_id)
            require_if_match(request.headers.get("if-match"),
                             current_etag=draft_etag(scope, task_id, version=version, checksum=checksum))
            if draft is None:
                raise InvalidRequestError("请先保存工作流基线")
            from app.api.v3.model_connections import web_selection
            selection = web_selection(request, context, identity, scope, Action.MANAGE_VERIFICATION_TASK,
                                      categories=("design", "reports"))
            result = evolution.propose(
                scope=scope, design_id=design_id, task_id=task_id, base=draft.graph,
                request=payload, client=selection.client,
            )
            set_ide_headers(response)
            return result

    @router.post(f"{WORKSPACE_TASK}/workflow/validate", response_model=WorkflowValidationView)
    def validate_graph(request: Request, response: Response, task_id: EntityId,
                       payload: WorkflowValidateRequest,
                       identity: Identity = Depends(get_identity),
                       context: EnterpriseContext = Depends(get_context)) -> WorkflowValidationView:
        # 无副作用：校验不落库，因此走读身份（与 POST structure/validate 同一先例）。
        scope, design_id, task_id = access(request, identity, context, Action.VIEW_DESIGN)
        graph = payload.graph
        if graph is None:
            graph = workflows.require_draft(scope=scope, design_id=design_id, task_id=task_id).graph
        set_ide_headers(response)
        return validation_view(workflows.validate(graph))

    @router.post(f"{WORKSPACE_TASK}/workflow/versions", response_model=WorkflowVersionCreatedView,
                 status_code=201, responses={200: {"model": WorkflowVersionCreatedView}})
    def publish(request: Request, response: Response, task_id: EntityId,
                payload: WorkflowPublishRequest,
                identity: Identity = Depends(require_csrf),
                context: EnterpriseContext = Depends(get_context)) -> WorkflowVersionCreatedView:
        scope, design_id, task_id = access(request, identity, context, Action.MANAGE_VERIFICATION_TASK)
        draft = workflows.require_draft(scope=scope, design_id=design_id, task_id=task_id)
        require_if_match(request.headers.get("if-match"),
                         current_etag=draft_etag(scope, task_id, version=draft.version,
                                                 checksum=draft.checksum))
        # 发布的就是这份 head：客户端无法提交另一张图来「顺便发布」。
        version, created, report = workflows.publish(
            scope=scope, design_id=design_id, task_id=task_id, graph=draft.graph,
            expected_version=draft.version, expected_checksum=draft.checksum,
            actor=identity.principal.subject, now=datetime.now(UTC), message=payload.message,
        )
        response.status_code = 201 if created else 200
        set_ide_headers(response)
        return WorkflowVersionCreatedView(
            created=created, version=version_view(version), validation=validation_view(report),
        )

    @router.get(f"{WORKSPACE_TASK}/workflow/versions",
                response_model=Page[WorkflowVersionSummaryView])
    def list_versions(request: Request, response: Response, task_id: EntityId,
                      limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
                      cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
                      identity: Identity = Depends(get_identity),
                      context: EnterpriseContext = Depends(get_context)) -> Page[WorkflowVersionSummaryView]:
        scope, design_id, task_id = access(request, identity, context, Action.VIEW_DESIGN)
        signer = codec()
        # 游标绑定 scope/主体/Task/排序：换条件必须重新查询，不能续翻。
        binding = CursorBinding(
            scope_key=scope.scope_key, subject=identity.principal.subject,
            resource=f"{scope.scope_key}/tasks/{task_id}/workflow/versions", filters={},
            sort="version:desc",
        )
        position = signer.decode(cursor, binding=binding) if cursor is not None else None
        if position is not None and position.version is None:
            raise InvalidRequestError("分页游标与排序不匹配，请重新查询")
        # 多取一条探测下一页；limit 已到存储上限时无法探测，退化为「满页即可能还有下一页」。
        probe = limit + 1 if limit < MAX_PAGE_LIMIT else limit
        records = workflows.list_versions(scope=scope, design_id=design_id, task_id=task_id,
                                          limit=probe,
                                          before_version=position.version if position else None)
        has_more = len(records) > limit if probe > limit else len(records) == limit
        items = records[:limit]
        next_cursor = None
        if has_more and items:
            next_cursor = signer.encode(
                CursorPosition(id=items[-1].workflow_version_id, version=items[-1].version),
                binding=binding)
        set_ide_headers(response)
        return Page[WorkflowVersionSummaryView](
            items=tuple(summary_view(record) for record in items), next_cursor=next_cursor,
            has_more=has_more,
        )

    @router.get(f"{WORKSPACE_TASK}/workflow/versions/{{workflow_version_id}}",
                response_model=WorkflowVersionView)
    def get_version(request: Request, response: Response, task_id: EntityId,
                    workflow_version_id: EntityId,
                    identity: Identity = Depends(get_identity),
                    context: EnterpriseContext = Depends(get_context)) -> WorkflowVersionView:
        scope, design_id, task_id = access(request, identity, context, Action.VIEW_DESIGN)
        record = workflows.get_version(scope=scope, design_id=design_id, task_id=task_id,
                                       workflow_version_id=workflow_version_id)
        set_ide_headers(response)
        return version_view(record)

    @router.get(f"{WORKSPACE_TASK}/workflow/capabilities",
                response_model=WorkflowCapabilityListView)
    def get_capabilities(request: Request, response: Response, task_id: EntityId,
                         identity: Identity = Depends(get_identity),
                         context: EnterpriseContext = Depends(get_context)
                         ) -> WorkflowCapabilityListView:
        access(request, identity, context, Action.VIEW_DESIGN)
        set_ide_headers(response)
        return WorkflowCapabilityListView(
            items=tuple(WorkflowCapabilityEntry(**entry) for entry in workflows.capabilities()),
            compiler_version=COMPILER_VERSION,
        )

    # ---------------------------------------------------------------- 绑定

    @router.get(f"{WORKSPACE_TASK}/binding", response_model=TaskBindingView)
    def get_binding(request: Request, response: Response, task_id: EntityId,
                    identity: Identity = Depends(get_identity),
                    context: EnterpriseContext = Depends(get_context)) -> TaskBindingView:
        scope, design_id, task_id = access(request, identity, context, Action.VIEW_DESIGN)
        record = workflows.get_binding(scope=scope, design_id=design_id, task_id=task_id)
        set_ide_headers(response, etag=binding_etag(scope, task_id, record))
        return binding_view(record, task_id=task_id, design_id=design_id)

    @router.put(f"{WORKSPACE_TASK}/binding", response_model=TaskBindingView)
    def put_binding(request: Request, response: Response, task_id: EntityId,
                    payload: TaskBindingUpdateRequest,
                    identity: Identity = Depends(require_csrf),
                    context: EnterpriseContext = Depends(get_context)) -> TaskBindingView:
        scope, design_id, task_id = access(request, identity, context, Action.MANAGE_VERIFICATION_TASK)
        current = workflows.get_binding(scope=scope, design_id=design_id, task_id=task_id)
        require_if_match(request.headers.get("if-match"),
                         current_etag=binding_etag(scope, task_id, current))
        record = workflows.set_binding(
            scope=scope, design_id=design_id, task_id=task_id,
            revision_id=payload.revision_id, plan_version_id=payload.plan_version_id,
            workflow_version_id=payload.workflow_version_id,
            simulator_profile_id=payload.simulator_profile_id,
            expected_version=0 if current is None else current.binding_version,
            actor=identity.principal.subject, now=datetime.now(UTC),
        )
        set_ide_headers(response, etag=binding_etag(scope, task_id, record))
        return binding_view(record, task_id=task_id, design_id=design_id)

    # -------------------------------------------------- Plan 完整输入（旁表）

    @router.get(f"{PLANS}/{{plan_version_id}}/full-input", response_model=PlanFullInputView)
    def get_full_input(request: Request, response: Response, task_id: EntityId,
                       plan_version_id: EntityId,
                       identity: Identity = Depends(get_identity),
                       context: EnterpriseContext = Depends(get_context)) -> PlanFullInputView:
        scope, design_id, _task_id = access(request, identity, context, Action.VIEW_DESIGN)
        record = workflows.get_plan_pin(scope=scope, design_id=design_id,
                                        plan_version_id=plan_version_id)
        if record is None:
            # 旧 Plan 没有旁表行：这是「没有登记」，不是「读失败」，也不能伪造一份。
            raise ResourceNotFoundError("该 Plan 版本没有登记完整输入", plan_version_id=plan_version_id)
        set_ide_headers(response)
        return full_input_view(record)

    @router.put(f"{PLANS}/{{plan_version_id}}/full-input",
                response_model=PlanFullInputCreatedView, status_code=201,
                responses={200: {"model": PlanFullInputCreatedView}})
    def pin_full_input(request: Request, response: Response, task_id: EntityId,
                       plan_version_id: EntityId, payload: PlanFullInputRequest,
                       identity: Identity = Depends(require_csrf),
                       context: EnterpriseContext = Depends(get_context)) -> PlanFullInputCreatedView:
        scope, design_id, task_id = access(request, identity, context, Action.MANAGE_VERIFICATION_TASK)
        binding_id, created = workflows.pin_plan(
            scope=scope, design_id=design_id, task_id=task_id, plan_version_id=plan_version_id,
            pin=payload.pin, actor=identity.principal.subject, now=datetime.now(UTC),
        )
        record = workflows.get_plan_pin(scope=scope, design_id=design_id,
                                        plan_version_id=plan_version_id)
        if record is None:  # pragma: no cover - 刚写入必然可读
            raise ResourceNotFoundError("完整输入登记后回读失败", plan_version_id=plan_version_id)
        response.status_code = 201 if created else 200
        set_ide_headers(response)
        return PlanFullInputCreatedView(created=created, binding=full_input_view(record))

    install_ide_routes(app, router)


__all__ = ["register_ide_workflow_routes"]
