"""first_counter 可见测试（CirFix 适配，Phase E1）。

上游 RTL 用 ``#1`` 延时更新寄存器，因此每个时钟沿后要等 2ns 才能采到新值。
语义：同步高有效复位、enable 时 4 位加 1、计到 15 的下一拍拉高 overflow_out（此后保持）。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

CLK_PERIOD_NS = 10
SETTLE_NS = 2
EXPECTED_TEST_COUNT = 5


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _cycle(dut, *, reset: int = 0, enable: int = 0) -> tuple[int, int]:
    dut.reset.value = reset
    dut.enable.value = enable
    await RisingEdge(dut.clk)
    await Timer(SETTLE_NS, unit="ns")
    return int(dut.counter_out.value), int(dut.overflow_out.value)


@cocotb.test()
async def test_reset_clears_state(dut):
    """reset=1 的时钟沿后计数与溢出标志都必须为 0。"""
    await _start_clock(dut)
    for index in range(3):
        count, overflow = await _cycle(dut, reset=1, enable=1)
        assert count == 0, f"复位第 {index} 拍 counter_out 期望 0，实际 {count}"
        assert overflow == 0, f"复位第 {index} 拍 overflow_out 期望 0，实际 {overflow}"


@cocotb.test()
async def test_counts_one_per_cycle(dut):
    """enable=1 每拍加 1。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    for expected in range(1, 6):
        count, _ = await _cycle(dut, enable=1)
        assert count == expected, f"第 {expected} 拍 counter_out 期望 {expected}，实际 {count}"


@cocotb.test()
async def test_holds_when_disabled(dut):
    """enable=0 时计数保持，不允许自行漂移。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    for _ in range(3):
        await _cycle(dut, enable=1)
    count, overflow = await _cycle(dut, enable=0)
    assert count == 3, f"禁用后 counter_out 期望 3，实际 {count}"
    assert overflow == 0, "计数未到 15 时 overflow_out 必须为 0"
    for _ in range(3):
        count, _ = await _cycle(dut, enable=0)
        assert count == 3, f"禁用期间 counter_out 应保持 3，实际 {count}"


@cocotb.test()
async def test_wraps_and_sets_overflow(dut):
    """数到 15 的下一拍回绕到 0，并把 overflow_out 拉高。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    for expected in range(1, 15):
        count, overflow = await _cycle(dut, enable=1)
        assert count == expected, f"counter_out 期望 {expected}，实际 {count}"
        assert overflow == 0, f"计数 {count} 时 overflow_out 应为 0"

    count, overflow = await _cycle(dut, enable=1)
    assert count == 15, f"counter_out 期望 15，实际 {count}"
    assert overflow == 0, "刚到 15 的这一拍 overflow_out 仍应为 0（下一拍才置位）"

    count, overflow = await _cycle(dut, enable=1)
    assert count == 0, f"回绕后 counter_out 期望 0，实际 {count}"
    assert overflow == 1, "回绕拍 overflow_out 必须为 1"


@cocotb.test()
async def test_overflow_sticky_until_reset(dut):
    """overflow_out 一旦置位就保持，只有复位能清掉。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    for _ in range(16):
        _, _overflow = await _cycle(dut, enable=1)
    for index in range(4):
        count, overflow = await _cycle(dut, enable=index % 2)
        assert overflow == 1, f"第 {index} 拍 overflow_out 应保持 1，实际 {overflow}"
        assert count <= 3, f"回绕后 counter_out 应在 0..3，实际 {count}"

    count, overflow = await _cycle(dut, reset=1)
    assert count == 0 and overflow == 0, f"复位后应为 (0,0)，实际 ({count},{overflow})"
