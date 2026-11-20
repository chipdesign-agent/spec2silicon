"""依据异步 FIFO 规格的事务/延迟模型；用事务序号而不是 RTL Gray 逻辑。"""
from __future__ import annotations

from collections import deque


class AsyncFifoModel:
    def __init__(self, depth: int = 16, width: int = 8) -> None:
        if depth < 4 or depth & (depth - 1) or width < 1:
            raise ValueError("FIFO 参数非法")
        self.depth, self.mask = depth, (1 << width) - 1
        self.reset()

    def reset(self) -> None:
        self.writes = self.reads = self.dout = 0
        self.seen_reads = [0, 0]
        self.seen_writes = [0, 0]
        self.full, self.empty = False, True
        self.data: deque[int] = deque()

    def edge(self, *, write_edge: bool, read_edge: bool, wr_en: int = 0,
             rd_en: int = 0, din: int = 0) -> dict[str, int]:
        old_writes, old_reads = self.writes, self.reads
        accepted_write = write_edge and wr_en and not self.full
        accepted_read = read_edge and rd_en and not self.empty
        if accepted_read:
            self.dout = self.data.popleft()
            self.reads += 1
        if accepted_write:
            self.data.append(din & self.mask)
            self.writes += 1
        if write_edge:
            self.full = self.writes - self.seen_reads[1] == self.depth
            self.seen_reads = [old_reads, self.seen_reads[0]]
        if read_edge:
            self.empty = self.reads == self.seen_writes[1]
            self.seen_writes = [old_writes, self.seen_writes[0]]
        return self.outputs()

    def outputs(self) -> dict[str, int]:
        return {"full": int(self.full), "empty": int(self.empty), "dout": self.dout}
