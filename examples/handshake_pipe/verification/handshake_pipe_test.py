"""handshake_pipe 可见测试集（7 个用例）。

证据规则（AGENTS.md 红线 1）：本文件不产生任何 "PASS" 字样；通过与否只由
cocotb 生成的 ``results.xml`` 计数决定。用例数量固定为 ``EXPECTED_TEST_COUNT``。
"""

from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

CLK_PERIOD_NS = 10
EXPECTED_TEST_COUNT = 7
DEFAULT_SEED = 20261112


class PipeModel:
    """两级 valid/ready 流水线模型（按规格独立实现，不读取 RTL）。"""

    def __init__(self) -> None:
        self.s0: int | None = None
        self.s1: int | None = None

    def step(self, *, rst: int, in_valid: int, in_data: int, out_ready: int) -> dict[str, int]:
        s1_ready = bool(out_ready) or self.s1 is None
        s0_ready = s1_ready or self.s0 is None
        accepted = int(bool(s0_ready) and bool(in_valid))
        # 真正的"被消费"必须同时满足输出级非空与 out_ready=1。
        emitted_before = self.s1 if (self.s1 is not None and out_ready) else None

        if rst:
            self.s0 = None
            self.s1 = None
        else:
            new_s1 = self.s0 if s1_ready else self.s1
            if s0_ready and in_valid:
                new_s0 = in_data & 0xFF
            elif self.s0 is not None and s1_ready:
                new_s0 = None
            else:
                new_s0 = self.s0
            self.s0, self.s1 = new_s0, new_s1

        post_s1_ready = bool(out_ready) or self.s1 is None
        return {
            "in_ready": int(post_s1_ready or self.s0 is None),
            "out_valid": int(self.s1 is not None),
            "out_data": 0 if self.s1 is None else self.s1,
            "occupancy": (0 if self.s0 is None else 1) + (0 if self.s1 is None else 1),
            "accepted": accepted,
            "emitted": emitted_before,
        }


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


async def _reset(dut, cycles: int = 2) -> None:
    dut.rst.value = 1
    dut.in_valid.value = 0
    dut.in_data.value = 0
    dut.out_ready.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _cycle(dut, *, rst: int = 0, in_valid: int = 0, in_data: int = 0, out_ready: int = 0):
    dut.rst.value = rst
    dut.in_valid.value = in_valid
    dut.in_data.value = in_data & 0xFF
    dut.out_ready.value = out_ready
    # in_ready 是组合信号且依赖本拍 out_ready，因此必须在沿前读出，
    # 才是"本拍是否真被接收"的判据（沿后读到的已属于下一拍）。
    await Timer(1, unit="ns")
    await ReadOnly()
    in_ready_pre = int(dut.in_ready.value)
    await RisingEdge(dut.clk)
    await ReadOnly()
    sample = {
        "in_ready": int(dut.in_ready.value),
        "in_ready_pre": in_ready_pre,
        "out_valid": int(dut.out_valid.value),
        "out_data": int(dut.out_data.value),
        "occupancy": int(dut.occupancy.value),
    }
    await NextTimeStep()
    return sample


def _observed(values: dict[str, int]) -> tuple[int, int, int, int]:
    """out_valid=0 时 out_data 是"保持上一拍"的无关值，比较前统一屏蔽为 -1。"""
    out_valid = values["out_valid"]
    return (
        values["in_ready"],
        out_valid,
        values["out_data"] if out_valid else -1,
        values["occupancy"],
    )


@cocotb.test()
async def test_reset_is_idle(dut):
    """复位期间即使有输入/输出握手也不接收：empty、in_ready=1、out_data=0。"""
    await _start_clock(dut)
    dut.rst.value = 1
    dut.in_valid.value = 1
    dut.in_data.value = 0x5A
    dut.out_ready.value = 1
    for index in range(3):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.occupancy.value) == 0, f"复位第 {index} 拍 occupancy 应为 0"
        assert int(dut.out_valid.value) == 0, f"复位第 {index} 拍 out_valid 应为 0"
        assert int(dut.in_ready.value) == 1, f"复位第 {index} 拍 in_ready 应为 1"
        assert int(dut.out_data.value) == 0, f"复位第 {index} 拍 out_data 应为 0"
        await NextTimeStep()


@cocotb.test()
async def test_single_beat_latency(dut):
    """单拍数据：接收后第 2 拍出现在 out_valid，握手后清空。"""
    await _start_clock(dut)
    await _reset(dut)

    accepted = await _cycle(dut, in_valid=1, in_data=0x11)
    assert accepted["occupancy"] == 1, f"接收后 occupancy 期望 1，实际 {accepted['occupancy']}"
    assert accepted["out_valid"] == 0, "单拍数据当拍不应出现在输出"

    visible = await _cycle(dut)
    assert visible["out_valid"] == 1, "数据应在下一拍出现在输出"
    assert visible["out_data"] == 0x11, f"输出数据期望 0x11，实际 {visible['out_data']:#04x}"
    assert visible["occupancy"] == 1

    done = await _cycle(dut, out_ready=1)
    assert done["out_valid"] == 0 and done["occupancy"] == 0, "握手后流水线应清空"


