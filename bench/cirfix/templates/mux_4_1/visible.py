"""mux_4to1_case 可见测试（CirFix 适配，Phase E1）。

语义：纯组合 4 选 1（sel 0..3 → a/b/c/d），输出位宽 4 位。
"""

from __future__ import annotations

import cocotb
from cocotb.triggers import Timer

SETTLE_NS = 1
EXPECTED_TEST_COUNT = 4


async def _apply(dut, *, a: int, b: int, c: int, d: int, sel: int) -> int:
    dut.a.value = a & 0xF
    dut.b.value = b & 0xF
    dut.c.value = c & 0xF
    dut.d.value = d & 0xF
    dut.sel.value = sel & 0x3
    await Timer(SETTLE_NS, unit="ns")
    return int(dut.out.value)


@cocotb.test()
async def test_selects_a(dut):
    """sel=0 选 a。"""
    got = await _apply(dut, a=0xA, b=0xB, c=0xC, d=0xD, sel=0)
    assert got == 0xA, f"sel=0 期望 0xA，实际 {got:#x}"


@cocotb.test()
async def test_selects_bcd(dut):
    """sel=1/2/3 分别选 b/c/d。"""
    for sel, want in ((1, 0xB), (2, 0xC), (3, 0xD)):
        got = await _apply(dut, a=0xA, b=0xB, c=0xC, d=0xD, sel=sel)
        assert got == want, f"sel={sel} 期望 {want:#x}，实际 {got:#x}"


@cocotb.test()
async def test_input_change_updates_output(dut):
    """被选中输入变化时输出跟着变化。"""
    for value in (0x1, 0x9, 0x5):
        got = await _apply(dut, a=value, b=0, c=0, d=0, sel=0)
        assert got == value, f"a={value:#x} 时期望 {value:#x}，实际 {got:#x}"


@cocotb.test()
async def test_sweep_all_selects(dut):
    """四个选择脚逐一切换，每个都必须取到对应输入。"""
    data = (0x3, 0x6, 0x9, 0xC)
    for sel in range(4):
        got = await _apply(dut, a=data[0], b=data[1], c=data[2], d=data[3], sel=sel)
        assert got == data[sel], f"sel={sel} 期望 {data[sel]:#x}，实际 {got:#x}"
