"""商业仿真器（VCS / Xcelium / Questa）的如实探测与 provider 桥适配。

红线 2 的可执行版本：工具缺失、许可不可用、平台不允许执行时，必须分别返回
:attr:`ProbeFailure.NOT_INSTALLED` / :attr:`ProbeFailure.LICENSE_UNAVAILABLE` /
:attr:`ProbeFailure.UNSUPPORTED`，**绝不假装成功**。

本模块不启动任何进程：

* 可执行文件只做 ``PATH`` 查找（:func:`shutil.which`），不 ``--version``；
* 许可证只看环境变量是否被指过，不做 flexlm 握手；
* "能不能跑" 只查 :mod:`app.runtime.whitelist` —— 平台没登记该命令就是
  UNSUPPORTED，本模块也不会顺手往白名单里加条目（那等于授予执行权限）。

因此本地探测得到的 ``ProbeFindings`` 默认 **没有任何工具条目**，也就
不会授予能力。版本字符串必须由真实执行过、且已过白名单的探测产出
（:func:`app.tools.eda.probe.probe_tool`）显式传进来，能力才可能出现 ——
这与 §5.4 "能力只能来自 discovery + 管理员批准" 是同一条规矩。

四层事实到本地语义的映射（固定，不得当成网络事实读）：

``reachable`` = 厂商可执行文件在 ``PATH`` 上；
``protocol_ok`` = 平台执行白名单里登记了该命令（允许与它对话）；
``auth_ok``     = 许可环境变量已配置；
``tools``       = 只有显式给出被观测到的版本时才非空。
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from app.observability.logging import get_logger
from app.protocols.gateway import ProtocolGateway, Transport
from app.runtime.whitelist import DEFAULT_COMMANDS, CommandSpec
from app.tools.eda.remote_adapter import (
    AdapterStatus,
    DiscoverResult,
    McpBridgeAdapter,
    ProviderContext,
)
from app.verification.provider_models import (
    DiscoveredTool,
    LicenseState,
    ProbeFailure,
    ProbeFindings,
)
from app.workflow.unified.models import StageKind

logger = get_logger("tools.eda.commercial")

#: 只有 ``arbitrary`` 之外的三个品牌需要目录核对；``arbitrary`` 走通用桥。
COMMERCIAL_VENDORS: tuple[str, ...] = ("vcs", "xcelium", "questa")

#: 探测通道标识：本地 ``PATH``/环境变量检查，不是网络，也不是测试回放。
LOCAL_TRANSPORT: Literal["local"] = "local"


@dataclass(frozen=True)
class CommercialProduct:
    """一个商业产品在平台上的登记信息（不含任何安装绝对路径，红线 7）。"""

    vendor: str
    display: str
    #: ``PATH`` 上可能的可执行文件名；任一命中即视为"装着"。
    binaries: tuple[str, ...]
    #: 许可环境变量名；任一被设置即视为"已指过许可"（不等于握手成功）。
    license_envs: tuple[str, ...]
    #: discovery 期望出现的工具名；对不上说明桥报的不是这一家。
    discovery_names: tuple[str, ...]
    adapter: str
    parser: str
    native_report: str
    stages: tuple[StageKind, ...]
    #: 仅记录给桥侧/管理员参考；本模块绝不据此执行进程。
    version_flag: str = "-version"
    notes: str = field(default="", compare=False)


#: 三款商业工具的目录。``adapter=cocotb``/``parser=results-xml`` 是本平台唯一
#: 批准的 cocotb 证据组合；没有厂商原生报告解析器，就不可能有厂商原生结论。
COMMERCIAL_PRODUCTS: Mapping[str, CommercialProduct] = {
    product.vendor: product
    for product in (
        CommercialProduct(
            vendor="vcs",
            display="Synopsys VCS",
            binaries=("vcs", "vcs1"),
            license_envs=("SNPSLMD_LICENSE_FILE", "LM_LICENSE_FILE"),
            discovery_names=("vcs", "vcs1"),
            adapter="cocotb",
            parser="results-xml",
            native_report="results.xml",
            stages=(StageKind.SIMULATION, StageKind.LINT),
            version_flag="-ID",
            notes="编译 + 仿真两段；本平台只在桥侧完成封装后取 results.xml",
        ),
        CommercialProduct(
            vendor="xcelium",
            display="Cadence Xcelium",
            binaries=("xrun", "irun"),
            license_envs=("CDS_LIC_FILE", "LM_LICENSE_FILE"),
            discovery_names=("xrun", "irun"),
            adapter="cocotb",
            parser="results-xml",
            native_report="results.xml",
            stages=(StageKind.SIMULATION, StageKind.LINT),
            notes="irun 为旧入口；两者任一存在即认为装着，版本由 discovery 给出",
        ),
        CommercialProduct(
            vendor="questa",
            display="Siemens Questa",
            binaries=("vsim", "vlog", "vopt"),
            license_envs=("MGLS_LICENSE_FILE", "QUEDA_LICENSE", "LM_LICENSE_FILE"),
            discovery_names=("vsim", "vlog"),
            adapter="cocotb",
            parser="results-xml",
            native_report="results.xml",
            stages=(StageKind.SIMULATION,),
            notes="vsim -c 批处理入口；本平台不尝试 GUI 会话",
        ),
    )
}


@dataclass(frozen=True)
class CommercialAvailability:
    """一次本地检查的结果；只是"这台机器上有没有这些东西"，不含任何执行结论。"""

    vendor: str
    #: 命中的 ``PATH`` 解析结果；空表示一个都没找到。
    found: tuple[tuple[str, str], ...]
    license_configured: tuple[str, ...]
    whitelisted_keys: tuple[str, ...]
    failure: ProbeFailure | None
    detail: str

    @property
    def installed(self) -> bool:
        return bool(self.found)

    @property
    def executable_locally(self) -> bool:
        """装着 **且** 平台允许执行：两者同时成立才可能进入本地执行路径。"""

        return self.installed and bool(self.whitelisted_keys)


def whitelisted_executables() -> dict[str, str]:
    """当前执行白名单里 ``executable -> command key`` 的投影（只读）。"""

    specs: tuple[CommandSpec, ...] = DEFAULT_COMMANDS
    return {spec.executable: spec.key for spec in specs}


def commercial_availability(
    vendor: str,
    *,
    env: Mapping[str, str] | None = None,
    finder: Callable[[str], str | None] = shutil.which,
    allowed: Mapping[str, str] | None = None,
) -> CommercialAvailability:
    """按"装着 → 允许执行 → 许可已指"三层做本地检查，任何一层不过都给明确归类。"""

    product = COMMERCIAL_PRODUCTS.get(vendor)
    if product is None:
        return CommercialAvailability(
            vendor=vendor, found=(), license_configured=(), whitelisted_keys=(),
            failure=ProbeFailure.UNSUPPORTED,
            detail=f"未登记的商业品牌: {vendor}（可用: {sorted(COMMERCIAL_PRODUCTS)}）",
        )
    environ = os.environ if env is None else env
    whitelist = whitelisted_executables() if allowed is None else dict(allowed)

    found = tuple(
        (name, resolved) for name in product.binaries
        if (resolved := finder(name))
    )
    keys = tuple(
        whitelist[name] for name, _ in found if name in whitelist
    )
    licensed = tuple(
        name for name in product.license_envs if (environ.get(name) or "").strip()
    )
    if not found:
        return CommercialAvailability(
            vendor=vendor, found=(), license_configured=(), whitelisted_keys=(),
            failure=ProbeFailure.NOT_INSTALLED,
            detail=(
                f"{product.display} 可执行文件不在 PATH 上（查找: "
                f"{'、'.join(product.binaries)}）；需要厂商安装与许可证"
            ),
        )
    if not keys:
        return CommercialAvailability(
            vendor=vendor, found=found, license_configured=licensed, whitelisted_keys=(),
            failure=ProbeFailure.UNSUPPORTED,
            detail=(
                f"{product.display} 已安装但命令未进执行白名单（"
                f"{'、'.join(name for name, _ in found)}）；"
                "扩展白名单需要显式决策，本模块不自行登记"
            ),
        )
    if not licensed:
        return CommercialAvailability(
            vendor=vendor, found=found, license_configured=(), whitelisted_keys=keys,
            failure=ProbeFailure.LICENSE_UNAVAILABLE,
            detail=(
                f"{product.display} 已安装且允许执行，但未配置许可环境变量（"
                f"{'、'.join(product.license_envs)} 任一）"
            ),
        )
    return CommercialAvailability(
        vendor=vendor, found=found, license_configured=licensed, whitelisted_keys=keys,
        failure=None,
        detail=(
            f"{product.display}：已安装、命令已进白名单、许可环境已配置；"
            "未执行任何进程，版本与能力仍需 discovery 印证"
        ),
    )


def probe_commercial_provider(
    vendor: str,
    *,
    env: Mapping[str, str] | None = None,
    finder: Callable[[str], str | None] = shutil.which,
    allowed: Mapping[str, str] | None = None,
    observed_versions: Mapping[str, str] | None = None,
) -> ProbeFindings:
    """把本地三层检查写成 :class:`ProbeFindings`；版本必须来自真实观测。"""

    product = COMMERCIAL_PRODUCTS.get(vendor)
    availability = commercial_availability(
        vendor, env=env, finder=finder, allowed=allowed
    )
    if product is None or availability.failure is not None:
        failure = availability.failure or ProbeFailure.UNSUPPORTED
        return ProbeFindings(
            reachable=failure is not ProbeFailure.NOT_INSTALLED,
            protocol_ok=failure in {ProbeFailure.LICENSE_UNAVAILABLE},
            auth_ok=False, tools=(), failure=failure,
            detail=availability.detail, transport=LOCAL_TRANSPORT,
        )
    versions = {str(key): str(value).strip() for key, value in (observed_versions or {}).items()}
    tools = tuple(
        DiscoveredTool(
            name=name, version=versions[name], adapter=product.adapter,
            parser=product.parser, stages=product.stages,
            native_report=product.native_report, license_state=LicenseState.AVAILABLE,
        )
        for name in sorted(versions)
        if name in set(product.discovery_names) and versions[name]
    )
    if not tools:
        # 三层都成立也没有被观测到的版本：给不出版本就不给能力（不猜）。
        expected = "、".join(product.discovery_names)
        return ProbeFindings(
            reachable=True, protocol_ok=True, auth_ok=True,
            license=LicenseState.AVAILABLE, observed_vendor=vendor, tools=(),
            failure=ProbeFailure.UNSUPPORTED,
            detail=f"{availability.detail}；未收到 {expected} 的真实版本，不予登记能力",
            transport=LOCAL_TRANSPORT,
        )
    return ProbeFindings(
        reachable=True, protocol_ok=True, auth_ok=True,
        license=LicenseState.AVAILABLE, observed_vendor=vendor, tools=tools,
        detail=availability.detail, transport=LOCAL_TRANSPORT,
    )


class CommercialBridgeAdapter(McpBridgeAdapter):
    """VCS/Xcelium/Questa 共用一座桥与七个动作，只是 discovery 期望不同。

    与通用桥的唯一差别：discovery 报回来的品牌必须与登记的候选品牌一致，且工具
    名必须落在该产品的期望清单里。对不上就降级为"没有可用工具"，绝不把别家的
    工具登记成本品牌的能力。
    """

    def __init__(
        self,
        gateway: ProtocolGateway,
        transport: Transport,
        vendor: str,
        *,
        secret_ref: str | None = None,
        call_id_factory: Callable[[], str] | None = None,
        transport_label: Literal["http", "mcp", "scripted"] | None = None,
    ) -> None:
        if vendor not in COMMERCIAL_PRODUCTS:
            raise ValueError(f"未登记的商业品牌: {vendor}")
        super().__init__(
            gateway, transport, secret_ref=secret_ref,
            call_id_factory=call_id_factory, transport_label=transport_label,
        )
        self.vendor = vendor
        self.product = COMMERCIAL_PRODUCTS[vendor]

    def discover(self, ctx: ProviderContext) -> DiscoverResult:
        outcome = super().discover(ctx)
        if outcome.status is not AdapterStatus.OK:
            return outcome
        mismatch = self._vendor_mismatch(outcome.findings)
        if mismatch is None:
            return outcome
        logger.info(
            "commercial discovery rejected",
            extra={"run_id": ctx.provider_version_id, "provider_id": ctx.provider_id,
                   "vendor": self.vendor, "reason": mismatch},
        )
        findings = ProbeFindings(
            reachable=True, protocol_ok=True, auth_ok=True,
            license=outcome.findings.license, tools=(),
            failure=ProbeFailure.PROTOCOL_MISMATCH, detail=mismatch,
            transport=outcome.findings.transport,
        )
        return DiscoverResult(status=AdapterStatus.UNSUPPORTED, findings=findings,
                              detail=mismatch)

    def _vendor_mismatch(self, findings: ProbeFindings) -> str | None:
        """品牌或工具名对不上时给出原因；一致则返回 ``None``。"""

        observed = (findings.observed_vendor or "").strip().lower()
        if observed and observed != self.vendor:
            return (
                f"discovery 报回的品牌是 {observed}，与登记的 {self.vendor} 不一致，"
                "不予登记能力"
            )
        if not observed:
            return f"discovery 未回显 {self.product.display} 的品牌身份"
        expected = set(self.product.discovery_names)
        if not any(tool.name in expected for tool in findings.tools):
            return (
                f"discovery 未发现 {self.vendor} 的入口命令"
                f"（期望 {'、'.join(sorted(expected))} 之一）"
            )
        return None


class VcsAdapter(CommercialBridgeAdapter):
    """Synopsys VCS：固定品牌及 Cocotb 原生证据契约。"""

    def __init__(self, gateway: ProtocolGateway, transport: Transport,
                 *, secret_ref: str | None = None,
                 transport_label: Literal["http", "mcp", "scripted"] | None = None) -> None:
        super().__init__(gateway, transport, "vcs", secret_ref=secret_ref,
                         transport_label=transport_label)


class XceliumAdapter(CommercialBridgeAdapter):
    """Cadence Xcelium：固定 xrun/irun 品牌探测。"""

    def __init__(self, gateway: ProtocolGateway, transport: Transport,
                 *, secret_ref: str | None = None,
                 transport_label: Literal["http", "mcp", "scripted"] | None = None) -> None:
        super().__init__(gateway, transport, "xcelium", secret_ref=secret_ref,
                         transport_label=transport_label)


class QuestaAdapter(CommercialBridgeAdapter):
    """Siemens Questa：固定 vsim/vlog 品牌探测。"""

    def __init__(self, gateway: ProtocolGateway, transport: Transport,
                 *, secret_ref: str | None = None,
                 transport_label: Literal["http", "mcp", "scripted"] | None = None) -> None:
        super().__init__(gateway, transport, "questa", secret_ref=secret_ref,
                         transport_label=transport_label)


COMMERCIAL_ADAPTERS = {"vcs": VcsAdapter, "xcelium": XceliumAdapter, "questa": QuestaAdapter}


class OpenroadAdapter(McpBridgeAdapter):
    """OpenROAD：开源后端工具，不走商业许可模型。

    与商业 Adapter 的区别：不做品牌核对、不检查许可环境变量。
    discovery 回显的工具直接透传，只要桥可达即可。
    """

    def __init__(self, gateway: ProtocolGateway, transport: Transport,
                 *, secret_ref: str | None = None,
                 transport_label: Literal["http", "mcp", "scripted"] | None = None) -> None:
        super().__init__(
            gateway, transport, secret_ref=secret_ref, transport_label=transport_label or "http",
        )


#: 开源工具不走商业许可模型，但复用同一套桥调用契约。
OPEN_SOURCE_ADAPTERS: dict[str, type[McpBridgeAdapter]] = {"openroad": OpenroadAdapter}

#: 合并查找：provider factory 按 vendor 取适配器，商业与开源分别登记。
ALL_VENDOR_ADAPTERS: dict[str, type[McpBridgeAdapter]] = {
    **COMMERCIAL_ADAPTERS, **OPEN_SOURCE_ADAPTERS,
}


__all__ = [
    "ALL_VENDOR_ADAPTERS",
    "COMMERCIAL_ADAPTERS",
    "OPEN_SOURCE_ADAPTERS",
    "OpenroadAdapter",
    "QuestaAdapter",
    "VcsAdapter",
    "XceliumAdapter",
    "COMMERCIAL_PRODUCTS",
    "COMMERCIAL_VENDORS",
    "CommercialAvailability",
    "CommercialBridgeAdapter",
    "CommercialProduct",
    "LOCAL_TRANSPORT",
    "commercial_availability",
    "probe_commercial_provider",
    "whitelisted_executables",
]
