"""受管 execution 与资源采样的持久化（C 批）。

* execution 记录只存元数据与 Artifact 引用键，不存日志正文；
* 终态写回带 ``fencing_token`` 条件，迟到的旧 Worker/attempt 一律被拒；
* 指标采样来自 ``docker stats``，单次采样标记 ``sampled_max=false``，
  不冒充内核峰值；缺失字段保持 ``NULL``（前端显示 unknown）。
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.sandbox.models import ContainerRef, ContainerState, FailureClass, ResourceSample
from app.security.scope import ResourceScope

METRICS_SAMPLE_INTERVAL_S = 2
METRICS_RETENTION_HOURS = 24


class ExecutionRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    execution_id: str
    job_id: str
    attempt: int = Field(ge=1)
    fencing_token: int = Field(ge=1)
    scope: ResourceScope
    subject: str
    stage: str
    container_id: str
    container_name: str
    image_reference: str
    image_id: str
    state: ContainerState
    exit_code: int | None = None
    failure_class: FailureClass | None = None
    oom_killed: bool | None = None
    approved_cpus: int
    approved_memory_mib: int
    observed_cpus: float | None = None
    observed_memory_mib: int | None = None
    log_ref: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ExecutionStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def begin(
        self,
        *,
        scope: ResourceScope,
        subject: str,
        job_id: str,
        attempt: int,
        fencing_token: int,
        stage: str,
        ref: ContainerRef,
        image_id: str,
        approved_cpus: int,
        approved_memory_mib: int,
        observed_cpus: float | None = None,
        observed_memory_mib: int | None = None,
        now: datetime | None = None,
    ) -> ExecutionRecord:
        if not scope.executable:
            raise InvalidRequestError("execution 必须属于工作区级作用域")
        if not stage or len(stage) > 32:
            raise InvalidRequestError("stage 非法", stage=stage)
        moment = now or datetime.now(UTC)
        execution_id = uuid.uuid4().hex
        with self._db.transaction() as conn:
            self._db.execute(
                conn,
                "INSERT INTO platform_executions "
                "(execution_id, job_id, attempt, fencing_token, scope_key, tenant_id, "
                " project_id, workspace_id, owner_subject, subject, stage, container_id, "
                " container_name, image_reference, image_id, state, exit_code, failure_class, "
                " oom_killed, approved_cpus, approved_memory_mib, observed_cpus, "
                " observed_memory_mib, log_ref, started_at, finished_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "        %s, NULL, NULL, NULL, %s, %s, %s, %s, NULL, %s, NULL)",
                (
                    execution_id,
                    job_id,
                    attempt,
                    fencing_token,
                    scope.scope_key,
                    scope.tenant,
                    scope.project,
                    scope.workspace,
                    scope.owner,
                    subject,
                    stage,
                    ref.container_id,
                    ref.name,
                    ref.image,
                    image_id,
                    ContainerState.CREATED.value,
                    approved_cpus,
                    approved_memory_mib,
                    observed_cpus,
                    observed_memory_mib,
                    moment.replace(tzinfo=None),
                ),
            )
        record = self.get(execution_id, scope=scope)
        if record is None:  # pragma: no cover - 刚插入
            raise ResourceNotFoundError("execution 写入后不可见", execution_id=execution_id)
        return record

    def mark_running(
        self, execution_id: str, *, fencing_token: int, now: datetime | None = None
    ) -> ExecutionRecord:
        moment = now or datetime.now(UTC)
        changed = self._update_state(
            execution_id,
            fencing_token=fencing_token,
            state=ContainerState.RUNNING,
            allowed=(ContainerState.CREATED,),
            now=moment,
        )
        if changed != 1:
            raise ConflictError("execution 不在 CREATED 或 fencing 已过期", execution_id=execution_id)
        record = self.get(execution_id)
        if record is None:  # pragma: no cover
            raise ResourceNotFoundError("execution 不存在", execution_id=execution_id)
        return record

    def finish_unstarted(self, execution_id: str, *, fencing_token: int) -> None:
        """仅由持有 Docker CREATED 原生回执且未提交 start 的执行器调用。"""
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn, "UPDATE platform_executions SET exit_code=NULL, failure_class=%s, "
                "finished_at=UTC_TIMESTAMP(6) WHERE execution_id=%s AND fencing_token=%s "
                "AND finished_at IS NULL AND state=%s",
                (FailureClass.EVIDENCE_INVALID, execution_id, fencing_token, ContainerState.CREATED),
            )
        if changed != 1:
            raise ConflictError("未启动 execution 已收口或 fencing 已过期", execution_id=execution_id)

    def finish(
        self,
        execution_id: str,
        *,
        fencing_token: int,
        state: ContainerState,
        exit_code: int | None = None,
        failure_class: FailureClass | None = None,
        oom_killed: bool | None = None,
        log_ref: str | None = None,
        now: datetime | None = None,
    ) -> ExecutionRecord:
        """终态写回；``state`` 只接受 EXITED/DEAD。"""

        if state not in {ContainerState.EXITED, ContainerState.DEAD}:
            raise InvalidRequestError("execution 终态只接受 EXITED/DEAD", state=state.value)
        moment = now or datetime.now(UTC)
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_executions SET state=%s, exit_code=%s, failure_class=%s, "
                "       oom_killed=%s, log_ref=COALESCE(%s, log_ref), finished_at=%s "
                " WHERE execution_id=%s AND fencing_token=%s AND finished_at IS NULL",
                (
                    state.value,
                    exit_code,
                    None if failure_class is None else failure_class.value,
                    None if oom_killed is None else int(oom_killed),
                    log_ref,
                    moment.replace(tzinfo=None),
                    execution_id,
                    fencing_token,
                ),
            )
        if changed != 1:
            raise ConflictError(
                "execution 已终态或 fencing 已过期，拒绝写回",
                execution_id=execution_id,
                fencing_token=fencing_token,
            )
        record = self.get(execution_id)
        if record is None:  # pragma: no cover
            raise ResourceNotFoundError("execution 不存在", execution_id=execution_id)
        return record

    def get(
        self, execution_id: str, *, scope: ResourceScope | None = None
    ) -> ExecutionRecord | None:
        sql = "SELECT * FROM platform_executions WHERE execution_id = %s"
        params: list[object] = [execution_id]
        if scope is not None:
            sql += " AND scope_key = %s"
            params.append(scope.scope_key)
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, params)
        return None if row is None else _record(row)

    def for_job(self, job_id: str, *, scope: ResourceScope) -> tuple[ExecutionRecord, ...]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_executions WHERE job_id = %s AND scope_key = %s "
                " ORDER BY started_at, stage",
                (job_id, scope.scope_key),
            )
        return tuple(_record(row) for row in rows)

    def find_by_container(self, container_id: str) -> ExecutionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_executions WHERE container_id = %s",
                (container_id,),
            )
        return None if row is None else _record(row)

    def known_container_ids(self, *, limit: int = 500) -> set[str]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT container_id FROM platform_executions "
                " WHERE finished_at IS NULL ORDER BY started_at DESC LIMIT %s",
                (limit,),
            )
        return {str(row["container_id"]) for row in rows}

    def _update_state(
        self,
        execution_id: str,
        *,
        fencing_token: int,
        state: ContainerState,
        allowed: tuple[ContainerState, ...],
        now: datetime,
    ) -> int:
        placeholders = ", ".join(["%s"] * len(allowed))
        with self._db.transaction() as conn:
            return self._db.execute(
                conn,
                "UPDATE platform_executions SET state=%s "
                f" WHERE execution_id=%s AND fencing_token=%s AND state IN ({placeholders})",
                (state.value, execution_id, fencing_token, *(item.value for item in allowed)),
            )


class SimulationResultStore:
    """解析证据先落库，之后 Worker 才能收口；旧 fencing 与跨作用域写入拒绝。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def save(self, record: ExecutionRecord, evidence: dict[str, object]) -> None:
        counts = evidence.get("counts") or {}
        with self._db.transaction() as conn:
            job = self._db.fetch_one(
                conn, "SELECT * FROM platform_jobs WHERE job_id=%s FOR UPDATE",
                (record.job_id,),
            )
            if (job is None or job["scope_key"] != record.scope.scope_key
                    or int(job["fencing_token"]) != record.fencing_token
                    or int(job["attempt"]) != record.attempt or job["state"] != "RUNNING"):
                raise ConflictError("拒绝旧 fencing 或非运行作业的仿真证据写入")
            self._db.execute(
                conn,
                "INSERT INTO platform_simulation_results "
                "(execution_id, job_id, attempt, fencing_token, scope_key, design_id, "
                "tests, failures, skipped, expected_tests, verdict, outcome, reason, "
                "evidence_json, created_at) VALUES "
                "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (record.execution_id, record.job_id, record.attempt, record.fencing_token,
                 record.scope.scope_key, evidence.get("design"), counts.get("tests"),
                 counts.get("failures"), counts.get("skipped"), evidence.get("expected_tests"),
                 evidence.get("verdict"), evidence["outcome"], evidence["reason"],
                 json.dumps(evidence, ensure_ascii=False, sort_keys=True),
                 datetime.now(UTC).replace(tzinfo=None)),
            )

    def for_job(self, job_id: str, *, scope: ResourceScope) -> tuple[dict[str, object], ...]:
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT evidence_json FROM platform_simulation_results "
                "WHERE job_id=%s AND scope_key=%s ORDER BY attempt, created_at",
                (job_id, scope.scope_key),
            )
        return tuple(json.loads(row["evidence_json"]) for row in rows)


