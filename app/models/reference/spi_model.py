"""SPI mode0 的绝对周期日程模型，不复刻 RTL 移位状态机。"""
from __future__ import annotations


class SpiModel:
    def __init__(self) -> None:
        self.elapsed: int | None = None
        self.divider = 1
        self.tx_byte = 0
        self.received: list[int] = []
        self.rx_data = 0
        self.done = 0

    def outputs(self) -> dict[str, int]:
        active = self.elapsed is not None
        elapsed = self.elapsed or 0
        index = elapsed // (2 * self.divider)
        return {"busy": int(active), "cs_n": int(not active), "done": self.done,
                "sclk": (elapsed // self.divider) % 2 if active else 0,
                "mosi": (self.tx_byte >> (7-index)) & 1 if active else 0,
                "rx_data": self.rx_data}

    def step(self, *, rst: int = 0, start: int = 0, tx_data: int = 0,
             clk_div: int = 1, miso: int = 0) -> dict[str, int]:
        result = self.outputs()
        if rst:
            self.__init__()
            return result
        self.done = 0
        if self.elapsed is None:
            if start:
                self.elapsed = 0
                self.divider = max(1, clk_div)
                self.tx_byte = tx_data & 255
                self.received = []
        else:
            self.elapsed += 1
            if self.elapsed % (2*self.divider) == self.divider:
                self.received.append(miso & 1)
            if self.elapsed == 16*self.divider:
                self.rx_data = sum(value << (7-index) for index, value in enumerate(self.received))
                self.elapsed = None
                self.done = 1
        return result
