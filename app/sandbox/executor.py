"""受管 Docker 执行器（C 批）：把一次领取变成一次受管 execution。

职责边界：

* 只执行**已批准**的镜像与参数：镜像来自部署配置，argv/mounts/stage 来自提交时
  写入作业的批准负载（不是此刻客户端可以改的字段）；
* 启动后核对容器实际资源，不匹配立即停止并拒绝执行；
* 执行期间每 2s 采样，结束后采集有界日志、inspect 证据，再写 execution 终态；
* 最终 ``JobOutcome`` 必须由注入的 ``verdict`` 决定：退出码 0 **不等于** PASS，
  结论必须来自原生报告解析（results.xml / sby / coverage 等）；
* 容器不自动 ``--rm``；只有显式 ``cleanup=True`` 且已确认退出才删除。
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.errors import (
    ChipDesignError,
    ConfigurationError,
    InvalidRequestError,
    IsolationUnavailableError,
)
from app.events.store import EventStore
from app.observability.logging import get_logger
from app.runtime.process import ProcessExecutor
from app.sandbox.controller import HostSandboxController, ResolvedImage
from app.sandbox.models import (
    ContainerInspection,
    ContainerRef,
    ContainerSpec,
    ContainerState,
    FailureClass,
    LogChunk,
    MountSpec,
    ResourceSample,
    classify_failure,
)
from app.sandbox.storage import ExecutionRecord, ExecutionStore, MetricsStore
from app.scheduling.models import ClaimResult, JobOutcome, JobRecord
from app.scheduling.worker import ExecutionResult

logger = get_logger("sandbox.executor")

#: 计划要求每 2s 采集 CPU/RAM。
SAMPLE_INTERVAL_S = 2.0
#: 启动后等待容器进入 running 的轮询上限。
START_POLL_S = 0.2
START_DEADLINE_S = 60.0


@dataclass(frozen=True)
class ExecutionOutcome:
    """执行器的原生证据摘要；``verdict`` 只能基于这些证据做结论。"""

    execution: ExecutionRecord
    inspection: ContainerInspection
    timed_out: bool
    log: LogChunk
    latest_sample: ResourceSample | None
    failure_class: FailureClass
    claim: ClaimResult | None = None


Verdict = Callable[[ExecutionOutcome], JobOutcome | ExecutionResult]


class ManagedDockerExecutor:
    """``JobExecutor`` 的受管实现；由 Worker 注入。"""

    def __init__(
        self,
        controller: HostSandboxController,
        executor: ProcessExecutor,
        *,
        image: str,
        executions: ExecutionStore,
        metrics: MetricsStore,
        events: EventStore,
        verdict: Verdict,
        log_root: Path | str,
        sample_interval_s: float = SAMPLE_INTERVAL_S,
        cleanup: bool = False,
        allow_image_pull: bool = True,
    ) -> None:
        if not image:
            raise ConfigurationError("受管执行器必须由部署配置批准镜像")
        if sample_interval_s < 0.5:
            raise ConfigurationError("采样间隔过小", sample_interval_s=sample_interval_s)
        self._controller = controller
        self._executor = executor
        self._image = image
        self._executions = executions
        self._metrics = metrics
        self._events = events
        self._verdict = verdict
        self._log_root = Path(log_root)
        self._interval = sample_interval_s
        self._cleanup = cleanup
        self._allow_image_pull = allow_image_pull

    def __call__(self, claim: ClaimResult) -> ExecutionResult:
        job = claim.job
        spec, stage = self._spec(claim)
        resolved = self._controller.resolve_image(self._image, pull=self._allow_image_pull)
        ref = self._controller.create(spec, image=resolved)
        record = self._executions.begin(
            scope=job.scope,
            subject=job.subject,
            job_id=job.job_id,
            attempt=claim.attempt.attempt,
            fencing_token=claim.lease.fencing_token,
            stage=stage,
            ref=ref,
            image_id=resolved.image_id,
            approved_cpus=spec.cpus,
            approved_memory_mib=spec.memory_mib,
        )
        self._event(job.scope, job, "execution_started", record, ref)
        try:
            self._controller.start(ref)
            self._executions.mark_running(
                record.execution_id, fencing_token=claim.lease.fencing_token
            )
            self._controller.verify_observed(ref, spec)
        except ChipDesignError:
            self._abort(record, ref, claim.lease.fencing_token)
            raise

        timed_out = False
        latest: ResourceSample | None = None
        deadline = time.monotonic() + job.approved.timeout_s
        inspection = self._controller.inspect(ref)
        while inspection.state in {ContainerState.CREATED, ContainerState.RUNNING}:
            sample = self._controller.sample(ref)
            if sample is not None:
                latest = sample
                self._metrics.record(record.execution_id, sample)
            if time.monotonic() >= deadline:
                timed_out = True
                break
            time.sleep(self._interval)
            inspection = self._controller.inspect(ref)

        if timed_out:
            self._controller.stop(ref)
            inspection = self._controller.inspect(ref)

        if inspection.state not in {ContainerState.EXITED, ContainerState.DEAD}:
            raise IsolationUnavailableError("未确认容器停止，拒绝收口或释放租约")

        sink = self._sink(job.scope.scope_key, job.job_id, claim.attempt.attempt)
        stream = self._controller.capture_logs(ref, sink=sink)
        log = self._controller.preview_logs(sink)
        failure = classify_failure(
            exit_code=inspection.exit_code,
            timed_out=timed_out,
            oom_killed=inspection.oom_killed,
            log_text=log.text,
        )
        finished = self._executions.finish(
            record.execution_id,
            fencing_token=claim.lease.fencing_token,
            state=inspection.state,
            exit_code=inspection.exit_code,
            failure_class=failure,
            oom_killed=inspection.oom_killed,
            log_ref=_relative_ref(sink, self._log_root),
            now=datetime.now(UTC),
        )
        self._event(
            job.scope,
            job,
            "execution_stopped",
            finished,
            ref,
            extra={
                "exit_code": inspection.exit_code,
                "failure_class": failure.value,
                "log_truncated": stream.truncated,
                "dropped_bytes": stream.dropped_bytes,
            },
        )
        outcome = ExecutionOutcome(
            execution=finished,
            inspection=inspection,
            timed_out=timed_out,
            log=log,
            latest_sample=latest,
            failure_class=failure,
            claim=claim,
        )
        try:
            verdict = self._verdict(outcome)
        except ChipDesignError as exc:
            verdict = ExecutionResult(
                outcome=JobOutcome.BLOCKED, reason=f"verdict_error:{exc.code}"
            )
        if self._cleanup and inspection.state in {ContainerState.EXITED, ContainerState.DEAD}:
            try:
                self._controller.remove(ref)
            except ChipDesignError:
                logger.warning("受管容器清理失败", extra={"container": ref.container_id})
        return ExecutionResult(
            outcome=verdict.outcome if isinstance(verdict, ExecutionResult) else verdict,
            reason=(verdict.reason if isinstance(verdict, ExecutionResult) else
                    failure.value if failure is not FailureClass.UNKNOWN else ""),
            # 停止由 controller 自己确认；未确认时保留资源租约。
            stop_confirmed_by="host_sandbox_controller",
        )

    # ------------------------------------------------------------------ 内部

    def _spec(self, claim: ClaimResult) -> tuple[ContainerSpec, str]:
        request = claim.job.request
        argv = request.get("argv")
        if not isinstance(argv, (list, tuple)) or not argv or len(argv) > 64:
            raise InvalidRequestError("作业缺少批准的 argv（拒绝用未登记命令执行）")
        if not all(isinstance(item, str) and item for item in argv):
            raise InvalidRequestError("批准的 argv 必须是字符串数组")
        stage = str(request.get("stage", "run"))[:32]
        workdir = str(request.get("workdir", "/"))
        mounts: list[MountSpec] = []
        raw_mounts = request.get("mounts", [])
        if not isinstance(raw_mounts, list) or len(raw_mounts) > 16:
            raise InvalidRequestError("批准的挂载列表非法")
        for item in raw_mounts:
            if not isinstance(item, Mapping):
                raise InvalidRequestError("挂载项必须是对象")
            mounts.append(
                MountSpec(
                    host_path=str(item.get("host_path", "")),
                    container_path=str(item.get("container_path", "")),
                    read_only=bool(item.get("read_only", True)),
                )
            )
        spec = ContainerSpec(
            job_id=claim.job.job_id,
            attempt=claim.attempt.attempt,
            fencing_token=claim.lease.fencing_token,
            tenant=claim.job.scope.tenant,
            project=claim.job.scope.project or "",
            workspace=claim.job.scope.workspace or "",
            subject=claim.job.subject,
            owner=claim.job.scope.owner or "",
            image=self._image,
            argv=tuple(str(item) for item in argv),
            mounts=tuple(mounts),
            cpus=claim.job.approved.cpus,
            memory_mib=claim.job.approved.memory_mib,
            workdir=workdir,
            user=_host_user(),
        )
        return spec, stage

    def _sink(self, scope_key: str, job_id: str, attempt: int) -> Path:
        safe_scope = scope_key.replace("/", "_")
        target = self._log_root / safe_scope / job_id
        target.mkdir(parents=True, exist_ok=True)
        return target / f"a{attempt}.log"

    def _event(
        self,
        scope,
        job: JobRecord,
        kind: str,
        record: ExecutionRecord,
        ref: ContainerRef,
        *,
        extra: dict[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "execution_id": record.execution_id,
            "stage": record.stage,
            "container": ref.container_id,
            "image_id": record.image_id,
        }
        if extra:
            payload.update(extra)
        try:
            self._events.append_now(
                scope=scope,
                # 与提交时的 run 键一致：重跑沿用 base_run_id，否则就是 job_id。
                run_id=job.base_run_id or job.job_id,
                kind=kind,
                payload=payload,
                job_id=job.job_id,
            )
        except ChipDesignError:
            # 事件失败不能反向改写 execution 结论。
            logger.warning("execution 事件写入失败", extra={"exe": record.execution_id})

    def _abort(self, record: ExecutionRecord, ref: ContainerRef, fencing_token: int) -> None:
        try:
            report = self._controller.stop(ref)
            inspection = self._controller.inspect(ref)
            if not report.stopped or inspection.state not in {
                ContainerState.EXITED, ContainerState.DEAD,
            }:
                raise IsolationUnavailableError("启动中止但容器停止未确认")
            self._executions.finish(
                record.execution_id,
                fencing_token=fencing_token,
                state=inspection.state,
                failure_class=FailureClass.UNKNOWN,
                log_ref=None,
                now=datetime.now(UTC),
            )
            logger.warning(
                "execution 启动中止",
                extra={"exe": record.execution_id, "stopped": report.stopped},
            )
        except ChipDesignError:
            logger.warning("execution 中止收口失败", extra={"exe": record.execution_id})


def _host_user() -> str:
    try:
        return f"{os.getuid()}:{os.getgid()}"
    except AttributeError:  # pragma: no cover - 仅非 POSIX
        return ""


def _relative_ref(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        # 不应发生（sink 由 _sink 在 root 下生成）；宁可不写引用也不泄露绝对路径。
        return path.name


__all__ = [
    "SAMPLE_INTERVAL_S",
    "ExecutionOutcome",
    "ManagedDockerExecutor",
    "Verdict",
]
