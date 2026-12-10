"""真实 MySQL 上的 Plan 完整输入旁表：归属复核、幂等重放、指针一致性。

领域判定（命令注入入口、顺序无关摘要、红线 4 基准）在
``tests/unit/test_verification_plan_models.py``；这里只盯 SQL 语义 ——
尤其是 ``platform_verification_plan_bindings.simulator_profile_version_id``
**没有数据库级外键**（unified_14 建表早于 unified_15 的 profile 表），
归属与启停完全依赖这条写路径上的复核。

同一个 fixture 顺带覆盖 :class:`~app.verification.workflow_store.VerificationWorkflowStore`
的草稿/发布/归档真实读写，因为旁表的四个指针必须由它们产生。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.models import DesignDraftBody, DesignRecord
from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    PreconditionFailedError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanBindingRecord, PlanInputPin
from app.verification.profile_models import SimulatorProfileSpec, VersionStatus
from app.verification.profile_service import SimulatorProfileService
from app.verification.profile_store import SimulatorProfileStore
from app.verification.task_models import (
    VerificationPlanBody,
    VerificationPlanVersionRecord,
    VerificationTaskStatus,
)
from app.verification.task_service import VerificationTaskService
from app.verification.task_store import VerificationTaskStore
from app.verification.workflow_models import WorkflowGraph, WorkflowNode
from app.verification.workflow_service import VerificationWorkflowService
from app.verification.workflow_store import VerificationWorkflowStore
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_mysql

pytestmark = pytest.mark.storage_docker

ACTOR = "user:it-plan"
RESOURCES = ResourceRequest(cpus=2, memory_mib=4096, timeout_s=900)
ENTRY_TEXT = "module fifo(input clk); endmodule\n"
TB_CHECKSUM = "sha256:" + "1" * 64


def _now() -> datetime:
    return datetime.now(UTC)


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-plan", "chip", f"w-{uuid4().hex[:12]}", ACTOR)


def _body(design_id: str) -> DesignDraftBody:
    return DesignDraftBody.model_validate({
        "schema": 3,
        "design_id": design_id,
        "top_module": "fifo",
        "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": ENTRY_TEXT}],
        "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "design_configuration": {"verification_package": "legacy"},
    })


def _design(design_id: str, scope: ResourceScope) -> DesignRecord:
    now = _now()
    return DesignRecord(
        design_id=design_id, scope=scope, design_key=f"fifo-{uuid4().hex[:8]}",
        source="user", status="active", display_name="FIFO", top_module="fifo",
        head_revision_id=None, head_seq=0, draft_version=0, draft_checksum=None,
        created_by=ACTOR, created_at=now, updated_at=now,
    )


def _graph(kinds: tuple[str, ...] = ("lint", "simulation")) -> WorkflowGraph:
    nodes = [WorkflowNode.model_validate({"id": kind, "kind": kind}) for kind in kinds]
    return WorkflowGraph.model_validate({"nodes": nodes, "data_edges": []})


def _bigger() -> ResourceRequest:
    """与 :data:`RESOURCES` 正文不同的 Plan 请求：换字段才能让 append_plan 产新版本。"""

    return ResourceRequest(cpus=2, memory_mib=8192, timeout_s=900)


def _profile_spec(**overrides: object) -> SimulatorProfileSpec:
    base: dict[str, object] = {
        "catalogue_profile_id": "verilator",
        "hdl_standard": "systemverilog-2017",
        "trace_format": "vcd",
        "coverage": True,
        "stages": ["simulation", "lint", "coverage"],
        "resources": RESOURCES.model_dump(mode="json"),
    }
    base.update(overrides)
    return SimulatorProfileSpec.model_validate(base)


@dataclass(frozen=True)
class Harness:
    opened: UnifiedMySQLFixture
    scope: ResourceScope
    design_id: str
    revision_id: str
    task_id: str
    plan: VerificationPlanVersionRecord
    workflow_version_id: str
    profile_id: str
    profile_version_id: str
    tasks: VerificationTaskService
    workflows: VerificationWorkflowService
    profiles: SimulatorProfileService
    profile_store: SimulatorProfileStore

    @classmethod
    def create(cls, opened: UnifiedMySQLFixture) -> Harness:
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

        tasks = VerificationTaskService(
            VerificationTaskStore(database), ledger,
            workflow_keys={("managed-sim", 1)},
        )
        task, plan = tasks.create(
            scope=scope, design_id=design_id, task_key="pin", name="Sim",
            description="plan binding contract", actor=ACTOR, now=_now(),
            initial_plan=VerificationPlanBody(
                profile="managed-sim", profile_version=1, resources=RESOURCES,
                top_module="fifo", accept_clamp=False,
            ),
            initial_message="v1",
        )

        profile_store = SimulatorProfileStore(database)
        profiles = SimulatorProfileService(profile_store)
        profile, profile_version, _report = profiles.create(
            scope=scope, name=f"sim-{uuid4().hex[:8]}", display_name="Sim",
            description="it", spec=_profile_spec(), actor=ACTOR, now=_now(),
        )

        workflows = VerificationWorkflowService(VerificationWorkflowStore(database))
        graph = _graph()
        draft, _created = workflows.save_draft(
            scope=scope, design_id=design_id, task_id=task.task_id, graph=graph,
            expected_version=0, expected_checksum="", actor=ACTOR, now=_now(),
            message="draft",
        )
        published, _new, _validation = workflows.publish(
            scope=scope, design_id=design_id, task_id=task.task_id, graph=graph,
            expected_version=draft.version, expected_checksum=draft.checksum,
            actor=ACTOR, now=_now(), message="v1",
        )
        return cls(
            opened=opened, scope=scope, design_id=design_id,
            revision_id=str(head.head_revision_id), task_id=task.task_id, plan=plan,
            workflow_version_id=published.workflow_version_id,
            profile_id=profile.profile_id,
            profile_version_id=profile_version.profile_version_id,
            tasks=tasks, workflows=workflows, profiles=profiles,
            profile_store=profile_store,
        )

    def pin(self, **overrides: object) -> PlanInputPin:
        base: dict[str, object] = {
            "revision_id": self.revision_id,
            "workflow_version_id": self.workflow_version_id,
            "simulator_profile_version_id": self.profile_version_id,
            "resources": RESOURCES.model_dump(mode="json"),
            "providers": [
                {"stage": "simulation", "backend": "local"},
                {"stage": "lint", "backend": "local"},
            ],
            "assets": {
                "files": [
                    {"path": "tb/test_fifo.py", "role": "testbench",
                     "checksum": TB_CHECKSUM, "size_bytes": 1200},
                ],
                "expected_tests": 7,
            },
        }
        base.update(overrides)
        return PlanInputPin.model_validate(base)

    def bind(self, pin: PlanInputPin | None = None) -> tuple[str, bool]:
        return self.workflows.pin_plan(
            scope=self.scope, design_id=self.design_id, task_id=self.task_id,
            plan_version_id=self.plan.plan_version_id, pin=pin or self.pin(),
            actor=ACTOR, now=_now(),
        )

    def read(self) -> PlanBindingRecord | None:
        return self.workflows.get_plan_pin(
            scope=self.scope, design_id=self.design_id,
            plan_version_id=self.plan.plan_version_id,
        )

    def bind_plan(self, pin: PlanInputPin, plan_version_id: str) -> tuple[str, bool]:
        return self.workflows.pin_plan(
            scope=self.scope, design_id=self.design_id, task_id=self.task_id,
            plan_version_id=plan_version_id, pin=pin, actor=ACTOR, now=_now(),
        )

    def next_plan(self) -> str:
        """追加一个 Plan 版本：旁表是「一个版本一份输入」，需要新载体。

        Plan 按正文 checksum 幂等，所以必须换一个真实字段（内存上限），
        否则拿回来的是已存在的那一版，测试会在错误的前提下通过。
        """

        plan, created = self.tasks.append_plan(
            scope=self.scope, design_id=self.design_id, task_id=self.task_id,
            body=VerificationPlanBody(
                profile="managed-sim", profile_version=1, resources=_bigger(),
                top_module="fifo", accept_clamp=False,
            ),
            message="v2", actor=ACTOR, now=_now(),
        )
        assert created is True
        return plan.plan_version_id

    def head_version(self) -> int:
        """profile head 的当前 CAS 版本号（退役也要走 head）。"""

        return self.profiles.require(scope=self.scope, profile_id=self.profile_id).version

    def binding_rows(self) -> int:
        with self.opened.database.connection() as conn:
            row = self.opened.database.fetch_one(
                conn,
                "SELECT COUNT(*) AS count FROM platform_verification_plan_bindings "
                "WHERE plan_version_id=%s",
                (self.plan.plan_version_id,),
            )
        assert row is not None
        return int(row["count"])


@pytest.fixture(scope="module")
def unified_mysql(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    root = tmp_path_factory.mktemp("unified-plan-mysql")
    # 容器按模块复用：每个用例各自的 scope_key 已经保证互不干扰，
    # 逐用例起 mysql:8.4 只会在低配机器上把「等 60 秒就绪」变成随机基础设施故障。
    with isolated_unified_mysql(root, unified=True, ready_ledger=True) as opened:
        yield opened


# ---------------------------------------------------------------- 读写往返


def test_pin_plan_roundtrips_the_frozen_input(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    assert fx.read() is None  # 旧 Plan 没有旁表行，读回 None 而不是报错

    binding_id, created = fx.bind()
    assert created is True and binding_id

    record = fx.read()
    assert record is not None
    assert record.plan_binding_id == binding_id
    assert record.checksum == record.pin.checksum
    assert record.pin.revision_id == fx.revision_id
    assert record.pin.expected_tests == 7
    assert record.task_id == fx.task_id
    assert record.design_id == fx.design_id


def test_identical_replay_is_idempotent_and_appends_nothing(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    first, created = fx.bind()
    assert created is True
    again, re_created = fx.bind()
    assert re_created is False
    assert again == first
    assert fx.binding_rows() == 1


def test_different_content_for_the_same_plan_version_conflicts(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Harness.create(unified_mysql)
    original, _ = fx.bind()
    with pytest.raises(ConflictError, match="已登记"):
        fx.bind(fx.pin(seed=9))
    # 失败的那次不得留下第二行，也不得改动已冻结的那一份。
    assert fx.binding_rows() == 1
    record = fx.read()
    assert record is not None and record.plan_binding_id == original
    assert record.pin.seed is None


def test_pointer_columns_may_be_null_for_a_minimal_pin(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Harness.create(unified_mysql)
    fx.bind(fx.pin(workflow_version_id=None, simulator_profile_version_id=None))
    record = fx.read()
    assert record is not None
    assert record.pin.workflow_version_id is None
    assert record.pin.simulator_profile_version_id is None


# -------------------------------------------------------------- 归属复核


def test_unknown_plan_version_is_not_found(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    with pytest.raises(ResourceNotFoundError, match="Plan"):
        fx.workflows.pin_plan(
            scope=fx.scope, design_id=fx.design_id, task_id=fx.task_id,
            plan_version_id=uuid4().hex, pin=fx.pin(), actor=ACTOR, now=_now(),
        )


def test_revision_from_another_design_is_rejected(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    other = Harness.create(unified_mysql)
    with pytest.raises(ResourceNotFoundError, match="Revision"):
        fx.bind(fx.pin(revision_id=other.revision_id))


def test_workflow_version_from_another_task_is_rejected(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Harness.create(unified_mysql)
    other = Harness.create(unified_mysql)
    with pytest.raises(ResourceNotFoundError, match="工作流版本"):
        fx.bind(fx.pin(workflow_version_id=other.workflow_version_id))
    # 跨作用域同样只说「不存在」，不确认对方资源的存在性。
    with pytest.raises(ResourceNotFoundError):
        other.workflows.pin_plan(
            scope=other.scope, design_id=other.design_id, task_id=other.task_id,
            plan_version_id=other.plan.plan_version_id,
            pin=other.pin(workflow_version_id=fx.workflow_version_id),
            actor=ACTOR, now=_now(),
        )


def test_profile_version_from_another_scope_is_rejected(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Harness.create(unified_mysql)
    other = Harness.create(unified_mysql)
    with pytest.raises(ResourceNotFoundError, match="Profile"):
        fx.bind(fx.pin(simulator_profile_version_id=other.profile_version_id))


def test_retired_profile_version_cannot_be_pinned(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    # 默认指针指向 v1，直接退役会被挡：这条规则兜住「已发布的运行失去配方」。
    with pytest.raises(ConflictError, match="默认版本"):
        fx.profile_store.set_version_status(
            scope=fx.scope, profile_id=fx.profile_id, version=1,
            status=VersionStatus.RETIRED, expected_version=fx.head_version(),
            actor=ACTOR, now=_now(),
        )
    # 把默认切到新版本之后，旧版本才可以退役（正文不变，只改状态位）。
    newer, created, _report = fx.profiles.add_version(
        scope=fx.scope, profile_id=fx.profile_id, spec=_profile_spec(resources=_bigger()),
        expected_version=fx.head_version(), actor=ACTOR, now=_now(), message="v2",
    )
    assert created is True and newer.version == 2
    retired = fx.profile_store.set_version_status(
        scope=fx.scope, profile_id=fx.profile_id, version=1,
        status=VersionStatus.RETIRED, expected_version=fx.head_version(),
        actor=ACTOR, now=_now(),
    )
    assert retired.status is VersionStatus.RETIRED
    with pytest.raises(ConflictError, match="退役"):
        fx.bind(fx.pin(simulator_profile_version_id=retired.profile_version_id))
    # 挡的是那个指针，不是整个 Profile：现役版本仍可正常登记。
    fx.bind_plan(fx.pin(simulator_profile_version_id=newer.profile_version_id), fx.next_plan())


def test_disabled_profile_head_cannot_be_pinned(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    # 先正常登记一份，证明停用只挡住新的绑定，不会把历史 Plan 变成读不出来。
    binding_id, _created = fx.bind()
    head = fx.profiles.require(scope=fx.scope, profile_id=fx.profile_id)
    fx.profiles.set_enabled(
        scope=fx.scope, profile_id=fx.profile_id, enabled=False,
        expected_version=head.version, actor=ACTOR, now=_now(),
    )
    version = fx.profiles.get_version(scope=fx.scope, profile_id=fx.profile_id, version=1)
    with pytest.raises(ConflictError, match="停用"):
        fx.bind_plan(fx.pin(simulator_profile_version_id=version.profile_version_id),
                     fx.next_plan())
    record = fx.read()
    assert record is not None and record.plan_binding_id == binding_id


def test_archived_task_refuses_new_pins(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    task = fx.tasks.get(scope=fx.scope, design_id=fx.design_id, task_id=fx.task_id)
    fx.tasks.update(
        scope=fx.scope, design_id=fx.design_id, task_id=fx.task_id,
        expected_version=task.version, name="Sim", description="archived",
        status=VerificationTaskStatus.ARCHIVED, actor=ACTOR, now=_now(),
    )
    with pytest.raises(ConflictError, match="归档"):
        fx.bind()


# ------------------------------------------------------------ 完整性与 CAS


def test_revision_pointer_is_guarded_by_a_foreign_key(unified_mysql: UnifiedMySQLFixture) -> None:
    """``revision_id`` 有真外键：想绕开服务改指针，MySQL 就先把这次写入拒掉。"""

    fx = Harness.create(unified_mysql)
    fx.bind()
    with pytest.raises(StorageBackendError), fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn,
            "UPDATE platform_verification_plan_bindings SET revision_id=%s "
            "WHERE plan_version_id=%s",
            (uuid4().hex, fx.plan.plan_version_id),
        )
    record = fx.read()
    assert record is not None and record.pin.revision_id == fx.revision_id


def test_profile_pointer_drift_is_an_integrity_error(unified_mysql: UnifiedMySQLFixture) -> None:
    """profile 指针没有外键（unified_14 早于 unified_15），只能靠读路径复核。

    这一列被绕开服务改过时返回 500，而不是挑一份当真：列上的指针与正文
    已经互相矛盾，任何一边都不足以再被当成冻结输入。
    """

    fx = Harness.create(unified_mysql)
    fx.bind()
    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn,
            "UPDATE platform_verification_plan_bindings SET simulator_profile_version_id=%s "
            "WHERE plan_version_id=%s",
            (uuid4().hex, fx.plan.plan_version_id),
        )
    with pytest.raises(ArtifactIntegrityError, match="simulator_profile_version_id"):
        fx.read()


def test_spec_tampering_breaks_the_row_checksum(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    fx.bind()
    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn,
            "UPDATE platform_verification_plan_bindings SET spec_json=%s "
            "WHERE plan_version_id=%s",
            ('{"schema": 2, "revision_id": "x"}', fx.plan.plan_version_id),
        )
    with pytest.raises(ArtifactIntegrityError, match="checksum"):
        fx.read()


def test_plan_pin_read_requires_the_same_design(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Harness.create(unified_mysql)
    fx.bind()
    other = Harness.create(unified_mysql)
    # 别的 design 读不到这一行：按 design_id 过滤，返回 None 而不是泄露摘要。
    assert other.workflows.get_plan_pin(
        scope=other.scope, design_id=other.design_id,
        plan_version_id=fx.plan.plan_version_id,
    ) is None


def test_draft_cas_rejects_stale_writes(unified_mysql: UnifiedMySQLFixture) -> None:
    """顺带覆盖草稿 head 的 CAS：这是「改草稿不影响已发布版本」的前提。"""

    fx = Harness.create(unified_mysql)
    with pytest.raises(PreconditionFailedError, match="他人修改"):
        fx.workflows.save_draft(
            scope=fx.scope, design_id=fx.design_id, task_id=fx.task_id,
            graph=_graph(("simulation",)), expected_version=0, expected_checksum="",
            actor=ACTOR, now=_now(), message="stale",
        )
    draft = fx.workflows.require_draft(
        scope=fx.scope, design_id=fx.design_id, task_id=fx.task_id
    )
    assert draft.version == 1
    # 已发布版本不会因为草稿继续编辑而变化。
    published = fx.workflows.get_version(
        scope=fx.scope, design_id=fx.design_id, task_id=fx.task_id,
        workflow_version_id=fx.workflow_version_id,
    )
    assert [node.kind.value for node in published.graph.nodes] == ["lint", "simulation"]
