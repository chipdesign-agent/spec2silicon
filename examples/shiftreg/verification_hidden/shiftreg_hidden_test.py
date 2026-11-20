"""shiftreg 隐藏测试集（4 个用例）——与可见测试独立实现。

覆盖：随机串行流比对、msb_d 跨 load 时序、填满到 0xFF、移位中复位。
"""

from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

CLK_PERIOD_NS = 10
EXPECTED_TEST_COUNT = 4
DEFAULT_SEED = 20261112


class ShiftModel:
    """按规格独立实现的左移寄存器（不读取 RTL）。"""

    def __init__(self) -> None:
        self.q = 0
        self.msb_d = 0

    def step(self, *, rst: int, load: int, en: int, din: int, sin: int) -> tuple[int, int]:
        old_msb = (self.q >> 7) & 1
        if rst:
            self.q = 0
            self.msb_d = 0
        else:
            if load:
                self.q = din & 0xFF
            elif en:
                self.q = ((self.q << 1) | (sin & 1)) & 0xFF
            self.msb_d = old_msb
        return self.q, self.msb_d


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


async def _pulse_reset(dut, cycles: int = 2) -> None:
    dut.rst.value = 1
    dut.load.value = 0
    dut.en.value = 0
    dut.din.value = 0
    dut.sin.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _drive(dut, *, rst: int, load: int, en: int, din: int, sin: int) -> dict[str, int]:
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
async def test_random_stream_against_model(dut):
    """固定种子 48 拍随机 load/en/sin，逐拍与模型比对 q/msb_d 与三个组合标志。"""
    seed = _seed()
    rng = random.Random(seed)
    model = ShiftModel()
    await _start_clock(dut)
    await _pulse_reset(dut)

    for index in range(48):
        load = 1 if rng.random() < 0.25 else 0
        en = 1 if rng.random() < 0.60 else 0
        din = rng.randrange(256)
        sin = rng.randrange(2)
        want_q, want_msb_d = model.step(rst=0, load=load, en=en, din=din, sin=sin)
        sample = await _drive(dut, rst=0, load=load, en=en, din=din, sin=sin)
        want = (
            want_q,
            (want_q >> 7) & 1,
            want_msb_d,
            1 if want_q == 0xFF else 0,
            1 if want_q else 0,
        )
        got = (
            sample["q"],
            sample["msb"],
            sample["msb_d"],
            sample["all_ones"],
            sample["any_set"],
        )
        assert got == want, (
            f"第 {index} 拍不匹配（seed={seed}）："
            f"q/msb/msb_d/all_ones/any_set 期望 {want}，实际 {got}；"
            f"输入 load={load} en={en} din={din:#04x} sin={sin}"
        )


@cocotb.test()
async def test_msb_d_across_load(dut):
    """load 拍的 msb_d 记录装入前的 q[7]；装入值不影响当拍 msb_d。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    sample = await _drive(dut, rst=0, load=1, en=0, din=0x01, sin=0)
    assert sample["q"] == 0x01
    assert sample["msb_d"] == 0, "首次装入的当拍 msb_d 应为 0"

    sample = await _drive(dut, rst=0, load=1, en=0, din=0x80, sin=0)
    assert sample["q"] == 0x80
    assert sample["msb_d"] == 0, "装入 0x80 时 msb_d 仍是上一拍 q[7]=0"

    sample = await _drive(dut, rst=0, load=1, en=0, din=0x00, sin=0)
    assert sample["q"] == 0x00
    assert sample["msb_d"] == 1, "装入 0x00 时 msb_d 应记录上一拍 q[7]=1"


@cocotb.test()
async def test_fill_to_all_ones(dut):
    """从 0 起串行输入 1：8 拍后恰好变成 0xFF，且 all_ones 只在此时为 1。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    for step in range(1, 9):
        sample = await _drive(dut, rst=0, load=0, en=1, din=0, sin=1)
        want_q = (1 << step) - 1
        assert sample["q"] == want_q, (
            f"第 {step} 次串入后 q 期望 {want_q:#04x}，实际 {sample['q']:#04x}"
        )
        assert sample["all_ones"] == (1 if want_q == 0xFF else 0), (
            f"第 {step} 次串入后 all_ones 不匹配（q={want_q:#04x}）"
        )

    sample = await _drive(dut, rst=0, load=0, en=1, din=0, sin=0)
    assert sample["q"] == 0xFE, f"继续左移应得到 0xFE，实际 {sample['q']:#04x}"
    assert sample["all_ones"] == 0


@cocotb.test()
async def test_reset_mid_shift(dut):
    """移位过程中拉复位：q/msb_d 立即清零，之后从 0 重新开始。"""
    await _start_clock(dut)
    await _pulse_reset(dut)
    await _drive(dut, rst=0, load=1, en=0, din=0xF0, sin=0)
    await _drive(dut, rst=0, load=0, en=1, din=0, sin=1)

    sample = await _drive(dut, rst=1, load=1, en=1, din=0xAA, sin=1)
    assert sample["q"] == 0, f"复位拍 q 应为 0，实际 {sample['q']:#04x}"
    assert sample["msb_d"] == 0
    assert sample["any_set"] == 0 and sample["all_ones"] == 0

    sample = await _drive(dut, rst=0, load=0, en=1, din=0, sin=1)
    assert sample["q"] == 0x01, f"复位后第一次移位应得到 0x01，实际 {sample['q']:#04x}"
    assert sample["msb_d"] == 0
