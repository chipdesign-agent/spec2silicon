"""rr_arbiter 隐藏测试集（4 个用例）——与可见测试独立实现。

覆盖：长跑公平性、指针模 4 回绕、空闲保持指针、固定种子随机比对。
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


class ArbiterModel:
    """按 ptr 起始的轮转顺序独立实现（不读取 RTL）。"""

    def __init__(self) -> None:
        self.ptr = 0
        self.grant = 0

    def step(self, *, rst: int, req: int) -> tuple[int, int]:
        if rst:
            self.ptr = 0
            self.grant = 0
            return self.grant, self.ptr
        for offset in range(4):
            index = (self.ptr + offset) % 4
            if req & (1 << index):
                self.grant = 1 << index
                self.ptr = (index + 1) % 4
                return self.grant, self.ptr
        self.grant = 0
        return self.grant, self.ptr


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
    dut.req.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _drive(dut, *, rst: int, req: int) -> dict[str, int]:
    dut.rst.value = rst
    dut.req.value = req & 0xF
    await RisingEdge(dut.clk)
    await ReadOnly()
    sample = {
        "grant": int(dut.grant.value),
        "active": int(dut.active.value),
        "ptr": int(dut.ptr.value),
    }
    await NextTimeStep()
    return sample


@cocotb.test()
async def test_fairness_long_run(dut):
    """16 拍持续全请求：授权顺序必须是 4 个完整轮转（无饥饿）。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    expected = [0b0001, 0b0010, 0b0100, 0b1000] * 4
    got = []
    for _ in expected:
        sample = await _drive(dut, rst=0, req=0xF)
        got.append(sample["grant"])
    assert got == expected, f"长跑轮转不匹配：{got}"


@cocotb.test()
async def test_pointer_wraps_modulo_four(dut):
    """ptr 序列 0→1→2→3→0 必须严格按模 4 回绕。"""
    await _start_clock(dut)
    await _pulse_reset(dut)

    expected_ptr = [1, 2, 3, 0, 1, 2, 3, 0]
    got_ptr = []
    for _ in expected_ptr:
        sample = await _drive(dut, rst=0, req=0xF)
        got_ptr.append(sample["ptr"])
    assert got_ptr == expected_ptr, f"ptr 回绕序列不匹配：{got_ptr}"


@cocotb.test()
async def test_idle_keeps_pointer(dut):
    """把 ptr 推到 2 后长时间无请求：ptr 必须保持 2，且 grant 一直为 0。"""
    await _start_clock(dut)
    await _pulse_reset(dut)
    parked = await _drive(dut, rst=0, req=0b0110)  # ptr=0 优先 1，授权 bit1 -> ptr=2
    assert parked["ptr"] == 2, f"准备阶段 ptr 应为 2，实际 {parked['ptr']}"

    for index in range(6):
        sample = await _drive(dut, rst=0, req=0)
        assert sample["ptr"] == 2, f"空闲第 {index} 拍 ptr 漂移为 {sample['ptr']}"
        assert sample["grant"] == 0
        assert sample["active"] == 0


@cocotb.test()
async def test_randomized_against_model(dut):
    """固定种子随机 60 拍，逐拍与独立模型比对 grant/active/ptr。"""
    seed = _seed()
    rng = random.Random(seed)
    model = ArbiterModel()
    await _start_clock(dut)
    await _pulse_reset(dut)

    for index in range(60):
        req = rng.randrange(16)
        want_grant, want_ptr = model.step(rst=0, req=req)
        sample = await _drive(dut, rst=0, req=req)
        got = (sample["grant"], sample["active"], sample["ptr"])
        want = (want_grant, 1 if want_grant else 0, want_ptr)
        assert got == want, (
            f"第 {index} 拍不匹配（seed={seed}）：grant/active/ptr 期望 {want}，"
            f"实际 {got}；req={req:#06b}"
        )
