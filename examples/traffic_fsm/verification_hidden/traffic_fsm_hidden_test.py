"""traffic_fsm 隐藏测试集（4 个用例）——与可见测试独立实现。

判定规则不变：结论只来自 ``results.xml`` 计数。隐藏测试覆盖逐拍 hold 序列、
prev_state 时序、长跑周期性，以及非 GREEN 状态下的复位。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

CLK_PERIOD_NS = 10
EXPECTED_TEST_COUNT = 4

GREEN = 0
YELLOW = 1
RED = 2
CYCLE = 11


class TrafficModel:
    """按规格独立实现的 11 拍红绿灯状态机（不读取 RTL）。"""

    def __init__(self) -> None:
        self.state = GREEN
        self.hold = 0
        self.prev_state = 0

    def step(self, *, rst: int, tick: int) -> tuple[int, int, int]:
        old_state = self.state
        if rst:
            self.state = GREEN
            self.hold = 0
            self.prev_state = 0
        elif tick:
            if self.state == GREEN:
                if self.hold == 3:
                    self.state = YELLOW
                    self.hold = 0
                else:
                    self.hold += 1
            elif self.state == YELLOW:
                if self.hold == 1:
                    self.state = RED
                    self.hold = 0
                else:
                    self.hold += 1
            elif self.hold == 4:
                self.state = GREEN
                self.hold = 0
            else:
                self.hold += 1
            self.prev_state = old_state
        return self.state, self.hold, self.prev_state


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _pulse_reset(dut, cycles: int = 2) -> None:
    dut.rst.value = 1
    dut.tick.value = 1
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _cycle(dut, *, rst: int = 0, tick: int = 1) -> dict[str, int]:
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


@cocotb.test()
async def test_hold_sequence_is_exact(dut):
    """逐拍 hold 序列（含状态切换拍）必须与规格一致。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    expected = [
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
    ]
    got = []
    for _ in expected:
        sample = await _cycle(dut)
        got.append((sample["state"], sample["hold"]))
    assert got == expected, f"hold 序列不匹配：期望 {expected}，实际 {got}"


@cocotb.test()
async def test_prev_state_is_delayed(dut):
    """prev_state 恒等于上一拍的 state（tick 拍内更新）。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    previous = 0
    for index in range(20):
        sample = await _cycle(dut)
        assert sample["prev_state"] == previous, (
            f"第 {index} 拍 prev_state 期望 {previous}，实际 {sample['prev_state']} "
            f"（state={sample['state']}）"
        )
        previous = sample["state"]


@cocotb.test()
async def test_long_run_matches_model(dut):
    """44 拍（4 个完整周期）逐拍与独立模型比对 state/hold/prev_state。"""
    model = TrafficModel()
    await _start_clock(dut)
    await _pulse_reset(dut)

    for index in range(4 * CYCLE):
        want = model.step(rst=0, tick=1)
        sample = await _cycle(dut, tick=1)
        got = (sample["state"], sample["hold"], sample["prev_state"])
        assert got == want, (
            f"第 {index} 拍不匹配：state/hold/prev_state 期望 {want}，实际 {got}"
        )


@cocotb.test()
async def test_reset_in_red_state(dut):
    """在 RED 中拉复位：立刻回到 GREEN 且 hold/prev_state 清零。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    for _ in range(7):
        sample = await _cycle(dut, tick=1)
    assert sample["state"] == RED, f"7 拍后应处于 RED，实际 {sample['state']}"

    reset_sample = await _cycle(dut, rst=1, tick=1)
    assert reset_sample["state"] == GREEN
    assert reset_sample["hold"] == 0
    assert reset_sample["prev_state"] == 0
    assert reset_sample["green"] == 1
    assert reset_sample["yellow"] == 0 and reset_sample["red"] == 0

    after = await _cycle(dut, tick=1)
    assert after["state"] == GREEN and after["hold"] == 1, "复位后应从 GREEN 第 1 拍重新开始"
