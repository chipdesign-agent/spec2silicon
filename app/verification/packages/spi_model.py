"""SPI mode0 帧时刻表模型；输出由协议半周期序号决定，不读取 RTL。"""
from __future__ import annotations


class SpiModel:
    def __init__(self) -> None:
        self.tx_byte = self.rx_shift = self.rx_data = 0
        self.divider = 1
        self.elapsed = 0
        self.active = False
        self.done = 0

    @property
    def outputs(self) -> dict[str, int]:
        half = self.elapsed // self.divider if self.active else 0
        return {"sclk": int(self.active and half % 2 == 1), "cs_n": int(not self.active),
                "mosi": ((self.tx_byte >> (7 - half // 2)) & 1) if self.active else 0,
                "busy": int(self.active), "done": self.done, "rx_data": self.rx_data}

    def step(self, *, start: int = 0, tx_data: int = 0, clk_div: int = 1,
             miso: int = 0, rst: int = 0) -> dict[str, int]:
        if rst:
            self.__init__()
            return self.outputs
        self.done = 0
        if not self.active:
            if start:
                self.active = True
                self.tx_byte = tx_data & 255
                self.divider = max(clk_div, 1)
                self.elapsed = 0
                self.rx_shift = 0
        else:
            self.elapsed += 1
            if self.elapsed % self.divider == 0:
                half = self.elapsed // self.divider
                if half % 2:
                    self.rx_shift = ((self.rx_shift << 1) | (miso & 1)) & 255
                if half == 16:
                    self.active = False
                    self.rx_data = self.rx_shift
                    self.done = 1
        return self.outputs
