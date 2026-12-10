"""Run 冻结输入（unified_16）的领域契约、入口强制与读回复核。

这些用例不碰 mysql：store 侧只验证「正文/列/缺项码」三者必须一致的读回逻辑，
真正的同事务原子性、幂等重放与 Plan 事后变化由 ``tests/integration/test_run_input_pin_mysql.py`` 盯。
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import Mock, patch

import pytest

from app.errors import ArtifactIntegrityError, ConfigurationError, ConflictError
from app.models.design_snapshot import ToolchainProfile
from app.persistence.input_pin_schema import RUN_INPUT_PINS
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanInputPin
from app.verification.task_models import VerificationContext
from app.workflow.unified.input_pin import UNBOUND_REASONS, RunInputPin, pin_managed_run
from app.workflow.unified.input_pin_store import _INSERT_PIN, _PIN_COLUMNS, RunInputPinStore
from app.workflow.unified.models import LaunchSpec, StageKind, StageSpec, Workflow
from app.workflow.unified.runs import RunService

ACTOR = "user:alice"
RESOURCES = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300)
DESIGN = "b" * 32
REVISION = "e" * 32
SNAPSHOT = "sha256:" + "1" * 64
BINDING_SHA = "sha256:" + "2" * 64
RUN_ID = "d" * 32


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


def _workflow() -> Workflow:
    return Workflow(
        workflow_id="managed-simulation", version=1,
        stages=(StageSpec(stage_id="sim", kind=StageKind.SIMULATION),),
    )


def _spec(**updates: object) -> LaunchSpec:
    payload: dict[str, object] = {
        "runtime_profile": "managed-simulation", "runtime_profile_version": 1,
        "approved_toolchain": ToolchainProfile(), "requested_resources": RESOURCES,
        "approved_resources": RESOURCES,
    }
    payload.update(updates)
    return LaunchSpec.model_validate(payload)


def _context() -> VerificationContext:
    return VerificationContext.model_validate({
        "task_id": "a" * 32, "plan_version_id": "c" * 32, "plan_version": 1,
        "plan_checksum": "sha256:" + "3" * 64,
    })


def _plan_pin(**updates: object) -> PlanInputPin:
    payload: dict[str, object] = {
        "revision_id": REVISION,
        "workflow_version_id": "1" * 32,
        "simulator_profile_version_id": "2" * 32,
        "resources": {"cpus": 1, "memory_mib": 2048, "timeout_s": 300},
        "providers": [{"stage": "simulation", "backend": "local", "recipe": "default"}],
        "assets": {
            "files": [{"path": "verification/fifo_test.py", "role": "testbench",
                       "checksum": "sha256:" + "8" * 64, "size_bytes": 128}],
            "expected_tests": 7,
        },
    }
    payload.update(updates)
    return PlanInputPin.model_validate(payload)


def _pin(**updates: object) -> RunInputPin:
    """默认构造一个「绑定 Plan」的冻结输入；测试用 updates 打破某一维。"""

    payload: dict[str, object] = {
        "design_id": DESIGN, "revision_id": REVISION, "snapshot_hash": SNAPSHOT,
        "binding_checksum": BINDING_SHA, "workflow": _workflow(), "spec": _spec(),
        "accept_clamp": False, "verification": _context(), "plan_pin": _plan_pin(),
    }
    payload.update(updates)
    return pin_managed_run(**payload)  # type: ignore[arg-type]


def _pin_row(pin: RunInputPin, *, scope: ResourceScope, run_id: str) -> dict[str, Any]:
    return {
        "run_id": run_id, "scope_key": scope.scope_key, "design_id": pin.design_id,
        "revision_id": pin.revision_id, "snapshot_hash": pin.snapshot_hash, "source": pin.source,
        "task_id": pin.task_id, "plan_version_id": pin.plan_version_id,
        "plan_version": pin.plan_version, "plan_checksum": pin.plan_checksum,
        "workflow_version_id": pin.workflow_version_id,
        "simulator_profile_version_id": pin.simulator_profile_version_id,
        "provider_digest": pin.provider_digest, "assets_digest": pin.assets_digest,
        "expected_tests": pin.expected_tests, "pin_sha256": pin.checksum,
        "payload_json": json.dumps(pin.payload(), separators=(",", ":")),
        "reason_json": json.dumps(list(pin.missing_dimensions()), separators=(",", ":")),
    }


# ------------------------------------------------------------------ 领域契约


def test_bound_pin_mirrors_every_plan_dimension() -> None:
    plan = _plan_pin()
    pin = _pin(plan_pin=plan)

    assert pin.source == "plan" and pin.complete and pin.missing_dimensions() == ()
    assert (pin.task_id, pin.plan_version_id, pin.plan_version) == ("a" * 32, "c" * 32, 1)
    assert pin.workflow_version_id == plan.workflow_version_id
    assert pin.simulator_profile_version_id == plan.simulator_profile_version_id
    assert pin.assets_digest == plan.protected_digest and pin.expected_tests == 7
    assert pin.providers == plan.providers


def test_payload_round_trip_survives_alias_and_extra_forbid() -> None:
    pin = _pin()
    raw = json.loads(json.dumps(pin.payload()))

    assert RunInputPin.model_validate(raw) == pin
    assert raw["schema"] == 1 and "schema_version" not in raw
    # 正文换个排列也必须还是同一份输入：摘要只认内容，不认客户端顺序。
    assert RunInputPin.from_payload(dict(reversed(list(raw.items())))).checksum == pin.checksum
    with pytest.raises(ValueError, match="schema"):
        RunInputPin.from_payload({**raw, "schema": 99})


def test_unbound_pin_must_cite_a_registered_reason() -> None:
    for reason in sorted(UNBOUND_REASONS):
        pin = _pin(verification=None, plan_pin=None, reason=reason)
        assert pin.source == "unbound" and not pin.complete
        assert pin.missing_dimensions() == (reason,)
        assert pin.providers == () and pin.assets_digest is None
    with pytest.raises(ValueError, match="缺项码"):
        _pin(verification=None, plan_pin=None, reason="self_declared_ok")


def test_plan_disagreement_fails_closed() -> None:
    assert _pin().complete
    with pytest.raises(ValueError, match="Revision"):
        _pin(plan_pin=_plan_pin(revision_id="f" * 32))
    with pytest.raises(ValueError, match="资源"):
        _pin(plan_pin=_plan_pin(resources=ResourceRequest(cpus=4, memory_mib=8192, timeout_s=1800)))
    with pytest.raises(ValueError, match="Top"):
        _pin(plan_pin=_plan_pin(top_module="other"))
    # clamp 许可也得一致：请求方偷偷放宽后 pin 就不能再自证输入。
    with pytest.raises(ValueError, match="clamp"):
        _pin(accept_clamp=True)


def test_unpinned_pointers_are_reported_not_hidden() -> None:
    pin = _pin(plan_pin=_plan_pin(workflow_version_id=None, simulator_profile_version_id=None))

    assert not pin.complete
    assert set(pin.missing_dimensions()) == {"workflow_version_unpinned", "simulator_profile_unpinned"}


# ------------------------------------------------------------------ 写入口


def _service() -> tuple[RunService, Mock]:
    designs = Mock()
    designs.read_revision.return_value = Mock(
        revision=Mock(design_id=DESIGN, snapshot_hash=SNAPSHOT, top_module="fifo")
    )
    store = Mock()
    store.insert.return_value = Mock(run=Mock(), created=True)
    return RunService(designs, store), store


def _submitted_pin(**kwargs: object) -> RunInputPin:
    service, store = _service()
    with patch("app.workflow.unified.runs.build_binding", return_value=Mock(binding_checksum=BINDING_SHA)):
        service.submit(  # type: ignore[arg-type]
            scope=_scope(), actor=ACTOR, design_id=DESIGN, design_revision_id=REVISION,
            workflow=_workflow(), spec=_spec(), idempotency_key="key-1", **kwargs,
        )
    pin = store.insert.call_args.kwargs["pin"]
    assert isinstance(pin, RunInputPin)
    return pin


def test_bound_submission_without_plan_pin_is_refused() -> None:
    service, store = _service()
    with (patch("app.workflow.unified.runs.build_binding", return_value=Mock(binding_checksum=BINDING_SHA)),
          pytest.raises(ConflictError, match="尚未登记完整输入")):
        service.submit(  # type: ignore[arg-type]
            scope=_scope(), actor=ACTOR, design_id=DESIGN, design_revision_id=REVISION,
            workflow=_workflow(), spec=_spec(), idempotency_key="key-1", verification=_context(),
        )
    store.insert.assert_not_called()


def test_unbound_entries_still_freeze_a_pin_with_their_reason() -> None:
    assert _submitted_pin(pin_reason="legacy_job_entry").missing_dimensions() == ("legacy_job_entry",)
    assert _submitted_pin(regression=True).missing_dimensions() == ("regression_dispatch",)
    assert _submitted_pin().missing_dimensions() == ("no_verification_context",)


def test_bound_submission_mirrors_plan_into_the_stored_pin() -> None:
    service, store = _service()
    with patch("app.workflow.unified.runs.build_binding", return_value=Mock(binding_checksum=BINDING_SHA)):
        service.submit(  # type: ignore[arg-type]
            scope=_scope(), actor=ACTOR, design_id=DESIGN, design_revision_id=REVISION,
            workflow=_workflow(), spec=_spec(), idempotency_key="key-1",
            verification=_context(), plan_pin=_plan_pin(),
        )
    pin = store.insert.call_args.kwargs["pin"]

    assert pin.source == "plan" and pin.complete
    assert pin.binding_checksum == BINDING_SHA
    assert pin.plan_checksum == _context().plan_checksum


def test_unregistered_reason_is_a_configuration_error() -> None:
    service, _ = _service()
    with pytest.raises(ConfigurationError, match="缺项码"):
        service.submit(  # type: ignore[arg-type]
            scope=_scope(), actor=ACTOR, design_id=DESIGN, design_revision_id=REVISION,
            workflow=_workflow(), spec=_spec(), idempotency_key="key-1", pin_reason="looks_harmless",
        )


# ------------------------------------------------------------------ 读回复核


def _store() -> RunInputPinStore:
    return object.__new__(RunInputPinStore)


def test_declared_columns_and_placeholders_stay_aligned() -> None:
    declared = tuple(column.name for column in RUN_INPUT_PINS.columns)

    assert declared == _PIN_COLUMNS
    assert _INSERT_PIN.count("%s") == len(declared)


def test_hydration_returns_the_frozen_body() -> None:
    pin = _pin()
    row = _pin_row(pin, scope=_scope(), run_id=RUN_ID)

    assert _store()._hydrate(row, scope=_scope(), run_id=RUN_ID) == pin


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("pin_sha256", "sha256:" + "9" * 64, "登记摘要"),
        ("assets_digest", "sha256:" + "9" * 64, "列与正文不一致"),
        ("reason_json", '["no_verification_context"]', "缺项码"),
        ("payload_json", "{}", "正文"),
    ],
)
def test_hydration_rejects_any_inconsistency(field: str, value: object, message: str) -> None:
    pin = _pin()
    row = _pin_row(pin, scope=_scope(), run_id=RUN_ID) | {field: value}

    with pytest.raises(ArtifactIntegrityError, match=message):
        _store()._hydrate(row, scope=_scope(), run_id=RUN_ID)


def test_hydration_rejects_foreign_run_ownership() -> None:
    row = _pin_row(_pin(), scope=_scope(), run_id=RUN_ID)

    with pytest.raises(ArtifactIntegrityError, match="列与正文不一致"):
        _store()._hydrate(row, scope=_scope(), run_id="9" * 32)
