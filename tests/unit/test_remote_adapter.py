"""P4-4：远程 EDA provider 的统一 Adapter（全程本地脚本回放，不发任何网络）。

这里钉死的是方案 §5.4 与红线 1/2/9 的可执行版本：

* ``discover`` 的四个事实（可达 / 协议 / 认证 / 工具）不能跳层，桥侧自称
  "已认证但没有工具清单" 也只能落 ``DENIED``/``NOT_INSTALLED``，不能变成能力；
* 结论必须带 ``transport`` 指纹：``scripted`` 回放的 capability_digest 与
  ``http`` 现场是两个指纹，归档不能拿回放冒充现场；
* ``submit`` 超时的处置顺序是 **先按幂等键回查**，回查确认不存在才算可重提，
  仍无定论就停在 ``UNCERTAIN`` —— 任何分支里远程提交调用次数都只有 1 次；
* ``collect`` 只接受相对路径 + 内联正文 + 摘要，URL 形态的 artifact 引用直接拒；
* ``logs`` 先把本次请求带过的凭据物料抹掉再截断，日志里不留 bearer 值。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.protocols.gateway import ProtocolGateway, TransportResponse
from app.protocols.models import ProtocolKind
from app.protocols.security import EndpointGuard, EnvSecretResolver
from app.tools.eda.backends import McpBridgeConfig
from app.tools.eda.mcp_backend import approval_from_bridge
from app.tools.eda.remote_adapter import (
    MAX_LOG_CHARS,
    AdapterStatus,
    McpBridgeAdapter,
    ProviderContext,
    QueryResult,
    RemoteFile,
    SubmitRequest,
    approved_capabilities,
    parse_discovery_payload,
)
from app.verification.provider_models import (
    LicenseState,
    ProbeFailure,
    ProviderStatus,
    ProviderVersionRecord,
    RemoteProviderSpec,
)

PUBLIC_IP = "93.184.216.34"
SECRET_MATERIAL = "bearer-material-4f1e9a77"
BRIDGE = McpBridgeConfig(
    endpoint_id="acme-eda",
    uri="https://eda.example.com/bridge",
    secret_ref="eda-bridge",
)
APPROVAL = approval_from_bridge(BRIDGE)
SPEC = RemoteProviderSpec(
    vendor="vcs",
    protocol="mcp",
    adapter_version="bridge-1",
    endpoint_id=BRIDGE.endpoint_id,
    endpoint=APPROVAL.target.uri,
    secret_ref="eda-bridge",
)
CTX = ProviderContext(
    tenant_id="t1",
    provider_id="eda-1",
    provider_version_id="pv-1",
    spec=SPEC,
    approval=APPROVAL,
    protocol=ProtocolKind.MCP,
)

SUBMIT_MARK = b'"operation":"submit"'
RECONCILE_MARK = b'"idempotency_key"'


def _digest(seed: str) -> str:
    return "sha256:" + hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _reply(payload: object, *, status: int = 200) -> TransportResponse:
    return TransportResponse(status=status, body=json.dumps(payload).encode("utf-8"))


def _submit_calls(stub: _StubBridge) -> int:
    """数一下这次到底提交了几次——任何分支里都必须只有一发。"""

    return sum(1 for call in stub.calls if SUBMIT_MARK in bytes(call["body"]))


class _StubBridge:
    """测试传输：按脚本回应，并把请求头带回给断言用。"""

    def __init__(self, responder: Callable[[bytes, Mapping[str, str]], TransportResponse]) -> None:
        self._responder = responder
        self.calls: list[dict[str, object]] = []

    def call(
        self,
        *,
        uri: str,
        headers: Mapping[str, str],
        timeout_s: float,
        body: bytes = b"",
    ) -> TransportResponse:
        snapshot = dict(headers)
        self.calls.append({"uri": uri, "headers": snapshot, "body": bytes(body)})
        return self._responder(bytes(body), snapshot)


def _adapter(
    responder: Callable[[bytes, Mapping[str, str]], TransportResponse],
) -> tuple[McpBridgeAdapter, _StubBridge]:
    stub = _StubBridge(responder)
    gateway = ProtocolGateway(
        guard=EndpointGuard(lambda host: (PUBLIC_IP,)),
        secrets=EnvSecretResolver({"CDA_SECRET_EDA_BRIDGE": SECRET_MATERIAL}),
    )
    return McpBridgeAdapter(gateway, stub, transport_label="scripted"), stub  # type: ignore[arg-type]


def _tool(name: str = "vcs", **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": name,
        "version": "2024.06",
        "adapter": "cocotb",
        "parser": "results-xml",
        "stages": ["simulation"],
        "native_report": "results.xml",
        "license": "available",
    }
    payload.update(overrides)
    return payload


def _discovery(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "reachable": True,
        "protocol_ok": True,
        "auth_ok": True,
        "license": "available",
        "vendor": "vcs",
        "protocol_version": "1",
        "tools": [_tool()],
        "detail": "bridge ready",
    }
    payload.update(overrides)
    return payload


def _submit_request(**overrides: object) -> SubmitRequest:
    payload: dict[str, object] = {
        "design": "fifo",
        "top": "fifo",
        "entry_file": "rtl/fifo.sv",
        "bundle_digest": _digest("bundle"),
        "verification_digest": _digest("verification"),
        "input_digest": _digest("inputs"),
        "attempt_identity": _digest("attempt-1"),
        "fencing_token": 7,
        "idempotency_key": "idem-2026-11-23-0001",
        "timeout_s": 600.0,
    }
    payload.update(overrides)
    return SubmitRequest.model_validate(payload)


def test_all_remote_actions_are_distinguishable_on_the_wire() -> None:
    """七动作复用 URL 时不能只靠相同的 remote_job_id 正文猜动作。"""
    adapter, stub = _adapter(lambda body, headers: _reply({}))
    adapter.discover(CTX)
    adapter.submit(CTX, _submit_request())
    adapter.query(CTX, "job-1")
    adapter.cancel(CTX, "job-1")
    adapter.logs(CTX, "job-1")
    adapter.collect(CTX, "job-1")
    adapter.recover(CTX, idempotency_key="idem-1", attempt_identity=_digest("attempt-1"))
    assert [call["headers"]["x-cda-operation"] for call in stub.calls] == [
        "discover", "submit", "query", "cancel", "logs", "collect", "reconcile",
    ]
    assert all(call["uri"] == APPROVAL.target.uri for call in stub.calls)


# ------------------------------------------------------------------- discover


def test_discovery_grants_capabilities_only_from_full_findings() -> None:
    adapter, stub = _adapter(lambda body, headers: _reply(_discovery()))

    outcome = adapter.discover(CTX)

    assert outcome.status is AdapterStatus.OK
    assert outcome.findings.grants_capabilities is True
    assert outcome.findings.ran_simulation is False
    assert outcome.findings.transport == "scripted"
    assert approved_capabilities(outcome.findings)[0].adapter == "cocotb"
    assert stub.calls[0]["headers"]["authorization"] == f"Bearer {SECRET_MATERIAL}"


def test_discovery_without_tools_reports_not_installed() -> None:
    adapter, _ = _adapter(
        lambda body, headers: _reply(_discovery(tools=[], not_installed=True))
    )

    outcome = adapter.discover(CTX)

    assert outcome.status is AdapterStatus.NOT_INSTALLED
    assert outcome.findings.failure is ProbeFailure.NOT_INSTALLED
    assert outcome.findings.grants_capabilities is False
    assert outcome.findings.tools == ()


def test_discovery_license_unavailable_is_its_own_fact() -> None:
    adapter, _ = _adapter(
        lambda body, headers: _reply(_discovery(license="unavailable", tools=[]))
    )

    outcome = adapter.discover(CTX)

    assert outcome.status is AdapterStatus.LICENSE_UNAVAILABLE
    assert outcome.findings.license is LicenseState.UNAVAILABLE
    assert outcome.findings.auth_ok is True
    assert outcome.findings.failure is ProbeFailure.LICENSE_UNAVAILABLE


def test_discovery_refuses_fabricated_auth_layer() -> None:
    """桥自称"认证失败"却附带工具清单：认证这一层不成立，工具必须被丢弃。"""

    adapter, _ = _adapter(
        lambda body, headers: _reply(_discovery(auth_ok=False, tools=[_tool()]))
    )

    outcome = adapter.discover(CTX)

    assert outcome.status is AdapterStatus.REJECTED
    assert outcome.findings.auth_ok is False
    assert outcome.findings.tools == ()
    assert outcome.findings.failure is ProbeFailure.DENIED
    assert outcome.findings.grants_capabilities is False


def test_discovery_unreachable_does_not_fabricate_protocol() -> None:
    adapter, _ = _adapter(
        lambda body, headers: _reply(_discovery(reachable=False, protocol_ok=True, auth_ok=True))
    )

    outcome = adapter.discover(CTX)

    assert outcome.status is AdapterStatus.FAILED
    assert outcome.findings.reachable is False
    assert outcome.findings.protocol_ok is False
    assert outcome.findings.auth_ok is False
    assert outcome.findings.failure is ProbeFailure.UNREACHABLE


def test_unparsable_response_is_unsupported_not_failure() -> None:
    adapter, _ = _adapter(lambda body, headers: TransportResponse(status=200, body=b"<html>"))

    outcome = adapter.discover(CTX)

    assert outcome.status is AdapterStatus.UNSUPPORTED
    assert outcome.findings.failure is ProbeFailure.UNSUPPORTED


def test_http_error_maps_to_rejected_without_tools() -> None:
    adapter, _ = _adapter(lambda body, headers: TransportResponse(status=401, body=b"{}"))

    outcome = adapter.discover(CTX)

    assert outcome.status is AdapterStatus.REJECTED
    assert outcome.findings.auth_ok is False
    assert outcome.findings.failure is ProbeFailure.DENIED


def test_scripted_channel_cannot_impersonate_live_findings() -> None:
    """同一批工具在两种通道下必须是两个能力指纹（回放不能顶替现场批准）。"""

    scripted = parse_discovery_payload(_discovery(), vendor="vcs", transport="scripted")
    live = parse_discovery_payload(_discovery(), vendor="vcs", transport="http")

    assert scripted.tools == live.tools
    assert scripted.transport == "scripted"
    assert scripted.capability_digest() != live.capability_digest()


# ---------------------------------------------------------------------- submit


def test_submit_timeout_reconciles_instead_of_resubmitting() -> None:
    request = _submit_request()

    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        if SUBMIT_MARK in body:
            raise TimeoutError("bridge did not answer in time")
        return _reply({
            "jobs": [{
                "remote_job_id": "job-77", "state": "running",
                "attempt_identity": request.attempt_identity,
            }],
        })

    adapter, stub = _adapter(responder)

    outcome = adapter.submit(CTX, request)

    assert outcome.status is AdapterStatus.OK
    assert outcome.remote_job_id == "job-77"
    assert outcome.echoed_identity == request.attempt_identity
    assert _submit_calls(stub) == 1


def test_submit_timeout_with_empty_reconcile_is_safe_to_retry() -> None:
    request = _submit_request()

    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        if SUBMIT_MARK in body:
            raise TimeoutError("no answer")
        return _reply({"jobs": []})

    adapter, stub = _adapter(responder)

    outcome = adapter.submit(CTX, request)

    assert outcome.status is AdapterStatus.FAILED
    assert outcome.remote_job_id is None
    assert "安全重提" in outcome.detail
    assert _submit_calls(stub) == 1


def test_submit_stays_uncertain_when_reconcile_also_times_out() -> None:
    request = _submit_request()

    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        raise TimeoutError("bridge unreachable")

    adapter, stub = _adapter(responder)

    outcome = adapter.submit(CTX, request)

    assert outcome.status is AdapterStatus.UNCERTAIN
    assert outcome.remote_job_id is None
    assert outcome.echoed_identity is None
    assert _submit_calls(stub) == 1


def test_submit_requires_echoed_attempt_identity() -> None:
    request = _submit_request()
    adapter, _ = _adapter(
        lambda body, headers: _reply({"remote_job_id": "job-1", "attempt_identity": _digest("other")})
    )

    outcome = adapter.submit(CTX, request)

    assert outcome.status is AdapterStatus.UNSUPPORTED
    assert "attempt" in outcome.detail


def test_submit_without_job_id_is_unsupported() -> None:
    adapter, _ = _adapter(lambda body, headers: _reply({"state": "queued"}))

    outcome = adapter.submit(CTX, _submit_request())

    assert outcome.status is AdapterStatus.UNSUPPORTED
    assert outcome.remote_job_id is None


# --------------------------------------------------------------------- recover


def test_recover_ignores_jobs_from_other_attempts() -> None:
    mine = _digest("attempt-1")

    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        return _reply({
            "jobs": [
                {"remote_job_id": "job-mine", "state": "running", "attempt_identity": mine},
                {"remote_job_id": "job-other", "state": "succeeded",
                 "native_report": "results.xml", "native_report_checksum": _digest("x"),
                 "attempt_identity": _digest("attempt-2")},
            ],
        })

    adapter, _ = _adapter(responder)

    outcome = adapter.recover(CTX, idempotency_key="idem-2026-11-23-0001", attempt_identity=mine)

    assert outcome.reconciled is True
    assert [job.remote_job_id for job in outcome.jobs] == ["job-mine"]


def test_recover_without_job_list_is_unsupported() -> None:
    adapter, _ = _adapter(lambda body, headers: _reply({"detail": "no such field"}))

    outcome = adapter.recover(CTX, idempotency_key="idem-2026-11-23-0001",
                              attempt_identity=_digest("attempt-1"))

    assert outcome.status is AdapterStatus.UNSUPPORTED
    assert outcome.reconciled is False
    assert outcome.jobs == ()


# ----------------------------------------------------------------- query/cancel


def test_query_reports_evidence_only_with_native_report() -> None:
    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        return _reply({"state": "succeeded", "native_report": "results.xml",
                       "native_report_checksum": _digest("xml")})

    adapter, _ = _adapter(responder)

    outcome = adapter.query(CTX, "job-1")

    assert outcome.state == "succeeded"
    assert outcome.evidence_ready is True
    assert outcome.native_report == "results.xml"


def test_query_succeeded_without_native_report_is_rejected() -> None:
    """作业自称成功但拿不出原生报告：这不能成为验证结论，构造即失败。"""

    with pytest.raises(ValidationError):
        QueryResult(status=AdapterStatus.OK, remote_job_id="job-1", state="succeeded")


def test_query_drops_absolute_or_remote_report_paths() -> None:
    """报告引用不可信时：保留桥自述的状态，但这次调用不能当成证据。"""

    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        return _reply({"state": "succeeded", "native_report": "https://x/results.xml",
                       "native_report_checksum": _digest("xml")})

    adapter, _ = _adapter(responder)

    outcome = adapter.query(CTX, "job-1")

    assert outcome.state == "succeeded"
    assert outcome.status is AdapterStatus.UNSUPPORTED
    assert outcome.native_report is None
    assert outcome.evidence_ready is False


def test_cancel_only_claims_cancelled_when_bridge_says_so() -> None:
    adapter, _ = _adapter(lambda body, headers: _reply({"cancelled": True}))

    outcome = adapter.cancel(CTX, "job-1")

    assert outcome.status is AdapterStatus.OK
    assert outcome.cancelled is True


# ---------------------------------------------------------------------- collect


def test_collect_rejects_remote_artifact_urls() -> None:
    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        return _reply({"files": [{"name": "https://evil.example/results.xml",
                                  "checksum": _digest("x")}]})

    adapter, _ = _adapter(responder)

    outcome = adapter.collect(CTX, "job-1")

    assert outcome.status is AdapterStatus.UNSUPPORTED
    assert "产物" in outcome.detail


def test_collect_verifies_inline_checksum() -> None:
    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        return _reply({"files": [{"name": "results.xml", "content": "<a/>",
                                  "checksum": _digest("something-else")}],
                       "input_digest": _digest("inputs")})

    adapter, _ = _adapter(responder)

    outcome = adapter.collect(CTX, "job-1")

    assert outcome.status is AdapterStatus.UNSUPPORTED
    assert outcome.files == ()


def test_collect_requires_expected_native_reports() -> None:
    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        return _reply({"files": [{"name": "stdout.log", "content": "ok",
                                  "checksum": _digest("ok")}]})

    adapter, _ = _adapter(responder)

    outcome = adapter.collect(CTX, "job-1", expected_names=("results.xml",))

    assert outcome.status is AdapterStatus.UNSUPPORTED
    assert "results.xml" in outcome.detail


def test_collect_returns_relative_files_with_echo() -> None:
    xml = "<testsuites/>"

    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        return _reply({"files": [{"name": "results.xml", "content": xml,
                                  "checksum": _digest(xml)}],
                       "input_digest": _digest("inputs")})

    adapter, _ = _adapter(responder)

    outcome = adapter.collect(CTX, "job-1", expected_names=("results.xml",))

    assert outcome.status is AdapterStatus.OK
    assert outcome.files[0].name == "results.xml"
    assert outcome.echoed_input_digest == _digest("inputs")


def test_remote_file_rejects_parent_traversal() -> None:
    with pytest.raises(ValidationError):
        RemoteFile.model_validate({"name": "../etc/passwd", "checksum": _digest("x")})


# ------------------------------------------------------------------------ logs


def test_logs_mask_credential_material_before_truncation() -> None:
    leaked = (
        f"launching with Authorization: Bearer {SECRET_MATERIAL}\n"
        + "x" * (MAX_LOG_CHARS + 512)
    )

    def responder(body: bytes, headers: Mapping[str, str]) -> TransportResponse:
        return _reply({"text": leaked})

    adapter, _ = _adapter(responder)

    outcome = adapter.logs(CTX, "job-1")

    assert outcome.status is AdapterStatus.OK
    assert SECRET_MATERIAL not in outcome.text
    assert outcome.truncated is True
    assert len(outcome.text) <= MAX_LOG_CHARS
    assert outcome.digest == _digest(outcome.text)


def test_logs_digest_matches_returned_body_when_short() -> None:
    adapter, _ = _adapter(lambda body, headers: _reply({"text": "lint clean\n"}))

    outcome = adapter.logs(CTX, "job-1")

    assert outcome.truncated is False
    assert outcome.digest == _digest(outcome.text)


# ----------------------------------------------------------------- 治理边界


def test_provider_context_requires_matching_approval() -> None:
    other = approval_from_bridge(
        McpBridgeConfig(endpoint_id="acme-eda", uri="https://other.example.com/bridge")
    )

    with pytest.raises(ValueError, match="endpoint"):
        ProviderContext(
            tenant_id="t1", provider_id="eda-1", provider_version_id="pv-1",
            spec=SPEC, approval=other, protocol=ProtocolKind.MCP,
        )


def test_unknown_operation_is_refused_before_any_network() -> None:
    adapter, stub = _adapter(lambda body, headers: _reply({}))

    with pytest.raises(ValueError):
        adapter._call(CTX, "exec", timeout_s=5.0)  # noqa: SLF001 - 边界本身就是要测的

    assert stub.calls == []


def test_grant_rejects_unapproved_adapters() -> None:
    """发现得到工具不等于能用：adapter/parser 不在批准白名单就不能授权。"""

    findings = parse_discovery_payload(
        _discovery(tools=[_tool(adapter="acme", parser="acme-native")]),
        vendor="vcs", transport="http",
    )

    assert findings.grants_capabilities is True
    assert approved_capabilities(findings) == ()
    with pytest.raises(ValueError, match="adapter"):
        _record().grant(findings=findings, probe_id="a" * 32,
                       probe_checksum=_digest("probe"), actor="tester")


def test_grant_rejects_unconfirmed_vendor() -> None:
    """登记的是 vcs，探测回来的是别的品牌 → 不予批准（能力不能手填品牌）。"""

    findings = parse_discovery_payload(_discovery(vendor="xcelium"), vendor="vcs",
                                       transport="http")

    assert findings.observed_vendor == "xcelium"
    with pytest.raises(ValueError, match="vendor"):
        _record().grant(findings=findings, probe_id="a" * 32,
                       probe_checksum=_digest("probe"), actor="tester")


def _record() -> ProviderVersionRecord:
    return ProviderVersionRecord(
        provider_version_id="pv-1", tenant_id="t1", provider_id="eda-1",
        scope=APPROVAL.scope, version=1, spec=SPEC, status=ProviderStatus.PENDING,
        capabilities={}, checksum="", created_by="tester", created_at=datetime.now(UTC),
    )
