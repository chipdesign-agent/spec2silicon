"""工作流依赖容器。

图节点只依赖这里的抽象（``RTLDesigner`` / ``Linter`` / ``SimulationRunner`` / ``DebugPolicy``），
因此单元测试可以注入假实现，而生产路径注入真实的 Verilator + cocotb + Artifact Store。

红线 5：节点永远拿不到"任意命令"能力，仿真/检查只能经由这些已封装的入口。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.agent.debug_policy import DebugPolicy, InspectOnlyPolicy
from app.agent.designers import RTLDesigner
from app.agent.llm import StructuredLLM
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import SimulationRunner
from app.tools.eda.verilator import Linter

DEFAULT_EXPECTED_TESTS = 7
DEFAULT_SEED = 20261112
#: 默认可见测试台（相对 example_dir）；改这个值即"换了测试台"，仿真器会切 TEST_MODULE/VERIF_DIR
DEFAULT_TESTBENCH_RELPATH = "verification/fifo_test.py"
#: golden 参考 RTL（相对 example_dir）：只用于 Debug 前置归因的对照运行，永不送进模型
DEFAULT_GOLDEN_RTL_RELPATH = "rtl/fifo.sv"


@dataclass(frozen=True)
class WorkflowDeps:
    """一次工作流运行所需的全部外部依赖。"""

    store: ArtifactStore
    example_dir: Path
    designer: RTLDesigner
    linter: Linter
    runner: SimulationRunner
    debug_policy: DebugPolicy = InspectOnlyPolicy()
    spec_path: Path | None = None
    llm: StructuredLLM | None = None
    llm_label: str = ""
    """本次模型调用的来源标签（live/record/replay + 录制目录），由 CLI 从 provenance 填入。

    只用于 history / 报告的可审计标注：回放结果与实时推理必须在文字上就能区分。
    """
    testbench_relpath: str = DEFAULT_TESTBENCH_RELPATH
    golden_rtl_relpath: str = DEFAULT_GOLDEN_RTL_RELPATH
    gate_non_rtl_failures: bool = False
    """Debug 前置归因闸门（Phase 5.5）：开启后先用 golden RTL + 同一测试台做一次对照运行，

    若对照也失败（TESTBENCH）或仿真根本没产出结果（ENVIRONMENT），就**不调用模型、不改 RTL**，
    直接 give_up。默认关闭，因为每次失败要额外跑一次仿真；bench 对负例开启，
    用于证明"测试期望写错时系统不会把正确的 RTL 改坏"。
    """
    reference_model_path: Path | None = None
    expected_tests: int = DEFAULT_EXPECTED_TESTS
    seed: int = DEFAULT_SEED
    timeout_s: float = 1800.0
    max_retries: int = 2
    waves: bool = False
    """是否在仿真时抓波形（Verilator ``WAVES=1``）。开启后拿不到波形即报错。"""
    clarify: bool = False
    """是否在 spec 之后中断等待人工确认（需配 checkpointer，否则无法持久化中断点）。"""

    def __post_init__(self) -> None:
        if self.expected_tests < 1:
            raise ValueError("expected_tests 至少为 1")
        if self.max_retries < 0:
            raise ValueError("max_retries 不能为负数")
        if self.spec_path is None and self.llm is None:
            raise ValueError("必须提供 spec_path 或 llm 之一（否则无法得到 Specification）")

    @property
    def testbench_path(self) -> Path:
        return self.example_dir / self.testbench_relpath