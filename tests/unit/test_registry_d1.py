"""D 批动态注册与阶段路由的纯逻辑测试（不连 MySQL、不执行任何工具）。

这些用例只校验声明/规则/回退/绑定契约：选中工具不等于验证通过，UNKNOWN 健康
也不等于可用；真实执行证据仍以原生报告为准。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.errors import InvalidRequestError, UnsupportedToolError
from app.registry.models import (
    Ecosystem,
    EntryKind,
    EntryStatus,
    FormalMode,
    FormalTaskRef,
    HealthRecord,
    HealthState,
    ParamKind,
    ParamSpec,
    RegistryCandidate,
    RegistryEntry,
    RegistryRevision,
    RejectionReason,
    RouteDecision,
    RouteRequest,
    SourceKind,
    Stage,
    ToolBinding,
    ToolCapability,
    Transport,
    binding_from_decision,
)
from app.registry.resolver import require_selected, resolve
from app.registry.seed import default_entries
from app.security.scope import ResourceScope

NOW = datetime(2026, 1, 1, tzinfo=UTC)
WORKSPACE = ResourceScope.workspace_scope("acme", "p1", "w1", "user:alice")
PROJECT = ResourceScope.project_scope("acme", "p1")
BINDING_ID = "0123456789abcdef0123456789abcdef"
RUN_ID = "fedcba9876543210fedcba9876543210"


# --------------------------------------------------------------------------- 构造


def _health(
    entry_id: str,
    state: HealthState = HealthState.HEALTHY,
    *,
    ttl_s: int = 60,
    now: datetime = NOW,
) -> HealthRecord:
    return HealthRecord(
        entry_id=entry_id,
        revision=1,
        state=state,
        source="test_probe",
        checked_at=now,
        expires_at=now + timedelta(seconds=ttl_s),
    )


def _capability(
    stage: Stage = Stage.SIM,
    *,
    equivalence: str = "sim-results-xml",
    signoff: bool = False,
    native_report: str = "results.xml",
    formal_tasks: tuple[FormalTaskRef, ...] = (),
) -> ToolCapability:
    return ToolCapability(
        stage=stage,
        native_report=native_report,
        equivalence_class=equivalence,
        signoff=signoff,
        formal_tasks=formal_tasks,
    )


def _candidate(
    entry_id: str = "cocotb.sim",
    *,
    stage: Stage = Stage.SIM,
    adapter: str = "cocotb",
    parser: str = "results-xml",
    capabilities: tuple[ToolCapability, ...] | None = None,
    params: tuple[ParamSpec, ...] = (),
    priority: int = 100,
    status: EntryStatus = EntryStatus.ENABLED,
    kind: EntryKind = EntryKind.TOOL,
    source: SourceKind = SourceKind.OPEN_SOURCE,
    health: HealthRecord | None = None,
    scope: ResourceScope = PROJECT,
    revision: int = 1,
) -> RegistryCandidate:
    entry = RegistryEntry(
        entry_id=entry_id,
        kind=kind,
        source_kind=source,
        ecosystem=Ecosystem.GENERIC,
        transport=(
            Transport.LOCAL_PROCESS if kind is EntryKind.COMPONENT else Transport.DOCKER
        ),
        scope=scope,
        display_name=entry_id,
        priority=priority,
        status=status,
    )
    snapshot = RegistryRevision(
        revision=revision,
        adapter=adapter,
        parser=parser,
        capabilities=(_capability(stage),) if capabilities is None else capabilities,
        params=params,
    )
    return RegistryCandidate(
        entry=entry, revision=snapshot, health=health or _health(entry_id)
    )


def _request(**overrides: object) -> RouteRequest:
    values: dict[str, object] = {"scope": WORKSPACE, "stage": Stage.SIM, "now": NOW}
    values.update(overrides)
    return RouteRequest(**values)  # type: ignore[arg-type]


def _reasons(decision: RouteDecision) -> set[RejectionReason]:
    return {item.reason for item in decision.rejections}


def _sim_params() -> tuple[ParamSpec, ...]:
    return (
        ParamSpec(name="test_module", required=True),
        ParamSpec(name="seed", kind=ParamKind.INTEGER, minimum=0, maximum=999),
    )


def _formal_candidate() -> RegistryCandidate:
    capability = _capability(
        Stage.FORMAL,
        equivalence="formal-status",
        native_report="status",
        formal_tasks=(FormalTaskRef(task_id="safety", mode=FormalMode.PROVE),),
    )
    return _candidate(
        "sby.formal",
        stage=Stage.FORMAL,
        adapter="sby",
        parser="status-file",
        capabilities=(capability,),
    )


def _seed_candidates() -> tuple[RegistryCandidate, ...]:
    """默认登记 + 未探测健康：与 seed 语义一致，但完全不落库。"""

    return tuple(
        RegistryCandidate(
            entry=entry,
            revision=revision,
            health=HealthRecord.unknown(entry.entry_id, revision.revision, now=NOW),
        )
        for entry, revision in default_entries(tenant="acme", project="p1", now=NOW)
    )


# --------------------------------------------------------------------------- 选择顺序


def test_explicit_selection_beats_priority() -> None:
    decision = resolve(
        [
            _candidate("aaa.sim", priority=900),
            _candidate("zzz.sim", priority=10),
        ],
        _request(requested_entry_id="zzz.sim"),
    )

    assert decision.strict is True
    assert decision.selected is not None
    assert decision.selected.entry_id == "zzz.sim"
    assert RejectionReason.NOT_SELECTED in _reasons(decision)


def test_priority_descends_then_stable_entry_id_decides() -> None:
    decision = resolve(
        [_candidate("b.sim", priority=100), _candidate("a.sim", priority=100)],
        _request(),
    )

    assert decision.selected is not None
    assert decision.selected.entry_id == "a.sim"
    assert {item.entry_id for item in decision.rejections} == {"b.sim"}


def test_policy_priority_overrides_come_from_request_not_client_defaults() -> None:
    decision = resolve(
        [_candidate("a.sim", priority=100), _candidate("b.sim", priority=100)],
        _request(priority_overrides={"b.sim": 900}),
    )

    assert decision.selected is not None
    assert decision.selected.entry_id == "b.sim"


def test_every_candidate_is_selected_or_rejected_with_reason() -> None:
    component = _candidate(
        "e.component",
        kind=EntryKind.COMPONENT,
        capabilities=(_capability(Stage.SIM),),
    )
    candidates = [
        _candidate("a.sim"),
        _candidate("b.disabled", status=EntryStatus.DISABLED),
        _candidate("c.lint", stage=Stage.LINT, capabilities=(_capability(Stage.LINT),)),
        _candidate("d.unapproved", adapter="custom", parser="results-xml"),
        component,
    ]

    decision = resolve(candidates, _request())

    assert decision.selected is not None
    assert decision.selected.entry_id == "a.sim"
    covered = {decision.selected.entry_id} | {item.entry_id for item in decision.rejections}
    assert covered == {item.entry.entry_id for item in candidates}
    reasons = {item.entry_id: item.reason for item in decision.rejections}
    assert reasons["b.disabled"] is RejectionReason.DISABLED
    assert reasons["c.lint"] is RejectionReason.STAGE_UNSUPPORTED
    assert reasons["d.unapproved"] is RejectionReason.ADAPTER_NOT_APPROVED
    assert reasons["e.component"] is RejectionReason.NOT_EXECUTABLE


def test_scope_tombstone_and_revision_mismatch_are_rejected() -> None:
    other_tenant = _candidate(
        "other.sim", scope=ResourceScope.project_scope("other", "p1")
    )
    tombstoned = _candidate("gone.sim", status=EntryStatus.TOMBSTONED)
    stale = _candidate("stale.sim", revision=2)

    decision = resolve([other_tenant, tombstoned, stale], _request())

    assert decision.selected is None
    reasons = {item.entry_id: item.reason for item in decision.rejections}
    assert reasons["other.sim"] is RejectionReason.SCOPE
    assert reasons["gone.sim"] is RejectionReason.TOMBSTONED
    assert reasons["stale.sim"] is RejectionReason.REVISION_MISMATCH


# --------------------------------------------------------------------------- Formal


def test_formal_requires_registered_task_and_exact_mode() -> None:
    candidate = _formal_candidate()

    unregistered = resolve(
        [_formal_candidate()], _request(stage=Stage.FORMAL, formal_task_id="integrity")
    )
    assert unregistered.selected is None
    assert _reasons(unregistered) == {RejectionReason.FORMAL_TASK_UNREGISTERED}

    downgrade = resolve(
        [_formal_candidate()],
        _request(
            stage=Stage.FORMAL,
            formal_task_id="safety",
            formal_mode=FormalMode.BMC,
        ),
    )
    assert downgrade.selected is None
    assert _reasons(downgrade) == {RejectionReason.FORMAL_MODE_MISMATCH}

    matched = resolve(
        [candidate],
        _request(
            stage=Stage.FORMAL,
            formal_task_id="safety",
            formal_mode=FormalMode.PROVE,
        ),
    )
    assert matched.selected is not None
    assert matched.selected.formal_task_id == "safety"
    assert matched.selected.formal_mode is FormalMode.PROVE


def test_formal_request_shape_and_no_fallback() -> None:
    with pytest.raises(ValueError):
        RouteRequest(scope=WORKSPACE, stage=Stage.FORMAL)
    with pytest.raises(ValueError):
        RouteRequest(
            scope=WORKSPACE,
            stage=Stage.FORMAL,
            formal_task_id="safety",
            allow_fallback=True,
        )
    with pytest.raises(ValueError):
        RouteRequest(scope=WORKSPACE, stage=Stage.SIM, formal_task_id="safety")

    blocked = resolve(
        [_formal_candidate()],
        _request(
            stage=Stage.FORMAL,
            formal_task_id="safety",
            requested_entry_id="unknown.formal",
        ),
    )

    assert blocked.selected is None
    assert RejectionReason.FORMAL_NO_FALLBACK in _reasons(blocked)


# --------------------------------------------------------------------------- 参数


def test_params_intersect_with_registered_schema() -> None:
    candidate = _candidate(params=_sim_params())

    unknown = resolve(
        [_candidate(params=_sim_params())],
        _request(params={"test_module": "fifo_test", "shell": "sh"}),
    )
    assert unknown.selected is None
    assert _reasons(unknown) == {RejectionReason.PARAMS}

    missing = resolve([_candidate(params=_sim_params())], _request(params={}))
    assert missing.selected is None
    assert _reasons(missing) == {RejectionReason.PARAMS}

    flag_like = resolve(
        [_candidate(params=_sim_params())],
        _request(params={"test_module": "-Wno-fatal"}),
    )
    assert flag_like.selected is None
    assert _reasons(flag_like) == {RejectionReason.PARAMS}

    canonical = resolve(
        [candidate],
        _request(params={"test_module": "fifo_test", "seed": "007"}),
    )
    assert canonical.selected is not None
    assert canonical.params == {"test_module": "fifo_test", "seed": "7"}

    out_of_range = resolve(
        [_candidate(params=_sim_params())],
        _request(params={"test_module": "fifo_test", "seed": "1000"}),
    )
    assert out_of_range.selected is None
    assert _reasons(out_of_range) == {RejectionReason.PARAMS}


# --------------------------------------------------------------------------- 健康与签核


def test_health_unhealthy_and_unknown_block_by_default() -> None:
    unhealthy = resolve(
        [_candidate(health=_health("cocotb.sim", HealthState.UNHEALTHY))], _request()
    )
    assert unhealthy.selected is None
    assert _reasons(unhealthy) == {RejectionReason.HEALTH}

    unknown = resolve([_candidate(health=HealthRecord.unknown("cocotb.sim", 1))], _request())
    assert unknown.selected is None
    assert _reasons(unknown) == {RejectionReason.HEALTH_UNKNOWN}


def test_unknown_is_only_usable_for_open_source_without_signoff() -> None:
    candidate = _candidate(health=HealthRecord.unknown("cocotb.sim", 1))

    relaxed = resolve([candidate], _request(allow_unverified_open_source=True))
    assert relaxed.selected is not None
    assert relaxed.selected.health is HealthState.UNKNOWN
    assert relaxed.selected.signoff is False

    commercial = _candidate(
        source=SourceKind.COMMERCIAL, health=HealthRecord.unknown("cocotb.sim", 1)
    )
    blocked = resolve([commercial], _request(allow_unverified_open_source=True))
    assert blocked.selected is None
    assert _reasons(blocked) == {RejectionReason.HEALTH_UNKNOWN}

    signoff = resolve(
        [candidate],
        _request(allow_unverified_open_source=True, require_signoff=True),
    )
    assert signoff.selected is None
    assert RejectionReason.HEALTH_UNKNOWN in _reasons(signoff)


def test_expired_health_record_falls_back_to_unknown() -> None:
    expired = _health("cocotb.sim", HealthState.HEALTHY, ttl_s=60)
    later = NOW + timedelta(seconds=90)

    blocked = resolve([_candidate(health=expired)], _request(now=later))
    assert blocked.selected is None
    assert _reasons(blocked) == {RejectionReason.HEALTH_UNKNOWN}

    relaxed = resolve(
        [_candidate(health=expired)],
        _request(now=later, allow_unverified_open_source=True),
    )
    assert relaxed.selected is not None
    assert relaxed.selected.health is HealthState.UNKNOWN


def test_signoff_request_needs_declared_signoff_and_synth_cannot_claim_it() -> None:
    blocked = resolve([_candidate()], _request(require_signoff=True))
    assert blocked.selected is None
    assert _reasons(blocked) == {RejectionReason.SIGNOFF_REQUIRED}

    signed = _candidate(
        "vendor.sim",
        capabilities=(_capability(Stage.SIM, signoff=True),),
    )
    allowed = resolve([signed], _request(require_signoff=True))
    assert allowed.selected is not None
    assert allowed.selected.signoff is True

    with pytest.raises(ValueError):
        _capability(
            Stage.SYNTH,
            equivalence="synth-stat",
            native_report="stat.json",
            signoff=True,
        )
    with pytest.raises(ValueError):
        _capability(
            Stage.FORMAL,
            equivalence="formal-status",
            formal_tasks=(FormalTaskRef(task_id="safety", mode=FormalMode.PROVE),),
            signoff=True,
        )


# --------------------------------------------------------------------------- 回退


def test_fallback_is_off_by_default_and_records_reason_when_allowed() -> None:
    unavailable = _candidate("vendor.sim", status=EntryStatus.DISABLED)
    replacement = _candidate("cocotb.sim")

    strict = resolve(
        [unavailable, replacement], _request(requested_entry_id="vendor.sim")
    )
    assert strict.selected is None
    assert RejectionReason.FALLBACK_NOT_ALLOWED in _reasons(strict)

    fallback = resolve(
        [unavailable, replacement],
        _request(requested_entry_id="vendor.sim", allow_fallback=True),
    )
    assert fallback.selected is not None
    assert fallback.selected.entry_id == "cocotb.sim"
    assert fallback.fallback is True
    assert "vendor.sim" in fallback.fallback_reason
    assert "disabled" in fallback.fallback_reason

    exhausted = resolve(
        [unavailable, replacement],
        _request(requested_entry_id="vendor.sim", allow_fallback=True, fallback_used=True),
    )
    assert exhausted.selected is None
    assert RejectionReason.FALLBACK_EXHAUSTED in _reasons(exhausted)


def test_fallback_requires_equivalent_class_and_same_signoff_flag() -> None:
    unavailable = _candidate("vendor.sim", status=EntryStatus.DISABLED)

    different_class = _candidate(
        "cocotb.sim", capabilities=(_capability(Stage.SIM, equivalence="sim-log"),)
    )
    mismatch = resolve(
        [unavailable, different_class],
        _request(requested_entry_id="vendor.sim", allow_fallback=True),
    )
    assert mismatch.selected is None
    assert RejectionReason.EQUIVALENCE_REQUIRED in _reasons(mismatch)

    different_signoff = _candidate(
        "cocotb.sim", capabilities=(_capability(Stage.SIM, signoff=True),)
    )
    blocked = resolve(
        [unavailable, different_signoff],
        _request(requested_entry_id="vendor.sim", allow_fallback=True),
    )
    assert blocked.selected is None
    assert RejectionReason.EQUIVALENCE_REQUIRED in _reasons(blocked)


# --------------------------------------------------------------------------- 绑定


def test_binding_freezes_selected_revision_and_params() -> None:
    decision = resolve(
        [_candidate(params=_sim_params())],
        _request(params={"test_module": "fifo_test", "seed": "7"}),
    )
    binding = binding_from_decision(
        decision,
        binding_id=BINDING_ID,
        scope=WORKSPACE,
        run_id=RUN_ID,
        created_by="user:alice",
        now=NOW,
    )

    assert decision.selected is not None
    assert binding.entry_id == decision.selected.entry_id
    assert binding.revision == decision.selected.revision
    assert binding.params == {"test_module": "fifo_test", "seed": "7"}
    assert binding.requested_entry_id is None
    assert binding.requested_revision is None
    assert binding.fallback is False
    assert binding.active is True


def test_binding_records_requested_tool_and_never_fakes_revision() -> None:
    direct = binding_from_decision(
        resolve([_candidate()], _request(requested_entry_id="cocotb.sim")),
        binding_id=BINDING_ID,
        scope=WORKSPACE,
        run_id=RUN_ID,
        created_by="user:alice",
    )
    assert direct.requested_entry_id == "cocotb.sim"
    assert direct.requested_revision == 1

    fallback = binding_from_decision(
        resolve(
            [
                _candidate("vendor.sim", status=EntryStatus.DISABLED),
                _candidate("cocotb.sim"),
            ],
            _request(requested_entry_id="vendor.sim", allow_fallback=True),
        ),
        binding_id=BINDING_ID,
        scope=WORKSPACE,
        run_id=RUN_ID,
        created_by="user:alice",
    )
    assert fallback.fallback is True
    assert fallback.requested_entry_id == "vendor.sim"
    assert fallback.requested_revision is None
    assert fallback.entry_id == "cocotb.sim"


def test_binding_rejects_unselected_decision_and_invalid_scope() -> None:
    blocked = resolve([_candidate(health=HealthRecord.unknown("cocotb.sim", 1))], _request())

    with pytest.raises(InvalidRequestError):
        binding_from_decision(
            blocked,
            binding_id=BINDING_ID,
            scope=WORKSPACE,
            run_id=RUN_ID,
            created_by="user:alice",
        )
    with pytest.raises(ValueError):
        ToolBinding(
            binding_id=BINDING_ID,
            scope=PROJECT,
            run_id=RUN_ID,
            stage=Stage.SIM,
            entry_id="cocotb.sim",
            revision=1,
        )
    with pytest.raises(ValueError):
        ToolBinding(
            binding_id=BINDING_ID,
            scope=WORKSPACE,
            run_id=RUN_ID,
            stage=Stage.SIM,
            entry_id="cocotb.sim",
            revision=1,
            fallback=True,
        )


def test_require_selected_reports_blocked_reasons() -> None:
    blocked = resolve([_candidate(health=HealthRecord.unknown("cocotb.sim", 1))], _request())

    with pytest.raises(UnsupportedToolError) as caught:
        require_selected(blocked)

    assert caught.value.code == "UNSUPPORTED"
    assert caught.value.http_status == 503
    assert "health_unknown" in caught.value.context["reasons"]


# --------------------------------------------------------------------------- 首登记


def test_default_entries_are_declarations_only() -> None:
    entries = default_entries(tenant="acme", project="p1", now=NOW)

    assert {entry.entry_id for entry, _ in entries} == {
        "verilator.lint",
        "cocotb.sim",
        "yosys.synth",
        "sby.formal",
        "coverage.dat",
    }
    for entry, revision in entries:
        assert entry.scope == PROJECT
        assert entry.kind is EntryKind.TOOL
        assert entry.source_kind is SourceKind.OPEN_SOURCE
        assert revision.revision == entry.current_revision == 1
        assert revision.adapter_approved is True
        assert revision.schema_digest is not None
        assert revision.schema_digest.startswith("sha256:")
        assert revision.created_at == NOW

    revisions = {entry.entry_id: revision for entry, revision in entries}
    synth = revisions["yosys.synth"].capability(Stage.SYNTH)
    assert synth is not None
    assert synth.signoff is False
    formal = revisions["sby.formal"].capability(Stage.FORMAL)
    assert formal is not None
    assert {task.task_id for task in formal.formal_tasks} == {
        "fifo_enhanced_safety",
        "fifo_enhanced_integrity",
        "fifo_enhanced_reachability",
    }


def test_seed_route_blocks_without_health_evidence() -> None:
    candidates = _seed_candidates()

    blocked = resolve(candidates, _request(params={"test_module": "fifo_test"}))
    assert blocked.selected is None
    assert RejectionReason.HEALTH_UNKNOWN in _reasons(blocked)

    relaxed = resolve(
        candidates,
        _request(params={"test_module": "fifo_test"}, allow_unverified_open_source=True),
    )
    assert relaxed.selected is not None
    assert relaxed.selected.entry_id == "cocotb.sim"
    assert relaxed.selected.health is HealthState.UNKNOWN
    assert relaxed.selected.signoff is False
    assert relaxed.selected.native_report == "results.xml"


def test_seed_formal_never_downgrades_or_skips_probe() -> None:
    candidates = _seed_candidates()

    mismatch = resolve(
        candidates,
        _request(
            stage=Stage.FORMAL,
            formal_task_id="fifo_enhanced_safety",
            formal_mode=FormalMode.BMC,
        ),
    )
    assert mismatch.selected is None
    assert RejectionReason.FORMAL_MODE_MISMATCH in _reasons(mismatch)

    unprobed = resolve(
        candidates,
        _request(
            stage=Stage.FORMAL,
            formal_task_id="fifo_enhanced_safety",
            formal_mode=FormalMode.PROVE,
            allow_unverified_open_source=True,
        ),
    )
    assert unprobed.selected is None
    assert RejectionReason.HEALTH_UNKNOWN in _reasons(unprobed)