@cocotb.test()
async def test_backpressure_fills_pipeline(dut):
    """out_ready=0 时两级填满：occupancy=2、in_ready=0、输出保持稳定。"""
    await _start_clock(dut)
    await _reset(dut)

    first = await _cycle(dut, in_valid=1, in_data=0x21)
    assert first["occupancy"] == 1

    second = await _cycle(dut, in_valid=1, in_data=0x22)
    assert second["occupancy"] == 2, f"第二拍 occupancy 期望 2，实际 {second['occupancy']}"
    assert second["in_ready"] == 0, "两级满时 in_ready 必须为 0"
    assert second["out_valid"] == 1 and second["out_data"] == 0x21

    for index in range(3):
        sample = await _cycle(dut, in_valid=1, in_data=0x23)
        assert sample["occupancy"] == 2, f"背压第 {index} 拍 occupancy 漂移"
        assert sample["in_ready"] == 0, f"背压第 {index} 拍 in_ready 应为 0"
        assert sample["out_data"] == 0x21, f"背压第 {index} 拍输出数据被覆盖"


@cocotb.test()
async def test_drain_preserves_order(dut):
    """解除背压后按接收顺序输出，不重复、不丢失。"""
    await _start_clock(dut)
    await _reset(dut)
    await _cycle(dut, in_valid=1, in_data=0x21)
    filled = await _cycle(dut, in_valid=1, in_data=0x22)
    assert filled["out_data"] == 0x21

    popped = await _cycle(dut, out_ready=1)
    assert popped["out_valid"] == 1 and popped["out_data"] == 0x22, (
        f"解除背压后应先输出 0x22，实际 {popped['out_data']:#04x}"
    )
    assert popped["occupancy"] == 1

    empty = await _cycle(dut, out_ready=1)
    assert empty["out_valid"] == 0 and empty["occupancy"] == 0


@cocotb.test()
async def test_no_bubble_without_input(dut):
    """持续 out_ready=1 但没有输入：不允许出现虚假有效拍。"""
    await _start_clock(dut)
    await _reset(dut)

    for index in range(5):
        sample = await _cycle(dut, out_ready=1)
        assert sample["out_valid"] == 0, f"第 {index} 拍无输入却 out_valid=1"
        assert sample["occupancy"] == 0
        assert sample["in_ready"] == 1


@cocotb.test()
async def test_simultaneous_push_pop_throughput(dut):
    """填满后同拍 push/pop：每拍稳定输出一拍数据，顺序正确。"""
    await _start_clock(dut)
    await _reset(dut)
    await _cycle(dut, in_valid=1, in_data=0x21)
    filled = await _cycle(dut, in_valid=1, in_data=0x22)
    assert filled["out_data"] == 0x21

    expected = [0x22, 0xA0, 0xA1, 0xA2]
    for index, data in enumerate((0xA0, 0xA1, 0xA2, 0xA3)):
        sample = await _cycle(dut, in_valid=1, in_data=data, out_ready=1)
        assert sample["out_valid"] == 1, f"第 {index} 拍应持续有输出"
        assert sample["occupancy"] == 2, f"第 {index} 拍 occupancy 应保持 2"
        assert sample["in_ready"] == 1, f"第 {index} 拍 in_ready 应为 1"
        assert sample["out_data"] == expected[index], (
            f"第 {index} 拍输出期望 {expected[index]:#04x}，实际 {sample['out_data']:#04x}"
        )

    tail = await _cycle(dut, out_ready=1)
    assert tail["out_data"] == 0xA3 and tail["occupancy"] == 1
    final = await _cycle(dut, out_ready=1)
    assert final["out_valid"] == 0 and final["occupancy"] == 0


@cocotb.test()
async def test_randomized_protocol(dut):
    """固定种子 60 拍随机握手，逐拍比对输出并与模型核对接收/吐出数据。"""
    seed = _seed()
    rng = random.Random(seed)
    model = PipeModel()
    await _start_clock(dut)
    await _reset(dut)

    pushed: list[int] = []
    popped: list[int] = []
    for index in range(60):
        in_valid = 1 if rng.random() < 0.55 else 0
        in_data = rng.randrange(256)
        out_ready = 1 if rng.random() < 0.60 else 0
        want = model.step(rst=0, in_valid=in_valid, in_data=in_data, out_ready=out_ready)
        sample = await _cycle(dut, in_valid=in_valid, in_data=in_data, out_ready=out_ready)
        got = _observed(sample)
        want_tuple = _observed(want)
        assert got == want_tuple, (
            f"第 {index} 拍不匹配（seed={seed}）："
            f"in_ready/out_valid/out_data/occupancy 期望 {want_tuple}，实际 {got}；"
            f"输入 in_valid={in_valid} in_data={in_data:#04x} out_ready={out_ready}"
        )
        if sample["in_ready_pre"] and in_valid:
            pushed.append(in_data)
        if want["emitted"] is not None:
            popped.append(want["emitted"])

    remaining = []
    if model.s1 is not None:
        remaining.append(model.s1)
    if model.s0 is not None:
        remaining.append(model.s0)
    assert popped + remaining == pushed, (
        f"数据完整性不满足：pushed={pushed} popped={popped} remaining={remaining}"
    )
