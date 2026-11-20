"""UART 位级独立规范模型，不依赖收发器状态机或 RTL。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UartFrame:
    data: int | None
    parity_error: bool
    framing_error: bool


class UartModel:
    def __init__(self, bit_cycles: int = 868) -> None:
        if bit_cycles < 16:
            raise ValueError("位周期必须支持 16 倍采样")
        self.bit_cycles = bit_cycles

    @staticmethod
    def encode(data: int, *, parity: bool = False, odd: bool = False) -> tuple[int, ...]:
        bits = [(data >> index) & 1 for index in range(8)]
        return tuple([0, *bits, *((sum(bits) % 2 ^ int(odd),) if parity else ()), 1])

    @staticmethod
    def decode(bits: tuple[int, ...], *, parity: bool = False, odd: bool = False) -> UartFrame:
        if len(bits) != 10 + int(parity) or bits[0] != 0 or set(bits) - {0, 1}:
            raise ValueError("UART 帧结构非法")
        payload = bits[1:9]
        parity_error = parity and bits[9] != (sum(payload) % 2 ^ int(odd))
        framing_error = bits[-1] != 1
        data = sum(bit << index for index, bit in enumerate(payload))
        return UartFrame(None if parity_error or framing_error else data,
                         bool(parity_error), framing_error)

    def waveform(self, data: int, *, parity: bool = False, odd: bool = False) -> tuple[int, ...]:
        return tuple(bit for bit in self.encode(data, parity=parity, odd=odd)
                     for _ in range(self.bit_cycles))