class MetricsStore:
    """``docker stats`` 采样的写入与读取；只保存数值，不保存原始输出。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def record(self, execution_id: str, sample: ResourceSample) -> None:
        with self._db.transaction() as conn:
            self._db.execute(
                conn,
                "INSERT INTO platform_metrics_samples "
                "(execution_id, container_id, sampled_at, cpu_percent, cpus_used, "
                " memory_used_mib, memory_limit_mib, pids, sampled_max) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    execution_id,
                    sample.container_id,
                    sample.sampled_at.replace(tzinfo=None),
                    sample.cpu_percent,
                    sample.cpus_used,
                    sample.memory_used_mib,
                    sample.memory_limit_mib,
                    sample.pids,
                    int(sample.sampled_max),
                ),
            )

    def series(self, execution_id: str, *, limit: int = 240) -> tuple[ResourceSample, ...]:
        if not 1 <= limit <= 2000:
            raise InvalidRequestError("limit 必须在 1..2000", limit=limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_metrics_samples WHERE execution_id = %s "
                " ORDER BY sampled_at DESC LIMIT %s",
                (execution_id, limit),
            )
        return tuple(_sample(row) for row in reversed(rows))

    def latest(self, execution_id: str) -> ResourceSample | None:
        series = self.series(execution_id, limit=1)
        return series[-1] if series else None

    def prune(self, *, now: datetime | None = None, hours: int = METRICS_RETENTION_HOURS) -> int:
        if hours < 1:
            raise InvalidRequestError("hours 必须为正数", hours=hours)
        moment = now or datetime.now(UTC)
        cutoff = (moment - timedelta(hours=hours)).replace(tzinfo=None)
        with self._db.transaction() as conn:
            return self._db.execute(
                conn,
                "DELETE FROM platform_metrics_samples WHERE sampled_at < %s",
                (cutoff,),
            )


def _aware(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return datetime.fromisoformat(str(value)).replace(tzinfo=UTC)


def _as_int(value: object) -> int | None:
    """``DECIMAL``/``BIGINT`` 等驱动返回类型统一收敛为 ``int``。"""

    return None if value is None else int(str(value))


def _as_float(value: object) -> float | None:
    return None if value is None else float(str(value))


def _record(row: dict[str, object]) -> ExecutionRecord:
    owner = row["owner_subject"]
    if not owner:
        raise InvalidRequestError("execution 缺少工作区归属人", execution_id=str(row["execution_id"]))
    return ExecutionRecord(
        execution_id=str(row["execution_id"]),
        job_id=str(row["job_id"]),
        attempt=int(row["attempt"]),  # type: ignore[arg-type]
        fencing_token=int(row["fencing_token"]),  # type: ignore[arg-type]
        scope=ResourceScope.workspace_scope(
            str(row["tenant_id"]),
            str(row["project_id"]),
            str(row["workspace_id"]),
            str(owner),
        ),
        subject=str(row["subject"]),
        stage=str(row["stage"]),
        container_id=str(row["container_id"]),
        container_name=str(row["container_name"]),
        image_reference=str(row["image_reference"]),
        image_id=str(row["image_id"]),
        state=ContainerState(str(row["state"])),
        exit_code=_as_int(row["exit_code"]),
        failure_class=(
            None if row["failure_class"] is None else FailureClass(str(row["failure_class"]))
        ),
        oom_killed=None if row["oom_killed"] is None else bool(row["oom_killed"]),
        approved_cpus=int(row["approved_cpus"]),  # type: ignore[arg-type]
        approved_memory_mib=int(row["approved_memory_mib"]),  # type: ignore[arg-type]
        observed_cpus=_as_float(row["observed_cpus"]),
        observed_memory_mib=_as_int(row["observed_memory_mib"]),
        log_ref=None if row["log_ref"] is None else str(row["log_ref"]),
        started_at=_aware(row["started_at"]),
        finished_at=_aware(row["finished_at"]),
    )


def _sample(row: dict[str, object]) -> ResourceSample:
    return ResourceSample(
        container_id=str(row["container_id"]),
        sampled_at=_aware(row["sampled_at"]) or datetime.now(UTC),
        cpu_percent=_as_float(row["cpu_percent"]),
        cpus_used=_as_float(row["cpus_used"]),
        memory_used_mib=_as_int(row["memory_used_mib"]),
        memory_limit_mib=_as_int(row["memory_limit_mib"]),
        pids=_as_int(row["pids"]),
        sampled_max=bool(row["sampled_max"]),
    )


def execution_payload(record: ExecutionRecord) -> str:
    """只用于日志/事件的小对象摘要（不包含日志正文与凭据）。"""

    return json.dumps(
        {
            "execution_id": record.execution_id,
            "job_id": record.job_id,
            "attempt": record.attempt,
            "stage": record.stage,
            "state": record.state.value,
            "exit_code": record.exit_code,
            "failure_class": None if record.failure_class is None else record.failure_class.value,
            "container_id": record.container_id,
            "image_id": record.image_id,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


__all__ = [
    "METRICS_RETENTION_HOURS",
    "METRICS_SAMPLE_INTERVAL_S",
    "ExecutionRecord",
    "ExecutionStore",
    "MetricsStore",
    "SimulationResultStore",
    "execution_payload",
]
