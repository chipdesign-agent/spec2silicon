"""单记录器取证测试台：只有 CycleBench 会失败。

用于验证 **CycleTrace 存在而 FailureWindow 缺失** 时的口径：FailureRecorder 一次都不
失败，因此不会写出 ``failure_context.json``；这正是 Stage A 钉死的旧假陈述场景——
"测试侧没有写出信号采样"曾把整份 CycleBench 证据一起否掉。命名避开 ``*_test.py``。

红线 4：不修改任何既有测试或 Reference Model；FIFO golden 语义原样使用。
"""
from __future__ import annotations

from typing import Any

import cocotb

from app.verification.packages.drivers import CycleBench
from app.verification.packages.fifo_model import FifoModel

#: 与 examples/fifo/spec.yaml 的 golden 参数一致。
INPUTS = {"rst": 1, "wr_en": 0, "rd_en": 0, "din": 0}
OUTPUTS = ("dout", "full", "empty")


@cocotb.test()
async def test_cycle_trace(dut: Any) -> None:
    """真实推进若干拍后期望 full=1 → 只写 cycle_trace.json。"""
    bench = CycleBench(dut, model=FifoModel(8, 16), clock="clk",
                       inputs=dict(INPUTS), outputs=OUTPUTS)
    await bench.step(rst=1, wr_en=0, rd_en=0)
    await bench.step(rst=0, wr_en=0, rd_en=0)
    for value in range(6):
        await bench.step(wr_en=1, rd_en=0, din=value)
    # DEPTH=16，只写了 6 拍：full 必然为 0，这里故意要求 1 以留下周期轨迹。
    bench.check({"full": 1})
