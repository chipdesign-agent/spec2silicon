"""decoder_3to8 可见测试（CirFix 适配，Phase E1）。

语义（来自上游 README/tb 与本项目 spec.yaml）：en=1 时 8 个低有效输出中恰好一个为 0，
由 {A,B,C} 选择；en=0 时全部为 1。本文件不产出任何 "PASS" 字样，结论只看 results.xml。
"""

from __future__ import annotations

import cocotb
from cocotb.triggers import Timer

SETTLE_NS = 1
EXPECTED_TEST_COUNT = 5


def _y(dut) -> int:
    """把 Y7..Y0 拼成 8 位整数（Y7 是最高位）。"""
    value = 0
    for index in range(8):
        value |= int(getattr(dut, f"Y{index}").value) << index
    return value


async def _apply(dut, *, en: int, addr: int) -> int:
    dut.en.value = en
    dut.A.value = (addr >> 2) & 1
    dut.B.value = (addr >> 1) & 1
    dut.C.value = addr & 1
    await Timer(SETTLE_NS, unit="ns")
    return _y(dut)


def _expected(*, en: int, addr: int) -> int:
    if not en:
        return 0xFF
    return (~(1 << addr)) & 0xFF


@cocotb.test()
async def test_disabled_outputs_high(dut):
    """en=0 时无论地址是什么，8 个输出必须全为 1。"""
    for addr in range(8):
        got = await _apply(dut, en=0, addr=addr)
        assert got == 0xFF, f"en=0 addr={addr} 期望 0xFF，实际 {got:#04x}"


@cocotb.test()
async def test_enabled_selects_single_low(dut):
    """en=1 时地址 0..7 各自只把对应输出拉低。"""
    for addr in range(8):
        got = await _apply(dut, en=1, addr=addr)
        want = _expected(en=1, addr=addr)
        assert got == want, f"en=1 addr={addr} 期望 {want:#04x}，实际 {got:#04x}"


@cocotb.test()
async def test_output_table(dut):
    """逐条对照查表（与上游 tb 的激励序列一致：地址 0/2/4/6）。"""
    table = {0: 0xFE, 2: 0xFB, 4: 0xEF, 6: 0xBF}
    for addr, want in table.items():
        got = await _apply(dut, en=1, addr=addr)
        assert got == want, f"addr={addr} 期望 {want:#04x}，实际 {got:#04x}"


@cocotb.test()
async def test_address_change_updates_output(dut):
    """地址连续变化时输出必须跟着变化，不能停在旧值。"""
    sequence = [3, 5, 0, 7]
    for addr in sequence:
        got = await _apply(dut, en=1, addr=addr)
        want = _expected(en=1, addr=addr)
        assert got == want, f"切换 addr={addr} 后期望 {want:#04x}，实际 {got:#04x}"


@cocotb.test()
async def test_enable_gates_all_outputs(dut):
    """同一地址下反复开/关使能：关时全 1，开时只有一个 0。"""
    addr = 5
    for en in (1, 0, 1, 0):
        got = await _apply(dut, en=en, addr=addr)
        want = _expected(en=en, addr=addr)
        assert got == want, f"en={en} addr={addr} 期望 {want:#04x}，实际 {got:#04x}"
