"""受管容器有限恢复（C 批）：对账与收口，不删除、不全局 prune。

边界：

* 只处理**平台已登记**的容器：``platform_executions`` 中未终态的行；
* daemon 里存在但数据库没有的受管容器只**报告**为孤儿，是否处理由运维决定；
* 数据库有、daemon 已不存在时保留 ``unknown``，不臆造退出原因；
* 收口写入沿用执行时的 ``fencing_token``：作业已被新 attempt 接管时写回会被
  拒绝（``ConflictError``），恢复过程不会覆盖更新的真相。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.errors import ChipDesignError
from app.events.store import EventStore
from app.observability.logging import get_logger
from app.sandbox.controller import HostSandboxController
from app.sandbox.models import (
    ContainerInspection,
    ContainerState,
    FailureClass,
    classify_failure,
)
from app.sandbox.storage import ExecutionRecord, ExecutionStore

logger = get_logger("sandbox.recovery")

#: 单次扫描最多对账的容器数：恢复是运维动作，不做全量遍历。
RECOVERY_LIMIT = 500
_TERMINAL = frozenset({ContainerState.EXITED, ContainerState.DEAD})


@dataclass(frozen=True)
class RecoveryAction:
    """一次把悬空 execution 收口为终态的记录。"""

    execution_id: str
    container_id: str
    state: ContainerState
    exit_code: int | None
    failure_class: FailureClass


@dataclass(frozen=True)
class RecoveryReport:
    scanned: int
    finalized: tuple[RecoveryAction, ...]
    still_running: tuple[str, ...]
    missing: tuple[str, ...]
    orphans: tuple[ContainerInspection, ...]


class SandboxRecovery:
    """一个有界的恢复扫描；可在 CLI/定时任务里调用。"""

    def __init__(
        self,
        controller: HostSandboxController,
        executions: ExecutionStore,
        *,
        events: EventStore | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._controller = controller
        self._executions = executions
        self._events = events
        self._clock = clock or (lambda: datetime.now(UTC))

    def scan(self, *, limit: int = RECOVERY_LIMIT) -> RecoveryReport:
        if limit < 1:
            limit = 1
        known = self._executions.known_container_ids(limit=limit)
        orphans = self._controller.recoverable_orphans(known)
        finalized: list[RecoveryAction] = []
        running: list[str] = []
        missing: list[str] = []
        for container_id in sorted(known):
            record = self._executions.find_by_container(container_id)
            if record is None or record.finished_at is not None:
                continue
            inspection = self._inspect(container_id)
            if inspection is None:
                # daemon 已无此容器：不猜退出码，保持未知，等人工核对。
                missing.append(record.execution_id)
                continue
            if inspection.state in _TERMINAL:
                action = self._finalize(record, inspection)
                if action is not None:
                    finalized.append(action)
                continue
            running.append(record.execution_id)
        return RecoveryReport(
            scanned=len(known),
            finalized=tuple(finalized),
            still_running=tuple(running),
            missing=tuple(missing),
            orphans=tuple(orphans),
        )

    # ------------------------------------------------------------------ 内部

    def _inspect(self, container_id: str) -> ContainerInspection | None:
        try:
            return self._controller.inspect(container_id)
        except ChipDesignError:
            return None

    def _finalize(
        self, record: ExecutionRecord, inspection: ContainerInspection
    ) -> RecoveryAction | None:
        failure = classify_failure(
            exit_code=inspection.exit_code,
            oom_killed=inspection.oom_killed,
        )
        try:
            self._executions.finish(
                record.execution_id,
                fencing_token=record.fencing_token,
                state=inspection.state,
                exit_code=inspection.exit_code,
                failure_class=failure,
                oom_killed=inspection.oom_killed,
                now=self._clock(),
            )
        except ChipDesignError:
            # 已终态 / fencing 过期：说明有更新的真相，保留它。
            logger.warning(
                "恢复收口被拒绝（已终态或 fencing 过期）",
                extra={"execution_id": record.execution_id},
            )
            return None
        self._emit(record, inspection, failure)
        return RecoveryAction(
            execution_id=record.execution_id,
            container_id=record.container_id,
            state=inspection.state,
            exit_code=inspection.exit_code,
            failure_class=failure,
        )

    def _emit(
        self,
        record: ExecutionRecord,
        inspection: ContainerInspection,
        failure: FailureClass,
    ) -> None:
        if self._events is None:
            return
        try:
            self._events.append_now(
                scope=record.scope,
                # 与执行器一致：重跑沿用 base_run_id（未知时退回 job_id）。
                run_id=record.job_id,
                kind="recovery_attempt",
                payload={
                    "execution_id": record.execution_id,
                    "container": record.container_id,
                    "state": inspection.state.value,
                    "failure_class": failure.value,
                },
                job_id=record.job_id,
            )
        except ChipDesignError:
            logger.warning(
                "恢复事件写入失败", extra={"execution_id": record.execution_id}
            )


__all__ = ["RECOVERY_LIMIT", "RecoveryAction", "RecoveryReport", "SandboxRecovery"]
