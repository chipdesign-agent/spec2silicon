"""P4-4：商业仿真器（VCS/Xcelium/Questa）必须如实报告不可用，不得伪造。

本文件里没有一条路径能产出 PASS：本地探测只做 ``PATH`` 查找与环境变量判断，
**不执行任何进程**（用一段会抛错的 ``finder`` 也能证明它从不运行命令）；
远程桥的 discovery 若报回别的品牌，能力一律清零。
"""

from __future__ import annotations

import json
from collections.abc import Mapping

import pytest

from app.protocols.gateway import ProtocolGateway, TransportResponse
from app.protocols.models import ProtocolKind
from app.protocols.security import EndpointGuard, EnvSecretResolver
from app.tools.eda.backends import McpBridgeConfig
from app.tools.eda.commercial import (
    COMMERCIAL_PRODUCTS,
    COMMERCIAL_VENDORS,
    CommercialBridgeAdapter,
    commercial_availability,
    probe_commercial_provider,
    whitelisted_executables,
)
from app.tools.eda.mcp_backend import ScriptedTransport, approval_from_bridge
from app.tools.eda.remote_adapter import ProviderContext
from app.verification.provider_models import (
    ProbeFailure,
    RemoteProviderSpec,
)

PUBLIC_IP = "93.184.216.34"
BRIDGE = McpBridgeConfig(endpoint_id="acme-eda", uri="https://eda.example.com/bridge")
APPROVAL = approval_from_bridge(BRIDGE)
EXECUTED: list[str] = []


def _ctx(vendor: str) -> ProviderContext:
    spec = RemoteProviderSpec(
        vendor=vendor, protocol="mcp", adapter_version="bridge-1",
        endpoint_id=BRIDGE.endpoint_id, endpoint=APPROVAL.target.uri,
    )
    return ProviderContext(
        tenant_id="t1", provider_id=f"eda-{vendor}", provider_version_id="pv-1",
        spec=spec, approval=APPROVAL, protocol=ProtocolKind.MCP,
    )


def _bridge(vendor: str, payload: Mapping[str, object]) -> CommercialBridgeAdapter:
    def responder(body: bytes) -> TransportResponse:
        return TransportResponse(status=200, body=json.dumps(payload).encode("utf-8"))

    gateway = ProtocolGateway(
        guard=EndpointGuard(lambda host: (PUBLIC_IP,)),
        secrets=EnvSecretResolver({}),
    )
    return CommercialBridgeAdapter(
        gateway, ScriptedTransport(responder, calls=[]), vendor, transport_label="scripted",
    )


def _tool(name: str) -> dict[str, object]:
    return {
        "name": name, "version": "U-2023.03", "adapter": "cocotb",
        "parser": "results-xml", "stages": ["simulation"],
        "native_report": "results.xml", "license": "available",
    }


def _discovery(vendor: str, names: tuple[str, ...]) -> dict[str, object]:
    return {
        "reachable": True, "protocol_ok": True, "auth_ok": True,
        "license": "available", "vendor": vendor, "protocol_version": "1",
        "tools": [_tool(name) for name in names],
    }


# ------------------------------------------------------------------ 本地三层


@pytest.mark.parametrize("vendor", COMMERCIAL_VENDORS)
def test_missing_binaries_are_reported_not_installed(vendor: str) -> None:
    def finder(name: str) -> None:
        EXECUTED.append(name)
        return None

    availability = commercial_availability(vendor, env={}, finder=finder, allowed={})

    assert availability.failure is ProbeFailure.NOT_INSTALLED
    assert availability.installed is False
    assert availability.executable_locally is False
    findings = probe_commercial_provider(vendor, env={}, finder=finder, allowed={})
    assert findings.failure is ProbeFailure.NOT_INSTALLED
    assert findings.tools == ()
    assert findings.reachable is False
    assert findings.transport == "local"
    assert findings.ran_simulation is False


def test_installed_but_not_whitelisted_is_unsupported() -> None:
    """装着 ≠ 能跑：命令没进执行白名单就是 UNSUPPORTED，且不会去跑它。"""

    seen: list[str] = []

    def finder(name: str) -> str:
        seen.append(name)
        return f"/opt/vendor/bin/{name}"

    availability = commercial_availability("vcs", env={"LM_LICENSE_FILE": "27020@h"},
                                           finder=finder, allowed={})

    assert availability.installed is True
    assert availability.failure is ProbeFailure.UNSUPPORTED
    assert "白名单" in availability.detail
    assert availability.executable_locally is False
    assert seen and all("/" not in item for item in seen)


