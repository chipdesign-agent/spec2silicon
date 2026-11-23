"""异步 FIFO 事件模型：用序号与两级延迟建模，不读取 RTL 或仿造 Gray 结构。"""
from __future__ import annotations

from app.verification.packages.catalog import select_parameters


class AsyncFifoModel:
    def __init__(self, data_width: int = 8, depth: int = 16) -> None:
        select_parameters("async_fifo", "enhanced-v1", {"DATA_WIDTH": data_width, "DEPTH": depth})
        self.depth = depth
        self.mask = (1 << data_width) - 1
        self.modulus = depth * 2
        self.memory = [0] * depth
        self.write_sequence = self.read_sequence = 0
        self.read_in_write = [0, 0]
        self.write_in_read = [0, 0]
        self.full = 0
        self.empty = 1
        self.dout = 0
        self.epoch = 0

    @property
    def outputs(self) -> dict[str, int]:
        return {"dout": self.dout, "full": self.full, "empty": self.empty}

    def reset(self, *, wrst: int, rrst: int) -> dict[str, int]:
        if wrst:
            self.write_sequence = 0
            self.read_in_write = [0, 0]
            self.full = 0
        if rrst:
            self.read_sequence = 0
            self.write_in_read = [0, 0]
            self.empty = 1
            self.dout = 0
        if wrst and rrst:
            self.epoch += 1
        return self.outputs

    def tick(self, *, write_edge: bool, read_edge: bool, wr_en: int = 0, rd_en: int = 0,
             din: int = 0, wrst: int = 0, rrst: int = 0) -> dict[str, int]:
        # 同时发生的边沿必须使用共同的沿前快照，不能顺序调用两个域。
        self.reset(wrst=wrst, rrst=rrst)
        old_write, old_read = self.write_sequence, self.read_sequence
        accept_write = bool(write_edge and not wrst and wr_en and not self.full)
        accept_read = bool(read_edge and not rrst and rd_en and not self.empty)
        read_value = self.memory[old_read % self.depth] if accept_read else self.dout
        if write_edge and not wrst:
            self.write_sequence = (old_write + int(accept_write)) % self.modulus
            self.full = int((self.write_sequence - self.read_in_write[1]) % self.modulus == self.depth)
            self.read_in_write = [old_read, self.read_in_write[0]]
        if read_edge and not rrst:
            self.read_sequence = (old_read + int(accept_read)) % self.modulus
            self.empty = int(self.read_sequence == self.write_in_read[1])
            self.write_in_read = [old_write, self.write_in_read[0]]
            self.dout = read_value
        if accept_write:
            self.memory[old_write % self.depth] = din & self.mask
        return self.outputs
