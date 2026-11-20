"""串行接口的确定性线级驱动；公开工具，不承载隐藏测试向量。"""
from __future__ import annotations

from typing import Any

from app.models.reference.spi_model import SpiModel
from app.models.reference.uart_model import UartModel
from app.verification.drivers import CycleDriver


class SpiDriver(CycleDriver):
    def __init__(self, dut: Any) -> None:
        super().__init__(dut, "clk", ("start", "clk_div", "sclk", "cs_n", "mosi", "miso",
                                      "busy", "done", "tx_data", "rx_data"))
        self.model = SpiModel()

    async def tick(self, **values: int) -> None:
        inputs = dict(rst=0, start=0, tx_data=0, clk_div=1, miso=0)
        inputs.update(values)
        expected = self.model.step(**inputs)
        await self.step(inputs, None if inputs["rst"] else expected)

    async def reset(self) -> None:
        await self.tick(rst=1)
        await self.tick()

    async def exchange(self, data: int, response: int, divider: int) -> None:
        await self.tick(start=1, tx_data=data, clk_div=divider)
        half = max(1, divider)
        for cycle in range(16 * half):
            bit = (response >> (7 - cycle // (2 * half))) & 1
            await self.tick(miso=bit, tx_data=data ^ 255, clk_div=divider ^ 7,
                            start=int(cycle == half))
        await self.tick()
        await self.tick()
        self.require(int(self.dut.rx_data.value) == response)


class UartDriver(CycleDriver):
    def __init__(self, dut: Any) -> None:
        super().__init__(dut, "clk", ("rx", "tx", "tx_busy", "rx_data", "rx_valid",
                                      "parity_error", "framing_error", "tx_start"))
        self.model = UartModel()
        self.inputs = dict(rst=0, tx_start=0, tx_data=0, parity_en=0, parity_odd=0, rx=1)
        self.events: list[tuple[int, int, int, int]] = []

    async def tick(self, expected: dict[str, int] | None = None, **values: int) -> None:
        self.inputs.update(values)
        await self.step(dict(self.inputs), expected)
        valid = int(self.dut.rx_valid.value)
        parity, framing = int(self.dut.parity_error.value), int(self.dut.framing_error.value)
        if valid or parity or framing:
            self.events.append((valid, parity, framing, int(self.dut.rx_data.value)))

    async def reset(self) -> None:
        await self.tick(rst=1, rx=1, tx_start=0)
        await self.tick({"tx": 1, "tx_busy": 0, "rx_valid": 0, "rx_data": 0}, rst=0)
        self.events.clear()

    async def exchange(self, data: int, *, parity: bool = False, odd: bool = False) -> None:
        """逐时钟检查发送波形，并从外部把相同波形送到 RX，覆盖全双工。"""
        self.events.clear()
        await self.tick(tx_start=1, tx_data=data, parity_en=int(parity), parity_odd=int(odd), rx=1)
        for cycle, bit in enumerate(self.model.waveform(data, parity=parity, odd=odd)):
            await self.tick({"tx": bit, "tx_busy": 1}, rx=bit,
                            tx_start=int(cycle == 123), tx_data=data ^ 255)
        for _ in range(self.model.bit_cycles):
            await self.tick({"tx": 1, "tx_busy": 0}, rx=1, tx_start=0)
        self.require(self.events == [(1, 0, 0, data)])

    async def receive(self, bits: tuple[int, ...], *, parity: bool = False,
                      odd: bool = False, period: int = 868, idle_bits: int = 1) -> None:
        expected = self.model.decode(bits, parity=parity, odd=odd)
        previous = int(self.dut.rx_data.value)
        self.events.clear()
        for bit in bits:
            for _ in range(period):
                await self.tick(rx=bit, parity_en=int(parity), parity_odd=int(odd), tx_start=0)
        for _ in range(idle_bits * period):
            await self.tick(rx=1)
        data = previous if expected.data is None else expected.data
        self.require(self.events == [(int(expected.data is not None), int(expected.parity_error),
                                      int(expected.framing_error), data)])
