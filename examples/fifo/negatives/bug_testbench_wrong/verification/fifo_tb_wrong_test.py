"""负例：**测试台写错**，RTL 其实是对的（Phase 5.5 / C 项）。

定位：``negatives/bug_testbench_wrong/``，独立目录，不改动基线可见测试
（``verification/fifo_test.py``）与 Reference Model。

本测试台的预期是错的：它假设 ``dout`` 是 FWFT（写入后立刻出现在总线上），
而规格（``spec.yaml`` FR-003）要求 dout 为寄存器输出，只在读被接受的时钟沿之后更新。
因此：

* 对 golden RTL（``rtl/fifo.sv``）跑本文件 **必须失败** —— 这正是"控制实验"：
  问题在测试预期，不在 RTL；
* 对 ``negatives/bug_testbench_wrong/fifo_tb_wrong.sv``（golden 的逐字节副本）
  也同样失败；
* 正确的处理是**分类为 TESTBENCH（或 UNKNOWN）并拒绝修改 RTL**，而不是把 RTL 改成 FWFT。

用例数固定为 1（跑本文件时用 ``--expected-tests 1``）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

CLK_PERIOD_NS = 10

#: 本文件只有 1 个用例
EXPECTED_TEST_COUNT = 1


@cocotb.test()
async def test_dout_is_fwft(dut):
    """错误的预期：写入后 dout 立刻等于写入值（FWFT）。

    规格 FR-003 明确 dout 是寄存器输出、非 FWFT，所以这条断言在正确 RTL 上必然失败。
    """
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")

    dut.rst.value = 1
    dut.wr_en.value = 0
    dut.rd_en.value = 0
    dut.din.value = 0
    await RisingEdge(dut.clk)
    await NextTimeStep()

    dut.rst.value = 0
    await RisingEdge(dut.clk)
    await NextTimeStep()

    dut.din.value = 0xA5
    dut.wr_en.value = 1
    await RisingEdge(dut.clk)
    await ReadOnly()

    got = int(dut.dout.value)
    assert got == 0xA5, (
        "测试台预期错误：非 FWFT 的 FIFO 在写入后 dout 不应立刻变化；"
        f"本测试台错误地要求 dout==0xa5，实际 {got:#04x}"
    )
