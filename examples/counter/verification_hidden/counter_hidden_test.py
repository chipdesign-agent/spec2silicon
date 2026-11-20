"""counter 隐藏测试集（5 个用例）——与可见测试独立实现，不共享驱动代码。

判定规则不变：结论只来自 ``results.xml`` 计数。隐藏测试用于区分
"可见测试未覆盖但语义确实被破坏" 的突变体（仅隐藏测试检出）。
"""

from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

CLK_PERIOD_NS = 10
EXPECTED_TEST_COUNT = 5
DEFAULT_SEED = 20261112


class CounterModel:
    """按规格独立实现的 8 位计数器（不读取 RTL）。"""

    def __init__(self) -> None:
        self.count = 0
        self.prev_count = 0

    def step(self, *, rst: int, en: int, load: int, load_val: int) -> tuple[int, int]:
        previous = self.count
        if rst:
            self.count = 0
            self.prev_count = 0
        else:
            if load:
                self.count = load_val & 0xFF
            elif en:
                self.count = (previous + 1) & 0xFF
            else:
                self.count = previous
            self.prev_count = previous
        return self.count, self.prev_count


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
    dut.en.value = 0
    dut.load.value = 0
    dut.load_val.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _drive(dut, *, rst: int, en: int, load: int, load_val: int) -> dict[str, int]:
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
async def test_at_max_boundary_sequence(dut):
    """逐拍扫描 0xFD..0x01：at_max 只在 0xFF 为 1，wrap 只在 en=1 且 0xFF 时为 1。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    loaded = await _drive(dut, rst=0, en=0, load=1, load_val=0xFD)
    assert loaded["count"] == 0xFD

    plan = [
        (1, 0xFE, 0, 0),
        (1, 0xFF, 1, 1),
        (0, 0xFF, 1, 0),
        (1, 0x00, 0, 0),
        (1, 0x01, 0, 0),
    ]
    for en, want_count, want_at_max, want_wrap in plan:
        sample = await _drive(dut, rst=0, en=en, load=0, load_val=0)
        assert sample["count"] == want_count, (
            f"en={en} 时 count 期望 {want_count:#04x}，实际 {sample['count']:#04x}"
        )
        assert sample["at_max"] == want_at_max, (
            f"count={want_count:#04x} 时 at_max 期望 {want_at_max}，实际 {sample['at_max']}"
        )
        assert sample["wrap"] == want_wrap, (
            f"count={want_count:#04x} en={en} 时 wrap 期望 {want_wrap}，实际 {sample['wrap']}"
        )


@cocotb.test()
async def test_load_during_max(dut):
    """count=0xFF 时 load 与 en 同时有效：load 必须赢，且 at_max 立刻清零。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    await _drive(dut, rst=0, en=0, load=1, load_val=0xFF)
    sample = await _drive(dut, rst=0, en=1, load=1, load_val=0x10)
    assert sample["count"] == 0x10, f"load 应覆盖 en，实际 {sample['count']:#04x}"
    assert sample["at_max"] == 0, "0xFF 被 load 覆盖后 at_max 必须为 0"
    assert sample["wrap"] == 0, "load 覆盖时 wrap 必须为 0"
    assert sample["prev_count"] == 0xFF, (
        f"load 拍的 prev_count 应为旧的 0xFF，实际 {sample['prev_count']:#04x}"
    )


@cocotb.test()
async def test_at_max_deasserts_after_wrap(dut):
    """回绕后 at_max/wrap 立即失效，不允许粘滞。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    await _drive(dut, rst=0, en=0, load=1, load_val=0xFF)
    for index in range(4):
        sample = await _drive(dut, rst=0, en=1, load=0, load_val=0)
        assert sample["at_max"] == 0, f"回绕后第 {index} 拍 at_max 仍为 1"
        assert sample["wrap"] == 0, f"回绕后第 {index} 拍 wrap 仍为 1"


@cocotb.test()
async def test_randomized_against_model(dut):
    """固定种子随机 80 拍，逐拍与独立模型比对 count/prev_count/at_max/wrap。"""
    seed = _seed()
    rng = random.Random(seed)
    model = CounterModel()
    await _start_clock(dut)
    await _pulse_reset(dut)

    for index in range(80):
        rst = 1 if rng.random() < 0.05 else 0
        load = 1 if rng.random() < 0.20 else 0
        en = 1 if rng.random() < 0.65 else 0
        load_val = rng.randrange(256)
        want_count, want_prev = model.step(rst=rst, en=en, load=load, load_val=load_val)
        sample = await _drive(dut, rst=rst, en=en, load=load, load_val=load_val)
        want_at_max = 1 if want_count == 0xFF else 0
        want_wrap = 1 if (en and not rst and not load and want_count == 0xFF) else 0
        got = (sample["count"], sample["prev_count"], sample["at_max"], sample["wrap"])
        want = (want_count, want_prev, want_at_max, want_wrap)
        assert got == want, (
            f"第 {index} 拍不匹配（seed={seed}）："
            f"count/prev/at_max/wrap 期望 {want}，实际 {got}；"
            f"输入 rst={rst} en={en} load={load} load_val={load_val:#04x}"
        )


@cocotb.test()
async def test_prev_count_across_load(dut):
    """load 拍的 prev_count 记录装入前的 count，而不是装入值。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    await _drive(dut, rst=0, en=1, load=0, load_val=0)
    await _drive(dut, rst=0, en=1, load=0, load_val=0)
    sample = await _drive(dut, rst=0, en=0, load=1, load_val=0xA5)
    assert sample["count"] == 0xA5
    assert sample["prev_count"] == 0x02, (
        f"load 拍 prev_count 期望 0x02，实际 {sample['prev_count']:#04x}"
    )
    sample = await _drive(dut, rst=0, en=1, load=0, load_val=0)
    assert sample["count"] == 0xA6
    assert sample["prev_count"] == 0xA5
