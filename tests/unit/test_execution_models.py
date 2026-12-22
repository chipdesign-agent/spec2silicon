"""P4-4：typed receipt 的判别联合与执行行读回校验（方案 §5.4 第 165 行）。

这里盯的是**数据形状上的伪证**，SQL 语义（唯一键、CAS、租约接管）留给
``tests/integration/test_eda_executions_mysql.py``：

* 远程回执不可能带容器身份，本地回执不可能缺容器身份——一旦可空，"缺身份"和
  "这是远程执行"在数据上就分不开，旧发布逻辑会拿占位 id 蒙过门禁；
* 声称 ``ok`` 的 collect/query 必须同时给出证据摘要与产出工具身份，否则证据无从复核；
* 回执正文里没有 ``license_state``、没有 ``signoff``：执行结论与签核结论分别归档（红线 9）；
* 终态不可回退，``uncertain`` 是唯一能回到"进行中"视图的状态；
* 读路径不看情面：列与正文互相打脸、摘要对不上、终态没有 ``finished_at``，
  一律 :class:`ArtifactIntegrityError`，不猜哪边是对的。
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.errors import ArtifactIntegrityError, ConflictError
from app.security.scope import ResourceScope
from app.tools.eda.remote_adapter import AdapterStatus, SubmitRequest
from app.verification.execution_models import (
    EXECUTION_TRANSITIONS,
    RECEIPT_KINDS,
    REQUIRED_PAYLOAD_KEYS,
    TERMINAL_STATES,
    TRANSPORT_LOCAL,
    TRANSPORT_REMOTE,
    ExecutionLease,
    ExecutionState,
    LeaseState,
    LocalContainerReceipt,
    ReceiptTool,
    RemoteExecutionRecord,
    RemoteProviderReceipt,
    SubmitIdentity,
    coerce_transport,
    container_execution_id,
    digest_idempotency_key,
    execution_payload_digest,
    lease_state_value,
    outcome_value,
    outcomes_for,
    parse_receipt,
    receipt_evidence,
    receipt_payload,
    receipt_row_digest,
    state_allows,
    state_value,
    submit_identity_of,
)
from app.verification.execution_store import _execution as _execution_from_row
from app.verification.execution_store import _hint_for, _lease, _receipt

TENANT = "acme"
ACTOR = "user:alice"
SCOPE = ResourceScope.tenant_scope(TENANT)
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
NAIVE = NOW.replace(tzinfo=None)
EXEC_ID = "e" * 32
RUN_ID = "1" * 32
STAGE_ID = "simulation"
ATTEMPT_ID = "3" * 32
VERSION_ID = "2" * 32
KEY = "attempt-key-0001"
SHA_A = f"sha256:{'a' * 64}"
SHA_B = f"sha256:{'b' * 64}"
SHA_C = f"sha256:{'c' * 64}"


# --------------------------------------------------------------------- 夹具


def tool(*, name: str = "vcs", parser: str = "results-xml") -> ReceiptTool:
    return ReceiptTool(name=name, version="U-2023.03", adapter="cocotb", parser=parser)


def identity(**over: object) -> SubmitIdentity:
    base: dict[str, object] = {
        "design": "eda-run", "top": "counter", "entry_file": "rtl/top.sv",
        "idempotency_key": KEY, "timeout_s": 600.0, "expected_tests": 12,
    }
    base.update(over)
    return SubmitIdentity.model_validate(base)


def remote_receipt(**over: object) -> RemoteProviderReceipt:
    base: dict[str, object] = {
        "transport": TRANSPORT_REMOTE, "kind": "collect", "outcome": AdapterStatus.OK,
        "occurred_at": NOW, "execution_id": EXEC_ID, "provider_version_id": VERSION_ID,
        "remote_job_id": "job-77", "input_digest": SHA_A, "attempt_identity": SHA_B,
        "evidence_digest": SHA_C, "tool": tool(), "evidence_ref": "out/results.xml",
    }
    base.update(over)
    return RemoteProviderReceipt.model_validate(base)


def local_receipt(**over: object) -> LocalContainerReceipt:
    base: dict[str, object] = {
        "transport": TRANSPORT_LOCAL, "kind": "collect", "outcome": AdapterStatus.OK,
        "occurred_at": NOW, "container_execution_id": "c" * 32,
        "image_id": "sha256:deadbeef", "command_key": "make-sim",
        "trace_sha256": SHA_A, "evidence_digest": SHA_B, "tool": tool(name="verilator"),
    }
    base.update(over)
    return LocalContainerReceipt.model_validate(base)


def execution_row(**over: object) -> dict[str, object]:
    body = identity().payload()
    row: dict[str, object] = {
        "execution_id": EXEC_ID, "scope_key": f"{TENANT}//", "run_id": RUN_ID,
        "stage_id": STAGE_ID, "attempt_id": ATTEMPT_ID, "provider_version_id": VERSION_ID,
        "transport": TRANSPORT_REMOTE, "state": ExecutionState.SUBMITTED.value,
        "remote_job_id": None,
        "idempotency_key_sha256": digest_idempotency_key(str(body["idempotency_key"])),
        "input_digest": SHA_A, "attempt_identity": SHA_B, "fencing_token": 1,
        "outcome_code": None, "result_digest": None,
        "payload_json": json.dumps(body, sort_keys=True, separators=(",", ":")),
        "submitted_at": NAIVE, "updated_at": NAIVE, "finished_at": None,
    }
    row.update(over)
    return row


def _execution(row: dict[str, object]) -> RemoteExecutionRecord:
    """包装读回函数：测试里只管造畸形列，作用域固定。"""

    return _execution_from_row(row, SCOPE)


def receipt_row_payload(receipt: LocalContainerReceipt | RemoteProviderReceipt,
                        **over: object) -> dict[str, object]:
    body = receipt_payload(receipt)
    row: dict[str, object] = {
        "receipt_id": "f" * 32, "scope_key": f"{TENANT}//", "execution_id": EXEC_ID,
        "run_id": RUN_ID, "stage_id": STAGE_ID, "seq": 1,
        "kind": receipt.kind, "transport": receipt.transport,
        "request_digest": SHA_A, "response_digest": SHA_B,
        "outcome": receipt.outcome.value,
        "remote_job_id": receipt.remote_job_id if isinstance(receipt,
                                                             RemoteProviderReceipt) else None,
        "payload_json": json.dumps(body, sort_keys=True, separators=(",", ":")),
        "payload_checksum": receipt_row_digest(body), "actor": ACTOR, "occurred_at": NAIVE,
    }
    row.update(over)
    return row


# ------------------------------------------------------------- 判别式不许混


def test_remote_receipt_cannot_carry_a_container_identity() -> None:
    """远程执行没有容器：塞一个 id 进来就是伪造，构造期就挡。"""

    with pytest.raises(ValidationError):
        remote_receipt(container_execution_id="c" * 32)


def test_local_receipt_must_carry_full_container_identity() -> None:
    for missing in ("container_execution_id", "image_id", "command_key", "trace_sha256"):
        with pytest.raises(ValidationError):
            local_receipt(**{missing: None})


def test_local_receipt_claiming_success_without_evidence_is_rejected() -> None:
    with pytest.raises(ValidationError, match="证据摘要"):
        local_receipt(evidence_digest=None)


def test_local_failure_receipt_needs_no_evidence() -> None:
    receipt = local_receipt(outcome=AdapterStatus.FAILED, evidence_digest=None, tool=None)
    assert receipt.outcome is AdapterStatus.FAILED


def test_remote_evidence_receipts_need_digest_and_tool() -> None:
    with pytest.raises(ValidationError, match="证据摘要"):
        remote_receipt(kind="collect", evidence_digest=None)
    with pytest.raises(ValidationError, match="哪个工具"):
        remote_receipt(kind="collect", tool=None)
    #: 证据只能由 collect/query 带回，否则就是往进度动作里塞结论。
    with pytest.raises(ValidationError, match="不产生证据"):
        remote_receipt(kind="submit", evidence_ref=None)
    #: 而证据又必须归属于一个具体作业，不然无法反查现场。
    with pytest.raises(ValidationError, match="具体作业"):
        remote_receipt(remote_job_id=None)


def test_evidence_only_attaches_to_evidence_bearing_actions() -> None:
    for kind in ("submit", "cancel", "recover"):
        with pytest.raises(ValidationError, match="不产生证据"):
            remote_receipt(kind=kind)


def test_remote_submit_receipt_may_have_no_evidence_yet() -> None:
    """提交阶段可能还没拿到作业身份：这时只能留过“动作已发生”。"""

    receipt = remote_receipt(kind="submit", evidence_digest=None, tool=None,
                             evidence_ref=None, remote_job_id=None)
    assert receipt.kind == "submit" and receipt.remote_job_id is None


@pytest.mark.parametrize("ref", ["/etc/passwd", "../secrets", "https://x/y.xml"])
def test_remote_evidence_reference_must_stay_inside_the_run_directory(ref: str) -> None:
    with pytest.raises(ValidationError, match="相对路径"):
        remote_receipt(evidence_ref=ref)


def test_receipts_carry_no_license_or_signoff_vocabulary() -> None:
    """执行回执不承载许可事实与签核结论（红线 9）——字段压根不存在。"""

    assert set(ReceiptTool.model_fields) == {"name", "version", "adapter", "parser"}
    for forbidden in ("license_state", "signoff", "area", "slack"):
        with pytest.raises(ValidationError):
            remote_receipt(**{forbidden: True})
        with pytest.raises(ValidationError):
            local_receipt(**{forbidden: True})


# --------------------------------------------------------------- 读回与投影


def test_parse_receipt_round_trips_both_variants() -> None:
    for original in (remote_receipt(), local_receipt()):
        parsed = parse_receipt(receipt_payload(original))
        assert parsed == original
        assert type(parsed) is type(original)


def test_parse_receipt_rejects_unknown_schema_version_and_garbage() -> None:
    body = receipt_payload(remote_receipt())
    with pytest.raises(ArtifactIntegrityError):
        parse_receipt({**body, "schema": 2})
    for junk in (None, 7, "not-json", "[]"):
        with pytest.raises(ArtifactIntegrityError):
            parse_receipt(junk)


def test_container_execution_id_helper_is_the_gate() -> None:
    """远程回执必须给出 ``None``：调用方拿到 None 就走远程门禁，不许补占位串。"""

    assert container_execution_id(local_receipt()) == "c" * 32
    assert container_execution_id(remote_receipt()) is None


def test_receipt_evidence_names_the_producing_tool() -> None:
    digest, label = receipt_evidence(remote_receipt())
    assert digest == SHA_C
    assert label == "vcs@U-2023.03/results-xml"


def test_receipt_evidence_without_a_digest_conflicts() -> None:
    with pytest.raises(ConflictError):
        receipt_evidence(remote_receipt(kind="submit", evidence_digest=None, tool=None))


# ----------------------------------------------------------------- 状态机


def test_terminal_states_are_final() -> None:
    for state in TERMINAL_STATES:
        assert EXECUTION_TRANSITIONS[state] == frozenset()
        for target in ExecutionState:
            assert not state_allows(state, target)


def test_uncertain_is_the_only_state_that_can_go_back_to_running() -> None:
    assert state_allows(ExecutionState.UNCERTAIN, ExecutionState.RUNNING)
    assert not state_allows(ExecutionState.SUBMITTED, ExecutionState.SUCCEEDED)
    assert not state_allows(ExecutionState.RUNNING, ExecutionState.SUCCEEDED)
    assert state_allows(ExecutionState.COLLECTING, ExecutionState.SUCCEEDED)


def test_needs_reconcile_only_when_result_is_unknown_and_job_is_unknown() -> None:
    record = _execution(execution_row())
    assert not record.needs_reconcile
    lost = replace(record, state=ExecutionState.UNCERTAIN)
    assert lost.needs_reconcile
    assert not replace(lost, remote_job_id="job-77").needs_reconcile


def test_digest_idempotency_key_is_stable_and_digest_shaped() -> None:
    first = digest_idempotency_key(KEY)
    assert first == digest_idempotency_key(KEY)
    assert first != digest_idempotency_key(f"{KEY}-x")
    assert first.startswith("sha256:") and len(first) == 71


def test_outcomes_for_keeps_succeeded_and_lost_narrow() -> None:
    assert outcomes_for(ExecutionState.SUCCEEDED) == (AdapterStatus.OK,)
    assert outcomes_for(ExecutionState.LOST) == (AdapterStatus.UNCERTAIN,)
    assert outcomes_for(ExecutionState.FAILED) == tuple(AdapterStatus)


# ----------------------------------------------------------- 提交正文


def test_submit_identity_of_keeps_replay_fields_but_not_file_bodies() -> None:
    request = SubmitRequest(
        design="eda-run", top="counter", entry_file="rtl/top.sv",
        files=(("top.sv", "module counter; endmodule"),), bundle_digest=SHA_A,
        verification_digest=SHA_A, input_digest=SHA_A, attempt_identity=SHA_B,
        fencing_token=3, idempotency_key=KEY, timeout_s=600.0, expected_tests=12,
    )
    payload = submit_identity_of(request).payload()
    assert payload["idempotency_key"] == KEY
    assert payload["schema"] == 1
    assert "files" not in payload and "bundle_digest" not in payload


def test_submit_identity_rejects_bad_design_name() -> None:
    with pytest.raises(ValidationError):
        identity(design="EDA Run")


def test_submit_identity_accepts_immutable_design_id() -> None:
    design_id = "448e4bc4563f4c6d82ee497fa9ef75cf"
    assert identity(design=design_id).design == design_id


def test_record_digest_catches_silent_column_edits() -> None:
    record = _execution(execution_row())
    assert record.digest() != replace(record, result_digest=SHA_B).digest()
    assert record.digest() != replace(record, state=ExecutionState.RUNNING).digest()
    assert record.digest() != replace(record, fencing_token=2).digest()
    assert record.digest() != replace(record, identity=identity(top="other")).digest()
    assert execution_payload_digest(record.identity) != record.digest()


# ------------------------------------------------- 执行行读回（fail-closed）


def test_execution_row_reads_back_cleanly() -> None:
    record = _execution(execution_row())
    assert record.state is ExecutionState.SUBMITTED
    assert record.scope.scope_key == f"{TENANT}//"
    assert record.submitted_at == NOW and record.finished_at is None
    assert record.identity.top == "counter"


def test_execution_readback_rejects_body_column_disagreement() -> None:
    tampered = dict(identity().payload(), idempotency_key="someone-elses-key")
    with pytest.raises(ArtifactIntegrityError, match="幂等键"):
        _execution(execution_row(
            payload_json=json.dumps(tampered, sort_keys=True, separators=(",", ":"))))


def test_execution_readback_requires_the_known_payload_keys() -> None:
    assert {"schema", "design", "idempotency_key"} == set(REQUIRED_PAYLOAD_KEYS)
    body = json.dumps({"schema": 1}, separators=(",", ":"))
    with pytest.raises(ArtifactIntegrityError, match="必需键"):
        _execution(execution_row(payload_json=body))
    with pytest.raises(ArtifactIntegrityError, match="JSON"):
        _execution(execution_row(payload_json="{"))


def test_execution_readback_rejects_truncated_or_extra_body() -> None:
    extra = dict(identity().payload(), license_state="available")
    with pytest.raises(ArtifactIntegrityError, match="契约不符"):
        _execution(execution_row(payload_json=json.dumps(
            extra, sort_keys=True, separators=(",", ":"))))
    #: 少一个有默认值的键：模型能补回来，但正文摘要就对不上了。
    thinner = {key: value for key, value in identity().payload().items()
               if key != "expected_tests"}
    with pytest.raises(ArtifactIntegrityError, match="对账"):
        _execution(execution_row(payload_json=json.dumps(
            thinner, sort_keys=True, separators=(",", ":"))))


@pytest.mark.parametrize("column", ["transport", "state", "outcome_code"])
def test_execution_readback_rejects_values_outside_the_enum(column: str) -> None:
    bad = {"transport": "local_container", "state": "done", "outcome_code": "passed"}[column]
    with pytest.raises(ArtifactIntegrityError):
        _execution(execution_row(**{column: bad}))


@pytest.mark.parametrize("column", ["input_digest", "attempt_identity", "result_digest"])
def test_execution_readback_rejects_malformed_digests(column: str) -> None:
    with pytest.raises(ArtifactIntegrityError):
        _execution(execution_row(**{column: "sha256:short"}))


def test_execution_readback_requires_input_and_attempt_digests() -> None:
    with pytest.raises(ArtifactIntegrityError, match="摘要"):
        _execution(execution_row(input_digest=None))


def test_execution_readback_ties_terminal_state_to_finished_at() -> None:
    with pytest.raises(ArtifactIntegrityError, match="finished_at"):
        _execution(execution_row(state=ExecutionState.SUCCEEDED.value,
                                 remote_job_id="job-77", result_digest=SHA_B,
                                 outcome_code=AdapterStatus.OK.value))
    with pytest.raises(ArtifactIntegrityError, match="finished_at"):
        _execution(execution_row(finished_at=NAIVE))


def test_execution_readback_only_accepts_remote_transport() -> None:
    with pytest.raises(ArtifactIntegrityError, match="远程 provider"):
        _execution(execution_row(transport=TRANSPORT_LOCAL))


def test_execution_readback_refuses_success_without_a_job_identity() -> None:
    with pytest.raises(ArtifactIntegrityError, match="作业身份"):
        _execution(execution_row(state=ExecutionState.SUCCEEDED.value, result_digest=SHA_B,
                                 outcome_code=AdapterStatus.OK.value, finished_at=NAIVE))
    with pytest.raises(ArtifactIntegrityError, match="结果摘要"):
        _execution(execution_row(state=ExecutionState.SUCCEEDED.value, remote_job_id="job-77",
                                 outcome_code=AdapterStatus.OK.value, finished_at=NAIVE))
    with pytest.raises(ArtifactIntegrityError, match="结果摘要"):
        _execution(execution_row(state=ExecutionState.SUCCEEDED.value, remote_job_id="job-77",
                                 result_digest=SHA_B, finished_at=NAIVE))


def test_execution_readback_rejects_an_outcome_that_disagrees_with_the_state() -> None:
    with pytest.raises(ArtifactIntegrityError, match="归类"):
        _execution(execution_row(state=ExecutionState.LOST.value, outcome_code="failed",
                                 finished_at=NAIVE))
    assert _execution(execution_row(state=ExecutionState.LOST.value,
                                    outcome_code="uncertain", finished_at=NAIVE))


def test_execution_readback_rejects_a_non_positive_fence() -> None:
    with pytest.raises(ArtifactIntegrityError, match="fence"):
        _execution(execution_row(fencing_token=0))


# --------------------------------------------------------- 回执行读回


def test_receipt_row_reads_back_and_recomputes_its_checksum() -> None:
    receipt = remote_receipt()
    row = _receipt(receipt_row_payload(receipt), SCOPE)
    assert row.receipt == receipt
    assert row.payload() == receipt_payload(receipt)
    assert row.payload_checksum == receipt_row_digest(row.payload())


def test_receipt_readback_rejects_a_swapped_body() -> None:
    receipt = remote_receipt()
    body = dict(receipt_payload(receipt), evidence_digest=SHA_B)
    with pytest.raises(ArtifactIntegrityError, match="payload_checksum"):
        _receipt(receipt_row_payload(receipt, payload_json=json.dumps(
            body, sort_keys=True, separators=(",", ":"))), SCOPE)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("kind", "discover"),
        ("transport", TRANSPORT_LOCAL),
        ("outcome", AdapterStatus.FAILED.value),
        ("request_digest", "sha1:abcd"),
    ],
)
def test_receipt_readback_rejects_columns_that_lag_the_body(column: str, value: str) -> None:
    with pytest.raises(ArtifactIntegrityError):
        _receipt(receipt_row_payload(remote_receipt(), **{column: value}), SCOPE)


def test_receipt_readback_only_knows_the_five_actions() -> None:
    assert frozenset({"submit", "query", "cancel", "collect", "recover"}) == RECEIPT_KINDS
    with pytest.raises(ArtifactIntegrityError):
        coerce_transport("ssh")
    with pytest.raises(ArtifactIntegrityError):
        lease_state_value("queued")
    with pytest.raises(ArtifactIntegrityError):
        state_value("done")
    assert outcome_value(None) is None and outcome_value("") is None
    assert outcome_value("not_installed") is AdapterStatus.NOT_INSTALLED


def test_lease_row_reads_back_active_only_while_held() -> None:
    row = {
        "execution_id": EXEC_ID, "scope_key": f"{TENANT}//", "run_id": RUN_ID,
        "stage_id": STAGE_ID, "attempt_id": ATTEMPT_ID, "worker_id": "worker-1",
        "session_id": "3f2a1b", "fencing_token": 2, "state": LeaseState.HELD.value,
        "heartbeat_at": NAIVE, "expires_at": NAIVE, "released_at": None,
    }
    lease = _lease(row, SCOPE)
    assert isinstance(lease, ExecutionLease) and lease.active
    assert not _lease({**row, "state": LeaseState.EXPIRED.value,
                       "released_at": NAIVE}, SCOPE).active


# ------------------------------------------------------------- 恢复提示


def test_recovery_hints_never_suggest_a_second_submit() -> None:
    blind = _execution(execution_row())
    hint = _hint_for(blind)
    assert hint.action == "reconcile" and "幂等键" in hint.reason
    assert hint.action != "submit"

    running = _execution(execution_row(state=ExecutionState.RUNNING.value,
                                       remote_job_id="job-77"))
    assert _hint_for(running).action == "query"

    collecting = _execution(execution_row(state=ExecutionState.COLLECTING.value,
                                          remote_job_id="job-77"))
    assert _hint_for(collecting).action == "collect"

    uncertain = _execution(execution_row(state=ExecutionState.UNCERTAIN.value,
                                         remote_job_id="job-77"))
    assert _hint_for(uncertain).action == "query"


def test_terminal_records_are_not_the_recovery_paths_job_anymore() -> None:
    """``lost`` 是终态：恢复扫描不再给它出主意，Worker 也不该继续动手。"""

    lost = _execution(execution_row(state=ExecutionState.LOST.value, finished_at=NAIVE,
                                    outcome_code=AdapterStatus.UNCERTAIN.value))
    assert lost.terminal
    assert EXECUTION_TRANSITIONS[lost.state] == frozenset()
    assert not state_allows(lost.state, ExecutionState.RUNNING)
