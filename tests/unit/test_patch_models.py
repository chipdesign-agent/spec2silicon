"""unified_17 领域契约的不变量测试（RTL Patch 提案 / 审批 / 子 Run 谱系）。

盯的是「构造期就该挡住的越界」，不是服务层的编排：

* Agent 改到测试或参考模型 → 构造失败（红线 4）；
* 空补丁、路径越界、伪造的 diff 引用 → 构造失败；
* 批准/拒绝的 CAS 与异常码口径 → 构造失败；
* 子 Run 复用父 Run 或父 Revision → 构造失败；
* 世代与预算上限来自 Plan 固定值，运行时不能自我放宽。
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.models.artifacts import ArtifactKind, ArtifactRef
from app.security.scope import ResourceScope
from app.verification import patch_models as pm

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)
SCOPE = ResourceScope.workspace_scope("acme", "proj", "ws", "user:alice")
SHA_A = "sha256:" + "a" * 64
SHA_B = "sha256:" + "b" * 64
SHA_C = "sha256:" + "c" * 64
SHA_D = "sha256:" + "d" * 64
ID1 = "1" * 32
ID2 = "2" * 32


def _ref(
    name: str,
    checksum: str = SHA_C,
    kind: ArtifactKind = ArtifactKind.RTL,
    media_type: str = "text/x-systemverilog",
) -> ArtifactRef:
    return ArtifactRef(
        run_id=ID1, name=name, version=1, filename=f"{name}.sv", checksum=checksum,
        size_bytes=64, media_type=media_type, kind=kind,
    )


def _file(path: str = "rtl/fifo.sv", **updates: Any) -> pm.PatchFile:
    body: dict[str, Any] = {
        "path": path, "role": "rtl", "base_checksum": SHA_A, "proposed_checksum": SHA_B,
        "additions": 3, "deletions": 1,
        # 补丁正文沿既有口径以 REPORT 类对象归档（与 canvas 提案一致）。
        "diff_ref": _ref("fifo_diff", SHA_D, ArtifactKind.REPORT, "text/x-diff"),
    }
    body.update(updates)
    return pm.PatchFile(**body)


def _protected() -> tuple[pm.ProtectedInput, ...]:
    return (
        pm.ProtectedInput(path="tb/fifo_test.py", role=pm.ProtectedRole.TEST, checksum=SHA_C),
        pm.ProtectedInput(path="tb/fifo_model.py", role=pm.ProtectedRole.REFERENCE_MODEL, checksum=SHA_D),
    )


def _proposal(**updates: Any) -> pm.PatchProposal:
    body: dict[str, Any] = {
        "proposal_id": ID1, "scope": SCOPE, "run_id": ID1, "stage_id": "sim_full",
        "attempt_id": ID2, "design_id": ID2, "base_revision_id": ID1,
        "base_pin_sha256": SHA_A, "protected_inputs": _protected(), "files": (_file(),),
        "trace_ref": _ref("agent_trace", SHA_D, ArtifactKind.REPORT, "application/json"),
        "patch_ref": _ref("patch_bundle", SHA_B, ArtifactKind.REPORT, "application/json"),
        "generation": 1, "llm_calls": 3, "agent_config_digest": SHA_B,
        "created_by": "user:alice", "created_at": NOW,
    }
    body.update(updates)
    return pm.PatchProposal(**body)


def test_well_formed_proposal_builds_and_reports_no_verdict() -> None:
    proposal = _proposal()
    assert proposal.state is pm.ProposalState.PROPOSED
    assert proposal.is_decidable()
    assert proposal.decision_version == 0
    assert proposal.checksum.startswith("sha256:")
    # 本域没有任何「通过」字段：补丁是否修好只由子 Run 的 results.xml 说。
    fields = {name.lower() for name in type(proposal).model_fields}
    assert not {"passed", "verdict", "simulation_pass"} & fields


def test_proposal_checksum_is_independent_of_manifest_ordering() -> None:
    files = (_file("rtl/b.sv"), _file("rtl/a.sv"))
    first = _proposal(files=files)
    second = _proposal(files=tuple(reversed(files)))
    assert first.checksum == second.checksum


def test_checksum_tracks_content_not_state_or_reference_metadata() -> None:
    base = _proposal()
    # 同一内容再登记一次（ArtifactRef 的 created_at 自然不同）必须得到同一摘要，否则幂等失效。
    assert _proposal().checksum == base.checksum
    # 批准与终结不改内容摘要；状态由 decision_version 单独做 CAS。
    approved = base.model_copy(update={
        "state": pm.ProposalState.APPROVED, "decision_version": 1, "closed_at": NOW,
    })
    assert approved.checksum == base.checksum
    # 但补丁正文一旦变化必须换摘要。
    changed = _proposal(files=(_file("rtl/fifo.sv", proposed_checksum=SHA_C),))
    assert changed.checksum != base.checksum


def test_agent_cannot_touch_protected_inputs() -> None:
    for path in ("tb/fifo_test.py", "tb/fifo_model.py"):
        with pytest.raises(ValidationError, match="受保护输入"):
            _proposal(files=(_file(), _file(path)))


def test_protected_role_is_fixed_and_baseline_must_exist() -> None:
    with pytest.raises(ValidationError, match="role"):
        _file("rtl/x.sv", role="test")
    with pytest.raises(ValidationError, match="测试或参考模型基准"):
        _proposal(protected_inputs=(
            pm.ProtectedInput(path="constraints/fifo.sva", role=pm.ProtectedRole.CONSTRAINT, checksum=SHA_C),
        ))


def test_empty_patch_and_fabricated_diff_ref_are_refused() -> None:
    with pytest.raises(ValidationError, match="没有改变任何字节"):
        _file(proposed_checksum=SHA_A)
    with pytest.raises(ValidationError, match="零但正文摘要不同"):
        _file(additions=0, deletions=0)
    with pytest.raises(ValidationError, match="疑似伪造"):
        _file(diff_ref=_ref("fifo_diff", SHA_B, ArtifactKind.REPORT, "text/x-diff"))


def test_patch_bundle_ref_is_required_and_enters_the_checksum() -> None:
    # 补丁正文引用是批准与 reverify 取字节的唯一入口：缺了它提案无从复验。
    with pytest.raises(ValidationError):
        body = _proposal().model_dump()
        body.pop("patch_ref")
        pm.PatchProposal(**body)
    with pytest.raises(ValidationError, match="REPORT 类对象"):
        _proposal(patch_ref=_ref("patch_bundle", SHA_B, ArtifactKind.RTL))
    changed = _proposal(patch_ref=_ref("patch_bundle", SHA_A, ArtifactKind.REPORT, "application/json"))
    assert changed.checksum != _proposal().checksum


@pytest.mark.parametrize("path", [
    "/etc/passwd", "../escape.sv", "rtl/../escape.sv", "rtl\\fifo.sv", "C:/rtl/fifo.sv", "rtl//fifo.sv",
])
def test_patch_and_protected_paths_must_be_repo_relative(path: str) -> None:
    with pytest.raises(ValidationError):
        _file(path)
    with pytest.raises(ValidationError):
        pm.ProtectedInput(path=path, role=pm.ProtectedRole.TEST, checksum=SHA_C)


def test_duplicate_paths_are_refused() -> None:
    with pytest.raises(ValidationError, match="路径重复"):
        _proposal(files=(_file("rtl/fifo.sv"), _file("rtl/fifo.sv", proposed_checksum=SHA_C)))
    with pytest.raises(ValidationError, match="受保护输入路径重复"):
        _proposal(protected_inputs=_protected() + (
            pm.ProtectedInput(path="tb/fifo_test.py", role=pm.ProtectedRole.ASSERTION, checksum=SHA_B),
        ))


def test_terminal_state_and_closed_at_must_agree() -> None:
    with pytest.raises(ValidationError, match="必须带终结时间"):
        _proposal(state=pm.ProposalState.REJECTED)
    with pytest.raises(ValidationError, match="不能带终结时间"):
        _proposal(closed_at=NOW)
    assert _proposal(
        state=pm.ProposalState.APPROVED, decision_version=1, closed_at=NOW
    ).is_decidable() is False


def test_transition_table_blocks_reopen_and_redecision() -> None:
    assert pm.proposal_allows(pm.ProposalState.PROPOSED, pm.ProposalState.APPROVED)
    assert pm.proposal_allows(pm.ProposalState.APPROVED, pm.ProposalState.INVALIDATED)
    for terminal in pm.TERMINAL_PROPOSALS:
        assert not pm.proposal_allows(terminal, pm.ProposalState.PROPOSED)
        assert not pm.proposal_allows(terminal, pm.ProposalState.APPROVED)
    # 批准后输入被换掉 → 只能失效，不能退回待批准再批一次。
    assert not pm.proposal_allows(pm.ProposalState.APPROVED, pm.ProposalState.REJECTED)


def test_protected_digest_is_stable_and_sensitive_to_content() -> None:
    forward = pm.protected_digest(_protected())
    backward = pm.protected_digest(tuple(reversed(_protected())))
    assert forward == backward
    assert forward != pm.protected_digest((
        pm.ProtectedInput(path="tb/fifo_test.py", role=pm.ProtectedRole.TEST, checksum=SHA_A),
        pm.ProtectedInput(path="tb/fifo_model.py", role=pm.ProtectedRole.REFERENCE_MODEL, checksum=SHA_D),
    ))
    with pytest.raises(ValueError, match="无法建立基准"):
        pm.protected_digest(())
    assert _proposal().protected_checksum == forward


def test_budget_and_generation_come_from_the_plan_not_runtime() -> None:
    with pytest.raises(ValidationError):
        pm.DebugBudget(max_generations=pm.MAX_FIX_GENERATIONS + 1, max_iterations=2, max_llm_calls=4)
    with pytest.raises(ValidationError, match="不得小于迭代上限"):
        pm.DebugBudget(max_iterations=5, max_llm_calls=2)
    with pytest.raises(ValidationError):
        _proposal(generation=pm.MAX_FIX_GENERATIONS + 1)


def _decision(**updates: Any) -> pm.PatchDecision:
    body: dict[str, Any] = {
        "decision_id": ID2, "scope": SCOPE, "proposal_id": ID1, "run_id": ID1,
        "action": pm.PatchAction.APPROVE, "expected_version": 0, "applied_version": 0,
        "request_digest": SHA_B, "verified_pin_sha256": SHA_A,
        "verified_protected_digest": _proposal().protected_checksum,
        "outcome": pm.DecisionOutcome.APPLIED, "actor": "user:bob", "occurred_at": NOW,
    }
    body.update(updates)
    return pm.PatchDecision(**body)


def test_applied_decision_must_be_a_clean_cas_with_no_anomaly() -> None:
    assert _decision().outcome is pm.DecisionOutcome.APPLIED
    with pytest.raises(ValidationError, match="CAS 版本必须一致"):
        _decision(applied_version=1)
    with pytest.raises(ValidationError, match="不能带异常码"):
        _decision(reason_code="CAS_MISMATCH")


@pytest.mark.parametrize("code", ["", "MADE_UP_CODE", "base_pin_drift"])
def test_refused_decision_requires_a_known_machine_code(code: str) -> None:
    with pytest.raises(ValidationError, match="异常码不在白名单"):
        _decision(outcome=pm.DecisionOutcome.REFUSED, reason_code=code, applied_version=0)
    assert _decision(
        outcome=pm.DecisionOutcome.REFUSED, reason_code="BASE_PIN_DRIFT"
    ).reason_code == "BASE_PIN_DRIFT"


def test_refused_decision_records_the_real_readback_not_the_baseline() -> None:
    # 批准时复验到别的输入：这一行必须是拒绝，且留下当时真正读到的摘要。
    decision = _decision(
        outcome=pm.DecisionOutcome.REFUSED, reason_code="PROTECTED_INPUT_CHANGED",
        verified_protected_digest=SHA_C,
    )
    assert decision.verified_protected_digest == SHA_C


def _edge(**updates: Any) -> pm.RunLineageEdge:
    body: dict[str, Any] = {
        "lineage_id": ID1, "scope": SCOPE, "parent_run_id": ID1, "child_run_id": ID2,
        "proposal_id": ID1, "decision_id": ID2, "reverify_operation": "3" * 32,
        "design_id": ID2, "parent_revision_id": ID1, "new_revision_id": ID2,
        "plan_version_id": "4" * 32, "generation": 2, "created_by": "user:alice",
        "created_at": NOW,
    }
    body.update(updates)
    return pm.RunLineageEdge(**body)


def test_lineage_edge_is_never_a_self_loop() -> None:
    with pytest.raises(ValidationError, match="不能是父 Run 自身"):
        _edge(child_run_id=ID1)
    with pytest.raises(ValidationError, match="必须产生新的 Revision"):
        _edge(new_revision_id=ID1)
    with pytest.raises(ValidationError):
        _edge(generation=pm.MAX_FIX_GENERATIONS + 1)
    assert _edge().generation == 2


def test_contracts_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        _proposal(some_day="2026-12-06")
    with pytest.raises(ValidationError):
        _file("rtl/fifo.sv", argv=["verilator"])
