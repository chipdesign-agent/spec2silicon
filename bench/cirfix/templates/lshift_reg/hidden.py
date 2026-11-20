"""lshift_reg 隐藏测试（CirFix 适配，Phase E1）——独立参考模型。

参考模型：8 位循环左移，复位优先，load 优先于移位。
"""

from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

CLK_PERIOD_NS = 10
SETTLE_NS = 1
EXPECTED_TEST_COUNT = 4
DEFAULT_SEED = 20261112


def _seed() -> int:
    raw = os.environ.get("FIFO_SEED", "")
    if not raw:
        return DEFAULT_SEED
    try:
        return int(raw, 0)
    except ValueError:
        raise RuntimeError(f"FIFO_SEED 不是合法整数: {raw!r}") from None


def _model_step(op: int, *, rstn: int, load_en: int, load_val: int) -> int:
    if not rstn:
        return 0
    if load_en:
        return load_val & 0xFF
    return ((op << 1) & 0xFF) | ((op >> 7) & 1)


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
async def test_randomized_against_model(dut):
    """固定种子随机 40 拍逐拍比对（复位 10%、load 35%、其余移位）。"""
    seed = _seed()
    rng = random.Random(seed + 11)
    await _start_clock(dut)
    model = 0
    model = _model_step(model, rstn=0, load_en=0, load_val=0)
    got = await _cycle(dut, rstn=0)
    assert got == model, f"复位拍期望 {model:#x}，实际 {got:#x}"
    for index in range(40):
        rstn = 0 if rng.random() < 0.10 else 1
        load_en = 1 if rng.random() < 0.35 else 0
        load_val = rng.randrange(256)
        model = _model_step(model, rstn=rstn, load_en=load_en, load_val=load_val)
        got = await _cycle(dut, rstn=rstn, load_en=load_en, load_val=load_val)
        assert got == model, (
            f"第 {index} 拍不匹配（seed={seed}）：期望 {model:#x}，实际 {got:#x}；"
            f"rstn={rstn} load_en={load_en} load_val={load_val:#x}"
        )


@cocotb.test()
async def test_single_bit_rotates_all_positions(dut):
    """单个 1 必须在 8 个位置依次出现，第 8 拍回到原位。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0)
    await _cycle(dut, rstn=1, load_en=1, load_val=0x01)
    for step in range(1, 9):
        want = 1 << (step % 8)
        got = await _cycle(dut, rstn=1, load_en=0)
        assert got == want, f"第 {step} 拍期望 {want:#x}，实际 {got:#x}"


@cocotb.test()
async def test_load_between_shifts(dut):
    """移位中途装入新值，必须立刻生效并从此新值继续移位。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0)
    await _cycle(dut, rstn=1, load_en=1, load_val=0x80)
    assert await _cycle(dut, rstn=1, load_en=0) == 0x01
    assert await _cycle(dut, rstn=1, load_en=1, load_val=0xA5) == 0xA5
    assert await _cycle(dut, rstn=1, load_en=0) == 0x4B
    assert await _cycle(dut, rstn=1, load_en=0) == 0x96


@cocotb.test()
async def test_reset_clears_even_with_shift_pending(dut):
    """连续移位中出现复位：输出必须立刻变 0，之后从 0 开始移位。"""
    await _start_clock(dut)
    await _cycle(dut, rstn=0)
    await _cycle(dut, rstn=1, load_en=1, load_val=0xFF)
    await _cycle(dut, rstn=1, load_en=0)
    assert await _cycle(dut, rstn=0, load_en=0) == 0
    assert await _cycle(dut, rstn=1, load_en=0) == 0
