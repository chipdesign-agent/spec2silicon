"""tff 隐藏测试（CirFix 适配，Phase E1）——独立参考模型。

重点覆盖复位极性（rstn 低有效）与 t 的翻转语义，两者都必须与 model 一致。
"""

from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

CLK_PERIOD_NS = 10
SETTLE_NS = 1
EXPECTED_TEST_COUNT = 3
DEFAULT_SEED = 20261112


class TffModel:
    def __init__(self) -> None:
        self.q = 0

    def step(self, *, rstn: int, t: int) -> int:
        if not rstn:
            self.q = 0
        elif t:
            self.q ^= 1
        return self.q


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


async def _drive(dut, *, rstn: int, t: int) -> int:
    dut.rstn.value = rstn
    dut.t.value = t
    await RisingEdge(dut.clk)
    await Timer(SETTLE_NS, unit="ns")
    return int(dut.q.value)


@cocotb.test()
async def test_active_low_reset_polarity(dut):
    """rstn=0 清 0，rstn=1 释放后按 t 工作（不允许极性反了）。"""
    await _start_clock(dut)
    await _drive(dut, rstn=1, t=1)
    await _drive(dut, rstn=1, t=1)
    got = await _drive(dut, rstn=0, t=1)
    assert got == 0, f"rstn=0 时 q 期望 0，实际 {got}"
    got = await _drive(dut, rstn=1, t=0)
    assert got == 0, f"释放复位且 t=0 时 q 应保持 0，实际 {got}"
    got = await _drive(dut, rstn=1, t=1)
    assert got == 1, f"释放复位且 t=1 时 q 应翻转为 1，实际 {got}"


@cocotb.test()
async def test_randomized_against_model(dut):
    """固定种子随机 40 拍逐拍比对。"""
    seed = _seed()
    rng = random.Random(seed + 1)
    model = TffModel()
    await _start_clock(dut)
    await _drive(dut, rstn=0, t=0)
    model.step(rstn=0, t=0)
    for index in range(40):
        rstn = 0 if rng.random() < 0.10 else 1
        t = 1 if rng.random() < 0.55 else 0
        want = model.step(rstn=rstn, t=t)
        got = await _drive(dut, rstn=rstn, t=t)
        assert got == want, (
            f"第 {index} 拍不匹配（seed={seed}）：期望 {want}，实际 {got}；"
            f"输入 rstn={rstn} t={t}"
        )


@cocotb.test()
async def test_reset_in_the_middle_of_toggling(dut):
    """翻转过程中插入复位：必须先清 0，再重新从 0 开始翻转。"""
    await _start_clock(dut)
    await _drive(dut, rstn=0, t=0)
    assert await _drive(dut, rstn=1, t=1) == 1
    assert await _drive(dut, rstn=1, t=1) == 0
    assert await _drive(dut, rstn=0, t=0) == 0
    assert await _drive(dut, rstn=1, t=1) == 1
    assert await _drive(dut, rstn=1, t=1) == 0
