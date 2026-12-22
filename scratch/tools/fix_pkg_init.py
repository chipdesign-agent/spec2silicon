#!/usr/bin/env python3
"""修正 BFS 漏判：包 __init__.py 在任意子模块被导入时必然执行。

规则：若岛 X 是包 init（app/foo/__init__.py），且存在任一**可达**模块形如 app.foo.bar，
      则 X 实际会被执行 -> 从"死代码"降级为"随包执行"，不得计入可删。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")

ISLANDS = [
    "app.agent", "app.agent.import_guard", "app.agent.input_view", "app.agent.v2",
    "app.api", "app.api.v2", "app.api.v2.store", "app.api.v3",
    "app.canvas", "app.design", "app.design.intake", "app.events",
    "app.k8s", "app.k8s.job_controller", "app.k8s.runtime_adapter",
    "app.models", "app.models.reference.apb_model",
    "app.models.reference.async_fifo_model", "app.models.reference.axi_lite_model",
    "app.models.reference.fifo_model", "app.models.reference.spi_model",
    "app.models.reference.uart_model", "app.models.run_projection",
    "app.observability", "app.persistence.execution_infra_store", "app.protocols",
    "app.registry", "app.runtime", "app.runtime.run_query",
    "app.sandbox", "app.sandbox.cleanup", "app.sandbox.instance", "app.sandbox.leases",
    "app.sandbox.lifecycle", "app.sandbox.orchestrating_executor",
    "app.sandbox.orchestrator", "app.sandbox.recovery", "app.sandbox.runtime_adapter",
    "app.scheduling", "app.security.bootstrap", "app.settings", "app.state",
    "app.storage", "app.tools", "app.tools.eda.asic_impl", "app.tools.eda.cli",
    "app.tools.eda.execution_provider", "app.tools.eda.formal_environment",
    "app.tools.eda.fpga_impl", "app.tools.eda.managed_provider",
    "app.tools.eda.synthesis_commercial", "app.tools.eda.synthesis_profiles",
    "app.tools.eda.tool_adapter", "app.tools.eda.waveform",
    "app.verification.drivers", "app.verification.execution_models",
    "app.verification.execution_service", "app.verification.execution_store",
    "app.verification.packages.apb_cases", "app.verification.packages.apb_model",
    "app.verification.packages.async_fifo_cases", "app.verification.packages.async_fifo_model",
    "app.verification.packages.axi_lite_cases", "app.verification.packages.axi_lite_model",
    "app.verification.packages.collector", "app.verification.packages.drivers",
    "app.verification.packages.fifo_cases", "app.verification.packages.fifo_model",
    "app.verification.packages.spi_cases", "app.verification.packages.spi_model",
    "app.verification.packages.uart_cases", "app.verification.packages.uart_model",
    "app.verification.serial_drivers", "app.workflow", "app.workflow.unified",
]


def all_app_modules() -> set[str]:
    listing = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "app/*.py"],
        check=True, capture_output=True, text=True,
    ).stdout.split()
    mods = set()
    for rel in listing:
        if rel.endswith("/__init__.py"):
            mods.add(rel[:-len("/__init__.py")].replace("/", "."))
        else:
            mods.add(rel[:-3].replace("/", "."))
    return mods


def is_pkg_init(mod: str) -> bool:
    return (REPO / mod.replace(".", "/") / "__init__.py").exists()


def main() -> None:
    islands = set(ISLANDS)
    allmods = all_app_modules()
    reachable = allmods - islands

    print(f"app 模块总数(含 init) = {len(allmods)}；报告岛 = {len(islands)}")
    print()
    print("=== A. 包 init 但全子树无任何可达模块（真的不会执行） ===")
    truly_cold_pkg = []
    for m in sorted(islands):
        if not is_pkg_init(m):
            continue
        kids = [r for r in reachable if r.startswith(m + ".")]
        if not kids:
            n = len([x for x in allmods if x.startswith(m + ".")])
            truly_cold_pkg.append((m, n))
            print(f"  {m:<32} 子树模块数(不含自身)={n}")
    print()
    print("=== B. 包 init 但子树有可达模块（=被误判，实际执行） ===")
    fixed = []
    for m in sorted(islands):
        if not is_pkg_init(m):
            continue
        kids = sorted(r for r in reachable if r.startswith(m + "."))
        if kids:
            fixed.append(m)
            print(f"  {m:<28} 由 {len(kids)} 个可达子模块带动，例: {kids[:3]}")
    print()
    print("=== C. 非 init 的模块岛，且不在任何 cocotb/文档/配置隐性引用里 ===")
    hidden = {
        "app.agent.import_guard", "app.agent.input_view",
        "app.models.reference.fifo_model", "app.models.reference.uart_model",
        "app.verification.drivers", "app.verification.serial_drivers",
        "app.verification.packages.apb_cases", "app.verification.packages.async_fifo_cases",
        "app.verification.packages.axi_lite_cases", "app.verification.packages.fifo_cases",
        "app.verification.packages.spi_cases", "app.verification.packages.uart_cases",
        "app.verification.packages.fifo_model", "app.verification.packages.uart_model",
    }
    noninit = [m for m in sorted(islands) if not is_pkg_init(m)]
    for m in noninit:
        tag = "HIDDEN-PATH" if m in hidden else ""
        print(f"  {m:<42} {tag}")
    print()
    print(f"汇总: init 误判 {len(fixed)} 个；hidden-path 非 init {len([m for m in noninit if m in hidden])} 个")


if __name__ == "__main__":
    main()
