"""阶段 E4：外部 MCP 仿真后端（用 ``ScriptedTransport``，不发任何网络请求）。

红线 1 的三条推论都在这里钉死：

1. 外部桥回 ``status: PASS`` / ``exit_code: 0`` 但拿不出可解析的 ``results.xml`` →
   ``EXTERNAL_REPORT_UNVERIFIED``，绝不判 PASS；
2. 回传的 XML 能解析且有用例失败 → 正常 ``FAIL``（这是有效结论，不是"未校验"）；
3. 工程/验证包指纹必须原样回显，否则视为"跑的不是这次提交"。

另外校验：隐藏测试文本永不出服务器（请求里只有候选 RTL 与验证包指纹）。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from app.errors import (
    EndpointDeniedError,
    ExternalReportUnverifiedError,
    GatewayCallError,
    UnsupportedToolError,
)
from app.models.enums import ArtifactKind, Verdict
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.protocols.gateway import TransportResponse
from app.protocols.security import EndpointGuard
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.backends import McpBridgeConfig
from app.tools.eda.mcp_backend import (
    MCP_COMMAND_KEY,
    BridgeHttpTransport,
    ScriptedTransport,
    approval_from_bridge,
    build_bridge_runner,
)
from app.tools.eda.profiles import get_profile
from app.tools.eda.rtl_bundle import store_bundle

RUN_ID = "run-20260101T000000Z-0123456789abcdef0123456789abcdef"
PUBLIC_IP = "93.184.216.34"
BRIDGE = McpBridgeConfig(endpoint_id="acme-sim", uri="https://bridge.example.com/simulate")
VERIFICATION_DIGEST = "sha256:" + "d" * 64
CANARY = "HIDDEN_ONLY_CANARY_9E1F"
FIFO_SV = "module fifo (input logic clk);\n  // candidate RTL\nendmodule\n"


# --------------------------------------------------------------------------- 夹具


@pytest.fixture()
def store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


@pytest.fixture()
def bundle(store: ArtifactStore):
    return store_bundle(
        store,
        RUN_ID,
        BundleTextInput(
            top="fifo",
            entry_file="fifo.sv",
            files=(SourceText(path="fifo.sv", text=FIFO_SV),),
            parameters={"DATA_WIDTH": 8, "DEPTH": 16},
        ),
    )


def _results_xml(*, tests: int = 2, failures: int = 0, suite: str = "fifo_test") -> str:
    rows = "".join(
        f'<testcase name="t{index}" classname="{suite}">'
        + ('<failure message="fake mismatch"/>' if index < failures else "")
        + "</testcase>"
        for index in range(tests)
    )
    return (
        '<?xml version="1.0"?>'
        f'<testsuites><testsuite name="{suite}" tests="{tests}" failures="{failures}" '
        f'errors="0" skipped="0">{rows}</testsuite></testsuites>'
    )


def _responding(build: Callable[[dict[str, object]], dict[str, object]]) -> ScriptedTransport:
    """把请求体喂给回调，回调产出响应 JSON；全程不发网络。"""

    def responder(body: bytes) -> TransportResponse:
        request = json.loads(body.decode("utf-8"))
        return TransportResponse(
            status=200, body=json.dumps(build(request)).encode("utf-8")
        )

    return ScriptedTransport(responder, calls=[])


def _ok(request: dict[str, object], **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "results_xml": _results_xml(),
        "bundle_digest": request["bundle_digest"],
        "verification_digest": request["verification_digest"],
        "stdout": "external bridge stdout",
        "stderr": "",
        "exit_code": 0,
        "duration_s": 1.5,
        "simulator_version": "5.050 (bridge)",
        "status": "PASS",
    }
    payload.update(overrides)
    return payload


def _runner(
    store: ArtifactStore,
    transport,
    *,
    profile_id: str = "verilator",
    bridge: McpBridgeConfig = BRIDGE,
):
    return build_bridge_runner(
        store=store,
        profile=get_profile(profile_id),
        design="fifo",
        bridge=bridge,
        transport=transport,
        guard=EndpointGuard(lambda host: (PUBLIC_IP,)),
    )


def _run(runner, rtl_bundle, **overrides: object):
    options: dict[str, object] = {
        "run_id": RUN_ID,
        "rtl": "rtl/fifo.sv",
        "bundle": rtl_bundle,
        "verification_package": "fifo-v2",
        "verification_digest": VERIFICATION_DIGEST,
        "testbench": "examples/fifo/verification/fifo_test.py",
        "expected_tests": 2,
        "seed": 7,
        "timeout_s": 30,
    }
    options.update(overrides)
    return runner.run(**options)  # type: ignore[arg-type]


class _BrokenTransport:
    def call(self, *, uri: str, headers, timeout_s: float, body: bytes = b"") -> TransportResponse:
        raise OSError("connection refused")


# --------------------------------------------------------------------------- 正常路径


def test_verdict_comes_from_returned_results_xml(store: ArtifactStore, bundle) -> None:
    transport = _responding(lambda request: _ok(request))
    run = _run(_runner(store, transport), bundle)

    assert run.summary.verdict is Verdict.PASS
    assert run.summary.counts.tests == 2
    assert run.summary.simulator == "verilator"
    assert run.summary.results_xml.kind is ArtifactKind.RESULTS_XML
    assert run.bundle_digest == bundle.digest
    assert run.results_path.read_text(encoding="utf-8").startswith("<?xml")
    # 归档执行入口是登记名，且不是本地 make
    assert run.execution.command_key == MCP_COMMAND_KEY
    assert run.execution.argv[:2] == ("mcp", "acme-sim")


def test_run_configuration_binds_external_evidence(store: ArtifactStore, bundle) -> None:
    transport = _responding(lambda request: _ok(request))
    run = _run(_runner(store, transport), bundle)
    assert run.run_configuration is not None

    configuration = json.loads(store.read_bytes(run.run_configuration))
    assert configuration["schema_version"] == 2
    assert configuration["bundle_digest"] == bundle.digest
    assert configuration["verification_digest"] == VERIFICATION_DIGEST
    assert configuration["results_checksum"] == run.summary.results_xml.checksum
    assert configuration["external_backend"]["endpoint_id"] == "acme-sim"
    # scripted 传输必须如实记录，避免把演示当真实外部执行
    assert configuration["external_backend"]["transport"] == "scripted"
    assert configuration["trace"] == "none"
    assert configuration["coverage"] is False


def test_request_targets_only_the_approved_endpoint(store: ArtifactStore, bundle) -> None:
    transport = _responding(lambda request: _ok(request))
    _run(_runner(store, transport), bundle)
    calls = transport.calls or []
    assert len(calls) == 1
    # 网关把默认端口显式化（443），但目标主机/路径必须与审批一致
    assert calls[0]["uri"] == approval_from_bridge(BRIDGE).target.uri
    assert calls[0]["uri"].endswith("/simulate")
    assert 1.0 <= float(calls[0]["timeout_s"]) <= 120.0


def test_failed_cases_are_a_valid_verdict_not_unverified(
    store: ArtifactStore, bundle
) -> None:
    """XML 能解析但用例失败 → 正常 FAIL；不能笼统当成"未校验"。"""
    transport = _responding(
        lambda request: _ok(request, results_xml=_results_xml(failures=1))
    )
    run = _run(_runner(store, transport), bundle)
    assert run.summary.verdict is Verdict.FAIL
    assert run.summary.counts.failures == 1


def test_expected_test_mismatch_is_fail_not_pass(store: ArtifactStore, bundle) -> None:
    transport = _responding(lambda request: _ok(request))
    run = _run(_runner(store, transport), bundle, expected_tests=3)
    assert run.summary.verdict is Verdict.FAIL


def test_experimental_profile_reports_its_own_simulator(
    store: ArtifactStore, bundle
) -> None:
    transport = _responding(lambda request: _ok(request, simulator_version="2023.4"))
    run = _run(_runner(store, transport, profile_id="questa-experimental"), bundle)
    assert run.summary.simulator == "questa"
    request = json.loads((transport.calls or [])[0]["body"])
    assert request["simulator"] == "questa"


# --------------------------------------------------------------------------- 未校验


@pytest.mark.parametrize(
    "payload",
    [
        {"status": "PASS", "exit_code": 0},  # 只有外部结论，没有原生报告
        {"status": "PASS", "results_xml": ""},  # 空报告
        {"status": "PASS", "results_xml": "<testsuites><testcase"},  # 截断 XML
        {"status": "PASS", "results_xml": "<testsuites></testsuites>"},  # 零用例
    ],
)
def test_unreadable_report_never_becomes_pass(
    store: ArtifactStore, bundle, payload: dict[str, object]
) -> None:
    transport = _responding(lambda request: payload)
    with pytest.raises(ExternalReportUnverifiedError) as excinfo:
        _run(_runner(store, transport), bundle)
    assert excinfo.value.code == "EXTERNAL_REPORT_UNVERIFIED"


def test_non_json_response_is_unverified(store: ArtifactStore, bundle) -> None:
    transport = ScriptedTransport(
        lambda body: TransportResponse(status=200, body=b"PASS"), calls=[]
    )
    with pytest.raises(ExternalReportUnverifiedError):
        _run(_runner(store, transport), bundle)


@pytest.mark.parametrize("field", ["bundle_digest", "verification_digest"])
def test_identity_echo_mismatch_is_unverified(
    store: ArtifactStore, bundle, field: str
) -> None:
    """回显的指纹对不上，说明跑的不是这次提交；结论只能是"未校验"。"""
    other = "sha256:" + "e" * 64
    transport = _responding(lambda request: _ok(request, **{field: other}))
    with pytest.raises(ExternalReportUnverifiedError) as excinfo:
        _run(_runner(store, transport), bundle)
    assert excinfo.value.context["actual"] == other


# --------------------------------------------------------------------------- 不支持的能力


def test_waveform_and_coverage_are_out_of_scope(store: ArtifactStore, bundle) -> None:
    transport = _responding(lambda request: _ok(request))
    runner = _runner(store, transport)

    with pytest.raises(UnsupportedToolError):
        _run(runner, bundle, waves=True)
    with pytest.raises(UnsupportedToolError):
        _run(runner, bundle, coverage=True)
    with pytest.raises(UnsupportedToolError):
        _run(runner, bundle, assertions=Path("examples/fifo/formal/fifo_sva.sv"))
    assert transport.calls == []  # 拒绝发生在调用之前


def test_versioned_package_and_bundle_are_mandatory(store: ArtifactStore, bundle) -> None:
    transport = _responding(lambda request: _ok(request))
    runner = _runner(store, transport)
    with pytest.raises(UnsupportedToolError):
        _run(runner, bundle, verification_digest=None)
    with pytest.raises(UnsupportedToolError):
        _run(runner, bundle, bundle=None)
    assert transport.calls == []


# --------------------------------------------------------------------------- 传输失败


def test_transport_failure_is_not_a_verdict(store: ArtifactStore, bundle) -> None:
    with pytest.raises(GatewayCallError) as excinfo:
        _run(_runner(store, _BrokenTransport()), bundle)
    assert excinfo.value.code == "GATEWAY_CALL_FAILED"


# --------------------------------------------------------------------------- 隐藏测试


def test_hidden_suite_text_never_leaves_the_server(store: ArtifactStore, bundle) -> None:
    transport = _responding(lambda request: _ok(request))
    _run(
        _runner(store, transport),
        bundle,
        testbench="examples/fifo/verification_hidden/fifo_hidden_test.py",
        expected_tests=2,
    )
    sent = (transport.calls or [])[0]["body"]
    request = json.loads(sent)

    assert request["visibility"] == "hidden"
    assert request["suite"] == "fifo_hidden_test"
    assert request["verification_digest"] == VERIFICATION_DIGEST
    # 只发候选 RTL，不发测试文件
    assert [item["path"] for item in request["files"]] == ["fifo.sv"]
    assert CANARY.encode("utf-8") not in sent


# --------------------------------------------------------------------------- 入口审批


@pytest.mark.parametrize(
    "uri",
    [
        "ftp://bridge.example.com/simulate",
        "https://user:secret@bridge.example.com/simulate",
        "https://bridge.example.com/simulate?token=1",
        "https://bridge.example.com/simulate#frag",
    ],
)
def test_bridge_entry_must_be_a_plain_https_url(uri: str) -> None:
    """请求体永远不参与目标选择：入口只来自部署配置，且必须无凭据/查询串/片段。"""
    with pytest.raises(UnsupportedToolError):
        approval_from_bridge(McpBridgeConfig(endpoint_id="acme-sim", uri=uri))


def test_bridge_approval_is_deployment_scoped() -> None:
    approval = approval_from_bridge(BRIDGE)
    assert approval.endpoint_id == "acme-sim"
    assert approval.target.host == "bridge.example.com"
    assert approval.target.path == "/simulate"
    assert approval.max_redirects == 0
    assert approval.host_allowlist == ("bridge.example.com",)


def test_bridge_transport_refuses_other_targets() -> None:
    """即使上层传错地址，传输层也只认已批准的入口。"""
    transport = BridgeHttpTransport(BRIDGE, resolver=lambda host: (PUBLIC_IP,))
    with pytest.raises(EndpointDeniedError):
        transport.call(
            uri="https://evil.example.com/simulate",
            headers={},
            timeout_s=5,
            body=b"{}",
        )
