"""APB4 登记地址表与完成沿副作用模型，不读取候选 RTL。"""
from __future__ import annotations


def byte_mask(strobe: int) -> int:
    return sum(0xFF << (8 * byte) for byte in range(4) if strobe & (1 << byte))


class ApbModel:
    def __init__(self) -> None:
        self.registers = {0: 0, 4: 0, 8: 0, 12: 0}
        self.waited = False

    def outputs(self, *, PSEL: int = 0, PENABLE: int = 0, PWRITE: int = 0,
                PADDR: int = 0, PRESETn: int = 1, **_: int) -> dict[str, int]:
        complete = bool(PRESETn and PSEL and PENABLE and self.waited)
        legal = PADDR in self.registers
        return {"PREADY": int(complete), "PSLVERR": int(complete and not legal),
                "PRDATA": self.registers[PADDR] if complete and legal and not PWRITE else 0}

    def step(self, *, PSEL: int = 0, PENABLE: int = 0, PWRITE: int = 0, PADDR: int = 0,
             PWDATA: int = 0, PSTRB: int = 0, irq_set: int = 0, PRESETn: int = 1) -> None:
        if not PRESETn:
            self.registers = dict.fromkeys(self.registers, 0)
            self.waited = False
            return
        complete = bool(PSEL and PENABLE and self.waited)
        clear_irq = 0
        if complete and PWRITE and PADDR in self.registers:
            mask = byte_mask(PSTRB)
            if PADDR in {0, 8}:
                self.registers[PADDR] = ((self.registers[PADDR] & ~mask) | (PWDATA & mask)) & 0xFFFFFFFF
            elif PADDR == 12:
                clear_irq = PWDATA & mask
        self.registers[12] = ((self.registers[12] & ~clear_irq) | irq_set) & 0xFFFFFFFF
        self.waited = bool(PSEL and PENABLE and not self.waited)
