"""traffic_fsm 可见测试集（7 个用例）。

证据规则（AGENTS.md 红线 1）：本文件不产生任何 "PASS" 字样；通过与否只由
cocotb 生成的 ``results.xml`` 计数决定。用例数量固定为 ``EXPECTED_TEST_COUNT``。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

CLK_PERIOD_NS = 10
EXPECTED_TEST_COUNT = 7

GREEN = 0
YELLOW = 1
RED = 2


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _reset(dut, cycles: int = 2) -> None:
    dut.rst.value = 1
    dut.tick.value = 1
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _tick(dut, *, rst: int = 0, tick: int = 1) -> dict[str, int]:
    """推进一拍，并在时钟沿后（ReadOnly）采样全部输出。"""
    dut.rst.value = rst
    dut.tick.value = tick
    await RisingEdge(dut.clk)
    await ReadOnly()
    sample = {
        "state": int(dut.state.value),
        "prev_state": int(dut.prev_state.value),
        "hold": int(dut.hold.value),
        "green": int(dut.green.value),
        "yellow": int(dut.yellow.value),
        "red": int(dut.red.value),
    }
    await NextTimeStep()
    return sample


async def _advance_to(dut, target: str, limit: int = 12) -> dict[str, int]:
    """按 tick=1 推进直到进入目标状态（用于让各用例独立）。"""
    state_of = {"green": GREEN, "yellow": YELLOW, "red": RED}
    wanted = state_of[target]
    for _ in range(limit):
        sample = await _tick(dut, tick=1)
        if sample["state"] == wanted:
            return sample
    raise AssertionError(f"{limit} 拍内未进入 {target} 状态")


@cocotb.test()
async def test_reset_enters_green(dut):
    """复位后必须是 GREEN、hold=0、prev_state=0，且 green 为一热。"""
    await _start_clock(dut)
    dut.rst.value = 1
    dut.tick.value = 1
    for index in range(3):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.state.value) == GREEN, f"复位第 {index} 拍 state 应为 GREEN"
        assert int(dut.hold.value) == 0, f"复位第 {index} 拍 hold 应为 0"
        assert int(dut.prev_state.value) == 0, f"复位第 {index} 拍 prev_state 应为 0"
        assert int(dut.green.value) == 1
        await NextTimeStep()


@cocotb.test()
async def test_green_lasts_four_ticks(dut):
    """GREEN 恰好停留 4 拍：hold 依次 1、2、3，然后进入 YELLOW。"""
    await _start_clock(dut)
    await _reset(dut)

    for want_hold in (1, 2, 3):
        sample = await _tick(dut)
        assert sample["state"] == GREEN, f"hold={want_hold} 时 state 应为 GREEN"
        assert sample["hold"] == want_hold, f"GREEN 第 {want_hold} 拍 hold 不匹配"

    sample = await _tick(dut)
    assert sample["state"] == YELLOW, "GREEN 第 4 拍后应进入 YELLOW"
    assert sample["hold"] == 0, "进入 YELLOW 时 hold 必须为 0"
    assert sample["green"] == 0 and sample["yellow"] == 1


@cocotb.test()
async def test_yellow_lasts_two_ticks(dut):
    """YELLOW 恰好停留 2 拍：hold=1 后进入 RED。"""
    await _start_clock(dut)
    await _reset(dut)
    await _advance_to(dut, "yellow")

    sample = await _tick(dut)
    assert sample["state"] == YELLOW and sample["hold"] == 1, "YELLOW 第 2 拍期望 hold=1"

    sample = await _tick(dut)
    assert sample["state"] == RED, "YELLOW 第 2 拍后应进入 RED"
    assert sample["hold"] == 0
    assert sample["red"] == 1


@cocotb.test()
async def test_red_lasts_five_ticks(dut):
    """RED 恰好停留 5 拍：hold=1..4 后回到 GREEN。"""
    await _start_clock(dut)
    await _reset(dut)
    await _advance_to(dut, "red")

    for want_hold in (1, 2, 3, 4):
        sample = await _tick(dut)
        assert sample["state"] == RED, f"hold={want_hold} 时 state 应为 RED"
        assert sample["hold"] == want_hold, f"RED 第 {want_hold} 拍 hold 不匹配"

    sample = await _tick(dut)
    assert sample["state"] == GREEN, "RED 第 5 拍后应回到 GREEN"
    assert sample["hold"] == 0


@cocotb.test()
async def test_full_cycle_period_is_eleven_ticks(dut):
    """完整周期 11 拍：11 个 tick 后精确回到 GREEN/hold=0。"""
    await _start_clock(dut)
    await _reset(dut)

    states = []
    for _ in range(11):
        sample = await _tick(dut)
        states.append((sample["state"], sample["hold"]))

    assert states == [
        (GREEN, 1),
        (GREEN, 2),
        (GREEN, 3),
        (YELLOW, 0),
        (YELLOW, 1),
        (RED, 0),
        (RED, 1),
        (RED, 2),
        (RED, 3),
        (RED, 4),
        (GREEN, 0),
    ], f"11 拍状态序列不匹配：{states}"


@cocotb.test()
async def test_tick_disabled_freezes_state(dut):
    """tick=0 时 state/hold/prev_state 全部保持。"""
    await _start_clock(dut)
    await _reset(dut)
    await _tick(dut)
    before = await _tick(dut)
    assert before["state"] == GREEN and before["hold"] == 2

    for index in range(5):
        sample = await _tick(dut, tick=0)
        assert sample["state"] == before["state"], f"tick=0 第 {index} 拍 state 漂移"
        assert sample["hold"] == before["hold"], f"tick=0 第 {index} 拍 hold 漂移"
        assert sample["prev_state"] == before["prev_state"], (
            f"tick=0 第 {index} 拍 prev_state 漂移"
        )


@cocotb.test()
async def test_outputs_stay_one_hot(dut):
    """连续 33 拍：green/yellow/red 恒为一热，且与 state 编码一致。"""
    await _start_clock(dut)
    await _reset(dut)

    for index in range(33):
        sample = await _tick(dut)
        flags = (sample["green"], sample["yellow"], sample["red"])
        assert sum(flags) == 1, f"第 {index} 拍输出不是一热：{flags}"
        assert flags[sample["state"]] == 1, (
            f"第 {index} 拍 state={sample['state']} 与输出 {flags} 不一致"
        )
