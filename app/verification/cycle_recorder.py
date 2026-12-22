"""legacy 逐周期驱动共用的周期轨迹记录器（schema 2）。

与 :class:`~app.verification.packages.drivers.CycleBench` 写同一个文件名、同一套
契约，但 ``source`` 如实记为 ``cycle_driver``——两者是不同生产者，判读侧不得混同。

本模块不 import cocotb：记录器只接收已经取好的整数值，采样与时序由各驱动自己负责，
这样它既能进测试台，也能在没有仿真器的单测里直接验证落盘契约。
"""
from __future__ import annotations

import json
import os
from collections import deque
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.tools.eda.cycle_trace import CYCLE_RECORD_LIMIT, CYCLE_TRACE_FILENAME, CycleTrace


class CycleTraceRecorder:
    """记录最近 32 个周期的 ``inputs`` / ``observed``；失败时写 ``cycle_trace.json``。"""

    def __init__(self) -> None:
        self.history: deque[dict[str, Any]] = deque(maxlen=CYCLE_RECORD_LIMIT)
        self.cycle = 0

    def record(self, inputs: Mapping[str, int], observed: Mapping[str, int]) -> None:
        """追加一个自检周期；``cycle`` 是测试侧序号，不是波形时间。"""
        self.history.append({
            "cycle": self.cycle,
            "inputs": {name: int(value) for name, value in inputs.items()},
            "observed": {name: int(value) for name, value in observed.items()},
        })
        self.cycle += 1

    def capture(self) -> None:
        """按 schema 2 落盘；没有记录时不写文件，已有证据时不覆盖（保留首个失败）。"""
        if not self.history:
            return
        location = os.environ.get("CDA_CYCLE_TRACE") or CYCLE_TRACE_FILENAME
        target = Path(location)
        if target.name != CYCLE_TRACE_FILENAME or target.parent.resolve() != Path.cwd().resolve():
            raise ValueError("周期轨迹只能写入当前运行目录的 cycle_trace.json")
        trace = CycleTrace(
            schema_version=2, source="cycle_driver",
            visibility=os.environ.get("CDA_TEST_VISIBILITY", "hidden"),
            cycles=tuple(self.history), failure_cycle=self.history[-1]["cycle"],
        )
        # 写完即校验：构造 CycleTrace 时就把不合法数据挡在落盘之前。
        try:
            with target.open("x", encoding="utf-8") as stream:
                json.dump(trace.model_dump(mode="json"), stream, sort_keys=True,
                          ensure_ascii=False, separators=(",", ":"))
                stream.write("\n")
        except FileExistsError:
            return
