"""handshake_pipe 隐藏测试集（4 个用例）——与可见测试独立实现。

模型采用"深度为 2 的队列"视角（与可见测试的两级寄存器写法不同），
覆盖：长跑随机协议、飞行中复位、带空隙的输出顺序、无重复无丢失。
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


class StageModel:
    """把两级流水看成"每拍最多前进一格"的两个存储级（输入级 0 / 输出级 1）。

    规格（与可见测试的寄存器写法不同，用列表槽位表达）：
      * 输出级空闲 <-> out_ready=1 或输出级为空；
      * 输入级空闲 <-> 输出级空闲或输入级为空；
      * 本拍被接收 <-> 输入级空闲且 in_valid=1；
      * 本拍被消费 <-> out_ready=1 且输出级非空；
      * out_valid = 输出级非空；out_data = 输出级数据（空时保持，测试屏蔽）；
      * occupancy = 两级非空计数。
    """

    def __init__(self) -> None:
        self.slots: list[int | None] = [None, None]

    def step(self, *, rst: int, in_valid: int, in_data: int, out_ready: int) -> dict[str, int]:
        if rst:
            self.slots = [None, None]
            return {
                "in_ready": 1,
                "out_valid": 0,
                "out_data": 0,
                "occupancy": 0,
                "accepted": 0,
                "emitted": None,
            }

        in_stage, out_stage = self.slots[0], self.slots[1]
        out_free = bool(out_ready) or out_stage is None
        in_free = out_free or in_stage is None
        accepted = int(bool(in_free) and bool(in_valid))
        emitted = out_stage if (out_stage is not None and out_ready) else None

        new_out = in_stage if out_free else out_stage
        if accepted:
            new_in = in_data & 0xFF
        elif in_stage is not None and out_free:
            new_in = None
        else:
            new_in = in_stage
        self.slots = [new_in, new_out]

        post_out_free = bool(out_ready) or self.slots[1] is None
        return {
            "in_ready": int(post_out_free or self.slots[0] is None),
            "out_valid": int(self.slots[1] is not None),
            "out_data": 0 if self.slots[1] is None else self.slots[1],
            "occupancy": sum(1 for slot in self.slots if slot is not None),
            "accepted": accepted,
            "emitted": emitted,
        }


def _observed(values: dict[str, int]) -> tuple[int, int, int, int]:
    """out_valid=0 时 out_data 属于"保持上一拍"的无关值，比较前屏蔽为 -1。"""
    out_valid = values["out_valid"]
    return (
        values["in_ready"],
        out_valid,
        values["out_data"] if out_valid else -1,
        values["occupancy"],
    )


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
    dut.in_valid.value = 0
    dut.in_data.value = 0
    dut.out_ready.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _drive(dut, *, rst: int, in_valid: int, in_data: int, out_ready: int) -> dict[str, int]:
    dut.rst.value = rst
    dut.in_valid.value = in_valid
    dut.in_data.value = in_data & 0xFF
    dut.out_ready.value = out_ready
    # in_ready 组合依赖本拍 out_ready，必须在沿前读，才是"本拍是否被接收"的依据。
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


@cocotb.test()
async def test_random_protocol_matches_stage_model(dut):
    """固定种子 120 拍随机握手：逐拍输出与两级模型比对，结束后数据完整。"""
    seed = _seed()
    rng = random.Random(seed)
    model = StageModel()
    await _start_clock(dut)
    await _pulse_reset(dut)

    pushed: list[int] = []
    popped: list[int] = []
    for index in range(120):
        in_valid = 1 if rng.random() < 0.60 else 0
        in_data = rng.randrange(256)
        out_ready = 1 if rng.random() < 0.50 else 0
        want = model.step(rst=0, in_valid=in_valid, in_data=in_data, out_ready=out_ready)
        sample = await _drive(dut, rst=0, in_valid=in_valid, in_data=in_data, out_ready=out_ready)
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

    assert popped == pushed[: len(popped)], (
        f"已输出的数据必须与接收顺序一致：pushed={pushed} popped={popped}"
    )


@cocotb.test()
async def test_reset_mid_flight(dut):
    """两级都有数据时复位：立即清空，输出不再有效，之后可正常重新接收。"""
    await _start_clock(dut)
    await _pulse_reset(dut)
    await _drive(dut, rst=0, in_valid=1, in_data=0x31, out_ready=0)
    filled = await _drive(dut, rst=0, in_valid=1, in_data=0x32, out_ready=0)
    assert filled["occupancy"] == 2 and filled["out_data"] == 0x31

    cleared = await _drive(dut, rst=1, in_valid=1, in_data=0x99, out_ready=1)
    assert cleared["occupancy"] == 0, f"复位拍 occupancy 应为 0，实际 {cleared['occupancy']}"
    assert cleared["out_valid"] == 0, "复位拍 out_valid 应为 0"
    assert cleared["in_ready"] == 1
    assert cleared["out_data"] == 0, f"复位拍 out_data 应为 0，实际 {cleared['out_data']:#04x}"

    after = await _drive(dut, rst=0, in_valid=1, in_data=0x41, out_ready=0)
    assert after["occupancy"] == 1
    visible = await _drive(dut, rst=0, in_valid=0, in_data=0, out_ready=0)
    assert visible["out_valid"] == 1 and visible["out_data"] == 0x41, (
        "复位后重新接收的数据应完整输出"
    )


@cocotb.test()
async def test_output_order_with_ready_gaps(dut):
    """输出通道按不定长空隙消费：数据顺序严格等于接收顺序。"""
    data = [0x10, 0x11, 0x12, 0x13, 0x14, 0x15]
    pattern = [0, 1, 0, 0, 1, 1, 0, 1, 1, 0, 1, 1]
    await _start_clock(dut)
    await _pulse_reset(dut)

    sent: list[int] = []
    received: list[int] = []
    next_index = 0
    prev_out_valid = 0
    prev_out_data = 0

    for cycle, out_ready in enumerate(pattern):
        in_valid = 1 if next_index < len(data) else 0
        in_data = data[next_index] if in_valid else 0
        sample = await _drive(
            dut, rst=0, in_valid=in_valid, in_data=in_data, out_ready=out_ready
        )
        if prev_out_valid and out_ready:
            received.append(prev_out_data)
        # 接收与否以本拍沿前的 in_ready 为准（它依赖本拍 out_ready）。
        if in_valid and sample["in_ready_pre"]:
            sent.append(in_data)
            next_index += 1
        prev_out_valid = sample["out_valid"]
        prev_out_data = sample["out_data"]

    for _ in range(4):
        sample = await _drive(dut, rst=0, in_valid=0, in_data=0, out_ready=1)
        if prev_out_valid:
            received.append(prev_out_data)
        prev_out_valid = sample["out_valid"]
        prev_out_data = sample["out_data"]

    assert sent == data, f"准备阶段应把全部数据送入，实际 {sent}"
    assert received == data, f"输出顺序不匹配：期望 {data}，实际 {received}"


@cocotb.test()
async def test_no_duplicate_or_loss(dut):
    """连续 24 拍 push 与稀疏 pop 后排空：输出序列必须与接收序列逐项相等。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    pushed: list[int] = []
    popped: list[int] = []
    prev_out_valid = 0
    prev_out_data = 0

    for cycle in range(24):
        in_data = 0x80 + cycle
        out_ready = 1 if cycle % 3 == 2 else 0
        sample = await _drive(
            dut, rst=0, in_valid=1, in_data=in_data, out_ready=out_ready
        )
        if prev_out_valid and out_ready:
            popped.append(prev_out_data)
        # 生产者持续置 in_valid=1，是否真被接收只看本拍沿前的 in_ready。
        if sample["in_ready_pre"]:
            pushed.append(in_data)
        prev_out_valid = sample["out_valid"]
        prev_out_data = sample["out_data"]

    for _ in range(2):
        sample = await _drive(dut, rst=0, in_valid=0, in_data=0, out_ready=1)
        if prev_out_valid:
            popped.append(prev_out_data)
        prev_out_valid = sample["out_valid"]
        prev_out_data = sample["out_data"]

    assert len(popped) == len(pushed), (
        f"数据丢失或重复：pushed={len(pushed)} popped={len(popped)}"
    )
    assert popped == pushed, f"输出顺序不匹配：pushed={pushed} popped={popped}"
