"""decoder_3to8 隐藏测试（CirFix 适配，Phase E1）——独立实现，不共享可见测试的驱动代码。

用独立参考模型穷举 {en,A,B,C} 的 16 种组合，并检查一热性质与禁止残留。
"""

from __future__ import annotations

import cocotb
from cocotb.triggers import Timer

SETTLE_NS = 1
EXPECTED_TEST_COUNT = 4


def _vector(dut) -> int:
    bits = [int(getattr(dut, f"Y{index}").value) for index in range(8)]
    result = 0
    for index, bit in enumerate(bits):
        result |= bit << index
    return result


def _model(en: int, code: int) -> int:
    """参考模型：低有效译码；未使能时全 1。"""
    if en == 0:
        return 0xFF
    return 0xFF ^ (1 << code)


async def _drive(dut, en: int, code: int) -> int:
    dut.en.value = en
    dut.A.value = (code >> 2) & 1
    dut.B.value = (code >> 1) & 1
    dut.C.value = code & 1
    await Timer(SETTLE_NS, unit="ns")
    return _vector(dut)


@cocotb.test()
async def test_exhaustive_truth_table(dut):
    """穷举 16 种输入组合，逐条与参考模型比对。"""
    for en in (0, 1):
        for code in range(8):
            got = await _drive(dut, en, code)
            want = _model(en, code)
            assert got == want, f"en={en} code={code} 期望 {want:#04x}，实际 {got:#04x}"


@cocotb.test()
async def test_one_hot_when_enabled(dut):
    """使能时输出中 0 的个数恰好为 1（不允许两位同时为 0）。"""
    for code in range(8):
        got = await _drive(dut, 1, code)
        zeros = 8 - bin(got).count("1")
        assert zeros == 1, f"code={code} 输出 {got:#010b} 的 0 位数={zeros}"


@cocotb.test()
async def test_alternating_patterns(dut):
    """交替地址不能残留上一拍的位。"""
    for code in (0, 7, 1, 6, 2, 5, 3, 4):
        got = await _drive(dut, 1, code)
        assert got == _model(1, code), f"code={code} 期望 {_model(1, code):#04x}，实际 {got:#04x}"


@cocotb.test()
async def test_disable_wins_after_enable(dut):
    """先选通再关使能：关后所有输出必须回到 1。"""
    await _drive(dut, 1, 3)
    for code in (0, 4, 7):
        got = await _drive(dut, 0, code)
        assert got == 0xFF, f"en=0 code={code} 期望 0xFF，实际 {got:#04x}"
