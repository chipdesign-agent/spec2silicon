"""企业 v3 执行面（C 批）：作业提交/查询/取消、SSE 事件流与资源日志读取。

边界：

* 本模块只做授权、参数校验与数据传输；调度在 ``app.scheduling``，容器在
  ``app.sandbox``，事件在 ``app.events``；
* 客户端只能选择部署登记的命令名，argv 由 :class:`JobCommandPolicy` 解析，
  不接受请求体里的自由命令；
* SSE 每轮重新解析会话/令牌并重新授权：会话失效或撤权立即断连；
* 日志只按 Artifact 引用键读取，拒绝绝对路径与 ``..``，单次读取有界。
"""

from __future__ import annotations

import asyncio
import os
import re
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.schemas import (
    ExecutionMetricsView,
    ExecutionView,
    JobCancelResponse,
    JobListView,
    JobSubmitRequest,
    JobSubmitResponse,
    JobView,
    ResourceSampleView,
    RunEventPage,
    RunEventView,
)
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import (
    ChipDesignError,
    ConfigurationError,
    DesignBindingRequiredError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.events.store import EventStore, format_keepalive, parse_last_event_id
from app.observability.logging import get_logger
from app.persistence.platform_db import PlatformDatabase
from app.sandbox.controller import DEFAULT_PREVIEW_BYTES
from app.sandbox.models import ContainerState
from app.sandbox.storage import ExecutionRecord, ExecutionStore, MetricsStore
from app.scheduling.commands import JobCommandPolicy
from app.scheduling.design_jobs import simulation_input
from app.scheduling.models import IDEMPOTENCY_PATTERN, JOB_ID_PATTERN, JobRecord, JobState
from app.scheduling.queue import JobQueue
from app.security.authorization import Action
from app.security.redaction import redact_text
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope, Role
from app.storage.artifact_store import ArtifactStore
from app.workflow.unified.profiles import SingleStageJobSubmission
from app.workflow.unified.runs import LogicalRunStore

logger = get_logger("api.v3.execution")

#: 与执行器约定的日志根目录；必须与 Worker 侧 ``log_root`` 一致。
LOG_ROOT_ENV = "CDA_JOB_LOG_ROOT"
LOG_ROOT_DIRNAME = "execution-logs"

SSE_POLL_S = 0.5
SSE_KEEPALIVE_S = 15.0
SSE_RECHECK_S = 5.0
SSE_PAGE = 200

EXECUTION_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


def register_execution_routes(
    app: FastAPI,
    *,
    database: PlatformDatabase,
    settings: EnterpriseSettings,
    artifacts: ArtifactStore,
    commands: JobCommandPolicy | None = None,
    logical_runs: LogicalRunStore | None = None,
    single_stage: SingleStageJobSubmission | None = None,
) -> None:
    """在工作区路径下挂载作业/事件/资源路由。"""

    jobs = JobQueue(database)
    events = EventStore(database)
    executions = ExecutionStore(database)
    metrics = MetricsStore(database)
    policy = commands or JobCommandPolicy.from_env()
    designs = DesignService(DesignStore(database), artifacts)
    log_root = _log_root(settings)

    # ------------------------------------------------------------------ 作业

    @app.post(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/jobs",
        response_model=JobSubmitResponse,
        status_code=202,
    )
    def submit_job(
        tenant: str,
        project: str,
        workspace: str,
        payload: JobSubmitRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> JobSubmitResponse:
        scope = _workspace_scope(context, tenant, project, workspace)
        if settings.unified_scratch_image_id is not None:
            context.authz.require_executable_workspace(
                identity.principal, scope, Action.CREATE_RUN, target_type="job", target_id=payload.command,
                request_id=request_id(request),
            )
            if single_stage is None:
                raise ConfigurationError("统一 Job 兼容入口缺少统一提交服务")
            if payload.design_revision_id is None:
                raise DesignBindingRequiredError("必须显式选择 design_revision_id，不能从草稿或 head 推断")
            key = request.headers.get("idempotency-key", "")
            if IDEMPOTENCY_PATTERN.fullmatch(key) is None:
                raise InvalidRequestError("统一 Job 兼容写入要求有效的 Idempotency-Key")
            command = policy.command_for(payload.command)
            if (command.design is None or payload.params or payload.priority != 0
                    or payload.stage not in {"run", "simulation"}):
                raise InvalidRequestError("统一 Job 兼容入口仅接受已登记的单阶段仿真和固定 Revision")
            from app.security.execution_authorization import delegation
            submitted, job = single_stage.submit(
                scope=scope, actor=identity.principal.subject, design_revision_id=payload.design_revision_id,
                authorization=delegation(identity, scope),
                registered_top=command.design, idempotency_key=key, resources=payload.resources,
                accept_clamp=payload.accept_clamp,
            )
            return JobSubmitResponse(
                job=JobView.from_record(job).model_copy(update={"reason": redact_text(job.reason)}),
                created=submitted.created, run_id=submitted.run.run_id, clamped=submitted.clamped,
            )
        _authorize(identity, context, scope, Action.CREATE_RUN, "job", payload.command, request)
        if payload.design_revision_id is None:
            raise DesignBindingRequiredError("必须显式选择 design_revision_id，不能从草稿或 head 推断")
        body = policy.approved_payload(
            payload.command, stage=payload.stage, params=payload.params
        )
        key = (request.headers.get("idempotency-key") or "").strip() or uuid.uuid4().hex
        if not IDEMPOTENCY_PATTERN.match(key):
            raise InvalidRequestError("Idempotency-Key 非法", value=key)
        snapshot = designs.read_revision(scope=scope, revision_id=payload.design_revision_id)
        simulation_input(body, snapshot)
        result = jobs.submit(
            scope=scope,
            subject=identity.principal.subject,
            idempotency_key=key,
            payload=body,
            resources=payload.resources,
            accept_clamp=payload.accept_clamp,
            priority=payload.priority,
            snapshot=snapshot,
        )
        if result.created:
            _emit(
                events,
                scope=scope,
                run_id=result.job.base_run_id or result.job.job_id,
                kind="job_queued",
                payload={
                    "job_id": result.job.job_id,
                    "command": payload.command,
                    "state": result.job.state.value,
                    "approved_cpus": result.job.approved.cpus,
                    "approved_memory_mib": result.job.approved.memory_mib,
                },
                job_id=result.job.job_id,
            )
        return JobSubmitResponse(
            job=JobView.from_record(result.job),
            created=result.created,
            clamped=result.clamped,
        )

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/jobs",
        response_model=JobListView,
    )
    def list_jobs(
        tenant: str,
        project: str,
        workspace: str,
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> JobListView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.READ, "job", "*", request)
        items = [JobView.from_record(job) for job in jobs.list_for_scope(scope, limit=limit)]
        return JobListView(items=items, total=len(items))

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/jobs/{job_id}",
        response_model=JobView,
    )
    def get_job(
        tenant: str,
        project: str,
        workspace: str,
        job_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> JobView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _hex_id(job_id, field="job_id")
        _authorize(identity, context, scope, Action.READ, "job", job_id, request)
        return JobView.from_record(_job_or_404(jobs, job_id, scope))

    @app.post(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/jobs/{job_id}/cancel",
        response_model=JobCancelResponse,
    )
    def cancel_job(
        tenant: str,
        project: str,
        workspace: str,
        job_id: str,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> JobCancelResponse:
        scope = _workspace_scope(context, tenant, project, workspace)
        _hex_id(job_id, field="job_id")
        _authorize(identity, context, scope, Action.CANCEL_RUN, "job", job_id, request)
        result = jobs.cancel(
            job_id,
            scope=scope,
            subject=identity.principal.subject,
            allow_any=_may_cancel_anyone(identity, scope),
        )
        return JobCancelResponse(
            job=JobView.from_record(result.job),
            canceled=result.canceled,
            detail=result.detail,
        )

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/jobs/{job_id}/executions",
        response_model=list[ExecutionView],
    )
    def list_executions(
        tenant: str,
        project: str,
        workspace: str,
        job_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> list[ExecutionView]:
        scope = _workspace_scope(context, tenant, project, workspace)
        _hex_id(job_id, field="job_id")
        _authorize(identity, context, scope, Action.READ, "job", job_id, request)
        _job_or_404(jobs, job_id, scope)
        return [
            ExecutionView.from_record(item)
            for item in executions.for_job(job_id, scope=scope)
        ]

    # ------------------------------------------------------------------ 事件流

    @app.get("/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{run_id}/events")
    def stream_events(
        tenant: str,
        project: str,
        workspace: str,
        run_id: str,
        request: Request,
        after_seq: int | None = Query(default=None, ge=0),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> StreamingResponse:
        scope = _workspace_scope(context, tenant, project, workspace)
        _hex_id(run_id, field="run_id")
        action = Action.VIEW_EXECUTION if logical_runs is not None else Action.READ
        _authorize(identity, context, scope, action, "run", run_id, request)
        _run_or_404(jobs, executions, run_id, scope, logical_runs=logical_runs)
        cursor = _start_seq(request, after_seq)
        if cursor > 0:
            # 客户端可能带着超出现有 seq 的 Last-Event-ID 重连；不做跳号假设。
            cursor = min(cursor, events.latest_seq(scope=scope, run_id=run_id))

        async def _pump():
            position = cursor
            idle = 0.0
            next_check = 0.0
            while True:
                if await request.is_disconnected():
                    return
                now = time.monotonic()
                if now >= next_check:
                    try:
                        await run_in_threadpool(_recheck, request, context, scope, run_id, action)
                    except ChipDesignError:
                        # 会话失效/撤权：结束连接，前端改走轮询并重新登录。
                        return
                    next_check = now + SSE_RECHECK_S
                try:
                    # 先观察终态再拉事件，避免在两次读取之间发布清单时漏发终态事件。
                    finished = await run_in_threadpool(
                        _round_finished, jobs, executions, run_id, scope, logical_runs=logical_runs,
                    )
                    page = await run_in_threadpool(
                        events.list,
                        scope=scope,
                        run_id=run_id,
                        after_seq=position,
                        limit=SSE_PAGE,
                    )
                except ChipDesignError:
                    return
                if page:
                    for event in page:
                        position = event.seq
                        yield event.as_sse()
                    idle = 0.0
                    if finished and len(page) < SSE_PAGE:
                        return
                elif finished:
                    return
                elif idle >= SSE_KEEPALIVE_S:
                    yield format_keepalive()
                    idle = 0.0
                else:
                    await asyncio.sleep(SSE_POLL_S)
                    idle += SSE_POLL_S

        return StreamingResponse(
            _pump(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{run_id}/events/page",
        response_model=RunEventPage,
    )
    def page_events(
        tenant: str,
        project: str,
        workspace: str,
        run_id: str,
        request: Request,
        after_seq: int = Query(default=0, ge=0),
        limit: int = Query(default=200, ge=1, le=500),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> RunEventPage:
        scope = _workspace_scope(context, tenant, project, workspace)
        _hex_id(run_id, field="run_id")
        action = Action.VIEW_EXECUTION if logical_runs is not None else Action.READ
        _authorize(identity, context, scope, action, "run", run_id, request)
        _run_or_404(jobs, executions, run_id, scope, logical_runs=logical_runs)
        page = events.list(scope=scope, run_id=run_id, after_seq=after_seq, limit=limit)
        return RunEventPage(
            run_id=run_id,
            items=[RunEventView.from_event(event) for event in page],
            latest_seq=events.latest_seq(scope=scope, run_id=run_id),
        )

    # ------------------------------------------------------------------ 执行观测

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/executions/{execution_id}/metrics",
        response_model=ExecutionMetricsView,
    )
    def execution_metrics(
        tenant: str,
        project: str,
        workspace: str,
        execution_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> ExecutionMetricsView:
        scope = _workspace_scope(context, tenant, project, workspace)
        _hex_id(execution_id, field="execution_id")
        _authorize(identity, context, scope, Action.READ, "execution", execution_id, request)
        record = _execution_or_404(executions, execution_id, scope)
        series = metrics.series(execution_id, limit=240)
        cpu = [item.cpu_percent for item in series if item.cpu_percent is not None]
        memory = [item.memory_used_mib for item in series if item.memory_used_mib is not None]
        return ExecutionMetricsView(
            execution=ExecutionView.from_record(record),
            samples=[ResourceSampleView.from_sample(item) for item in series],
            highest_cpu_percent=max(cpu) if cpu else None,
            highest_memory_mib=max(memory) if memory else None,
            peak_basis="sampled",
        )

    @app.get(
        "/api/v3/workspaces/{tenant}/{project}/{workspace}/executions/{execution_id}/logs"
    )
    def execution_logs(
        tenant: str,
        project: str,
        workspace: str,
        execution_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> PlainTextResponse:
        scope = _workspace_scope(context, tenant, project, workspace)
        _hex_id(execution_id, field="execution_id")
        _authorize(identity, context, scope, Action.READ, "execution", execution_id, request)
        record = _execution_or_404(executions, execution_id, scope)
        if not record.log_ref:
            raise ResourceNotFoundError("该 execution 没有日志", execution_id=execution_id)
        path = _log_path(log_root, record.log_ref)
        if not path.is_file():
            raise ResourceNotFoundError("日志文件已不存在", execution_id=execution_id)
        with path.open("rb") as handle:
            data = handle.read(DEFAULT_PREVIEW_BYTES)
        truncated = path.stat().st_size > len(data)
        # 预览是给人看的派生视图：宿主机路径/连接串在返回前统一脱敏，原文件不动。
        preview = redact_text(data.decode("utf-8", errors="replace"))
        return PlainTextResponse(
            content=preview,
            headers={
                "X-Log-Ref": record.log_ref,
                "X-Log-Truncated": "true" if truncated else "false",
                "X-Log-Bytes": str(len(data)),
            },
        )


# --------------------------------------------------------------------------- 内部工具


def _workspace_scope(
    context: EnterpriseContext, tenant: str, project: str, workspace: str
) -> ResourceScope:
    return context.spaces.resolve_workspace(
        _scope_id(tenant), _scope_id(project), _scope_id(workspace)
    )


def _scope_id(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise InvalidRequestError("作用域 ID 非法", value=value)
    return candidate


def _hex_id(value: str, *, field: str) -> str:
    """job_id / run_id / execution_id 都是 32 位小写十六进制。"""

    candidate = (value or "").strip()
    if not JOB_ID_PATTERN.match(candidate):
        raise InvalidRequestError(f"{field} 非法", value=value)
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


def _may_cancel_anyone(identity: Identity, scope: ResourceScope) -> bool:
    """工作区所有者与项目管理员可以取消他人作业；普通成员只能取消自己的。"""

    if identity.principal.subject == scope.owner:
        return True
    project_scope = ResourceScope.project_scope(scope.tenant, scope.project or "")
    return identity.principal.has_role(project_scope, Role.PROJECT_ADMIN)


def _job_or_404(jobs: JobQueue, job_id: str, scope: ResourceScope) -> JobRecord:
    record = jobs.get(job_id, scope=scope)
    if record is None:
        raise ResourceNotFoundError("作业不存在", job_id=job_id)
    return record


def _execution_or_404(
    executions: ExecutionStore, execution_id: str, scope: ResourceScope
) -> ExecutionRecord:
    if not EXECUTION_ID_PATTERN.match(execution_id or ""):
        raise InvalidRequestError("execution_id 非法", value=execution_id)
    record = executions.get(execution_id, scope=scope)
    if record is None:
        raise ResourceNotFoundError("execution 不存在", execution_id=execution_id)
    return record


def _run_or_404(
    jobs: JobQueue, executions: ExecutionStore, run_id: str, scope: ResourceScope,
    *, logical_runs: LogicalRunStore | None,
) -> None:
    if logical_runs is not None:
        if logical_runs.get(scope=scope, run_id=run_id) is not None:
            return
    elif executions.get(run_id, scope=scope) is not None or jobs.get(run_id, scope=scope) is not None:
        return
    raise ResourceNotFoundError("run 不存在", run_id=run_id)


def _round_finished(
    jobs: JobQueue, executions: ExecutionStore, run_id: str, scope: ResourceScope,
    *, logical_runs: LogicalRunStore | None,
) -> bool:
    if logical_runs is not None:
        run = logical_runs.get(scope=scope, run_id=run_id)
        if run is None:
            raise ResourceNotFoundError("run 不存在", run_id=run_id)
        return run.manifest is not None
    execution = executions.get(run_id, scope=scope)
    if execution is not None:
        return execution.finished_at is not None or execution.state in {
            ContainerState.EXITED,
            ContainerState.DEAD,
        }
    job = jobs.get(run_id, scope=scope)
    return job is not None and job.state is JobState.FINISHED


def _recheck(
    request: Request, context: EnterpriseContext, scope: ResourceScope, run_id: str, action: Action,
) -> None:
    """SSE 复用入口的身份解析；会话过期或撤权时结束连接。"""
    _authorize(get_identity(request, context), context, scope, action, "run", run_id, request)


def _start_seq(request: Request, after_seq: int | None) -> int:
    """``after_seq`` 优先，其次 ``Last-Event-ID``；两者都没有则从头开始。"""

    if after_seq is not None:
        return after_seq
    return parse_last_event_id(request.headers.get("last-event-id"))


def _emit(
    events: EventStore,
    *,
    scope: ResourceScope,
    run_id: str,
    kind: str,
    payload: dict[str, object],
    job_id: str | None,
) -> None:
    """事件是旁路证据：写失败不影响作业受理结论，但会记录告警。"""

    try:
        events.append_now(
            scope=scope, run_id=run_id, kind=kind, payload=payload, job_id=job_id
        )
    except ChipDesignError:
        logger.warning("作业事件写入失败", extra={"run_id": run_id, "kind": kind})


def _log_root(settings: EnterpriseSettings) -> Path:
    raw = (os.environ.get(LOG_ROOT_ENV) or "").strip()
    return Path(raw) if raw else settings.artifacts_root / LOG_ROOT_DIRNAME


def _log_path(root: Path, ref: str) -> Path:
    """只接受 root 下的相对引用；绝对路径与 ``..`` 一律拒绝。"""

    candidate = Path(ref)
    if candidate.is_absolute() or ".." in candidate.parts or not candidate.parts:
        raise InvalidRequestError("日志引用非法", ref=ref)
    resolved_root = root.resolve()
    resolved = (resolved_root / candidate).resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise InvalidRequestError("日志引用越出根目录", ref=ref)
    return resolved


__all__ = [
    "EXECUTION_ID_PATTERN",
    "LOG_ROOT_ENV",
    "SSE_KEEPALIVE_S",
    "SSE_PAGE",
    "register_execution_routes",
]
