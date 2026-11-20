"""counter 可见测试集（7 个用例）。

证据规则（AGENTS.md 红线 1）：本文件不产生任何 "PASS" 字样；通过与否只由
cocotb 生成的 ``results.xml`` 计数决定。用例数量固定为 ``EXPECTED_TEST_COUNT``。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

CLK_PERIOD_NS = 10
EXPECTED_TEST_COUNT = 7


async def _start_clock(dut) -> None:
    # 注意：cocotb.start_soon() 返回 Task，不能 await（时钟永不结束）
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _apply_reset(dut, cycles: int = 2) -> None:
    dut.rst.value = 1
    dut.en.value = 0
    dut.load.value = 0
    dut.load_val.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _cycle(dut, *, rst: int = 0, en: int = 0, load: int = 0, load_val: int = 0):
    """驱动一拍，并在时钟沿后（ReadOnly）采样四个输出。"""
    dut.rst.value = rst
    dut.en.value = en
    dut.load.value = load
    dut.load_val.value = load_val & 0xFF

    await RisingEdge(dut.clk)
    await ReadOnly()
    sample = {
        "count": int(dut.count.value),
        "prev_count": int(dut.prev_count.value),
        "at_max": int(dut.at_max.value),
        "wrap": int(dut.wrap.value),
    }
    await NextTimeStep()
    return sample


@cocotb.test()
async def test_reset_clears_state(dut):
    """复位优先：rst=1 期间即使 load/en 同时有效，count 与 prev_count 也必须为 0。"""
    await _start_clock(dut)
    dut.rst.value = 1
    dut.en.value = 1
    dut.load.value = 1
    dut.load_val.value = 0x5A

    for index in range(3):
        await RisingEdge(dut.clk)
        await ReadOnly()
        count = int(dut.count.value)
        prev_count = int(dut.prev_count.value)
        assert count == 0, f"复位第 {index} 拍 count 应为 0，实际 {count}"
        assert prev_count == 0, f"复位第 {index} 拍 prev_count 应为 0，实际 {prev_count}"
        assert int(dut.at_max.value) == 0, "复位后 at_max 必须为 0"
        await NextTimeStep()


@cocotb.test()
async def test_increments_when_enabled(dut):
    """en=1 每拍加 1，prev_count 落后 count 一拍。"""
    await _start_clock(dut)
    await _apply_reset(dut)

    previous = 0
    for expected in range(1, 6):
        sample = await _cycle(dut, en=1)
        assert sample["count"] == expected, (
            f"第 {expected} 拍 count 期望 {expected}，实际 {sample['count']}"
        )
        assert sample["prev_count"] == previous, (
            f"第 {expected} 拍 prev_count 期望 {previous}，实际 {sample['prev_count']}"
        )
        previous = expected


@cocotb.test()
async def test_holds_when_disabled(dut):
    """en=0 时 count 保持不变（不自动回绕、不漂移）。"""
    await _start_clock(dut)
    await _apply_reset(dut)
    loaded = await _cycle(dut, load=1, load_val=0x2A)
    assert loaded["count"] == 0x2A

    for index in range(4):
        sample = await _cycle(dut)
        assert sample["count"] == 0x2A, (
            f"禁用第 {index} 拍 count 应保持 0x2A，实际 {sample['count']:#04x}"
        )


@cocotb.test()
async def test_load_overrides_increment(dut):
    """load 优先于 en：同拍给 en=1 也必须装入 load_val。"""
    await _start_clock(dut)
    await _apply_reset(dut)

    sample = await _cycle(dut, en=1, load=1, load_val=0x42)
    assert sample["count"] == 0x42, f"load 后 count 期望 0x42，实际 {sample['count']:#04x}"

    sample = await _cycle(dut, en=1)
    assert sample["count"] == 0x43, f"load 后继续计数期望 0x43，实际 {sample['count']:#04x}"


@cocotb.test()
async def test_wrap_and_at_max(dut):
    """0xFF 处 at_max=1、wrap=1；再计一拍回绕到 0x00 且两个标志清零。"""
    await _start_clock(dut)
    await _apply_reset(dut)

    base = await _cycle(dut, load=1, load_val=0xFC)
    assert base["count"] == 0xFC
    assert base["at_max"] == 0 and base["wrap"] == 0

    for expected in (0xFD, 0xFE):
        sample = await _cycle(dut, en=1)
        assert sample["count"] == expected, f"count 期望 {expected:#04x}，实际 {sample['count']:#04x}"
        assert sample["at_max"] == 0, f"count={expected:#04x} 时 at_max 应为 0"
        assert sample["wrap"] == 0, f"count={expected:#04x} 时 wrap 应为 0"

    top = await _cycle(dut, en=1)
    assert top["count"] == 0xFF, f"count 期望 0xFF，实际 {top['count']:#04x}"
    assert top["at_max"] == 1, "count=0xFF 时 at_max 必须为 1"
    assert top["wrap"] == 1, "count=0xFF 且 en=1 时 wrap 必须为 1"

    wrapped = await _cycle(dut, en=1)
    assert wrapped["count"] == 0x00, f"回绕后 count 期望 0x00，实际 {wrapped['count']:#04x}"
    assert wrapped["at_max"] == 0 and wrapped["wrap"] == 0


@cocotb.test()
async def test_reset_has_priority_over_load(dut):
    """在 load/en 同时有效的拍上拉复位：结果必须是复位值。"""
    await _start_clock(dut)
    await _apply_reset(dut)
    await _cycle(dut, load=1, load_val=0x77)

    sample = await _cycle(dut, rst=1, en=1, load=1, load_val=0x99)
    assert sample["count"] == 0, f"复位拍 count 期望 0，实际 {sample['count']}"
    assert sample["prev_count"] == 0, f"复位拍 prev_count 期望 0，实际 {sample['prev_count']}"
    assert sample["at_max"] == 0


@cocotb.test()
async def test_prev_count_tracks_history(dut):
    """prev_count 严格等于上一拍的 count（含 load 拍）。"""
    await _start_clock(dut)
    await _apply_reset(dut)

    plan = [
        (1, 0, 0x00, 1, 0),
        (1, 0, 0x00, 2, 1),
        (0, 1, 0x80, 0x80, 2),
        (1, 0, 0x00, 0x81, 0x80),
        (0, 0, 0x00, 0x81, 0x81),
    ]
    for en, load, load_val, want_count, want_prev in plan:
        sample = await _cycle(dut, en=en, load=load, load_val=load_val)
        assert sample["count"] == want_count, (
            f"count 期望 {want_count:#04x}，实际 {sample['count']:#04x}"
        )
        assert sample["prev_count"] == want_prev, (
            f"prev_count 期望 {want_prev:#04x}，实际 {sample['prev_count']:#04x}"
        )
