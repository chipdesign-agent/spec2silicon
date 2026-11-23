"""AXI-Lite 五通道事件模型；分别缓存 AW/W，独立读方向，不读取 RTL。"""
from __future__ import annotations

from app.verification.packages.apb_model import byte_mask


class AxiLiteModel:
    def __init__(self) -> None:
        self.registers = dict.fromkeys((0, 4, 8, 12), 0)
        self.aw: int | None = None
        self.w: tuple[int, int] | None = None
        self.bvalid = self.rvalid = 0
        self.bresp = self.rresp = self.rdata = 0

    def outputs(self, ARESETn: int = 1) -> dict[str, int]:
        return {"AWREADY": int(bool(ARESETn) and self.aw is None and not self.bvalid),
                "WREADY": int(bool(ARESETn) and self.w is None and not self.bvalid),
                "ARREADY": int(bool(ARESETn) and not self.rvalid),
                "BVALID": self.bvalid if ARESETn else 0, "BRESP": self.bresp,
                "RVALID": self.rvalid if ARESETn else 0, "RDATA": self.rdata, "RRESP": self.rresp}

    def step(self, *, ARESETn: int = 1, AWVALID: int = 0, AWADDR: int = 0,
             WVALID: int = 0, WDATA: int = 0, WSTRB: int = 0, BREADY: int = 0,
             ARVALID: int = 0, ARADDR: int = 0, RREADY: int = 0) -> dict[str, int]:
        if not ARESETn:
            self.__init__()
            return self.outputs(0)
        before = self.outputs()
        commit = self.aw is not None and self.w is not None and not self.bvalid
        # 同沿读必须先取旧寄存器值，再提交缓存写。
        if ARVALID and before["ARREADY"]:
            self.rdata = self.registers.get(ARADDR, 0)
            self.rresp = 0 if ARADDR in self.registers else 2
            self.rvalid = 1
        elif self.rvalid and RREADY:
            self.rvalid = 0
        if commit:
            assert self.aw is not None and self.w is not None
            data, strobe = self.w
            self.bresp = 0 if self.aw in self.registers else 2
            if self.aw in self.registers:
                mask = byte_mask(strobe)
                self.registers[self.aw] = ((self.registers[self.aw] & ~mask) | (data & mask)) & 0xFFFFFFFF
            self.aw = None
            self.w = None
            self.bvalid = 1
        elif self.bvalid and BREADY:
            self.bvalid = 0
        if AWVALID and before["AWREADY"]:
            self.aw = AWADDR
        if WVALID and before["WREADY"]:
            self.w = (WDATA, WSTRB)
        return self.outputs()
