"""新设计的确定性测试驱动与现场采集；不包含隐藏测试序列。"""
from __future__ import annotations

from typing import Any

from cocotb.triggers import Timer

from app.models.reference.apb_model import ApbModel
from app.models.reference.async_fifo_model import AsyncFifoModel
from app.models.reference.axi_lite_model import AxiLiteModel
from app.tools.eda.failure_window import FailureRecorder
from app.verification.cycle_recorder import CycleTraceRecorder


class CycleDriver:
    """在上升沿之前检查组合/当前寄存器输出，再推进一拍。"""
    def __init__(self, dut: Any, clock: str, signals: tuple[str, ...]) -> None:
        self.dut, self.clock = dut, clock
        self.recorder = FailureRecorder(signals)
        self.trace = CycleTraceRecorder()

    def _observed(self) -> dict[str, int]:
        """当前可读的监视信号；读不到的信号不进轨迹（schema 2 不接受 None）。"""
        observed: dict[str, int] = {}
        for name in self.recorder.signals:
            try:
                observed[name] = int(getattr(self.dut, name).value)
            except (AttributeError, ValueError):
                continue
        return observed

    async def step(
        self, inputs: dict[str, int], expected: dict[str, int] | None = None
    ) -> dict[str, int]:
        getattr(self.dut, self.clock).value = 0
        for name, value in inputs.items():
            getattr(self.dut, name).value = value
        await Timer(5, unit="ns")
        self.recorder.sample(self.dut)
        self.trace.record(inputs, self._observed())
        actual = {name: int(getattr(self.dut, name).value) for name in (expected or {})}
        if expected is not None:
            try:
                self.recorder.check(actual, expected)
            except AssertionError:
                # 两份证据各自落盘：现场由 FailureRecorder 写，轨迹由本驱动写。
                self.trace.capture()
                raise
        getattr(self.dut, self.clock).value = 1
        await Timer(5, unit="ns")
        getattr(self.dut, self.clock).value = 0
        return actual

    def require(self, condition: bool) -> None:
        if not condition:
            self.recorder.capture()
            self.trace.capture()
            raise AssertionError("协议或时序要求不满足")


class ApbDriver(CycleDriver):
    def __init__(self, dut: Any) -> None:
        super().__init__(dut, "PCLK", ("PSEL", "PENABLE", "PWRITE", "PADDR", "PWDATA",
                                      "PSTRB", "PRDATA", "PREADY", "PSLVERR"))
        self.model = ApbModel()

    async def tick(self, **values: int) -> dict[str, int]:
        inputs = dict(PRESETn=1, PSEL=0, PENABLE=0, PWRITE=0, PADDR=0, PWDATA=0,
                      PSTRB=15, irq_set=0)
        inputs.update(values)
        return await self.step(inputs, self.model.step(**inputs))

    async def transfer(self, address: int, *, write: bool = False, data: int = 0,
                       strobes: int = 15, irq_set: int = 0) -> dict[str, int]:
        result = {}
        for enable in (0, 1, 1):
            result = await self.tick(PSEL=1, PENABLE=enable, PWRITE=int(write),
                                    PADDR=address, PWDATA=data, PSTRB=strobes, irq_set=irq_set)
        return result


