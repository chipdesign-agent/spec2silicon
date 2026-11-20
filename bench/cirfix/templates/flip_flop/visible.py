"""tff 可见测试（CirFix 适配，Phase E1）。

语义：clk 上升沿、rstn 低有效同步复位；rstn=1 时 t=1 翻转、t=0 保持。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

CLK_PERIOD_NS = 10
SETTLE_NS = 1
EXPECTED_TEST_COUNT = 4


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _cycle(dut, *, rstn: int, t: int) -> int:
    dut.rstn.value = rstn
    dut.t.value = t
    await RisingEdge(dut.clk)
    await Timer(SETTLE_NS, unit="ns")
    return int(dut.q.value)


@cocotb.test()
async def test_reset_clears_output(dut):
    """rstn=0 期间 q 必须为 0，即使 t=1。"""
    await _start_clock(dut)
    for index in range(3):
        got = await _cycle(dut, rstn=0, t=1)
        assert got == 0, f"复位第 {index} 拍 q 期望 0，实际 {got}"


@cocotb.test()
async def test_toggles_when_t_high(dut):
    """t=1 时每拍翻转。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0, t=0)
    for expected in (1, 0, 1, 0):
        got = await _cycle(dut, rstn=1, t=1)
        assert got == expected, f"翻转期望 {expected}，实际 {got}"


@cocotb.test()
async def test_holds_when_t_low(dut):
    """t=0 时 q 保持。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0, t=0)
    await _cycle(dut, rstn=1, t=1)
    for index in range(4):
        got = await _cycle(dut, rstn=1, t=0)
        assert got == 1, f"保持第 {index} 拍 q 期望 1，实际 {got}"


@cocotb.test()
async def test_toggle_then_hold(dut):
    """交替 t 时只有 t=1 的拍改变状态。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0, t=0)
    plan = [(1, 1), (0, 1), (1, 0), (0, 0), (1, 1)]
    for t, want in plan:
        got = await _cycle(dut, rstn=1, t=t)
        assert got == want, f"t={t} 时期望 q={want}，实际 {got}"
