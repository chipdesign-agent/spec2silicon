"""mux_4to1_case 隐藏测试（CirFix 适配，Phase E1）——独立参考模型。

参考模型直接取 ``(a,b,c,d)[sel]``；另外检查"未选中输入不得影响输出"。
"""

from __future__ import annotations

import os
import random

import cocotb
from cocotb.triggers import Timer

SETTLE_NS = 1
EXPECTED_TEST_COUNT = 3
DEFAULT_SEED = 20261112


def _seed() -> int:
    raw = os.environ.get("FIFO_SEED", "")
    if not raw:
        return DEFAULT_SEED
    try:
        return int(raw, 0)
    except ValueError:
        raise RuntimeError(f"FIFO_SEED 不是合法整数: {raw!r}") from None


def _model(values: tuple[int, int, int, int], sel: int) -> int:
    return values[sel]


async def _drive(dut, values: tuple[int, int, int, int], sel: int) -> int:
    dut.a.value = values[0]
    dut.b.value = values[1]
    dut.c.value = values[2]
    dut.d.value = values[3]
    dut.sel.value = sel
    await Timer(SETTLE_NS, unit="ns")
    return int(dut.out.value)


@cocotb.test()
async def test_exhaustive_random_vectors(dut):
    """4 组随机数据 × 4 个 sel，逐条与参考模型比对。"""
    seed = _seed()
    rng = random.Random(seed + 7)
    for vector in range(4):
        values = tuple(rng.randrange(16) for _ in range(4))
        for sel in range(4):
            got = await _drive(dut, values, sel)
            want = _model(values, sel)
            assert got == want, (
                f"第 {vector} 组 sel={sel} 期望 {want:#x}，实际 {got:#x}；数据 {values}"
            )


@cocotb.test()
async def test_unselected_inputs_do_not_leak(dut):
    """未选中输入变化不应改变输出。"""
    base = (0x1, 0x2, 0x4, 0x8)
    for sel in range(4):
        first = await _drive(dut, base, sel)
        for index in range(4):
            if index == sel:
                continue
            changed = list(base)
            changed[index] ^= 0xF
            got = await _drive(dut, tuple(changed), sel)
            assert got == first, (
                f"sel={sel} 时改了未选中输入 {index}，输出从 {first:#x} 变成 {got:#x}"
            )


@cocotb.test()
async def test_alternating_selection(dut):
    """sel 在 0/3/1/2 之间交替，输出必须跟着切换且无残留。"""
    values = (0xF, 0x0, 0xA, 0x5)
    for sel in (0, 3, 1, 2, 0, 3):
        got = await _drive(dut, values, sel)
        assert got == _model(values, sel), f"sel={sel} 期望 {_model(values, sel):#x}，实际 {got:#x}"
