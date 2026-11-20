"""lshift_reg 可见测试（CirFix 适配，Phase E1）。

语义：同步高有效 load、低有效复位（rstn）；rstn=0 清 0；rstn=1 且 load_en=1 装入
load_val；否则每拍左移一位，最高位回流到最低位（8 位循环左移）。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

CLK_PERIOD_NS = 10
SETTLE_NS = 1
EXPECTED_TEST_COUNT = 5


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _cycle(dut, *, rstn: int = 1, load_en: int = 0, load_val: int = 0) -> int:
    dut.rstn.value = rstn
    dut.load_en.value = load_en
    dut.load_val.value = load_val & 0xFF
    await RisingEdge(dut.clk)
    await Timer(SETTLE_NS, unit="ns")
    return int(dut.op.value)


@cocotb.test()
async def test_reset_clears_output(dut):
    """rstn=0 时输出清 0，且复位优先于 load。"""
    await _start_clock(dut)
    got = await _cycle(dut, rstn=0)
    assert got == 0, f"复位后期望 0，实际 {got:#x}"
    got = await _cycle(dut, rstn=1, load_en=1, load_val=0x5A)
    assert got == 0x5A, f"load_en=1 时期望装入 0x5A，实际 {got:#x}"
    got = await _cycle(dut, rstn=0, load_en=1, load_val=0xFF)
    assert got == 0, f"复位优先于 load，期望 0，实际 {got:#x}"


@cocotb.test()
async def test_load_value(dut):
    """load_en=1 时输出等于 load_val（而非移位）。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0)
    for value in (0x00, 0xFF, 0x81, 0x3C):
        got = await _cycle(dut, rstn=1, load_en=1, load_val=value)
        assert got == value, f"装入 {value:#x} 时期望 {value:#x}，实际 {got:#x}"


@cocotb.test()
async def test_msb_wraps_to_lsb(dut):
    """最高位溢出后回到最低位（循环移位，不是简单左移）。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0)
    await _cycle(dut, rstn=1, load_en=1, load_val=0x81)
    got = await _cycle(dut, rstn=1, load_en=0)
    assert got == 0x03, f"0x81 左移一拍期望 0x03，实际 {got:#x}"


@cocotb.test()
async def test_shift_sequence(dut):
    """连续 8 拍移位，逐拍比对期望值，第 8 拍回到原值。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0)
    await _cycle(dut, rstn=1, load_en=1, load_val=0x0F)
    expected = [0x1E, 0x3C, 0x78, 0xF0, 0xE1, 0xC3, 0x87, 0x0F]
    for index, want in enumerate(expected):
        got = await _cycle(dut, rstn=1, load_en=0)
        assert got == want, f"第 {index + 1} 次移位期望 {want:#x}，实际 {got:#x}"


@cocotb.test()
async def test_load_val_ignored_while_shifting(dut):
    """load_en=0 时改变 load_val 不得影响输出。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0)
    await _cycle(dut, rstn=1, load_en=1, load_val=0x12)
    got = await _cycle(dut, rstn=1, load_en=0, load_val=0xFF)
    assert got == 0x24, f"load_en=0 应按 0x12 移位得 0x24，实际 {got:#x}"
    got = await _cycle(dut, rstn=1, load_en=0, load_val=0x00)
    assert got == 0x48, f"load_en=0 应按 0x24 移位得 0x48，实际 {got:#x}"
