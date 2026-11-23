"""由登记非 FWFT 语义独立实现的 FIFO 队列模型，不读取候选 RTL。"""
from __future__ import annotations

from collections import deque

from app.verification.packages.catalog import select_parameters


class FifoModel:
    def __init__(self, data_width: int = 8, depth: int = 16) -> None:
        select_parameters("fifo", "enhanced-v1", {"DATA_WIDTH": data_width, "DEPTH": depth})
        self.depth = depth
        self.mask = (1 << data_width) - 1
        self.queue: deque[int] = deque()
        self.dout = 0

    @property
    def outputs(self) -> dict[str, int]:
        return {"dout": self.dout, "full": int(len(self.queue) == self.depth),
                "empty": int(not self.queue)}

    def step(self, *, wr_en: int = 0, rd_en: int = 0, din: int = 0, rst: int = 0) -> dict[str, int]:
        if rst:
            self.queue.clear()
            self.dout = 0
        else:
            accept_write = bool(wr_en and len(self.queue) < self.depth)
            accept_read = bool(rd_en and self.queue)
            if accept_read:
                self.dout = self.queue.popleft()
            if accept_write:
                self.queue.append(din & self.mask)
        return self.outputs
