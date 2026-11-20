"""AXI4-Lite 事务邮箱模型；依据握手与寄存器语义独立实现。"""
from __future__ import annotations


class AxiLiteModel:
    def __init__(self) -> None:
        self.registers = {0: 0, 4: 0, 8: 0, 12: 0}
        self.address: int | None = None
        self.write: tuple[int, int] | None = None
        self.bvalid = self.bresp = self.rvalid = self.rresp = self.rdata = 0

    def step(self, *, ARESETn: int = 1, AWVALID: int = 0, AWADDR: int = 0,
             WVALID: int = 0, WDATA: int = 0, WSTRB: int = 15, BREADY: int = 0,
             ARVALID: int = 0, ARADDR: int = 0, RREADY: int = 0) -> dict[str, int]:
        if not ARESETn:
            self.__init__()
        result = {"AWREADY": int(bool(ARESETn) and self.address is None and not self.bvalid),
                  "WREADY": int(bool(ARESETn) and self.write is None and not self.bvalid),
                  "BVALID": self.bvalid, "BRESP": self.bresp,
                  "ARREADY": int(bool(ARESETn) and not self.rvalid),
                  "RVALID": self.rvalid, "RRESP": self.rresp, "RDATA": self.rdata}
        if not ARESETn:
            return result
        commit = self.address is not None and self.write is not None and not self.bvalid
        # 同沿读取得写前值，不读取当前总线 WDATA。
        if ARVALID and result["ARREADY"]:
            self.rdata = self.registers.get(ARADDR, 0)
            self.rresp = 0 if ARADDR in self.registers else 2
            self.rvalid = 1
        elif result["RVALID"] and RREADY:
            self.rvalid = 0
        if result["BVALID"] and BREADY:
            self.bvalid = 0
        if commit:
            self.bresp = 0 if self.address in self.registers else 2
            if self.address in self.registers:
                data, strobes = self.write
                for byte in range(4):
                    if strobes & (1 << byte):
                        mask = 255 << (8 * byte)
                        current = self.registers[self.address]
                        self.registers[self.address] = (current & ~mask) | (data & mask)
            self.address = self.write = None
            self.bvalid = 1
        if AWVALID and result["AWREADY"]:
            self.address = AWADDR
        if WVALID and result["WREADY"]:
            self.write = (WDATA, WSTRB)
        return result
