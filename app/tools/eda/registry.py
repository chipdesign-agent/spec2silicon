"""EDA 工具注册表与整机环境探测。

探测结果是"这个环境能做什么"的唯一来源，直接对应 `COMPAT.md` 的表格；
任何一项拿不到真实输出，就必须保留 ``NOT_INSTALLED`` / ``UNSUPPORTED``，不允许推测。
"""

from __future__ import annotations

import platform
import socket
from collections.abc import Iterable

from app.models.results import EnvironmentReport
from app.runtime.process import ProcessExecutor
from app.tools.eda.base import EDAAdapter
from app.tools.eda.verilator import VerilatorAdapter


class VersionProbeAdapter(EDAAdapter):
    """只做版本探测的通用适配器（Phase 8/9/12 的执行能力由各自 Phase 补齐）。"""

    def __init__(
        self,
        tool: str,
        version_command: str,
        executor: ProcessExecutor,
        *,
        description: str = "",
    ) -> None:
        self.tool = tool
        self.version_command = version_command
        self._description = description or f"探测 {tool} 是否可用"
        super().__init__(executor)

    def describe(self) -> str:
        return self._description


def default_adapters(executor: ProcessExecutor) -> list[EDAAdapter]:
    """Phase 1 关注的全部工具。新增工具必须同时加入命令行白名单。"""
    return [
        VerilatorAdapter(executor),
        VersionProbeAdapter("make", "make.version", executor),
        VersionProbeAdapter(
            "yosys", "yosys.version", executor, description="综合与形式前端（Phase 9/12）"
        ),
        VersionProbeAdapter(
            "sby", "sby.version", executor, description="SymbiYosys 形式验证（Phase 9）"
        ),
        VersionProbeAdapter(
            "openroad", "openroad.version", executor, description="开源后端（Phase 12，演示级）"
        ),
        VersionProbeAdapter("docker", "docker.info", executor, description="容器隔离（Phase 6）"),
        # 商业综合器探测（只探测，不授予执行能力）
        VersionProbeAdapter(
            "dc", "dc.version", executor, description="Design Compiler ASIC 综合（商业，需许可证）"
        ),
        VersionProbeAdapter(
            "genus", "genus.version", executor, description="Cadence Genus ASIC 综合（商业，需许可证）"
        ),
        VersionProbeAdapter(
            "vivado", "vivado.version", executor, description="Xilinx Vivado FPGA 综合（商业，需许可证）"
        ),
    ]


def default_synthesis_adapters(executor: ProcessExecutor) -> list[EDAAdapter]:
    """综合专用适配器列表（开源 + 商业探测）。"""
    from app.tools.eda.yosys import YosysSynthesisAdapter

    return [
        YosysSynthesisAdapter(executor),
        # 商业综合器只做版本探测，实际执行走 MCP 桥
        VersionProbeAdapter("dc", "dc.version", executor, description="Design Compiler (ASIC)"),
        VersionProbeAdapter("genus", "genus.version", executor, description="Genus (ASIC)"),
        VersionProbeAdapter("vivado", "vivado.version", executor, description="Vivado (FPGA)"),
    ]


def probe_environment(
    executor: ProcessExecutor,
    *,
    adapters: Iterable[EDAAdapter] | None = None,
    host: str | None = None,
) -> EnvironmentReport:
    """逐个探测并汇总。任一工具异常不会中断其余探测。"""
    selected = list(adapters) if adapters is not None else default_adapters(executor)
    probes = [adapter.probe() for adapter in selected]
    return EnvironmentReport(
        host=host or socket.gethostname(),
        platform=platform.platform(),
        probes=probes,
    )
