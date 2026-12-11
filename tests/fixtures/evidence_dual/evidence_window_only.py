"""单记录器取证测试台：只有 FailureRecorder 会失败。

用于验证 **FailureWindow 存在而 CycleTrace 缺失** 时的口径：CycleBench 一次都不失败，
因此不会写出 ``cycle_trace.json``；调试输入必须说"周期轨迹未写出"，而不是把两份证据
一起说成不存在。命名同样避开 ``*_test.py``，见 ``evidence_dual_bench.py`` 的说明。

红线 4：不修改任何既有测试或 Reference Model；FIFO golden 语义原样使用。
"""
from __future__ import annotations

from typing import Any

import cocotb

from app.verification.drivers import CycleDriver

#: 与 examples/fifo/spec.yaml 的 golden 参数一致。
INPUTS = {"rst": 1, "wr_en": 0, "rd_en": 0, "din": 0}
OUTPUTS = ("dout", "full", "empty")


@cocotb.test()
async def test_failure_window(dut: Any) -> None:
    """期望 full=1 而复位后必然为 0 → 只写 failure_context.json。"""
    driver = CycleDriver(dut, "clk", OUTPUTS)
    await driver.step(dict(INPUTS), {"dout": 0, "full": 1, "empty": 1})
