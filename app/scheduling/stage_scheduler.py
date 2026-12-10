"""把统一 Run 的持久派发意图转为单个 Job；不执行工具。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC
from typing import Any

from pydantic import TypeAdapter

from app.design.binding import DesignBindingRef, RunBindingService, VerifiedBinding, build_binding
from app.errors import ArtifactIntegrityError, DesignBindingInvalidError, InvalidRequestError
from app.events.store import EventStore
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.design_jobs import verify_job_binding
from app.scheduling.models import JobRecord
from app.scheduling.queue import JobQueue
from app.security.scope import ResourceScope
from app.storage.unified_artifacts import StagedArtifact, UnifiedArtifactBytes
from app.workflow.unified.evidence import read_current_publications, select_inputs
from app.workflow.unified.models import LogicalRun, RunState, StageSpec, StageState, Workflow
from app.workflow.unified.outbox import DispatchState, intent_for
from app.workflow.unified.runs import LogicalRunStore, _run
from app.workflow.unified.runs import read_workflow as read_workflow

_INPUTS = TypeAdapter(dict[str, StagedArtifact])


@dataclass(frozen=True)
class VerifiedStageInputs:
    binding: VerifiedBinding
    run: LogicalRun
    stage: StageSpec
    dependencies: tuple[tuple[str, StagedArtifact, bytes], ...]


def stage_payload(
    run: LogicalRun, stage: StageSpec, inputs: Mapping[str, StagedArtifact] | None = None,
) -> dict[str, Any]:
    """只构造服务端可重算的阶段身份，不包含命令字符串或临时路径。"""
    body = {"unified_stage": {
        "run_id": run.run_id, "stage_id": stage.stage_id, "kind": stage.kind,
        "workflow_sha256": run.workflow_sha256,
        "runtime_profile": run.spec.runtime_profile, "runtime_profile_version": run.spec.runtime_profile_version,
    }}
    if inputs:
        body["unified_inputs"] = _INPUTS.dump_python(dict(inputs), mode="json")
    return body


def approved_inputs(
    db: PlatformDatabase, conn: Any, run: LogicalRun, workflow: Workflow, stage: StageSpec, job: JobRecord,
) -> dict[str, StagedArtifact]:
    try:
        pinned = _INPUTS.validate_python(job.request.get("unified_inputs", {}))
    except ValueError as exc:
        raise ArtifactIntegrityError("Job 的依赖引用格式无效") from exc
    if not stage.inputs and not pinned:
        return {}
    selected = select_inputs(workflow, stage.stage_id, read_current_publications(db, conn, run),
                             pinned=frozenset(pinned))
    if selected != pinned:
        raise ArtifactIntegrityError("Job 的依赖引用不是当前上游发布")
    return selected


class StageScheduler:
    def __init__(
        self, database: PlatformDatabase, *, bindings: RunBindingService, objects: UnifiedArtifactBytes | None = None,
    ) -> None:
        self._db = database
        self._objects = objects
        self._runs = LogicalRunStore(database)
        self._bindings = bindings
        self._queue = JobQueue(database)
        self._events = EventStore(database)

    def verify_inputs(self, *, run_id: str, job: JobRecord) -> VerifiedBinding:
        return self.prepare_inputs(run_id=run_id, job=job).binding

    def _read_dependencies(
        self, inputs: dict[str, StagedArtifact],
    ) -> tuple[tuple[str, StagedArtifact, bytes], ...]:
        if self._objects is None:
            if inputs:
                raise ArtifactIntegrityError("阶段执行器未装配权威依赖对象存储")
            return ()
        return tuple((name, ref, self._objects.read_verified(ref)) for name, ref in sorted(inputs.items()))

    def prepare_inputs(self, *, run_id: str, job: JobRecord) -> VerifiedStageInputs:
        """容器前核验 Job 自身三键、固定审批和已发布的上游字节。"""
        run = self._runs.get(scope=job.scope, run_id=run_id)
        if run is None or run.scope != job.scope or job.base_run_id is not None:
            raise DesignBindingInvalidError("Job 未关联同工作区的统一 Run")
        with self._db.connection() as conn:
            link = self._db.fetch_one(
                conn, "SELECT stage_id FROM platform_unified_stage_jobs WHERE run_id=%s AND job_id=%s",
                (run_id, job.job_id),
            )
            workflow = read_workflow(self._db, conn, run)
            stage = next((item for item in workflow.stages if link and item.stage_id == link["stage_id"]), None)
            if (stage is None or intent_for(job.scope, run_id, stage.stage_id).job_id != job.job_id
                    or job.approved != run.spec.approved_resources or job.requested != run.spec.requested_resources
                    or job.subject != run.actor):
                raise DesignBindingInvalidError("Job 身份或资源审批与统一 Run 不一致")
            inputs = approved_inputs(self._db, conn, run, workflow, stage, job)
        verified = verify_job_binding(job, approved=stage_payload(run, stage, inputs), bindings=self._bindings)
        binding = verified.binding
        if (binding.design_id, binding.design_revision_id, binding.snapshot_hash, binding.run_overrides) != (
            run.design_id, run.design_revision_id, run.snapshot_hash, run.spec.binding_overrides(),
        ):
            raise DesignBindingInvalidError("Job 专属绑定与逻辑 Run 的固定输入不一致")
        return VerifiedStageInputs(verified, run, stage, self._read_dependencies(inputs))

    def reconcile_pending(self, *, scope: ResourceScope, limit: int = 32) -> int:
        if not scope.executable or not 1 <= limit <= 200:
            raise InvalidRequestError("派发必须限定工作区和有效批大小")
        with self._db.connection() as conn:
            pending = self._db.fetch_all(
                conn, "SELECT run_id,stage_id FROM platform_unified_dispatch WHERE scope_key=%s AND state=%s "
                "ORDER BY created_at,run_id,stage_id LIMIT %s", (scope.scope_key, DispatchState.PENDING, limit),
            )
        return sum(self.dispatch(scope=scope, **row) for row in pending)

    def dispatch(self, *, scope: ResourceScope, run_id: str, stage_id: str) -> bool:
        intent = intent_for(scope, run_id, stage_id)
        with self._db.connection() as conn:
            existing = self._db.fetch_one(
                conn, "SELECT state FROM platform_unified_dispatch WHERE scope_key=%s AND run_id=%s AND stage_id=%s",
                (scope.scope_key, run_id, stage_id),
            )
        if existing is None or existing["state"] != DispatchState.PENDING:
            return False
        run = self._runs.get(scope=scope, run_id=run_id)
        if run is None or run.scope != scope:
            raise ArtifactIntegrityError("派发意图找不到同工作区的 Run")
        # 远端字节核验放在事务外；入队前重新核对持锁记录及取消状态。
        verified = self._bindings.verify(
            run_id=run_id, scope=scope, reference=DesignBindingRef(
                design_revision_id=run.design_revision_id, snapshot_hash=run.snapshot_hash,
                binding_checksum=run.binding_checksum,
            ),
        )
        if (verified.binding.design_id, verified.binding.scope, verified.binding.run_overrides) != (
            run.design_id, scope, run.spec.binding_overrides(),
        ):
            raise ArtifactIntegrityError("逻辑 Run 的设计或配置与绑定不一致")
        with self._db.connection() as conn:
            workflow = read_workflow(self._db, conn, run)
            relevant = any(edge.downstream_id == stage_id for edge in workflow.edges)
            inputs = (select_inputs(workflow, stage_id, read_current_publications(self._db, conn, run))
                      if relevant else {})
        self._read_dependencies(inputs)
        with self._db.transaction() as conn:
            run_row = self._db.fetch_one(
                conn, "SELECT * FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s FOR UPDATE",
                (run_id, scope.scope_key),
            )
            row = self._db.fetch_one(
                conn, "SELECT job_id,state FROM platform_unified_dispatch "
                "WHERE run_id=%s AND stage_id=%s AND scope_key=%s FOR UPDATE", (run_id, stage_id, scope.scope_key),
            )
            if row is None or row["state"] != DispatchState.PENDING:
                return False
            if run_row is None or row["job_id"] != intent.job_id:
                raise ArtifactIntegrityError("派发意图的固定身份不一致")
            current = _run(run_row)
            if current.cancel_requested_at is not None or current.state not in (RunState.QUEUED, RunState.RUNNING):
                return False
            if current != run.model_copy(update={"state": current.state, "generation": current.generation}):
                raise ArtifactIntegrityError("派发期间逻辑 Run 的固定内容发生变化")
            workflow = read_workflow(self._db, conn, current)
            stage = next((stage for stage in workflow.stages if stage.stage_id == stage_id), None)
            stage_row = self._db.fetch_one(
                conn, "SELECT state,stage_kind FROM platform_unified_stages WHERE run_id=%s AND stage_id=%s FOR UPDATE",
                (run_id, stage_id),
            )
            if stage is None or stage_row != {"state": StageState.READY, "stage_kind": stage.kind}:
                raise ArtifactIntegrityError("待派发阶段不是当前工作流的 READY 阶段")
            if stage.inputs and inputs != select_inputs(
                workflow, stage_id, read_current_publications(self._db, conn, current),
            ):
                # 并发重试变更了可用的可选输入；下一次从新快照验字节。
                return False
            clock = self._db.fetch_one(conn, "SELECT UTC_TIMESTAMP(6) AS moment", ())
            assert clock is not None
            moment = clock["moment"].replace(tzinfo=UTC)
            self._queue.enqueue_unified(
                conn, binding=build_binding(
                    run_id=intent.job_id, snapshot=verified.snapshot, overrides=current.spec.binding_overrides(),
                    created_by=current.actor, created_at=moment,
                ), payload=stage_payload(current, stage, inputs), requested=current.spec.requested_resources,
                approved=current.spec.approved_resources, moment=moment,
            )
            self._db.execute(
                conn, "INSERT INTO platform_unified_stage_jobs (run_id,stage_id,job_id) VALUES (%s,%s,%s)",
                (run_id, stage_id, intent.job_id),
            )
            self._db.execute(
                conn, "UPDATE platform_unified_stages SET state=%s,reason=NULL WHERE run_id=%s AND stage_id=%s",
                (StageState.QUEUED, run_id, stage_id),
            )
            self._db.execute(
                conn, "UPDATE platform_unified_dispatch SET state=%s,dispatched_at=UTC_TIMESTAMP(6) "
                "WHERE run_id=%s AND stage_id=%s", (DispatchState.DISPATCHED, run_id, stage_id),
            )
            self._db.execute(
                conn, "UPDATE platform_unified_runs SET generation=generation+1 WHERE run_id=%s", (run_id,),
            )
            self._events.append(conn, scope=scope, run_id=run_id, kind="job_queued", job_id=intent.job_id,
                                payload={"stage_id": stage_id}, now=moment)
            return True