class AxiLiteDriver(CycleDriver):
    """五通道逐拍对照，事务超时有界，不启动并发协程。"""

    def __init__(self, dut: Any) -> None:
        super().__init__(dut, "ACLK", (
            "ARESETn", "AWVALID", "AWREADY", "AWADDR", "WVALID", "WREADY",
            "WDATA", "WSTRB", "BVALID", "BREADY", "BRESP", "ARVALID", "ARREADY",
            "ARADDR", "RVALID", "RREADY", "RRESP", "RDATA",
        ))
        self.model = AxiLiteModel()

    async def tick(self, **values: int) -> dict[str, int]:
        inputs = dict(ARESETn=1, AWVALID=0, AWADDR=0, WVALID=0, WDATA=0,
                      WSTRB=15, BREADY=0, ARVALID=0, ARADDR=0, RREADY=0)
        inputs.update(values)
        return await self.step(inputs, self.model.step(**inputs))

    async def reset(self) -> None:
        await self.tick(ARESETn=0)
        await self.tick()

    async def write(self, address: int, data: int, *, strobes: int = 15,
                    aw_delay: int = 0, w_delay: int = 0, stall: int = 0) -> int:
        self.require(all(0 <= value <= 32 for value in (aw_delay, w_delay, stall)))
        aw_done = w_done = False
        for cycle in range(64):
            aw_valid = int(cycle >= aw_delay and not aw_done)
            w_valid = int(cycle >= w_delay and not w_done)
            result = await self.tick(AWVALID=aw_valid, AWADDR=address,
                                     WVALID=w_valid, WDATA=data, WSTRB=strobes)
            aw_done |= bool(aw_valid and result["AWREADY"])
            w_done |= bool(w_valid and result["WREADY"])
            if aw_done and w_done:
                break
        self.require(aw_done and w_done)
        result = {}
        for _ in range(4):
            result = await self.tick()
            if result["BVALID"]:
                break
        self.require(bool(result["BVALID"]))
        response = result["BRESP"]
        for _ in range(stall):
            result = await self.tick()
            self.require(result["BVALID"] == 1 and result["BRESP"] == response)
        await self.tick(BREADY=1)
        await self.tick()
        return response

    async def read(self, address: int, *, stall: int = 0) -> tuple[int, int]:
        self.require(0 <= stall <= 32)
        result = {}
        for _ in range(64):
            result = await self.tick(ARVALID=1, ARADDR=address)
            if result["ARREADY"]:
                break
        self.require(bool(result["ARREADY"]))
        result = await self.tick()
        self.require(bool(result["RVALID"]))
        response = (result["RDATA"], result["RRESP"])
        for _ in range(stall):
            result = await self.tick()
            self.require(result["RVALID"] == 1 and (result["RDATA"], result["RRESP"]) == response)
        await self.tick(RREADY=1)
        await self.tick()
        return response


class AsyncFifoDriver:
    def __init__(self, dut: Any) -> None:
        self.dut = dut
        self.model = AsyncFifoModel()
        self.recorder = FailureRecorder(("wr_en", "rd_en", "din", "dout", "full", "empty"))
        self.trace = CycleTraceRecorder()

    async def reset(self) -> None:
        for name in ("wclk", "rclk", "wr_en", "rd_en", "din"):
            getattr(self.dut, name).value = 0
        self.dut.wrst.value = self.dut.rrst.value = 1
        await Timer(3, unit="ns")
        self.model.reset()
        self.recorder.sample(self.dut)
        self.trace.record({"wr_en": 0, "rd_en": 0, "din": 0}, self.outputs())
        try:
            self.recorder.check(self.outputs(), self.model.outputs())
        except AssertionError:
            self.trace.capture()
            raise
        self.dut.wrst.value = self.dut.rrst.value = 0
        await Timer(2, unit="ns")

    def outputs(self) -> dict[str, int]:
        return {name: int(getattr(self.dut, name).value) for name in ("full", "empty", "dout")}

    async def step(self, *, w: bool, r: bool, wr: int = 0, rd: int = 0, data: int = 0) -> None:
        self.dut.wclk.value = self.dut.rclk.value = 0
        self.dut.wr_en.value, self.dut.rd_en.value, self.dut.din.value = wr, rd, data
        await Timer(2, unit="ns")
        expected = self.model.edge(write_edge=w, read_edge=r, wr_en=wr, rd_en=rd, din=data)
        self.dut.wclk.value, self.dut.rclk.value = int(w), int(r)
        await Timer(2, unit="ns")
        self.recorder.sample(self.dut, domain="write" if w else "read")
        self.trace.record({"wr_en": wr, "rd_en": rd, "din": data}, self.outputs())
        try:
            self.recorder.check(self.outputs(), expected)
        except AssertionError:
            self.trace.capture()
            raise
        self.dut.wclk.value = self.dut.rclk.value = 0
