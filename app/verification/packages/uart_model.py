"""UART 参数化协议模型；帧时刻表与中点采样独立实现，不读取候选 RTL。"""
from __future__ import annotations

from app.verification.packages.catalog import select_parameters


def frame_bits(data: int, parity_en: int = 0, parity_odd: int = 0) -> tuple[int, ...]:
    bits = tuple((data >> index) & 1 for index in range(8))
    parity = ((sum(bits) & 1) ^ int(bool(parity_odd)),) if parity_en else ()
    return (0, *bits, *parity, 1)


class UartModel:
    def __init__(self, bit_cycles: int = 868) -> None:
        select_parameters("uart", "enhanced-v1", {"BIT_CYCLES": bit_cycles})
        self.bit_cycles = bit_cycles
        self.tx_frame: tuple[int, ...] = ()
        self.tx_elapsed = 0
        self.synchronizer = [1, 1]
        self.rx_active = False
        self.rx_elapsed = 0
        self.rx_bits: list[int] = []
        self.rx_parity_en = self.rx_parity_odd = 0
        self.rx_data = self.rx_valid = self.parity_error = self.framing_error = 0

    @property
    def outputs(self) -> dict[str, int]:
        return {"tx": self.tx_frame[self.tx_elapsed // self.bit_cycles] if self.tx_frame else 1,
                "tx_busy": int(bool(self.tx_frame)), "rx_data": self.rx_data,
                "rx_valid": self.rx_valid, "parity_error": self.parity_error,
                "framing_error": self.framing_error}

    def step(self, *, tx_start: int = 0, tx_data: int = 0, parity_en: int = 0,
             parity_odd: int = 0, rx: int = 1, rst: int = 0) -> dict[str, int]:
        if rst:
            self.__init__(self.bit_cycles)
            return self.outputs
        self.rx_valid = self.parity_error = self.framing_error = 0
        if self.tx_frame:
            self.tx_elapsed += 1
            if self.tx_elapsed == len(self.tx_frame) * self.bit_cycles:
                self.tx_frame = ()
                self.tx_elapsed = 0
        elif tx_start:
            self.tx_frame = frame_bits(tx_data, parity_en, parity_odd)
            self.tx_elapsed = 0
        sampled = self.synchronizer[1]
        self.synchronizer = [int(bool(rx)), self.synchronizer[0]]
        if not self.rx_active:
            if not sampled:
                self.rx_active = True
                self.rx_elapsed = 0
                self.rx_bits = []
                self.rx_parity_en = int(bool(parity_en))
                self.rx_parity_odd = int(bool(parity_odd))
        else:
            self.rx_elapsed += 1
            # 分数累加器每八节拍对应半位，868 参数中点恰为434周期。
            middle = self.bit_cycles // 2
            if self.rx_elapsed >= middle and (self.rx_elapsed - middle) % self.bit_cycles == 0:
                symbol = (self.rx_elapsed - middle) // self.bit_cycles
                if symbol == 0:
                    if sampled:
                        self.rx_active = False
                elif 1 <= symbol <= 8:
                    self.rx_bits.append(sampled)
                elif self.rx_parity_en and symbol == 9:
                    self.rx_bits.append(sampled)
                else:
                    data = sum(value << bit for bit, value in enumerate(self.rx_bits[:8]))
                    expected = (sum(self.rx_bits[:8]) & 1) ^ self.rx_parity_odd
                    self.parity_error = int(bool(self.rx_parity_en) and self.rx_bits[8] != expected)
                    self.framing_error = int(not sampled)
                    if not self.parity_error and not self.framing_error:
                        self.rx_data = data
                        self.rx_valid = 1
                    self.rx_active = False
        return self.outputs
