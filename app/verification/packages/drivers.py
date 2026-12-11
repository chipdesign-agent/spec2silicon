"""增强包公共采样驱动：固定端口、确定周期、独立模型与有界失败窗口。"""
from __future__ import annotations

import json
import os
import random
from collections import deque
from pathlib import Path
from typing import Any

from cocotb.triggers import Timer

from app.tools.eda.cycle_trace import CYCLE_TRACE_FILENAME, CycleTrace
from app.verification.packages.catalog import select_parameters


def execution_configuration(design: str) -> dict[str, Any]:
    raw = os.environ.get("CDA_RUN_CONFIG")
    if not raw:
        raise ValueError("增强测试缺少完整工程执行配置")
    path = Path(raw)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
        raise ValueError("增强测试执行配置不可读")
    config = json.loads(path.read_bytes())
    if (
        config.get("schema_version") != 1
        or config.get("design") != design
        or config.get("verification_package") != "enhanced-v1"
    ):
        raise ValueError("增强测试配置身份不一致")
    select_parameters(design, "enhanced-v1", config.get("parameters", {}))
    if type(config.get("seed")) is not int:
        raise ValueError("增强测试种子未登记")
    return config


def pattern_values(name: str, width: int, count: int, rng: random.Random) -> list[int]:
    mask = (1 << width) - 1
    if name == "zero":
        return [0] * count
    if name == "ones":
        return [mask] * count
    if name == "alternating":
        return [(0xAAAA if index % 2 else 0x5555) & mask for index in range(count)]
    if name == "walking":
        return [1 << (index % width) for index in range(count)]
    if name == "seeded":
        return [rng.randrange(mask + 1) for _ in range(count)]
    raise ValueError("未登记数据模式")


class CycleBench:
    def __init__(self, dut: Any, *, model: Any, clock: str, inputs: dict[str, int],
                 outputs: tuple[str, ...], combinational: bool = False) -> None:
        self.dut = dut
        self.model = model
        self.clock = clock
        self.inputs = dict(inputs)
        self.output_names = outputs
        self.combinational = combinational
        self.cycle = 0
        self.history: deque[dict[str, Any]] = deque(maxlen=32)
        getattr(dut, clock).value = 0
        for name, value in self.inputs.items():
            getattr(dut, name).value = value

    def sample(self) -> dict[str, int]:
        return {name: int(getattr(self.dut, name).value) for name in self.output_names}

    def check(self, expected: dict[str, int]) -> dict[str, int]:
        observed = self.sample()
        checked = dict(expected)
        if "BVALID" in checked and not checked["BVALID"]:
            checked.pop("BRESP", None)
        if "RVALID" in checked and not checked["RVALID"]:
            checked.pop("RDATA", None)
            checked.pop("RRESP", None)
        self.history.append({"cycle": self.cycle, "inputs": dict(self.inputs), "observed": observed})
        for name, value in checked.items():
            if observed[name] != value:
                self._record_trace()
                raise AssertionError(f"{name} 周期{self.cycle}：实际{observed[name]}，期望{value}")
        return observed

    def _record_trace(self) -> None:
        """按 schema 2 写独立周期轨迹；与 FailureRecorder 的现场互不覆盖。

        写完即校验：构造 :class:`CycleTrace` 时就把不合法的数据挡在落盘之前，
        免得产出一个只有自己能读、下游 ``load_cycle_trace`` 必拒的文件。
        """
        location = os.environ.get("CDA_CYCLE_TRACE") or CYCLE_TRACE_FILENAME
        target = Path(location)
        if target.name != CYCLE_TRACE_FILENAME or target.parent.resolve() != Path.cwd().resolve():
            raise ValueError("周期轨迹只能写入当前运行目录的 cycle_trace.json")
        trace = CycleTrace(
            schema_version=2, source="cycle_bench",
            visibility=os.environ.get("CDA_TEST_VISIBILITY", "hidden"),
            cycles=tuple(self.history), failure_cycle=self.cycle,
        )
        # 一个仿真包含多个用例时保留首个失败，不覆盖已有证据。
        try:
            with target.open("x", encoding="utf-8") as stream:
                json.dump(trace.model_dump(mode="json"), stream, sort_keys=True,
                          ensure_ascii=False, separators=(",", ":"))
                stream.write("\n")
        except FileExistsError:
            return

    async def drive(self, **changes: int) -> None:
        """在低电平稳定输入，允许区分 access 等待与完成沿前的复位。"""
        if not set(changes) <= set(self.inputs):
            raise ValueError("驱动输入未登记")
        getattr(self.dut, self.clock).value = 0
        self.inputs.update(changes)
        for name, value in self.inputs.items():
            getattr(self.dut, name).value = value
        await Timer(5, unit="ns")
        if self.combinational:
            if self.inputs.get("PRESETn") == 0:
                self.model.step(**self.inputs)
            if self.cycle > 0 or self.inputs.get("PRESETn") == 0:
                self.check(self.model.outputs(**self.inputs))
        else:
            before = self.model.outputs
            if callable(before):
                before = before(self.inputs.get("ARESETn", 1))
            # 低有效异步复位在时钟沿前已经生效。
            if self.inputs.get("ARESETn") == 0:
                self.model.step(**self.inputs)
                before = self.model.outputs(0)
            if self.cycle > 0 or self.inputs.get("ARESETn") == 0:
                self.check(before)

    async def step(self, **changes: int) -> dict[str, int]:
        await self.drive(**changes)
        expected = self.model.step(**self.inputs)
        getattr(self.dut, self.clock).value = 1
        self.cycle += 1
        await Timer(5, unit="ns")
        if self.combinational:
            return self.check(self.model.outputs(**self.inputs))
        return self.check(expected)

    async def idle(self, cycles: int, **changes: int) -> dict[str, int]:
        observed = self.sample()
        for _ in range(cycles):
            observed = await self.step(**changes)
        return observed
