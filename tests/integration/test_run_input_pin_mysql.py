"""Run 冻结输入（unified_16）在真实 MySQL 上的写入、读回与防篡改证据。

这些用例只回答一件事：**Run 事后能不能自证它跑的是什么**。
* 提交瞬间必须落一行可自证的冻结输入，且与 Run 同事务；
* Plan 后续改版、旁表被改写，都不得回头改变已提交 Run 的正文；
* 读回时正文、摘要、反范式列、缺项码四者互斥校验，任一不符即存储完整性事故；
* 绑定 Plan 却没登记完整输入的入口一律拒绝，且不留下半状态。

数字与结论全部来自真实容器执行；不放宽门禁，也不用 Mock 代替。
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest

from app.errors import ArtifactIntegrityError, ConfigurationError, ConflictError
from app.models.rtl_bundle import text_bundle_digest
from app.scheduling.models import ResourceRequest
from app.verification.plan_models import (
    AssetRole,
    PlanAsset,
    PlanAssets,
    PlanInputPin,
    StageProvider,
)
from app.verification.task_models import VerificationContext
from app.workflow.unified.input_pin import RunInputPin
from app.workflow.unified.models import LaunchSpec, StageKind
from app.workflow.unified.runs import Submission
from tests.integration.test_verification_tasks_mysql import (
    ACTOR,
    RESOURCES,
    Fixture,
    _count,
    _now,
)
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_mysql

pytestmark = pytest.mark.storage_docker

TB_CHECKSUM = text_bundle_digest({"verification/fifo_test.py": "test"})


@pytest.fixture(scope="module")
def unified_mysql(tmp_path_factory: pytest.TempPathFactory) -> Iterator[UnifiedMySQLFixture]:
    root = tmp_path_factory.mktemp("unified-run-input-pin")
    with isolated_unified_mysql(root, unified=True, ready_ledger=True) as opened:
        yield opened


def _head(fx: Fixture) -> str:
    revision = fx.ledger.get(scope=fx.scope, design_id=fx.design_id).head_revision_id
    assert revision is not None
    return revision


def _pin_for(fx: Fixture, context: VerificationContext, **updates: object) -> PlanInputPin:
    """登记（并返回）该 Plan 版本的 schema 2 完整输入。"""

    pin = PlanInputPin(
        revision_id=_head(fx),
        resources=updates.pop("resources", RESOURCES),
        providers=(StageProvider(stage=StageKind.SIMULATION, backend="local", recipe="default"),),
        assets=PlanAssets(
            files=(
                PlanAsset(
                    path="verification/fifo_test.py", role=AssetRole.TESTBENCH,
                    checksum=TB_CHECKSUM, size_bytes=8,
                ),
            ),
            expected_tests=1,
        ),
        **updates,
    )
    fx.pins.pin_plan(
        scope=fx.scope, design_id=fx.design_id, task_id=context.task_id,
        plan_version_id=context.plan_version_id, pin=pin, actor=ACTOR, now=_now(),
    )
    return pin


def _submit(
    fx: Fixture, key: str, context: VerificationContext | None, pin: PlanInputPin | None,
    *, spec: LaunchSpec | None = None, **kwargs: object,
) -> Submission:
    return fx.run_service.submit(
        scope=fx.scope,
        actor=ACTOR,
        design_id=fx.design_id,
        design_revision_id=_head(fx),
        workflow=fx.workflow,
        spec=spec or fx.spec,
        idempotency_key=key,
        verification=context,
        plan_pin=pin,
        **kwargs,  # type: ignore[arg-type]
    )


def _rows(fx: Fixture, run_id: str) -> dict[str, object]:
    with fx.opened.database.connection() as conn:
        row = fx.opened.database.fetch_one(
            conn, "SELECT * FROM platform_run_input_pins WHERE run_id=%s", (run_id,)
        )
    assert row is not None
    return dict(row)


def test_bound_run_records_frozen_plan_input(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    context = fx.context(task.task_id, plan.plan_version_id)
    registered = _pin_for(fx, context)
    submitted = _submit(fx, "pin-bound", context, registered)
    run_id = submitted.run.run_id

    assert _count(fx.opened.database, "platform_run_input_pins", "run_id", run_id) == 1
    pin = fx.input_pin(run_id)
    assert isinstance(pin, RunInputPin)
    assert pin.source == "plan"
    assert (pin.task_id, pin.plan_version_id, pin.plan_version, pin.plan_checksum) == (
        task.task_id, plan.plan_version_id, plan.version, plan.checksum
    )
    assert pin.design_id == fx.design_id and pin.revision_id == _head(fx)
    assert pin.plan_pin == registered
    # Plan 侧没有登记工作流版本与 Simulator Profile 版本时，只能如实上报缺项，不得伪造。
    assert pin.missing_dimensions() == ("workflow_version_unpinned", "simulator_profile_unpinned")
    assert pin.complete is False
    assert pin.expected_tests == 1 and pin.assets_digest == registered.protected_digest
    assert pin.provider_digest == text_bundle_digest(
        [entry.model_dump(mode="json", by_alias=True) for entry in registered.providers]
    )
    assert pin.workflow_version_id is None and pin.simulator_profile_version_id is None
    assert pin.checksum == _rows(fx, run_id)["pin_sha256"]


def test_replay_returns_identical_pin_and_new_version_stays_separate(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    first_ctx = fx.context(task.task_id, plan.plan_version_id)
    first = _submit(fx, "pin-replay", first_ctx, _pin_for(fx, first_ctx))
    original = fx.input_pin(first.run.run_id)
    assert original is not None

    replay = _submit(fx, "pin-replay", first_ctx, original.plan_pin)
    assert replay.created is False and replay.run.run_id == first.run.run_id
    assert fx.input_pin(replay.run.run_id) == original
    assert _count(fx.opened.database, "platform_run_input_pins", "run_id", first.run.run_id) == 1

    # Plan 改版后另起一次 Run：新冻结输入指向新版本，绝不回写已提交的那一行。
    later = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=302)
    second_plan, created = fx.tasks.append_plan(
        scope=fx.scope, design_id=fx.design_id, task_id=task.task_id,
        body=fx.plan_body.model_copy(update={"resources": later}),
        message="v2", actor=ACTOR, now=_now(),
    )
    assert created is True
    second_ctx = fx.context(task.task_id, second_plan.plan_version_id)
    second_pin = _pin_for(fx, second_ctx, resources=later, seed=7)
    spec2 = fx.spec.model_copy(
        update={"requested_resources": later, "approved_resources": later}
    )
    second = _submit(fx, "pin-v2", second_ctx, second_pin, spec=spec2)

    assert second.run.run_id != first.run.run_id
    still = fx.input_pin(first.run.run_id)
    assert still == original and still.plan_pin is not None and still.plan_pin.seed is None
    pinned = fx.input_pin(second.run.run_id)
    assert pinned is not None and pinned.plan_version == 2
    assert pinned.plan_version_id == second_plan.plan_version_id
    assert pinned.plan_pin is not None and pinned.plan_pin.seed == 7
    assert pinned.requested_resources == later

    for_version = fx.runs.input_pins_for_plan(
        scope=fx.scope, plan_version_id=plan.plan_version_id
    )
    assert [item.plan_checksum for item in for_version] == [plan.checksum]
    assert for_version[0] == original
    second_version = fx.runs.input_pins_for_plan(
        scope=fx.scope, plan_version_id=second_plan.plan_version_id
    )
    assert len(second_version) == 1 and second_version[0] == pinned
    assert second_version[0].plan_version_id == second_plan.plan_version_id


def test_pin_row_tampering_is_detected_in_three_ways(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    context = fx.context(task.task_id, plan.plan_version_id)
    submitted = _submit(fx, "pin-tamper", context, _pin_for(fx, context))
    run_id = submitted.run.run_id
    assert fx.input_pin(run_id) is not None
    row = _rows(fx, run_id)

    def mutate(**columns: object) -> None:
        with fx.opened.database.transaction() as conn:
            fx.opened.database.execute(
                conn,
                "UPDATE platform_run_input_pins SET payload_json=%s,plan_version=%s,reason_json=%s "
                "WHERE run_id=%s",
                (
                    columns.get("payload_json", row["payload_json"]),
                    columns.get("plan_version", row["plan_version"]),
                    columns.get("reason_json", row["reason_json"]),
                    run_id,
                ),
            )

    # 1) 正文被改写但登记摘要没跟着改
    tampered = str(row["payload_json"]).replace('"seed":null', '"seed":42')
    assert tampered != row["payload_json"]
    mutate(payload_json=tampered)
    with pytest.raises(ArtifactIntegrityError, match="登记摘要"):
        fx.input_pin(run_id)

    # 2) 正文还原，反范式列与正文不符
    mutate(plan_version=7)
    with pytest.raises(ArtifactIntegrityError, match="列与正文"):
        fx.input_pin(run_id)

    # 3) 列还原，缺项码与正文推导结果不符
    mutate(plan_version=row["plan_version"], reason_json="[]")
    with pytest.raises(ArtifactIntegrityError, match="缺项码"):
        fx.input_pin(run_id)

    mutate()
    assert fx.input_pin(run_id) is not None


def test_run_pin_is_independent_from_plan_side_binding(unified_mysql: UnifiedMySQLFixture) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    context = fx.context(task.task_id, plan.plan_version_id)
    submitted = _submit(fx, "pin-independent", context, _pin_for(fx, context))
    run_id = submitted.run.run_id
    frozen = fx.input_pin(run_id)
    assert frozen is not None and frozen.plan_pin is not None

    # 旁表正文被绕开写入口改写：Plan 侧读回立刻是完整性事故，
    # 但已提交 Run 的冻结副本必须原样可读——否则报告就说不清自己基于什么。
    spec = fx.pins.get_plan_pin(
        scope=fx.scope, design_id=fx.design_id, plan_version_id=plan.plan_version_id
    )
    assert spec is not None
    payload = spec.pin.model_dump(mode="json", by_alias=True)
    payload["seed"] = 99
    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn,
            "UPDATE platform_verification_plan_bindings SET spec_json=%s WHERE plan_version_id=%s",
            (json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
             plan.plan_version_id),
        )
    with pytest.raises(ArtifactIntegrityError):
        fx.pins.get_plan_pin(
            scope=fx.scope, design_id=fx.design_id, plan_version_id=plan.plan_version_id
        )
    assert fx.input_pin(run_id) == frozen


def test_unbound_entries_record_registered_missing_dimensions(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Fixture.create(unified_mysql)
    direct = fx.submit("pin-direct")
    pin = fx.input_pin(direct.run.run_id)
    assert pin is not None and pin.source == "unbound"
    assert pin.missing_dimensions() == ("no_verification_context",)
    assert pin.plan_pin is None and pin.plan_checksum is None

    # 兼容入口（旧 Job / 回归派发）同样有 pin 行，但只能写已登记的缺项码。
    legacy = _submit(fx, "pin-legacy", None, None, pin_reason="legacy_job_entry")
    assert legacy.created is True
    legacy_pin = fx.input_pin(legacy.run.run_id)
    assert legacy_pin is not None
    assert legacy_pin.missing_dimensions() == ("legacy_job_entry",)

    backfill = _submit(fx, "pin-regression", None, None, regression=True)
    assert backfill.created is True
    backfill_pin = fx.input_pin(backfill.run.run_id)
    assert backfill_pin is not None
    assert backfill_pin.missing_dimensions() == ("regression_dispatch",)


def test_unregistered_reason_or_missing_plan_input_is_refused_without_half_state(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    context = fx.context(task.task_id, plan.plan_version_id)
    tables = ("platform_unified_runs", "platform_run_design_bindings", "platform_run_input_pins")
    baseline = {name: _count(fx.opened.database, name, "scope_key", fx.scope.scope_key) for name in tables}

    # 编不出合法缺项码的入口：配置错误，不是存储事故。
    with pytest.raises(ConfigurationError, match="未登记"):
        _submit(fx, "pin-bogus", None, None, pin_reason="because_i_said_so")
    # 绑定了 Plan 却没有登记完整输入：必须拒绝对外提交，而不是偷偷冻结一份猜测。
    with pytest.raises(ConflictError, match="尚未登记完整输入"):
        _submit(fx, "pin-unregistered", context, None)

    for name in tables:
        assert _count(fx.opened.database, name, "scope_key", fx.scope.scope_key) == baseline[name]


def test_pin_write_failure_rolls_back_the_whole_run_graph(
    unified_mysql: UnifiedMySQLFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    context = fx.context(task.task_id, plan.plan_version_id)

    def boom(*_args, **_kwargs):
        raise RuntimeError("pin fault")

    monkeypatch.setattr(fx.runs._input_pins, "insert_in_transaction", boom)
    with pytest.raises(RuntimeError, match="pin fault"):
        _submit(fx, "pin-rollback", context, _pin_for(fx, context))
    assert _count(fx.opened.database, "platform_unified_runs", "scope_key", fx.scope.scope_key) == 0
    assert _count(fx.opened.database, "platform_run_input_pins", "scope_key", fx.scope.scope_key) == 0


def test_historical_run_without_pin_row_reads_back_as_absent(
    unified_mysql: UnifiedMySQLFixture,
) -> None:
    fx = Fixture.create(unified_mysql)
    task, plan = fx.create_task()
    context = fx.context(task.task_id, plan.plan_version_id)
    submitted = _submit(fx, "pin-history", context, _pin_for(fx, context))
    run_id = submitted.run.run_id
    assert fx.input_pin(run_id) is not None
    # 模拟 unified_16 之前创建的历史 Run：没有登记行就只能报「未固定」，绝不补写。
    with fx.opened.database.transaction() as conn:
        fx.opened.database.execute(
            conn, "DELETE FROM platform_run_input_pins WHERE run_id=%s", (run_id,)
        )
    assert fx.input_pin(run_id) is None
    assert _count(fx.opened.database, "platform_run_input_pins", "run_id", run_id) == 0
    assert fx.runs.get(scope=fx.scope, run_id=run_id) is not None
