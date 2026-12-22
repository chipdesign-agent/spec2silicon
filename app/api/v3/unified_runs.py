"""工作区级统一运行 API；不读取或写入旧 V2 执行状态。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from fastapi import Depends, FastAPI, Header, Path, Query, Request, Response
from pydantic import Field, StrictBool, StrictInt, StringConstraints, model_validator

from app.api.v3.config import IDE_CURSOR_KEY_ENV
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import WORKSPACE_DESIGNS, _workspace_scope
from app.api.v3.ide_contract import CursorBinding, CursorCodec, CursorPosition, Page
from app.api.v3.schemas import ExecutionView, JobView
from app.errors import ConfigurationError, DesignBindingRequiredError, ResourceNotFoundError
from app.models.artifacts import NAME_PATTERN
from app.persistence.design_run_timeline import DesignRunTimelineStore
from app.sandbox.storage import ExecutionStore
from app.scheduling.models import JobOutcome, JobState, ResourceRequest
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.security.authorization import Action
from app.security.redaction import redact_text
from app.security.scope import ResourceScope
from app.workflow.unified.input_pin import RunInputPin
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.models import Contract, LogicalRun, Name, StableId, Stage, VerilogName, Workflow
from app.workflow.unified.orchestrator import Orchestrator
from app.workflow.unified.profiles import DEFAULT_RESOURCES, ManagedRunSubmission
from app.workflow.unified.runs import LogicalRunStore, RunQuery, WorkspaceOverview

WORKSPACE = "/api/v3/workspaces/{tenant}/{project}/{workspace}"
RUNS = f"{WORKSPACE}/runs"
RUN = f"{RUNS}/{{run_id}}"
MANIFEST = f"{RUN}/manifests/{{version}}"
RUN_JOB = f"{RUN}/jobs/{{job_id}}"
INPUT_PIN = f"{RUN}/input-pin"
ManifestVersion = Annotated[int, Path(ge=1, le=2**63 - 1)]
ArtifactName = Annotated[str, Path(max_length=128, pattern=NAME_PATTERN.pattern)]
IDEMPOTENCY_KEY = Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._:-]{1,128}$")
_STABLE_ID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
_RUN_STATE = Annotated[str, StringConstraints(
    pattern=r"^(QUEUED|RUNNING|CANCELING|PASSED|FAILED|BLOCKED|TIMEOUT|CANCELED)$"
)]
_RUN_ORDER = Annotated[str, Query(pattern=r"^(newest|oldest)$")]
_RUN_Q = Annotated[str | None, Query(max_length=128)]


class RunCreateRequest(Contract):
    design_revision_id: StableId | None = None
    profile: Name
    profile_version: StrictInt = Field(ge=1, le=2**31 - 1)
    top_module: VerilogName | None = None
    resources: ResourceRequest | None = None
    accept_clamp: StrictBool = False
    verification_task_id: StableId | None = None
    verification_plan_version_id: StableId | None = None

    @model_validator(mode="after")
    def complete_verification_reference(self) -> Self:
        if (self.verification_task_id is None) != (self.verification_plan_version_id is None):
            raise ValueError("Verification Task 与 Plan 必须同时提供或同时为空")
        return self


class RunCreateView(Contract):
    run: LogicalRun
    created: bool


class RunDetailView(Contract):
    run: LogicalRun
    stages: tuple[Stage, ...]
    workflow: Workflow


class RunInputPinView(Contract):
    """Run 的冻结输入；``pinned=False`` 只可能是 unified_16 之前的历史 Run。"""

    run_id: StableId
    pinned: bool
    pin: RunInputPin | None = None
    missing_dimensions: tuple[str, ...] = ()
    complete: bool = False

    @model_validator(mode="after")
    def pinned_matches_body(self) -> Self:
        if self.pinned != (self.pin is not None):
            raise ValueError("pinned 必须与冻结输入正文同时存在")
        if self.pin is None and (self.missing_dimensions or self.complete):
            raise ValueError("未固定的历史 Run 不得报告缺项或完整性")
        return self


class AttemptView(Contract):
    attempt_id: StableId
    attempt: int
    state: JobState
    outcome: JobOutcome | None
    reason: str
    worker_id: str
    started_at: datetime
    finished_at: datetime | None
    historical: bool


class RunJobView(Contract):
    job: JobView
    attempts: tuple[AttemptView, ...]
    containers: tuple[ExecutionView, ...]


class ToolCallView(Contract):
    ordinal: int
    command_key: str
    container_execution_id: StableId
    image_id: str
    trace_sha256: str
    started_at: datetime
    finished_at: datetime
    exit_code: int
    duration_s: float
    timed_out: bool


class WorkflowProfilesView(Contract):
    items: tuple[Workflow, ...]
    default_resources: ResourceRequest


class RunQueryView(Contract):
    """回显本次翻页绑定的条件；条件变了旧游标即失效。"""

    states: tuple[str, ...] = ()
    design_id: StableId | None = None
    workflow_id: Name | None = None
    query: str | None = Field(default=None, max_length=128)
    order: str
    limit: int = Field(ge=1, le=100)


class RunPageView(Page[LogicalRun]):
    total: int = Field(ge=0)
    filters: RunQueryView
    # 本页是否已覆盖命中的全部行。没配游标密钥时 has_more 永远是 false，
    # 调用方靠这个字段区分「真的到底」与「服务端翻页未配置而被截断」。
    complete: bool = False


_TIMELINE_STATE = Annotated[str, StringConstraints(
    pattern=r"^(QUEUED|PENDING|RUNNING|CANCELING|PASSED|SUCCEEDED|FAILED|BLOCKED|TIMEOUT|CANCELED)$"
)]


class DesignTimelineRunView(Contract):
    run_id: StableId
    run_kind: Literal["verification", "implementation"]
    design_id: StableId
    design_revision_id: StableId
    state: str
    flow: str
    runtime_profile: str | None = None
    platform: str | None = None
    created_at: datetime
    finished_at: datetime | None = None
    result_available: StrictBool


class DesignTimelineQueryView(Contract):
    states: tuple[str, ...] = ()
    query: str | None = Field(default=None, max_length=128)
    order: str
    limit: int = Field(ge=1, le=100)


class DesignTimelinePageView(Page[DesignTimelineRunView]):
    total: int = Field(ge=0)
    filters: DesignTimelineQueryView
    complete: bool = False


def register_unified_run_routes(
    app: FastAPI, *, runs: LogicalRunStore, submissions: ManagedRunSubmission | None,
    orchestrator: Orchestrator, attempts: UnifiedAttemptStore, manifests: RunManifestStore,
    executions: ExecutionStore, cursor_key: bytes | None = None,
    timeline: DesignRunTimelineStore | None = None,
) -> None:
    """挂载逻辑 Run 路由。

    ``submissions`` 为 None 时（没配执行镜像）只注册**只读**路由：历史 Run 的
    列表/详情/manifest/产物下载不依赖提交能力；提交与工作流目录才需要执行镜像。

    ``cursor_key`` 是 Run 列表游标的 HMAC 签名密钥；为 None 时列表仍按条件
    过滤并返回精确总量，但不发游标（不退回可伪造的明文 offset 分页）。
    """
    def visible_scope(
        tenant: str, project: str, workspace: str, request: Request,
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        return scope

    def current_run(run_id: StableId, scope: ResourceScope = Depends(visible_scope)) -> LogicalRun:
        run = runs.get(scope=scope, run_id=run_id)
        if run is None:
            raise ResourceNotFoundError("逻辑 Run 不存在")
        return run

    @app.get(f"{WORKSPACE}/workflow-profiles")
    def profiles(_scope: ResourceScope = Depends(visible_scope)) -> WorkflowProfilesView:
        # 没配执行镜像时没有受管工作流可提交：返回空目录，不假装有可提交流程。
        items = () if submissions is None else submissions.workflows()
        return WorkflowProfilesView(items=items, default_resources=DEFAULT_RESOURCES)

    @app.get(f"{WORKSPACE}/overview")
    def overview(
        request: Request, scope: ResourceScope = Depends(visible_scope),
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
        limit: int = Query(default=5, ge=1, le=20),
    ) -> WorkspaceOverview:
        context.authz.authorize(identity.principal, scope, Action.VIEW_DESIGN, request_id=request_id(request))
        return runs.overview(scope=scope, limit=limit)

    @app.get(RUNS, response_model=RunPageView)
    def list_runs(
        scope: ResourceScope = Depends(visible_scope),
        states: Annotated[tuple[_RUN_STATE, ...], Query()] = (),
        design_id: Annotated[_STABLE_ID | None, Query()] = None,
        workflow_id: Annotated[Name | None, Query()] = None, q: _RUN_Q = None,
        order: _RUN_ORDER = "newest", limit: Annotated[int, Query(ge=1, le=100)] = 50,
        cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
        identity: Identity = Depends(get_identity),
    ) -> RunPageView:
        """Run 列表：design/state/workflow 过滤与排序全部落在 SQL，不再取回 100 条本地筛。

        没配 ``IDE_CURSOR_KEY`` 时仍然过滤并给出精确总量，但 **不发游标**：
        明文 cursor 可被伪造，宁可只服务首页并用 ``complete=false`` 说明被截断。
        """
        oldest = order == "oldest"
        filters = RunQueryView(states=tuple(states), design_id=design_id, workflow_id=workflow_id,
                               query=q, order=order, limit=limit)
        if cursor_key is None:
            if cursor is not None:
                raise ConfigurationError("Run 翻页需要配置游标签名密钥", env=IDE_CURSOR_KEY_ENV)
            page = runs.page(scope=scope, request=RunQuery(
                states=filters.states, design_id=design_id, workflow_id=workflow_id, query=q,
                oldest_first=oldest, limit=limit,
            ))
            return RunPageView(items=page.items, next_cursor=None, has_more=False, count=page.total,
                               total=page.total, filters=filters, complete=page.total == len(page.items))
        signer = CursorCodec(cursor_key)
        binding = CursorBinding(
            scope_key=scope.scope_key, subject=identity.principal.subject,
            resource=f"{scope.scope_key}/runs", filters=filters.model_dump(mode="json"),
            sort=f"created_at:{'asc' if oldest else 'desc'}",
        )
        position = signer.decode(cursor, binding=binding) if cursor is not None else None
        page = runs.page(scope=scope, request=RunQuery(
            states=filters.states, design_id=design_id, workflow_id=workflow_id, query=q,
            oldest_first=oldest, limit=limit,
            after_created_at=position.created_at if position is not None else None,
            after_run_id=position.id if position is not None else None,
        ))
        next_cursor = None
        # 空页不得发续页游标：存储层已经保证这一点，路由再守一道，不把不一致送进响应模型。
        if page.items and page.next_run_id is not None and page.next_created_at is not None:
            next_cursor = signer.encode(
                CursorPosition(id=page.next_run_id, created_at=page.next_created_at), binding=binding,
            )
        return RunPageView(items=page.items, next_cursor=next_cursor, has_more=next_cursor is not None,
                           count=page.total, total=page.total, filters=filters,
                           complete=page.total == len(page.items))

    @app.get(f"{WORKSPACE_DESIGNS}/{{design_id}}/timeline", response_model=DesignTimelinePageView)
    def design_timeline(
        tenant: str, project: str, workspace: str, design_id: _STABLE_ID,
        states: Annotated[tuple[_TIMELINE_STATE, ...], Query()] = (),
        q: _RUN_Q = None, order: _RUN_ORDER = "newest",
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
        scope: ResourceScope = Depends(visible_scope),
        identity: Identity = Depends(get_identity),
    ) -> DesignTimelinePageView:
        if timeline is None:
            raise ConfigurationError("Design run timeline is not configured")
        oldest = order == "oldest"
        filters = DesignTimelineQueryView(states=tuple(states), query=q, order=order, limit=limit)
        position = None
        signer = None
        if cursor_key is None:
            if cursor is not None:
                raise ConfigurationError("Design timeline pagination requires the signed cursor key", env=IDE_CURSOR_KEY_ENV)
        else:
            signer = CursorCodec(cursor_key)
            binding = CursorBinding(
                scope_key=scope.scope_key,
                subject=identity.principal.subject,
                resource=f"{scope.scope_key}/designs/{design_id}/timeline",
                filters=filters.model_dump(mode="json"),
                sort=f"created_at:{'asc' if oldest else 'desc'}",
            )
            position = signer.decode(cursor, binding=binding) if cursor is not None else None
        page = timeline.page(
            scope=scope,
            design_id=design_id,
            states=filters.states,
            query=filters.query,
            oldest_first=oldest,
            limit=limit,
            after_created_at=position.created_at if position is not None else None,
            after_run_id=position.id if position is not None else None,
        )
        next_cursor = None
        if signer is not None and page.has_more and page.next_created_at is not None and page.next_run_id is not None:
            next_cursor = signer.encode(
                CursorPosition(id=page.next_run_id, created_at=page.next_created_at), binding=binding,
            )
        return DesignTimelinePageView(
            items=page.items,
            next_cursor=next_cursor,
            has_more=next_cursor is not None,
            count=page.total,
            total=page.total,
            filters=filters,
            complete=page.total == len(page.items),
        )

    @app.get(RUN)
    def run_detail(run: LogicalRun = Depends(current_run)) -> RunDetailView:
        return RunDetailView(run=run, stages=runs.stages(scope=run.scope, run_id=run.run_id),
                             workflow=runs.workflow(run))

    @app.get(INPUT_PIN)
    def run_input_pin(run: LogicalRun = Depends(current_run)) -> RunInputPinView:
        """只读回放；读不到就标“未固定”，绝不替历史 Run 补写一份猜测的输入。"""

        pin = runs.input_pin(scope=run.scope, run_id=run.run_id)
        if pin is None:
            return RunInputPinView(run_id=run.run_id, pinned=False)
        return RunInputPinView(
            run_id=run.run_id, pinned=True, pin=pin,
            missing_dimensions=pin.missing_dimensions(), complete=pin.complete,
        )

    @app.get(RUN_JOB)
    def run_job(job_id: StableId, run: LogicalRun = Depends(current_run)) -> RunJobView:
        job, records = attempts.job_history(run=run, job_id=job_id)
        containers = executions.for_job(job_id, scope=run.scope)
        identities = {(record.attempt, record.fencing_token) for record in records}
        return RunJobView(
            job=JobView.from_record(job).model_copy(update={"reason": redact_text(job.reason)}),
            attempts=tuple(AttemptView(
                attempt_id=record.attempt_id, attempt=record.attempt, state=record.state, outcome=record.outcome,
                reason=redact_text(record.reason), worker_id=record.worker_id,
                started_at=record.started_at, finished_at=record.finished_at,
                historical=record.attempt != job.attempt,
            ) for record in records),
            containers=tuple(ExecutionView.from_record(record) for record in containers
                             if (record.attempt, record.fencing_token) in identities and record.scope == run.scope),
        )

    @app.get(f"{RUN_JOB}/attempts/{{attempt_id}}/executions")
    def tool_calls(job_id: StableId, attempt_id: StableId,
                   run: LogicalRun = Depends(current_run)) -> tuple[ToolCallView, ...]:
        return tuple(ToolCallView(
            ordinal=record.ordinal, command_key=record.call.execution.command_key,
            container_execution_id=record.container_execution_id, image_id=record.image_id,
            trace_sha256=record.trace_sha256, started_at=record.call.started_at, finished_at=record.call.finished_at,
            exit_code=record.call.execution.exit_code, duration_s=record.call.execution.duration_s,
            timed_out=record.call.execution.timed_out,
        ) for record in attempts.recorded_calls(run=run, job_id=job_id, attempt_id=attempt_id))

    def authorized_download(
        request: Request, scope: ResourceScope = Depends(visible_scope),
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        context.authz.authorize(identity.principal, scope, Action.DOWNLOAD_ARTIFACT, target_type="run_evidence",
                                target_id=request.path_params["run_id"], request_id=request_id(request))
        return scope

    @app.get(MANIFEST, response_class=Response)
    def download_manifest(run_id: StableId, version: ManifestVersion,
                          scope: ResourceScope = Depends(authorized_download)) -> Response:
        ref, data = manifests.read_version(scope=scope, run_id=run_id, version=version)
        return _download(data, filename=ref.filename, checksum=ref.checksum, version=ref.version)

    @app.get(f"{MANIFEST}/stages/{{stage_id}}/artifacts/{{name}}", response_class=Response)
    def download_stage_artifact(
        run_id: StableId, version: ManifestVersion, stage_id: Name, name: ArtifactName,
        scope: ResourceScope = Depends(authorized_download),
    ) -> Response:
        ref, data = manifests.read_stage_artifact(scope=scope, run_id=run_id, version=version,
                                                  stage_id=stage_id, name=name)
        return _download(data, filename=ref.filename, checksum=ref.checksum, version=ref.version)

    # 提交需要执行镜像；只读历史 Run 的路由已在上面注册，不受此门禁影响。
    if submissions is not None:
        @app.post(f"{WORKSPACE_DESIGNS}/{{design_id}}/runs", status_code=202)
        def submit_run(
            tenant: str, project: str, workspace: str, design_id: StableId,
            payload: RunCreateRequest, request: Request, response: Response,
            key: Annotated[str, IDEMPOTENCY_KEY], identity: Identity = Depends(require_csrf),
            context: EnterpriseContext = Depends(get_context),
        ) -> RunCreateView:
            scope = _workspace_scope(context, tenant, project, workspace)
            context.authz.require_executable_workspace(
                identity.principal, scope, Action.CREATE_RUN, target_type="design", target_id=design_id,
                request_id=request_id(request),
            )
            if payload.design_revision_id is None:
                raise DesignBindingRequiredError("请先提交服务端草稿，并显式选择 design_revision_id")
            from app.security.execution_authorization import delegation
            result = submissions.submit(
                scope=scope, actor=identity.principal.subject, design_id=design_id,
                authorization=delegation(identity, scope),
                design_revision_id=payload.design_revision_id, idempotency_key=key,
                profile=payload.profile, version=payload.profile_version, resources=payload.resources,
                accept_clamp=payload.accept_clamp, top_module=payload.top_module,
                verification_task_id=payload.verification_task_id,
                verification_plan_version_id=payload.verification_plan_version_id,
            )
            response.status_code = 202 if result.created else 200
            return RunCreateView(run=result.run, created=result.created)

    @app.post(f"{RUN}/cancel")
    def cancel_run(
        request: Request, identity: Identity = Depends(require_csrf), run: LogicalRun = Depends(current_run),
        context: EnterpriseContext = Depends(get_context),
    ) -> LogicalRun:
        context.authz.require_executable_workspace(
            identity.principal, run.scope, Action.CANCEL_RUN, owner_subject=run.actor,
            target_type="run", target_id=run.run_id, request_id=request_id(request),
        )
        return orchestrator.request_cancellation(scope=run.scope, run_id=run.run_id)

    @app.post(f"{RUN_JOB}/retry")
    def retry_job(
        job_id: StableId, request: Request, identity: Identity = Depends(require_csrf),
        run: LogicalRun = Depends(current_run), context: EnterpriseContext = Depends(get_context),
    ) -> LogicalRun:
        context.authz.require_executable_workspace(
            identity.principal, run.scope, Action.RETRY_JOB, owner_subject=run.actor,
            target_type="job", target_id=job_id, request_id=request_id(request),
        )
        return attempts.retry(scope=run.scope, run_id=run.run_id, job_id=job_id)


def _download(data: bytes, *, filename: str, checksum: str, version: int) -> Response:
    return Response(content=data, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "X-Artifact-Checksum": checksum,
        "X-Artifact-Version": str(version), "ETag": f'"{checksum}"',
    })
