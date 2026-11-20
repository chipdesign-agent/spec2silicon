"""APB 协议及寄存器规范模型；不读取 RTL。"""
from __future__ import annotations


class ApbModel:
    def __init__(self) -> None:
        self.registers = {0: 0, 4: 0, 8: 0, 12: 0}
        self.access_age = 0

    def step(self, *, PRESETn: int = 1, PSEL: int = 0, PENABLE: int = 0,
             PWRITE: int = 0, PADDR: int = 0, PWDATA: int = 0,
             PSTRB: int = 15, irq_set: int = 0) -> dict[str, int]:
        if not PRESETn:
            self.__init__()
        ready = bool(PRESETn and PSEL and PENABLE and self.access_age == 1)
        legal = PADDR in self.registers
        result = {"PREADY": int(ready), "PSLVERR": int(ready and not legal),
                  "PRDATA": self.registers[PADDR] if ready and legal and not PWRITE else 0}
        if not PRESETn:
            return result
        if ready and PWRITE and legal and PADDR != 4:
            mask = sum(255 << (8 * byte) for byte in range(4) if PSTRB & (1 << byte))
            if PADDR == 12:
                self.registers[12] &= ~(PWDATA & mask)
            else:
                self.registers[PADDR] = (self.registers[PADDR] & ~mask) | (PWDATA & mask)
        self.registers[12] = (self.registers[12] | irq_set) & 0xFFFFFFFF
        self.access_age = 1 if PSEL and PENABLE and not ready else 0
        return result
