"""FIFO 参考模型（Reference Model）。

硬性规则（AGENTS.md 红线 4）：
* 本文件按 ``examples/fifo/spec.yaml`` 的 golden 语义独立实现；
* **不得参考 RTL 实现**，也不得为了让某个 RTL 通过而修改本模型；
* 纯标准库实现，不依赖 pydantic，以便直接在 cocotb 运行环境（conda EDA env）中导入。

非 FWFT 语义：``dout`` 只在读被接受的那个时钟沿之后更新，其余时刻保持。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FifoOutputs:
    """一个时钟沿之后的输出快照（对应 dut 的寄存器输出与由 count 派生的标志）。"""

    dout: int
    full: bool
    empty: bool
    count: int
    wr_accepted: bool
    rd_accepted: bool


class FifoModel:
    """周期精确的同步 FIFO 参考模型。"""

    def __init__(self, data_width: int = 8, depth: int = 16) -> None:
        if data_width < 1:
            raise ValueError("data_width 必须 >= 1")
        if depth < 2 or depth & (depth - 1):
            raise ValueError("depth 必须为 >= 2 的 2 的幂")
        self.data_width = data_width
        self.depth = depth
        self._mask = (1 << data_width) - 1
        self.mem: list[int] = [0] * depth
        self.wr_ptr = 0
        self.rd_ptr = 0
        self.count = 0
        self.dout = 0

    # ------------------------------------------------------------------ 状态

    @property
    def full(self) -> bool:
        return self.count == self.depth

    @property
    def empty(self) -> bool:
        return self.count == 0

    # ------------------------------------------------------------------ 行为

    def step(self, *, rst: int, wr_en: int, rd_en: int, din: int = 0) -> FifoOutputs:
        """推进一个时钟沿（同步复位优先于读写）。

        调用方传入的是"沿上被采样到"的输入值；返回值为"沿之后"的输出快照。
        """
        rst_b = self._as_bit("rst", rst)
        wr_b = self._as_bit("wr_en", wr_en)
        rd_b = self._as_bit("rd_en", rd_en)
        din_v = self._as_data("din", din)

        if rst_b:
            # FR-009 / CC-007：复位优先，读写都不发生；mem 内容不参与语义，故不清零。
            self.wr_ptr = 0
            self.rd_ptr = 0
            self.count = 0
            self.dout = 0
            return FifoOutputs(
                dout=0,
                full=False,
                empty=True,
                count=0,
                wr_accepted=False,
                rd_accepted=False,
            )

        # 接受条件基于"沿前"的 count（FR-004 / FR-005）
        wr_accepted = bool(wr_b) and not self.full
        rd_accepted = bool(rd_b) and not self.empty
        read_data = self.mem[self.rd_ptr]

        if wr_accepted:
            self.mem[self.wr_ptr] = din_v
            self.wr_ptr = (self.wr_ptr + 1) % self.depth
        if rd_accepted:
            self.dout = read_data
            self.rd_ptr = (self.rd_ptr + 1) % self.depth

        # FR-006/007/008：同周期读写时 count 的净变化由两个接受信号决定
        self.count += int(wr_accepted) - int(rd_accepted)

        return FifoOutputs(
            dout=self.dout,
            full=self.full,
            empty=self.empty,
            count=self.count,
            wr_accepted=wr_accepted,
            rd_accepted=rd_accepted,
        )

    def reset(self) -> FifoOutputs:
        return self.step(rst=1, wr_en=0, rd_en=0, din=0)

    # ------------------------------------------------------------------ 校验

    def _as_bit(self, name: str, value: int) -> int:
        if value not in (0, 1):
            raise ValueError(f"{name} 只能是 0/1，收到 {value!r}")
        return int(value)

    def _as_data(self, name: str, value: int) -> int:
        if not isinstance(value, int) or value < 0 or value > self._mask:
            raise ValueError(f"{name} 超出 {self.data_width} 位范围: {value!r}")
        return value
