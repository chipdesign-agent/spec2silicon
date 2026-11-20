"""fsm_full 隐藏测试（CirFix 适配，Phase E1）——独立参考模型。

参考模型严格复刻 RTL 的两段式结构：grant 由"上一拍 state"译码，state 由
next_state 逻辑推进（IDLE 按 req_0..3 优先级，GNTn 在请求保持时保持、否则回 IDLE）。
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

IDLE, GNT0, GNT1, GNT2, GNT3 = 0, 1, 2, 3, 4


def _seed() -> int:
    raw = os.environ.get("FIFO_SEED", "")
    if not raw:
        return DEFAULT_SEED
    try:
        return int(raw, 0)
    except ValueError:
        raise RuntimeError(f"FIFO_SEED 不是合法整数: {raw!r}") from None


class FsmModel:
    def __init__(self) -> None:
        self.state = IDLE
        self.grant = 0

    def _next_state(self, reqs: tuple[int, int, int, int]) -> int:
        if self.state == IDLE:
            for index in range(4):
                if reqs[index]:
                    return GNT0 + index
            return IDLE
        if self.state in (GNT0, GNT1, GNT2, GNT3):
            return self.state if reqs[self.state - 1] else IDLE
        return IDLE

    def _decode(self, state: int) -> int:
        if state in (GNT0, GNT1, GNT2, GNT3):
            return 1 << (state - 1)
        return 0

    def step(self, *, reset: int, reqs: tuple[int, int, int, int]) -> int:
        if reset:
            self.state = IDLE
            self.grant = 0
            return self.grant
        self.grant = self._decode(self.state)
        self.state = self._next_state(reqs)
        return self.grant


def _gnt(dut) -> int:
    value = 0
    for index in range(4):
        value |= int(getattr(dut, f"gnt_{index}").value) << index
    return value


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clock, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _cycle(dut, *, reset: int = 0, reqs: tuple[int, int, int, int] = (0, 0, 0, 0)) -> int:
    dut.reset.value = reset
    for index, level in enumerate(reqs):
        getattr(dut, f"req_{index}").value = level
    await RisingEdge(dut.clock)
    await Timer(SETTLE_NS, unit="ns")
    return _gnt(dut)


@cocotb.test()
async def test_randomized_against_model(dut):
    """固定种子随机 50 拍逐拍比对（复位 8%，每路请求独立 40% 概率）。"""
    seed = _seed()
    rng = random.Random(seed + 13)
    model = FsmModel()
    await _start_clock(dut)
    model.step(reset=1, reqs=(0, 0, 0, 0))
    got = await _cycle(dut, reset=1)
    assert got == 0, f"复位拍期望 0，实际 {got:#04b}"
    for index in range(50):
        reset = 1 if rng.random() < 0.08 else 0
        reqs = tuple(1 if rng.random() < 0.40 else 0 for _ in range(4))
        want = model.step(reset=reset, reqs=reqs)
        got = await _cycle(dut, reset=reset, reqs=reqs)
        assert got == want, (
            f"第 {index} 拍不匹配（seed={seed}）：期望 {want:#04b}，实际 {got:#04b}；"
            f"reset={reset} reqs={reqs}"
        )


@cocotb.test()
async def test_grant_is_one_hot(dut):
    """任意时刻最多一个 grant 有效，且只能授权给上一拍拉起的请求。

    golden 的 gnt 是寄存器输出：在时钟沿按"上一拍 state"译码，因此本拍采样到的
    grant 对应上一拍施加的 reqs（保持一拍），不能拿本拍 reqs 直接比对。
    """
    seed = _seed()
    rng = random.Random(seed + 17)
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    prev_reqs: tuple[int, int, int, int] = (0, 0, 0, 0)
    for index in range(30):
        reqs = tuple(1 if rng.random() < 0.5 else 0 for _ in range(4))
        got = await _cycle(dut, reset=0, reqs=reqs)
        assert bin(got).count("1") <= 1, f"第 {index} 拍出现多个 grant: {got:#04b}，reqs={reqs}"
        if got:
            granted = got.bit_length() - 1
            assert prev_reqs[granted] == 1, (
                f"第 {index} 拍授权 {got:#04b} 但上一拍对应请求未拉起；"
                f"prev_reqs={prev_reqs} reqs={reqs}"
            )
        prev_reqs = reqs


@cocotb.test()
async def test_req3_only_granted(dut):
    """只有 req_3 拉起时必须能授权 gnt_3（低优先级通道依然可达）。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    await _cycle(dut, reset=0, reqs=(0, 0, 0, 1))
    got = await _cycle(dut, reset=0, reqs=(0, 0, 0, 1))
    assert got == 0b1000, f"期望 gnt_3，实际 {got:#04b}"
    for _ in range(3):
        assert await _cycle(dut, reset=0, reqs=(0, 0, 0, 1)) == 0b1000


@cocotb.test()
async def test_grant_drops_after_release(dut):
    """撤销请求后 grant 不得无限保持：两拍内必须回到 0。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    await _cycle(dut, reset=0, reqs=(0, 1, 0, 0))
    assert await _cycle(dut, reset=0, reqs=(0, 1, 0, 0)) == 0b0010
    await _cycle(dut, reset=0, reqs=(0, 0, 0, 0))
    got = await _cycle(dut, reset=0, reqs=(0, 0, 0, 0))
    assert got == 0, f"撤销后第二拍期望 0，实际 {got:#04b}"
    for _ in range(3):
        got = await _cycle(dut, reset=0, reqs=(0, 0, 0, 0))
        assert got == 0, f"空闲态 grant 必须为 0，实际 {got:#04b}"
