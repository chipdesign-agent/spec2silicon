"""shiftreg 可见测试集（6 个用例）。

证据规则（AGENTS.md 红线 1）：本文件不产生任何 "PASS" 字样；通过与否只由
cocotb 生成的 ``results.xml`` 计数决定。用例数量固定为 ``EXPECTED_TEST_COUNT``。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

CLK_PERIOD_NS = 10
EXPECTED_TEST_COUNT = 6


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _reset(dut, cycles: int = 2) -> None:
    dut.rst.value = 1
    dut.load.value = 0
    dut.en.value = 0
    dut.din.value = 0
    dut.sin.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _cycle(dut, *, rst: int = 0, load: int = 0, en: int = 0, din: int = 0, sin: int = 0):
    dut.rst.value = rst
    dut.load.value = load
    dut.en.value = en
    dut.din.value = din & 0xFF
    dut.sin.value = sin & 1
    await RisingEdge(dut.clk)
    await ReadOnly()
    sample = {
        "q": int(dut.q.value),
        "msb": int(dut.msb.value),
        "msb_d": int(dut.msb_d.value),
        "all_ones": int(dut.all_ones.value),
        "any_set": int(dut.any_set.value),
    }
    await NextTimeStep()
    return sample


@cocotb.test()
async def test_reset_clears_all(dut):
    """复位优先：rst=1 期间即使 load/en 有效，q 与 msb_d 也必须为 0。"""
    await _start_clock(dut)
    dut.rst.value = 1
    dut.load.value = 1
    dut.en.value = 1
    dut.din.value = 0xFF
    dut.sin.value = 1
    for index in range(3):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.q.value) == 0, f"复位第 {index} 拍 q 应为 0"
        assert int(dut.msb_d.value) == 0, f"复位第 {index} 拍 msb_d 应为 0"
        assert int(dut.all_ones.value) == 0 and int(dut.any_set.value) == 0
        await NextTimeStep()


@cocotb.test()
async def test_parallel_load(dut):
    """load=1 时并行装入 din，msb 取第 7 位。"""
    await _start_clock(dut)
    await _reset(dut)

    sample = await _cycle(dut, load=1, din=0xA5)
    assert sample["q"] == 0xA5, f"load 后 q 期望 0xA5，实际 {sample['q']:#04x}"
    assert sample["msb"] == 1
    assert sample["all_ones"] == 0
    assert sample["any_set"] == 1


@cocotb.test()
async def test_shift_left_serial_in(dut):
    """en=1 时左移一位，sin 从低位进入。"""
    await _start_clock(dut)
    await _reset(dut)
    await _cycle(dut, load=1, din=0x81)

    for want in (0x02, 0x04, 0x08):
        sample = await _cycle(dut, en=1, sin=0)
        assert sample["q"] == want, f"左移后 q 期望 {want:#04x}，实际 {sample['q']:#04x}"


@cocotb.test()
async def test_hold_when_disabled(dut):
    """load/en 都无效时 q 保持。"""
    await _start_clock(dut)
    await _reset(dut)
    await _cycle(dut, load=1, din=0x3C)

    for index in range(3):
        sample = await _cycle(dut)
        assert sample["q"] == 0x3C, f"保持第 {index} 拍 q 漂移为 {sample['q']:#04x}"


@cocotb.test()
async def test_flags_track_register(dut):
    """all_ones/any_set/msb 跟随 q 变化。"""
    await _start_clock(dut)
    await _reset(dut)

    sample = await _cycle(dut, load=1, din=0xFF)
    assert sample["all_ones"] == 1, "q=0xFF 时 all_ones 必须为 1"
    assert sample["any_set"] == 1 and sample["msb"] == 1

    for _ in range(8):
        sample = await _cycle(dut, en=1, sin=0)
    assert sample["q"] == 0x00, f"移位 8 次后 q 应为 0，实际 {sample['q']:#04x}"
    assert sample["all_ones"] == 0, "q=0 时 all_ones 必须为 0"
    assert sample["any_set"] == 0, "q=0 时 any_set 必须为 0"
    assert sample["msb"] == 0


@cocotb.test()
async def test_msb_delayed_by_one_cycle(dut):
    """msb_d 严格等于上一拍的 q[7]。"""
    await _start_clock(dut)
    await _reset(dut)

    loaded = await _cycle(dut, load=1, din=0x80)
    assert loaded["q"] == 0x80
    assert loaded["msb_d"] == 0, "装入 0x80 的当拍 msb_d 仍是旧值 0"

    sample = await _cycle(dut, en=1, sin=0)
    assert sample["q"] == 0x00
    assert sample["msb_d"] == 1, "装入 0x80 的下一拍 msb_d 应为 1"

    sample = await _cycle(dut, en=1, sin=0)
    assert sample["msb_d"] == 0, "再下一拍 msb_d 应回到 0"
