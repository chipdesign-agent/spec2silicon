"""真实 MySQL 的 Verification Task/Plan 与统一 Run 事务契约。"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.models import DesignDraftBody, DesignRecord
from app.errors import ArtifactIntegrityError, ConfigurationError, ConflictError, ResourceNotFoundError
from app.models.design_snapshot import ToolchainProfile
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import LEGACY_PLATFORM_MIGRATIONS, PlatformDatabase
from app.persistence.schema import applied_migrations
from app.persistence.unified_schema import UNIFIED_MIGRATIONS
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.verification.plan_models import (
    AssetRole,
    PlanAsset,
    PlanAssets,
    PlanInputPin,
    StageProvider,
)
from app.verification.task_models import (
    VerificationContext,
    VerificationPlanBody,
    VerificationTaskStatus,
)
from app.verification.task_service import VerificationTaskService
from app.verification.task_store import VerificationTaskStore
from app.verification.workflow_store import VerificationWorkflowStore
from app.workflow.unified import runs as runs_module
from app.workflow.unified.input_pin import RunInputPin
from app.workflow.unified.models import LaunchSpec, RunState, StageKind, StageSpec, Workflow
from app.workflow.unified.runs import LogicalRunStore, RunService
from tests.support.unified_mysql import (
    UnifiedMySQLFixture,
    isolated_unified_mysql,
    seed_empty_ledger_checkpoint,
)

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-verification"
ENTRY_TEXT = "module fifo(input clk); endmodule\n"
RESOURCES = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300)


def _now() -> datetime:
    return datetime.now(UTC)


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-verification", "chip", f"w-{uuid4().hex[:12]}", ACTOR)


def _body(design_id: str) -> DesignDraftBody:
    return DesignDraftBody.model_validate(
        {
            "schema": 3,
            "design_id": design_id,
            "top_module": "fifo",
            "entry_file": "rtl/fifo.sv",
            "files": [{"path": "rtl/fifo.sv", "text": ENTRY_TEXT}],
            "include_dirs": ["."],
            "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
            "design_configuration": {"verification_package": "legacy"},
        }
    )


def _record(design_id: str, scope: ResourceScope) -> DesignRecord:
    now = _now()
    return DesignRecord(
        design_id=design_id,
        scope=scope,
        design_key="fifo",
        source="user",
        status="active",
        display_name="FIFO",
        top_module="fifo",
        head_revision_id=None,
        head_seq=0,
        draft_version=0,
        draft_checksum=None,
        created_by=ACTOR,
        created_at=now,
        updated_at=now,
    )


def _count(database: PlatformDatabase, table: str, column: str, value: str) -> int:
    with database.connection() as conn:
        row = database.fetch_one(conn, f"SELECT COUNT(*) AS count FROM `{table}` WHERE `{column}`=%s", (value,))
    assert row is not None
    return int(row["count"])


@dataclass(frozen=True)
class Fixture:
    opened: UnifiedMySQLFixture
    scope: ResourceScope
    design_id: str
    ledger: RevisionLedgerStore
    designs: RevisionLedgerService
    task_store: VerificationTaskStore
    tasks: VerificationTaskService
    runs: LogicalRunStore
    run_service: RunService
    pins: VerificationWorkflowStore
    workflow: Workflow
    spec: LaunchSpec
    plan_body: VerificationPlanBody

    @classmethod
    def create(cls, opened: UnifiedMySQLFixture) -> Fixture:
        scope = _scope()
        design_id = uuid4().hex
        ledger = RevisionLedgerStore(opened.database)
        designs = RevisionLedgerService(ledger, opened.artifacts)
        design = ledger.create(_record(design_id, scope), draft=_body(design_id))
        designs.commit(
            scope=scope,
            design=design,
            body=_body(design_id),
            expected_draft_version=0,
            actor=ACTOR,
            now=_now(),
            message="init",
        )
        task_store = VerificationTaskStore(opened.database)
        workflow = Workflow(
            workflow_id="managed-simulation",
            version=1,
            stages=(StageSpec(stage_id="sim", kind=StageKind.SIMULATION),),
        )
        tasks = VerificationTaskService(
            task_store,
            ledger,
            workflow_keys={(workflow.workflow_id, workflow.version)},
        )
        runs = LogicalRunStore(opened.database, verification_tasks=task_store)
        spec = LaunchSpec(
            runtime_profile=workflow.workflow_id,
            runtime_profile_version=workflow.version,
            approved_toolchain=ToolchainProfile(),
            requested_resources=RESOURCES,
            approved_resources=RESOURCES,
        )
        return cls(
            opened=opened,
            scope=scope,
            design_id=design_id,
            ledger=ledger,
            designs=designs,
            task_store=task_store,
            tasks=tasks,
            runs=runs,
            run_service=RunService(designs, runs),
            pins=VerificationWorkflowStore(opened.database),
            workflow=workflow,
            spec=spec,
            plan_body=VerificationPlanBody(
                profile=workflow.workflow_id,
                profile_version=workflow.version,
                resources=RESOURCES,
                top_module="fifo",
                accept_clamp=False,
            ),
        )

    def create_task(self, key: str = "simulation"):
        return self.tasks.create(
            scope=self.scope,
            design_id=self.design_id,
            task_key=key,
            name="Simulation",
            description="real mysql contract",
            actor=ACTOR,
            now=_now(),
            initial_plan=self.plan_body,
            initial_message="v1",
        )

    def context(self, task_id: str, plan_version_id: str) -> VerificationContext:
        context, _ = self.tasks.resolve_context(
            scope=self.scope,
            design_id=self.design_id,
            task_id=task_id,
            plan_version_id=plan_version_id,
        )
        return context

    def submit(self, key: str, context: VerificationContext | None = None):
        return self.run_service.submit(
            scope=self.scope,
            actor=ACTOR,
            design_id=self.design_id,
            design_revision_id=self.ledger.get(scope=self.scope, design_id=self.design_id).head_revision_id,
            workflow=self.workflow,
            spec=self.spec,
            idempotency_key=key,
            verification=context,
            plan_pin=None if context is None else self.pin_for(context),
        )

    def pin_for(self, context: VerificationContext) -> PlanInputPin:
        """取回（没有则先登记）该 Plan 版本的 schema 2 完整输入。

        只读路径先查旁表：归档后的 Plan 不能新建输入登记，但已有登记的
        同幂等键重放仍必须返回原来的 Run。写入口与生产一致——登记是一次
        独立请求，不夹在 Run 创建事务里。
        """

        existing = self.pins.get_plan_pin(
            scope=self.scope, design_id=self.design_id, plan_version_id=context.plan_version_id
        )
        if existing is not None:
            return existing.pin
        revision = self.ledger.get(scope=self.scope, design_id=self.design_id).head_revision_id
        assert revision is not None
        pin = PlanInputPin(
            revision_id=revision,
            resources=RESOURCES,
            providers=(StageProvider(stage=StageKind.SIMULATION, backend="local", recipe="default"),),
            assets=PlanAssets(
                files=(
                    PlanAsset(
                        path="verification/fifo_test.py", role=AssetRole.TESTBENCH,
                        checksum=text_bundle_digest({"verification/fifo_test.py": "test"}),
                        size_bytes=8,
                    ),
                ),
                expected_tests=1,
            ),
        )
        self.pins.pin_plan(
            scope=self.scope, design_id=self.design_id, task_id=context.task_id,
            plan_version_id=context.plan_version_id, pin=pin, actor=ACTOR, now=_now(),
        )
        return pin

    def input_pin(self, run_id: str) -> RunInputPin | None:
        return self.runs.input_pin(scope=self.scope, run_id=run_id)


@pytest.fixture(scope="module")
def unified_mysql(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    root = tmp_path_factory.mktemp("unified-verification-mysql")
    with isolated_unified_mysql(root, unified=True, ready_ledger=True) as opened:
        yield opened


def test_task_cas_unique_plan_idempotence_and_scope_isolation(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    assert task.version == 1 and plan.version == 1

    with pytest.raises(ConflictError, match="标识已存在"):
        fx.create_task()
    fx.create_task("secondary")

    updated = fx.tasks.update(
        scope=fx.scope,
        design_id=fx.design_id,
        task_id=task.task_id,
        expected_version=1,
        name="Simulation updated",
        description="real mysql contract",
        status=VerificationTaskStatus.OPEN,
        actor=ACTOR,
        now=_now(),
    )
    assert updated.version == 2
    with pytest.raises(ConflictError, match="已被他人修改"):
        fx.tasks.update(
            scope=fx.scope,
            design_id=fx.design_id,
            task_id=task.task_id,
            expected_version=1,
            name="stale",
            description="stale",
            status=VerificationTaskStatus.OPEN,
            actor=ACTOR,
            now=_now(),
        )

    replay, created = fx.tasks.append_plan(
        scope=fx.scope,
        design_id=fx.design_id,
        task_id=task.task_id,
        body=fx.plan_body,
        message="same content, different note",
        actor=ACTOR,
        now=_now(),
    )
    assert created is False and replay.plan_version_id == plan.plan_version_id
    changed = fx.plan_body.model_copy(
        update={"resources": ResourceRequest(cpus=1, memory_mib=2048, timeout_s=301)}
    )
    second, created = fx.tasks.append_plan(
        scope=fx.scope,
        design_id=fx.design_id,
        task_id=task.task_id,
        body=changed,
        message="v2",
        actor=ACTOR,
        now=_now(),
    )
    assert created is True and second.version == 2
    versions = fx.tasks.list_plans(scope=fx.scope, design_id=fx.design_id, task_id=task.task_id)
    assert [item.version for item in versions] == [2, 1]
    assert fx.tasks.get_plan(
        scope=fx.scope, design_id=fx.design_id, task_id=task.task_id, plan_version_id=plan.plan_version_id
    ) == plan

    other_scope = ResourceScope.workspace_scope("it-verification", "chip", "w-other", ACTOR)
    assert fx.task_store.get(scope=other_scope, design_id=fx.design_id, task_id=task.task_id) is None
    with pytest.raises(ResourceNotFoundError):
        fx.tasks.get(scope=other_scope, design_id=fx.design_id, task_id=task.task_id)
    other_design = uuid4().hex
    assert fx.task_store.get(scope=fx.scope, design_id=other_design, task_id=task.task_id) is None
    with pytest.raises(ResourceNotFoundError):
        fx.tasks.get(scope=fx.scope, design_id=other_design, task_id=task.task_id)

    summary = fx.tasks.summary(scope=fx.scope, design_id=fx.design_id, task_id=task.task_id)
    assert summary.latest_plan_version == 2 and summary.run_count == 0


def test_task_and_plan_checksum_tampering_is_rejected(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn,
            "UPDATE platform_verification_tasks SET name='tampered' WHERE task_id=%s",
            (task.task_id,),
        )
    with pytest.raises(ArtifactIntegrityError, match="checksum"):
        fx.task_store.get(scope=fx.scope, design_id=fx.design_id, task_id=task.task_id)

    payload = plan.body.payload()
    payload["accept_clamp"] = True
    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn,
            "UPDATE platform_verification_plan_versions SET body_json=%s WHERE plan_version_id=%s",
            (json.dumps(payload, ensure_ascii=False, sort_keys=True), plan.plan_version_id),
        )
    with pytest.raises(ArtifactIntegrityError, match="checksum"):
        fx.task_store.get_plan(
            scope=fx.scope,
            design_id=fx.design_id,
            task_id=task.task_id,
            plan_version_id=plan.plan_version_id,
        )


def test_task_run_graph_is_atomic_idempotent_and_history_compatible(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    changed = fx.plan_body.model_copy(
        update={"resources": ResourceRequest(cpus=1, memory_mib=2048, timeout_s=302)}
    )
    second, _ = fx.tasks.append_plan(
        scope=fx.scope,
        design_id=fx.design_id,
        task_id=task.task_id,
        body=changed,
        message="v2",
        actor=ACTOR,
        now=_now(),
    )
    context = fx.context(task.task_id, plan.plan_version_id)
    first = fx.submit("task-run-1", context)
    assert first.created is True and first.run.state is RunState.QUEUED
    assert first.run.verification_task_id == task.task_id
    assert first.run.verification_plan_version_id == plan.plan_version_id
    assert first.run.verification_plan_version == 1
    assert first.run.verification_plan_checksum == plan.checksum
    run_id = first.run.run_id
    assert _count(fx.opened.database, "platform_run_design_bindings", "run_id", run_id) == 1
    assert _count(fx.opened.database, "platform_unified_stages", "run_id", run_id) == 1
    assert _count(fx.opened.database, "platform_unified_dispatch", "run_id", run_id) == 1
    # 绑定了 Plan 的 Run 必须留下一行可自证的冻结输入，指向同一个 Plan 版本。
    pinned = fx.input_pin(run_id)
    assert pinned is not None and pinned.source == "plan"
    assert pinned.plan_version_id == plan.plan_version_id
    assert pinned.task_id == task.task_id and pinned.providers

    replay = fx.submit("task-run-1", context)
    assert replay.created is False and replay.run.run_id == run_id
    with pytest.raises(ConflictError, match="幂等键"):
        fx.submit("task-run-1", fx.context(task.task_id, second.plan_version_id))
    assert len(fx.runs.list_for_task(scope=fx.scope, design_id=fx.design_id, task_id=task.task_id)) == 1

    direct = fx.submit("direct-run")
    assert direct.created is True
    assert direct.run.verification_task_id is None
    assert direct.run.verification_plan_version_id is None
    assert direct.run.verification_plan_version is None
    assert direct.run.verification_plan_checksum is None
    with fx.opened.database.connection() as conn:
        row = fx.opened.database.fetch_one(
            conn,
            "SELECT verification_task_id,verification_plan_version_id,verification_plan_version,"
            "verification_plan_checksum FROM platform_unified_runs WHERE run_id=%s",
            (direct.run.run_id,),
        )
    assert row is not None and all(value is None for value in row.values())
    # 未绑定 Task/Plan 的入口同样有 pin 行，但只能写已登记的缺项码。
    loose = fx.input_pin(direct.run.run_id)
    assert loose is not None and loose.source == "unbound"
    assert loose.missing_dimensions() == ("no_verification_context",)


def test_archived_task_blocks_new_run_but_allows_existing_replay(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    context = fx.context(task.task_id, plan.plan_version_id)
    first = fx.submit("before-archive", context)
    fx.tasks.update(
        scope=fx.scope,
        design_id=fx.design_id,
        task_id=task.task_id,
        expected_version=1,
        name="Simulation",
        description="archived",
        status=VerificationTaskStatus.ARCHIVED,
        actor=ACTOR,
        now=_now(),
    )

    replay = fx.submit("before-archive", context)
    assert replay.created is False and replay.run.run_id == first.run.run_id
    with pytest.raises(ConflictError, match="归档"):
        fx.submit("after-archive", context)
    with pytest.raises(ConflictError, match="归档"):
        fx.tasks.append_plan(
            scope=fx.scope,
            design_id=fx.design_id,
            task_id=task.task_id,
            body=fx.plan_body,
            message="forbidden",
            actor=ACTOR,
            now=_now(),
        )
    assert len(fx.runs.list_for_task(scope=fx.scope, design_id=fx.design_id, task_id=task.task_id)) == 1
    archived = fx.tasks.get(scope=fx.scope, design_id=fx.design_id, task_id=task.task_id)
    assert archived.status is VerificationTaskStatus.ARCHIVED
    assert fx.tasks.get_plan(
        scope=fx.scope, design_id=fx.design_id, task_id=task.task_id, plan_version_id=plan.plan_version_id
    ) == plan


def test_binding_failure_rolls_back_entire_task_run_graph(
    unified_mysql: UnifiedMySQLFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    attempted: dict[str, str] = {}

    def fail_binding(*_args, **_kwargs):
        raise RuntimeError("binding fault")

    def record_binding(**kwargs):
        attempted["run_id"] = kwargs["run_id"]
        return original_binding(**kwargs)

    original_binding = runs_module.build_binding
    monkeypatch.setattr("app.workflow.unified.runs.build_binding", record_binding)
    monkeypatch.setattr(fx.runs._bindings, "insert_in_transaction", fail_binding)
    with pytest.raises(RuntimeError, match="binding fault"):
        fx.submit("rollback-run", fx.context(task.task_id, plan.plan_version_id))

    run_id = attempted["run_id"]
    for table in (
        "platform_unified_runs",
        "platform_run_design_bindings",
        # 冻结输入与 Run 同事务：绑定写失败时这一行也不能残留。
        "platform_run_input_pins",
        "platform_unified_stages",
        "platform_unified_stage_edges",
        "platform_unified_dispatch",
    ):
        assert _count(fx.opened.database, table, "run_id", run_id) == 0
    assert fx.task_store.get(scope=fx.scope, design_id=fx.design_id, task_id=task.task_id) == task
    assert len(fx.tasks.list_plans(scope=fx.scope, design_id=fx.design_id, task_id=task.task_id)) == 1


def test_archive_race_is_serialized_by_task_row_lock(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    context = fx.context(task.task_id, plan.plan_version_id)
    # 先登记 Plan 的完整输入再开并发窗口：登记是独立的写入口，
    # 把它挤进持锁窗口只会让提交线程停在旁表写锁上，测不到 Run 创建的事务内复核。
    fx.pin_for(context)
    entered = threading.Event()
    errors: list[BaseException] = []
    original_lock = fx.task_store.lock_context

    def observed_lock(conn, *, scope, design_id, context):
        entered.set()
        return original_lock(conn, scope=scope, design_id=design_id, context=context)

    fx.task_store.lock_context = observed_lock

    def submit() -> None:
        try:
            fx.submit("archive-race", context)
        except BaseException as exc:  # noqa: BLE001 - 线程必须把异常带回主线程断言
            errors.append(exc)

    worker = threading.Thread(target=submit, daemon=True)
    try:
        with fx.opened.database.transaction() as conn:
            fx.opened.database.fetch_one(
                conn,
                "SELECT task_id FROM platform_verification_tasks WHERE task_id=%s FOR UPDATE",
                (task.task_id,),
            )
            worker.start()
            assert entered.wait(timeout=5), "Run 创建线程未进入 Task 行锁复核"
            archived_checksum = text_bundle_digest({**task.payload(), "status": "archived"})
            fx.opened.database.execute(
                conn,
                "UPDATE platform_verification_tasks SET status='archived',version=version+1,checksum=%s "
                "WHERE task_id=%s",
                (archived_checksum, task.task_id),
            )
        worker.join(timeout=10)
        assert not worker.is_alive()
    finally:
        worker.join(timeout=10)
    assert len(errors) == 1 and isinstance(errors[0], ConflictError)
    assert "归档" in str(errors[0])
    assert _count(fx.opened.database, "platform_unified_runs", "scope_key", fx.scope.scope_key) == 0


def test_append_migration_is_idempotent_and_startup_fails_closed(tmp_path: Path) -> None:
    with isolated_unified_mysql(tmp_path / "unified-migration", unified=False) as opened:
        database = opened.database
        with database.connection() as conn:
            before = applied_migrations(conn)
        assert set(before) == {migration.name for migration in LEGACY_PLATFORM_MIGRATIONS}
        with pytest.raises(ConfigurationError, match="未就绪"):
            VerificationTaskStore(database)

        performed = database.apply_unified_schema()
        assert performed == tuple(migration.name for migration in UNIFIED_MIGRATIONS)
        with database.connection() as conn:
            after = applied_migrations(conn)
            columns = database.fetch_all(
                conn,
                "SELECT COLUMN_NAME,IS_NULLABLE FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='platform_unified_runs' "
                "AND COLUMN_NAME IN ('verification_task_id','verification_plan_version_id',"
                "'verification_plan_version','verification_plan_checksum')",
            )
        for migration in LEGACY_PLATFORM_MIGRATIONS:
            assert after[migration.name] == before[migration.name] == migration.checksum
        assert {row["COLUMN_NAME"]: row["IS_NULLABLE"] for row in columns} == {
            "verification_task_id": "YES",
            "verification_plan_version_id": "YES",
            "verification_plan_version": "YES",
            "verification_plan_checksum": "YES",
        }
        assert database.apply_unified_schema() == ()
        assert seed_empty_ledger_checkpoint(database) is True
        assert seed_empty_ledger_checkpoint(database) is False
        RevisionLedgerStore(database)

