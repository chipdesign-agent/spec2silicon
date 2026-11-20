"""EDA 适配器。所有 EDA 交互都收敛在本包内（AGENTS.md 架构约束）。"""

from app.tools.eda.base import EDAAdapter
from app.tools.eda.cocotb_runner import CocotbRunner, SimulationRun, SimulationRunner
from app.tools.eda.registry import VersionProbeAdapter, default_adapters, probe_environment
from app.tools.eda.results_xml import parse_failed_testcases, parse_results_xml
from app.tools.eda.verilator import COCOTB_MIN_VERILATOR, LINT_FLAGS, VerilatorAdapter

__all__ = [
    "COCOTB_MIN_VERILATOR",
    "LINT_FLAGS",
    "CocotbRunner",
    "EDAAdapter",
    "SimulationRun",
    "SimulationRunner",
    "VerilatorAdapter",
    "VersionProbeAdapter",
    "default_adapters",
    "parse_failed_testcases",
    "parse_results_xml",
    "probe_environment",
]