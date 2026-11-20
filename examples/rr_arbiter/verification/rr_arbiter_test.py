"""rr_arbiter 可见测试集（7 个用例）。

证据规则（AGENTS.md 红线 1）：本文件不产生任何 "PASS" 字样；通过与否只由
cocotb 生成的 ``results.xml`` 计数决定。用例数量固定为 ``EXPECTED_TEST_COUNT``。
"""

from __future__ import annotations

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

CLK_PERIOD_NS = 10
EXPECTED_TEST_COUNT = 7


async def _start_clock(dut) -> None:
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")


async def _reset(dut, cycles: int = 2) -> None:
    dut.rst.value = 1
    dut.req.value = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        await NextTimeStep()


async def _cycle(dut, *, rst: int = 0, req: int = 0) -> dict[str, int]:
    """驱动一拍；grant 是寄存器输出，沿后采样即本拍仲裁结果。"""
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
async def test_reset_is_idle(dut):
    """复位期间即使有请求也不授权：grant=0、active=0、ptr=0。"""
    await _start_clock(dut)
    dut.rst.value = 1
    dut.req.value = 0xF
    for index in range(3):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.grant.value) == 0, f"复位第 {index} 拍 grant 应为 0"
        assert int(dut.active.value) == 0, f"复位第 {index} 拍 active 应为 0"
        assert int(dut.ptr.value) == 0, f"复位第 {index} 拍 ptr 应为 0"
        await NextTimeStep()


@cocotb.test()
async def test_single_request_granted(dut):
    """只有一个请求时直接授权给它，并把指针推向下一位。"""
    await _start_clock(dut)
    await _reset(dut)

    sample = await _cycle(dut, req=0b0010)
    assert sample["grant"] == 0b0010, f"grant 期望 0b0010，实际 {sample['grant']:#06b}"
    assert sample["active"] == 1
    assert sample["ptr"] == 2, f"ptr 期望 2，实际 {sample['ptr']}"


@cocotb.test()
async def test_fairness_under_sustained_load(dut):
    """四路持续请求时严格轮转：0→1→2→3 循环两次。"""
    await _start_clock(dut)
    await _reset(dut)

    expected = [0b0001, 0b0010, 0b0100, 0b1000] * 2
    got = []
    for _ in expected:
        sample = await _cycle(dut, req=0xF)
        got.append(sample["grant"])
    assert got == expected, f"轮转顺序不匹配：期望 {expected}，实际 {got}"


@cocotb.test()
async def test_no_request_no_grant(dut):
    """无请求时 grant=0、active=0，且 ptr 保持不变。"""
    await _start_clock(dut)
    await _reset(dut)

    for index in range(4):
        sample = await _cycle(dut, req=0)
        assert sample["grant"] == 0, f"第 {index} 拍无请求却授权 {sample['grant']:#06b}"
        assert sample["active"] == 0
        assert sample["ptr"] == 0, f"第 {index} 拍 ptr 应保持 0，实际 {sample['ptr']}"


@cocotb.test()
async def test_priority_respects_pointer(dut):
    """指针为 1 时优先 1/2/3/0：req=1100 应先 2 再 3。"""
    await _start_clock(dut)
    await _reset(dut)
    await _cycle(dut, req=0xF)  # ptr: 0 -> 1

    sample = await _cycle(dut, req=0b1100)
    assert sample["grant"] == 0b0100, f"ptr=1 时应先授权 bit2，实际 {sample['grant']:#06b}"
    assert sample["ptr"] == 3

    sample = await _cycle(dut, req=0b1100)
    assert sample["grant"] == 0b1000, f"ptr=3 时应授权 bit3，实际 {sample['grant']:#06b}"
    assert sample["ptr"] == 0


@cocotb.test()
async def test_grant_is_subset_of_request(dut):
    """遍历 16 种请求组合：grant 一热且必须是 req 的子集。"""
    await _start_clock(dut)
    await _reset(dut)

    for req in range(16):
        for _ in range(2):
            sample = await _cycle(dut, req=req)
            grant = sample["grant"]
            assert grant & ~req == 0, f"req={req:#06b} 时授权位不在请求里：{grant:#06b}"
            assert bin(grant).count("1") <= 1, f"grant 不是一热：{grant:#06b}"
            assert sample["active"] == (1 if grant else 0), (
                f"active 与 grant 不一致：grant={grant:#06b} active={sample['active']}"
            )
            if req:
                assert grant != 0, f"req={req:#06b} 非空却未授权"


@cocotb.test()
async def test_pointer_advances_after_grant(dut):
    """指针严格等于被授权者 + 1（模 4）。"""
    await _start_clock(dut)
    await _reset(dut)

    for bit in (0, 1, 2, 3):
        sample = await _cycle(dut, req=1 << bit)
        assert sample["grant"] == 1 << bit, f"bit{bit} 未被授权：{sample['grant']:#06b}"
        assert sample["ptr"] == (bit + 1) % 4, (
            f"bit{bit} 授权后 ptr 期望 {(bit + 1) % 4}，实际 {sample['ptr']}"
        )
