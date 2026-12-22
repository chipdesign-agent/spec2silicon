#!/usr/bin/env python3
"""Phase 2 Stage A：按簇归并死码岛并求和，输出分级底稿（避免手算）。"""

from __future__ import annotations

LINES = {
    "app.api.v2.store": 24, "app.design.intake": 115,
    "app.k8s": 424, "app.k8s.job_controller": 483, "app.k8s.runtime_adapter": 111,
    "app.models.reference.apb_model": 29, "app.models.reference.async_fifo_model": 41,
    "app.models.reference.axi_lite_model": 49, "app.models.reference.fifo_model": 119,
    "app.models.reference.spi_model": 44, "app.models.reference.uart_model": 38,
    "app.models.run_projection": 147,
    "app.persistence.execution_infra_store": 448, "app.runtime.run_query": 654,
    "app.sandbox.cleanup": 197, "app.sandbox.instance": 249, "app.sandbox.leases": 443,
    "app.sandbox.lifecycle": 329, "app.sandbox.orchestrating_executor": 123,
    "app.sandbox.orchestrator": 346, "app.sandbox.runtime_adapter": 402,
    "app.security.bootstrap": 147,
    "app.tools.eda.asic_impl": 120, "app.tools.eda.cli": 172,
    "app.tools.eda.execution_provider": 466, "app.tools.eda.formal_environment": 62,
    "app.tools.eda.fpga_impl": 142, "app.tools.eda.managed_provider": 242,
    "app.tools.eda.synthesis_commercial": 327, "app.tools.eda.synthesis_profiles": 92,
    "app.tools.eda.tool_adapter": 357, "app.tools.eda.waveform": 28,
    "app.verification.drivers": 160, "app.verification.execution_models": 517,
    "app.verification.execution_service": 864, "app.verification.execution_store": 956,
    "app.verification.packages.apb_cases": 111, "app.verification.packages.apb_model": 36,
    "app.verification.packages.async_fifo_cases": 188,
    "app.verification.packages.async_fifo_model": 59,
    "app.verification.packages.axi_lite_cases": 156,
    "app.verification.packages.axi_lite_model": 53,
    "app.verification.packages.collector": 114, "app.verification.packages.drivers": 148,
    "app.verification.packages.fifo_cases": 101, "app.verification.packages.fifo_model": 33,
    "app.verification.packages.spi_cases": 107, "app.verification.packages.spi_model": 43,
    "app.verification.packages.uart_cases": 132, "app.verification.packages.uart_model": 76,
    "app.verification.serial_drivers": 83,
    "app.agent.import_guard": 161, "app.agent.input_view": 141,
}

CLUSTERS: dict[str, list[str]] = {
    "K1 未接线的编排式 Sandbox（第二代设计）": [
        "app.sandbox.orchestrating_executor", "app.sandbox.orchestrator",
        "app.sandbox.cleanup", "app.sandbox.leases",
        "app.sandbox.lifecycle", "app.sandbox.instance",
    ],
    "K2 k8s 第二执行后端": [
        "app.k8s", "app.k8s.job_controller", "app.k8s.runtime_adapter",
        "app.sandbox.runtime_adapter",
    ],
    "K3 Provider 抽象层（未接线）": [
        "app.tools.eda.managed_provider", "app.tools.eda.execution_provider",
    ],
    "K4 远程执行子系统（表活/码死）": [
        "app.verification.execution_models", "app.verification.execution_service",
        "app.verification.execution_store",
    ],
    "K5 未接线的租约持久层（表活/码死）": [
        "app.persistence.execution_infra_store",
    ],
    "K6 Run 投影/查询栈（v3 未使用）": [
        "app.runtime.run_query", "app.models.run_projection",
    ],
    "K7 零散无导入方": [
        "app.api.v2.store", "app.design.intake", "app.tools.eda.cli",
        "app.tools.eda.waveform", "app.tools.eda.formal_environment",
        "app.security.bootstrap",
    ],
    "K8 EDA 工具适配层（仅测试用）": [
        "app.tools.eda.tool_adapter", "app.tools.eda.synthesis_commercial",
        "app.tools.eda.synthesis_profiles", "app.tools.eda.asic_impl",
        "app.tools.eda.fpga_impl",
    ],
    "X1 Golden 参考模型（cocotb 容器内加载，勿动）": [
        "app.models.reference.apb_model", "app.models.reference.async_fifo_model",
        "app.models.reference.axi_lite_model", "app.models.reference.fifo_model",
        "app.models.reference.spi_model", "app.models.reference.uart_model",
        "app.verification.packages.apb_model", "app.verification.packages.async_fifo_model",
        "app.verification.packages.axi_lite_model", "app.verification.packages.fifo_model",
        "app.verification.packages.spi_model", "app.verification.packages.uart_model",
    ],
    "X2 cocotb 测试夹具/驱动（勿动）": [
        "app.verification.packages.apb_cases", "app.verification.packages.async_fifo_cases",
        "app.verification.packages.axi_lite_cases", "app.verification.packages.fifo_cases",
        "app.verification.packages.spi_cases", "app.verification.packages.uart_cases",
        "app.verification.packages.collector", "app.verification.packages.drivers",
        "app.verification.drivers", "app.verification.serial_drivers",
    ],
    "X3 Agent 辅助（需复核）": [
        "app.agent.import_guard", "app.agent.input_view",
    ],
}

assigned = {m for v in CLUSTERS.values() for m in v}
missing = set(LINES) - assigned
extra = assigned - set(LINES)
print(f"清单模块数 = {len(LINES)}；已归并 = {len(assigned)}")
if missing:
    print("!! 未归并:", sorted(missing))
if extra:
    print("!! 归并了不存在的模块:", sorted(extra))
print()

tot = 0
for name, mods in CLUSTERS.items():
    s = sum(LINES[m] for m in mods if m in LINES)
    tot += s
    print(f"{name:<42} {len(mods):>2} 模块  {s:>6} 行")
print(f"{'合计':<42} {sum(len(v) for v in CLUSTERS.values()):>2} 模块  {tot:>6} 行")
print()
keep = sum(sum(LINES[m] for m in v) for k, v in CLUSTERS.items() if k.startswith("X"))
cand = tot - keep
print(f"排除项（X* 不得删/需复核）= {keep} 行")
print(f"候选清理池（K1-K8）        = {cand} 行")
print(f"其中 K1-K7（有簇外零引用证据）= "
      f"{sum(sum(LINES[m] for m in v) for k, v in CLUSTERS.items() if k.startswith('K') and not k.startswith('K8'))} 行")