def test_whitelisted_without_license_is_license_unavailable() -> None:
    findings = probe_commercial_provider(
        "xcelium", env={}, finder=lambda name: f"/usr/bin/{name}",
        allowed={"xrun": "xrun.version"},
    )

    assert findings.reachable is True
    assert findings.protocol_ok is True
    assert findings.auth_ok is False
    assert findings.failure is ProbeFailure.LICENSE_UNAVAILABLE


def test_capabilities_still_need_a_real_version() -> None:
    """三层都过也不给能力：版本必须由真实观测提供，本平台不猜版本号。"""

    kwargs = dict(
        env={"LM_LICENSE_FILE": "27020@lichost"},
        finder=lambda name: f"/usr/bin/{name}",
        allowed={"vcs": "vcs.version"},
    )

    empty = probe_commercial_provider("vcs", **kwargs)  # type: ignore[arg-type]
    assert empty.failure is ProbeFailure.UNSUPPORTED
    assert empty.tools == ()
    assert empty.grants_capabilities is False

    armed = probe_commercial_provider("vcs", observed_versions={"vcs": "R-2020.12"},
                                      **kwargs)  # type: ignore[arg-type]
    assert armed.grants_capabilities is True
    assert armed.tools[0].adapter == "cocotb"
    assert armed.tools[0].parser == "results-xml"
    assert armed.transport == "local"


def test_unknown_vendor_is_unsupported_not_assumed() -> None:
    findings = probe_commercial_provider("cadence", env={}, finder=lambda name: None,
                                         allowed={})

    assert findings.failure is ProbeFailure.UNSUPPORTED
    assert findings.detail.startswith("未登记的商业品牌")


def test_every_catalogue_entry_is_approvable_shape() -> None:
    """目录里的 adapter/parser 必须仍在批准白名单内，否则整个链路是空转。"""

    from app.registry.models import is_approved_adapter

    for product in COMMERCIAL_PRODUCTS.values():
        assert is_approved_adapter(product.adapter, product.parser)
        assert product.native_report == "results.xml"
        assert product.stages
        assert product.discovery_names


def test_commercial_commands_are_absent_from_whitelist() -> None:
    """本机事实：白名单里没有 vcs/xrun/vsim —— 所以本地执行必然 NOT_INSTALLED。"""

    executables = whitelisted_executables()

    for product in COMMERCIAL_PRODUCTS.values():
        assert not (set(product.binaries) & set(executables))


# ------------------------------------------------------------------ 远程桥


def test_bridge_rejects_other_vendor_discovery() -> None:
    adapter = _bridge("vcs", _discovery("xcelium", ("xrun",)))

    outcome = adapter.discover(_ctx("vcs"))

    assert outcome.status.value == "unsupported"
    assert outcome.findings.tools == ()
    assert outcome.findings.failure is ProbeFailure.PROTOCOL_MISMATCH
    assert "不一致" in outcome.findings.detail


def test_bridge_requires_expected_entry_command() -> None:
    adapter = _bridge("questa", _discovery("questa", ("verilator",)))

    outcome = adapter.discover(_ctx("questa"))

    assert outcome.findings.tools == ()
    assert "入口命令" in outcome.findings.detail


def test_bridge_accepts_matching_vendor_and_entry() -> None:
    adapter = _bridge("vcs", _discovery("vcs", ("vcs", "verilator")))

    outcome = adapter.discover(_ctx("vcs"))

    assert outcome.findings.grants_capabilities is True
    assert [tool.name for tool in outcome.findings.tools] == ["vcs", "verilator"]


def test_bridge_rejects_discovery_without_vendor_echo() -> None:
    payload = _discovery("vcs", ("vcs",)) | {"vendor": ""}
    adapter = _bridge("vcs", payload)

    outcome = adapter.discover(_ctx("vcs"))

    assert outcome.status.value == "unsupported"
    assert "品牌" in outcome.findings.detail


def test_unknown_vendor_adapter_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match="未登记"):
        CommercialBridgeAdapter(ProtocolGateway(), lambda *a, **k: None, "synopsys")
