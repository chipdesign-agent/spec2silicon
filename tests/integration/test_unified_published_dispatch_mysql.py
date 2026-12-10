"""P4-3 真存储集成：画布发布的 DAG 真的变成 Run 的可调度阶段图。

单元层（``tests/unit/test_unified_published_*.py``）盯的是拒绝语义；这一层盯
**落库以后**的事实：

* 提交产生的阶段行与边行来自画布编译结果，端口名是画布上的名字，不是历史常量；
* 同一 profile/version 下多张不同画布各自登记，不互撞工作流主键；
* Run 的冻结输入能把同一张图算回来（``plan_sha256`` 一致），证据不会挂在别的图上；
* 已发布 DAG 的编译产物被绕开写入口改写后，读回立即是存储完整性事故，派发链断开；
* 阶段没被 Simulator Profile 批准时，提交直接失败，不留半状态的 Run 行；
* 没有绑定画布版本的入口（旧 Job、回归派发）不会被编译路径波及。

数字与结论全部来自真实 MySQL 容器执行。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.models import DesignDraftBody, DesignRecord
from app.errors import ArtifactIntegrityError, ConflictError
from app.models.design_snapshot import ToolchainProfile
from app.models.rtl_bundle import text_bundle_digest
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanInputPin
from app.verification.profile_models import SimulatorProfileSpec
from app.verification.profile_service import SimulatorProfileService
from app.verification.profile_store import SimulatorProfileStore
from app.verification.task_models import VerificationContext, VerificationPlanBody
from app.verification.task_service import VerificationTaskService
from app.verification.task_store import VerificationTaskStore
from app.verification.workflow_models import WorkflowGraph, WorkflowNode
from app.verification.workflow_service import VerificationWorkflowService
from app.verification.workflow_store import VerificationWorkflowStore
from app.workflow.unified.input_pin_store import RunInputPinStore
from app.workflow.unified.models import LaunchSpec, StageKind, StageSpec, Workflow
from app.workflow.unified.profiles import EDA_PROFILE
from app.workflow.unified.published import PublishedStagePlan
from app.workflow.unified.published_service import PublishedPlanService
from app.workflow.unified.runs import LogicalRunStore, RunService, Submission
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_mysql

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-dispatch"
RUNTIME_VERSION = 2
RESOURCES = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300)
ENTRY_TEXT = "module fifo(input clk); endmodule\n"
TB_CHECKSUM = text_bundle_digest({"verification/fifo_test.py": "test"})
SIM_TO_FORMAL = ({"source": "simulation", "from": "results", "target": "formal", "to": "sim"},)


def _now() -> datetime:
    return datetime.now(UTC)


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-dispatch", "chip", f"w-{uuid4().hex[:12]}", ACTOR)


def _body(design_id: str) -> DesignDraftBody:
    return DesignDraftBody.model_validate({
        "schema": 3, "design_id": design_id, "top_module": "fifo", "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": ENTRY_TEXT}], "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "design_configuration": {"verification_package": "legacy"},
    })


def _design(design_id: str, scope: ResourceScope) -> DesignRecord:
    now = _now()
    return DesignRecord(
        design_id=design_id, scope=scope, design_key=f"fifo-{uuid4().hex[:8]}", source="user",
        status="active", display_name="FIFO", top_module="fifo", head_revision_id=None,
        head_seq=0, draft_version=0, draft_checksum=None, created_by=ACTOR, created_at=now,
        updated_at=now,
    )


def _graph(kinds: tuple[str, ...], edges: tuple[dict[str, str], ...] = ()) -> WorkflowGraph:
    nodes = [WorkflowNode.model_validate({"id": kind, "kind": kind}) for kind in kinds]
    return WorkflowGraph.model_validate({"nodes": nodes, "data_edges": [dict(e) for e in edges]})


def _profile_spec(stages: tuple[str, ...]) -> SimulatorProfileSpec:
    return SimulatorProfileSpec.model_validate({
        "catalogue_profile_id": "verilator", "hdl_standard": "systemverilog-2017",
        "trace_format": "vcd", "coverage": True, "stages": list(stages),
        "resources": RESOURCES.model_dump(mode="json"),
    })


@dataclass(frozen=True)
class Harness:
    opened: UnifiedMySQLFixture
    scope: ResourceScope
    design_id: str
    revision_id: str
    task_id: str
    plan_version_id: str
    workflow_version_id: str
    profile_version_id: str
    workflows: VerificationWorkflowStore
    profiles: SimulatorProfileStore
    pins: RunInputPinStore
    run_service: RunService
    runs: LogicalRunStore
    spec: LaunchSpec

    @classmethod
    def create(
        cls, opened: UnifiedMySQLFixture, *,
        kinds: tuple[str, ...] = ("lint", "simulation", "formal"),
        edges: tuple[dict[str, str], ...] = SIM_TO_FORMAL,
        approved: tuple[str, ...] = ("lint", "simulation", "formal"),
    ) -> Harness:
        database = opened.database
        scope = _scope()
        design_id = uuid4().hex
        ledger = RevisionLedgerStore(database)
        designs = RevisionLedgerService(ledger, opened.artifacts)
        design = ledger.create(_design(design_id, scope), draft=_body(design_id))
        designs.commit(
            scope=scope, design=design, body=_body(design_id), expected_draft_version=0,
            actor=ACTOR, now=_now(), message="init",
        )
        head = ledger.get(scope=scope, design_id=design_id)
        assert head is not None and head.head_revision_id is not None

        task_store = VerificationTaskStore(database)
        tasks = VerificationTaskService(
            task_store, ledger, workflow_keys={(EDA_PROFILE, RUNTIME_VERSION)},
        )
        task, plan = tasks.create(
            scope=scope, design_id=design_id, task_key="dispatch", name="Dispatch",
            description="canvas dag dispatch contract", actor=ACTOR, now=_now(),
            initial_plan=VerificationPlanBody(
                profile=EDA_PROFILE, profile_version=RUNTIME_VERSION, resources=RESOURCES,
                top_module="fifo", accept_clamp=False,
            ),
            initial_message="v1",
        )

        profile_store = SimulatorProfileStore(database)
        _profile, profile_version, _report = SimulatorProfileService(profile_store).create(
            scope=scope, name=f"sim-{uuid4().hex[:8]}", display_name="Sim", description="it",
            spec=_profile_spec(approved), actor=ACTOR, now=_now(),
        )

        workflow_store = VerificationWorkflowStore(database)
        workflows = VerificationWorkflowService(workflow_store)
        graph = _graph(kinds, edges)
        draft, _created = workflows.save_draft(
            scope=scope, design_id=design_id, task_id=task.task_id, graph=graph,
            expected_version=0, expected_checksum="", actor=ACTOR, now=_now(), message="draft",
        )
        published, _new, _validation = workflows.publish(
            scope=scope, design_id=design_id, task_id=task.task_id, graph=graph,
            expected_version=draft.version, expected_checksum=draft.checksum,
            actor=ACTOR, now=_now(), message="v1",
        )

        runs = LogicalRunStore(database, verification_tasks=task_store)
        spec = LaunchSpec(
            runtime_profile=EDA_PROFILE, runtime_profile_version=RUNTIME_VERSION,
            approved_toolchain=ToolchainProfile(), requested_resources=RESOURCES,
            approved_resources=RESOURCES, top_module="fifo",
        )
        return cls(
            opened=opened, scope=scope, design_id=design_id,
            revision_id=str(head.head_revision_id), task_id=task.task_id,
            plan_version_id=plan.plan_version_id,
            workflow_version_id=published.workflow_version_id,
            profile_version_id=profile_version.profile_version_id,
            workflows=workflow_store, profiles=profile_store, pins=RunInputPinStore(database),
            run_service=RunService(designs, runs), runs=runs, spec=spec,
        )

    def dispatch(self) -> PublishedPlanService:
        return PublishedPlanService(
            workflows=self.workflows, profiles=self.profiles, pins=self.pins,
        )

    def pin(self, **overrides: object) -> PlanInputPin:
        base: dict[str, Any] = {
            "revision_id": self.revision_id,
            "workflow_version_id": self.workflow_version_id,
            "simulator_profile_version_id": self.profile_version_id,
            "top_module": "fifo",
            "resources": RESOURCES.model_dump(mode="json"),
            "providers": [
                {"stage": stage, "backend": "local", "recipe": "default"}
                for stage in ("lint", "simulation", "formal")
            ],
            "assets": {
                "files": [{"path": "verification/fifo_test.py", "role": "testbench",
                           "checksum": TB_CHECKSUM, "size_bytes": 8}],
                "expected_tests": 7,
            },
        }
        base.update(overrides)
        return PlanInputPin.model_validate(base)

    def context(self) -> VerificationContext:
        context, _plan = VerificationTaskService(
            VerificationTaskStore(self.opened.database),
            RevisionLedgerStore(self.opened.database),
            workflow_keys={(EDA_PROFILE, RUNTIME_VERSION)},
        ).resolve_context(
            scope=self.scope, design_id=self.design_id, task_id=self.task_id,
            plan_version_id=self.plan_version_id,
        )
        return context

    def plan_for(self, pin: PlanInputPin) -> PublishedStagePlan:
        return self.dispatch().plan_for_pin(
            scope=self.scope, design_id=self.design_id, task_id=self.task_id, pin=pin,
            profile=EDA_PROFILE, profile_version=RUNTIME_VERSION,
        )

    def submit(self, key: str, workflow: Workflow, pin: PlanInputPin) -> Submission:
        return self.run_service.submit(
            scope=self.scope, actor=ACTOR, design_id=self.design_id,
            design_revision_id=self.revision_id, workflow=workflow, spec=self.spec,
            idempotency_key=key, verification=self.context(), plan_pin=pin,
        )

    def count(self, table: str) -> int:
        with self.opened.database.connection() as conn:
            row = self.opened.database.fetch_one(
                conn, f"SELECT COUNT(*) AS count FROM `{table}` WHERE scope_key=%s",
                (self.scope.scope_key,),
            )
        assert row is not None
        return int(row["count"])


def _stages(fx: Harness, run_id: str) -> list[tuple[str, str]]:
    with fx.opened.database.connection() as conn:
        rows = fx.opened.database.fetch_all(
            conn, "SELECT stage_id,stage_kind FROM platform_unified_stages "
                  "WHERE run_id=%s ORDER BY position", (run_id,),
        )
    return [(str(row["stage_id"]), str(row["stage_kind"])) for row in rows]


def _edges(fx: Harness, run_id: str) -> list[tuple[str, str, str, str]]:
    with fx.opened.database.connection() as conn:
        rows = fx.opened.database.fetch_all(
            conn, "SELECT upstream_id,downstream_id,output_name,input_name "
                  "FROM platform_unified_stage_edges WHERE run_id=%s "
                  "ORDER BY downstream_id,input_name", (run_id,),
        )
    return [(str(row["upstream_id"]), str(row["downstream_id"]),
             str(row["output_name"]), str(row["input_name"])) for row in rows]


@pytest.fixture(scope="module")
def unified_mysql(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    root = tmp_path_factory.mktemp("unified-published-dispatch")
    with isolated_unified_mysql(root, unified=True, ready_ledger=True) as opened:
        yield opened


# ------------------------------------------------------------------- 派发形状


def test_canvas_dag_lands_in_the_run_as_canvas_shaped_stages(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    pin = fx.pin()
    plan = fx.plan_for(pin)
    assert plan.stage_ids[0] == "lint"
    assert plan.stage_ids.index("simulation") < plan.stage_ids.index("formal")

    submitted = fx.submit("dispatch-shape", plan.workflow, pin)
    run_id = submitted.run.run_id
    assert submitted.run.workflow_sha256 == plan.workflow.checksum
    assert _stages(fx, run_id) == [
        (stage_id, str(plan.contract(stage_id).kind)) for stage_id in plan.stage_ids
    ]
    # 边上的端口名来自画布：仿真产出 results，形式那边接的端口叫 sim。
    assert _edges(fx, run_id) == [("simulation", "formal", "results", "sim")]


def test_run_frozen_input_compiles_back_the_same_plan(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    pin = fx.pin()
    plan = fx.plan_for(pin)
    submitted = fx.submit("dispatch-roundtrip", plan.workflow, pin)

    resolved = fx.dispatch().plan_for_run(submitted.run)
    assert resolved is not None
    assert resolved.plan_sha256 == plan.plan_sha256
    assert resolved.workflow.checksum == submitted.run.workflow_sha256
    assert resolved.expected_tests == 7 and resolved.top_module == "fifo"


def test_unbound_entries_stay_on_the_legacy_path(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    # 没有绑定画布版本的 Plan（旧入口）不编译阶段图，也不能因此报错。
    pin = fx.pin(workflow_version_id=None, simulator_profile_version_id=None)
    standalone = Workflow(
        workflow_id=EDA_PROFILE, version=RUNTIME_VERSION,
        stages=(StageSpec(stage_id="sim", kind=StageKind.SIMULATION),),
    )
    submitted = fx.submit("dispatch-legacy", standalone, pin)
    assert fx.dispatch().plan_for_run(submitted.run) is None


def test_two_canvases_share_one_profile_without_colliding(unified_mysql: UnifiedMySQLFixture) -> None:
    # (workflow_id, version) 是全局唯一且不可变的：画布若都顶着 profile 登记，
    # 同一部署里第二张不同形状的画布会被判成“已登记其他定义”，不同 Task 互打死。
    plain = Harness.create(unified_mysql, kinds=("lint", "simulation"), edges=())
    wired = Harness.create(unified_mysql)
    records = []
    for fx, key in ((plain, "canvas-plain"), (wired, "canvas-wired")):
        pin = fx.pin()
        plan = fx.plan_for(pin)
        assert plan.workflow.workflow_id != EDA_PROFILE
        records.append((fx, plan, fx.submit(key, plan.workflow, pin)))

    (plain_fx, plain_plan, plain_run), (wired_fx, wired_plan, wired_run) = records
    assert plain_plan.workflow.workflow_id != wired_plan.workflow.workflow_id
    assert plain_run.run.workflow_id != wired_run.run.workflow_id
    assert _stages(plain_fx, plain_run.run.run_id) == [("lint", "lint"), ("simulation", "simulation")]
    assert _edges(plain_fx, plain_run.run.run_id) == []
    assert _edges(wired_fx, wired_run.run.run_id) == [("simulation", "formal", "results", "sim")]
    for fx, plan, submission in records:
        resolved = fx.dispatch().plan_for_run(submission.run)
        assert resolved is not None and resolved.plan_sha256 == plan.plan_sha256


# ------------------------------------------------------------------- fail-closed


def test_unapproved_stage_blocks_submission_without_run_rows(unified_mysql: UnifiedMySQLFixture) -> None:
    # 画布上有 formal，但 Simulator Profile 只批准了 lint/simulation。
    fx = Harness.create(unified_mysql, approved=("lint", "simulation"))
    pin = fx.pin()
    with pytest.raises(ConflictError, match="无法进入统一调度"):
        fx.plan_for(pin)
    assert fx.count("platform_unified_runs") == 0
    assert fx.count("platform_run_input_pins") == 0


def test_tampered_dag_document_breaks_the_evidence_chain(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    pin = fx.pin()
    plan = fx.plan_for(pin)
    submitted = fx.submit("dispatch-tamper", plan.workflow, pin)
    assert fx.dispatch().plan_for_run(submitted.run) is not None

    with fx.opened.database.transaction() as conn:
        row = fx.opened.database.fetch_one(
            conn, "SELECT dag_json FROM platform_verification_workflow_versions "
                  "WHERE workflow_version_id=%s", (fx.workflow_version_id,),
        )
        assert row is not None
        document = json.loads(str(row["dag_json"]))
        document["batches"] = [[node] for node in reversed(list(plan.stage_ids))]
        fx.opened.database.execute(
            conn, "UPDATE platform_verification_workflow_versions SET dag_json=%s "
                  "WHERE workflow_version_id=%s",
            (json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
             fx.workflow_version_id),
        )

    # 版本行的 dag_checksum 只冻结服务端编译产物，改写正文后读回就是摘要校验失败；
    # 分批顺序一致性（_batches）在单测里灌伪造记录覆盖，真库路径进不了那一步。
    with pytest.raises(ArtifactIntegrityError, match="DAG 摘要不匹配"):
        fx.dispatch().plan_for_run(submitted.run)


def test_tampered_dag_checksum_column_is_also_rejected(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    pin = fx.pin()
    plan = fx.plan_for(pin)
    submitted = fx.submit("dispatch-tamper-2", plan.workflow, pin)

    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn, "UPDATE platform_verification_workflow_versions SET dag_checksum=%s "
                  "WHERE workflow_version_id=%s", ("sha256:" + "0" * 64, fx.workflow_version_id),
        )
    with pytest.raises(ArtifactIntegrityError, match="DAG 摘要不匹配"):
        fx.dispatch().plan_for_run(submitted.run)


def test_run_pin_row_absence_reads_back_as_legacy(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    pin = fx.pin()
    plan = fx.plan_for(pin)
    submitted = fx.submit("dispatch-history", plan.workflow, pin)
    assert fx.dispatch().plan_for_run(submitted.run) is not None

    # 模拟 unified_16 之前的历史 Run：没有冻结输入行时只能说「未固定」，不能猜图。
    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn, "DELETE FROM platform_run_input_pins WHERE run_id=%s", (submitted.run.run_id,)
        )
    assert fx.dispatch().plan_for_run(submitted.run) is None
