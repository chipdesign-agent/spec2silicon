"""双记录器取证测试台：同一次仿真里同时跑 FailureRecorder 与 CycleBench。

这不是生产套件，也不替代任何既有测试；它只为 Stage B 的契约分裂修复提供**真实仿真**
证据：两个记录器都走各自生产模块的写入路径（``FailureRecorder.check`` 与
``CycleBench.check``），靠故意给出与 golden RTL 不符的期望来触发落盘。

命名刻意避开 ``*_test.py``：pytest 的 ``testpaths=tests`` 会把 ``*_test.py`` 当用例
收集，而这里的协程需要仿真器才能执行。运行侧由 ``CocotbRunner`` 按
``TEST_MODULE=<文件名去扩展名>`` 载入，与生产测试台同一条路径。

红线 4：本文件不修改任何既有测试或 Reference Model；FIFO golden 语义原样使用。
"""
from __future__ import annotations

from typing import Any

import cocotb

from app.verification.drivers import CycleDriver
from app.verification.packages.drivers import CycleBench
from app.verification.packages.fifo_model import FifoModel

#: 与 examples/fifo/spec.yaml 的 golden 参数一致。
INPUTS = {"rst": 1, "wr_en": 0, "rd_en": 0, "din": 0}
OUTPUTS = ("dout", "full", "empty")


@cocotb.test()
async def test_failure_window(dut: Any) -> None:
    """FailureRecorder 路径：期望 full=1 而复位后必然为 0 → 写 failure_context.json。"""
    driver = CycleDriver(dut, "clk", OUTPUTS)
    # 期望里 full=1 与 FIFO golden 语义（复位后 count=0 → full=0）矛盾，
    # 目的是确定性地触发一次 SIMULATION_MISMATCH 现场，而不是验证 RTL。
    await driver.step(dict(INPUTS), {"dout": 0, "full": 1, "empty": 1})


@cocotb.test()
async def test_cycle_trace(dut: Any) -> None:
    """CycleBench 路径：真实推进若干拍后期望 full=1 → 写 cycle_trace.json。"""
    bench = CycleBench(dut, model=FifoModel(8, 16), clock="clk",
                       inputs=dict(INPUTS), outputs=OUTPUTS)
    await bench.step(rst=1, wr_en=0, rd_en=0)
    await bench.step(rst=0, wr_en=0, rd_en=0)
    for value in range(6):
        await bench.step(wr_en=1, rd_en=0, din=value)
    # DEPTH=16，只写了 6 拍：full 必然为 0，这里故意要求 1 以留下周期轨迹。
    bench.check({"full": 1})
