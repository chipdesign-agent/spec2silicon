"""first_counter 隐藏测试（CirFix 适配，Phase E1）——独立参考模型 + 边界检查。

模型严格按 spec 的寄存器语义独立实现（不读 RTL）：
``count' = 0 if reset else (count+1 if enable else count)``；溢出标志在检测到
"本拍开始时 count==15" 后置位并保持（复位时清零）。
"""

from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

CLK_PERIOD_NS = 10
SETTLE_NS = 2
EXPECTED_TEST_COUNT = 4
DEFAULT_SEED = 20261112


class CounterModel:
    def __init__(self) -> None:
        self.count = 0
        self.overflow = 0

    def step(self, *, reset: int, enable: int) -> tuple[int, int]:
        previous = self.count
        if reset:
            self.count = 0
            self.overflow = 0
        elif enable:
            self.count = (previous + 1) & 0x0F
        if previous == 0x0F:
            self.overflow = 1
        return self.count, self.overflow


def _seed() -> int:
    raw = os.environ.get("FIFO_SEED", "")
    if not raw:
        return DEFAULT_SEED
    try:
        return int(raw, 0)
    except ValueError:
        raise RuntimeError(f"FIFO_SEED 不是合法整数: {raw!r}") from None


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _drive(dut, *, reset: int, enable: int) -> tuple[int, int]:
    dut.reset.value = reset
    dut.enable.value = enable
    await RisingEdge(dut.clk)
    await Timer(SETTLE_NS, unit="ns")
    return int(dut.counter_out.value), int(dut.overflow_out.value)


@cocotb.test()
async def test_randomized_against_model(dut):
    """固定种子随机 40 拍，逐拍与独立模型比对。"""
    seed = _seed()
    rng = random.Random(seed)
    model = CounterModel()
    await _start_clock(dut)
    await _drive(dut, reset=1, enable=0)
    for index in range(40):
        reset = 1 if rng.random() < 0.10 else 0
        enable = 1 if rng.random() < 0.70 else 0
        want = model.step(reset=reset, enable=enable)
        got = await _drive(dut, reset=reset, enable=enable)
        assert got == want, (
            f"第 {index} 拍不匹配（seed={seed}）：期望 {want}，实际 {got}；"
            f"输入 reset={reset} enable={enable}"
        )


@cocotb.test()
async def test_overflow_only_at_top(dut):
    """计数 0..14 期间 overflow_out 必须一直为 0。"""
    await _start_clock(dut)
    await _drive(dut, reset=1, enable=0)
    for expected in range(1, 15):
        count, overflow = await _drive(dut, reset=0, enable=1)
        assert count == expected, f"counter_out 期望 {expected}，实际 {count}"
        assert overflow == 0, f"count={count} 时 overflow_out 必须为 0"


@cocotb.test()
async def test_reset_priority_over_enable(dut):
    """reset 与 enable 同拍时复位获胜。"""
    await _start_clock(dut)
    await _drive(dut, reset=1, enable=0)
    for _ in range(5):
        await _drive(dut, reset=0, enable=1)
    count, overflow = await _drive(dut, reset=1, enable=1)
    assert (count, overflow) == (0, 0), f"复位拍期望 (0,0)，实际 ({count},{overflow})"


@cocotb.test()
async def test_overflow_sets_one_cycle_after_top(dut):
    """到达 15 的那一拍不置位，下一拍（同时回绕）才置位。"""
    await _start_clock(dut)
    await _drive(dut, reset=1, enable=0)
    for _ in range(15):
        count, overflow = await _drive(dut, reset=0, enable=1)
    assert (count, overflow) == (15, 0), f"到达 15 时期望 (15,0)，实际 ({count},{overflow})"
    count, overflow = await _drive(dut, reset=0, enable=1)
    assert (count, overflow) == (0, 1), f"回绕拍期望 (0,1)，实际 ({count},{overflow})"
