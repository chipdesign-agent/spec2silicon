"""fsm_full 可见测试（CirFix 适配，Phase E1）。

语义：4 通道固定优先级仲裁器。reset 高有效；IDLE 下按 req_0>req_1>req_2>req_3
进入对应 GNT 状态；GNT 状态在请求保持期间保持，请求撤销后回 IDLE。
grant 是寄存器、由"上一拍状态"译码，因此比请求晚一拍；回 IDLE 后 grant 再晚一拍清零。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

CLK_PERIOD_NS = 10
SETTLE_NS = 2
EXPECTED_TEST_COUNT = 5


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
async def test_reset_clears_grants(dut):
    """reset=1 的沿后所有 grant 为 0，且复位优先于请求。"""
    await _start_clock(dut)
    got = await _cycle(dut, reset=1, reqs=(1, 1, 1, 1))
    assert got == 0, f"复位后期望 0，实际 {got:#04b}"
    got = await _cycle(dut, reset=1, reqs=(0, 0, 0, 1))
    assert got == 0, f"复位期间即使 req_3=1 也期望 0，实际 {got:#04b}"


@cocotb.test()
async def test_grant_one_cycle_after_state(dut):
    """req_0 拉起后第二拍 gnt_0 才为 1（grant 由旧 state 译码）。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    first = await _cycle(dut, reset=0, reqs=(1, 0, 0, 0))
    assert first == 0, f"进入 GNT0 的那一拍 grant 应为 0，实际 {first:#04b}"
    second = await _cycle(dut, reset=0, reqs=(1, 0, 0, 0))
    assert second == 0b0001, f"第二拍应 gnt_0=1，实际 {second:#04b}"


@cocotb.test()
async def test_priority_order(dut):
    """IDLE 下多请求同时有效，必须按 req_0 > req_1 > req_2 > req_3 授权。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    await _cycle(dut, reset=0, reqs=(1, 1, 1, 1))
    got = await _cycle(dut, reset=0, reqs=(1, 1, 1, 1))
    assert got == 0b0001, f"全请求时期望 gnt_0，实际 {got:#04b}"
    await _cycle(dut, reset=1)
    await _cycle(dut, reset=0, reqs=(0, 1, 1, 1))
    got = await _cycle(dut, reset=0, reqs=(0, 1, 1, 1))
    assert got == 0b0010, f"req_1..3 请求时期望 gnt_1，实际 {got:#04b}"
    await _cycle(dut, reset=1)
    await _cycle(dut, reset=0, reqs=(0, 0, 1, 1))
    got = await _cycle(dut, reset=0, reqs=(0, 0, 1, 1))
    assert got == 0b0100, f"req_2/3 请求时期望 gnt_2，实际 {got:#04b}"


@cocotb.test()
async def test_grant_holds_while_requested(dut):
    """请求保持期间 grant 必须持续有效（不得每隔一拍闪断）。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    await _cycle(dut, reset=0, reqs=(0, 0, 0, 1))
    await _cycle(dut, reset=0, reqs=(0, 0, 0, 1))
    for cycle in range(4):
        got = await _cycle(dut, reset=0, reqs=(0, 0, 0, 1))
        assert got == 0b1000, f"第 {cycle} 拍保持期望 gnt_3，实际 {got:#04b}"


@cocotb.test()
async def test_release_returns_to_idle(dut):
    """请求撤销后 grant 再保持一拍然后清零，之后新请求可重新授权。"""
    await _start_clock(dut)
    await _cycle(dut, reset=1)
    await _cycle(dut, reset=0, reqs=(1, 0, 0, 0))
    assert await _cycle(dut, reset=0, reqs=(1, 0, 0, 0)) == 0b0001
    got = await _cycle(dut, reset=0, reqs=(0, 0, 0, 0))
    assert got == 0b0001, f"撤销请求当拍 grant 仍需保持，实际 {got:#04b}"
    got = await _cycle(dut, reset=0, reqs=(0, 0, 0, 0))
    assert got == 0, f"撤销请求第二拍 grant 应清零，实际 {got:#04b}"
    await _cycle(dut, reset=0, reqs=(0, 0, 1, 0))
    got = await _cycle(dut, reset=0, reqs=(0, 0, 1, 0))
    assert got == 0b0100, f"清空后新请求应重新授权 gnt_2，实际 {got:#04b}"
