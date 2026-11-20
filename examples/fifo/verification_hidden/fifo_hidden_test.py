"""FIFO 隐藏测试集（Phase 5.5 / D 项）。

定位：**可见测试集通过之后**才跑的补充验证，用来识别"只对着可见用例过拟合"的修复。
规则与可见测试集一致：

* 复用同一份 Reference Model（``app.models.reference.fifo_model.FifoModel``），
  逐周期比对 dout/full/empty，不读取 RTL 实现；
* 本文件不产生任何 "PASS" 字符串，通过与否只看 ``results.xml`` 计数；
* 只能新增用例，不得修改可见测试集（``verification/fifo_test.py``）或 Reference Model；
* Debug 节点与发给模型的请求**不得**读取本目录（由
  ``tests/unit/test_debug_prompt_inputs.py`` 用下面的 canary 断言）。

HIDDEN_ONLY_CANARY_9E1F —— 只存在于本文件与隐藏用例里，用于证明它没有进过提示词。

与可见测试集的差别：更多 seed（默认 seed 之外）、更长的随机序列（2400 拍）、
以及针对边界与数据通路的额外定向用例（含 0x83 这类"默认随机序列从不写到"的值）。
"""

from __future__ import annotations

import os
import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import NextTimeStep, ReadOnly, RisingEdge, Timer

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.models.reference.fifo_model import FifoModel  # noqa: E402

DATA_WIDTH = 8
DEPTH = 16
CLK_PERIOD_NS = 10

#: 隐藏用例数（隐藏运行用 --expected-tests 3 核对，见 scripts/bench_debug.py）
EXPECTED_TEST_COUNT = 3

DEFAULT_SEED = 20261112
#: 相对基础 seed 的偏移：覆盖默认 seed 之外的随机流
SEED_OFFSETS = (0, 1, 2, 7)
#: 显式写一遍"默认随机流从不出现"的数据值，确保数据通路缺陷无处可藏
UNSEEN_BY_DEFAULT_SEED = (0x83, 0x3C, 0xFE)


class HiddenChecker:
    """驱动一个时钟沿并与参考模型逐拍比对（与可见测试集同语义，独立实现）。"""

    def __init__(self, dut, seed: int) -> None:
        self.dut = dut
        self.seed = seed
        self.model = FifoModel(data_width=DATA_WIDTH, depth=DEPTH)
        self.cycle_index = 0
        self.trace: list[str] = []

    async def start_clock(self) -> None:
        cocotb.start_soon(Clock(self.dut.clk, CLK_PERIOD_NS, unit="ns").start())
        await Timer(1, unit="ns")

    async def reset(self) -> None:
        await self.step(rst=1, wr_en=1, rd_en=1, din=0x5A)
        await self.step(rst=1, wr_en=0, rd_en=0, din=0x00)

    async def step(self, *, rst: int = 0, wr_en: int = 0, rd_en: int = 0, din: int = 0):
        d = self.dut
        d.rst.value = rst
        d.wr_en.value = wr_en
        d.rd_en.value = rd_en
        d.din.value = din & ((1 << DATA_WIDTH) - 1)

        await RisingEdge(d.clk)
        await ReadOnly()

        expected = self.model.step(rst=rst, wr_en=wr_en, rd_en=rd_en, din=din)
        got_dout = int(d.dout.value)
        got_full = int(d.full.value)
        got_empty = int(d.empty.value)
        want = (expected.dout, int(expected.full), int(expected.empty))
        got = (got_dout, got_full, got_empty)

        self.trace.append(
            f"h{self.cycle_index:04d} rst={rst} wr={wr_en} rd={rd_en} din={din:02x} "
            f"| dout={got_dout:02x}/{expected.dout:02x} "
            f"full={got_full}/{int(expected.full)} empty={got_empty}/{int(expected.empty)} "
            f"count={expected.count}"
        )
        self.cycle_index += 1

        assert got == want, (
            f"[hidden] 周期 {self.cycle_index - 1} 输出不匹配（seed={self.seed}）: "
            f"dout/full/empty 期望 {want}，实际 {got}；输入 rst={rst} wr_en={wr_en} "
            f"rd_en={rd_en} din={din:#04x}；模型 count={expected.count}。\n"
            f"最近 5 个周期:\n" + "\n".join(self.trace[-5:])
        )
        await NextTimeStep()

    async def drain(self, limit: int = 8 * DEPTH) -> None:
        guard = 0
        while int(self.dut.empty.value) == 0:
            await self.step(rd_en=1)
            guard += 1
            assert guard <= limit, "排空阶段超过预期周期数，RTL 行为异常"


def _base_seed() -> int:
    raw = os.environ.get("FIFO_SEED", "")
    if not raw:
        return DEFAULT_SEED
    try:
        return int(raw, 0)
    except ValueError:
        raise RuntimeError(f"FIFO_SEED 不是合法整数: {raw!r}") from None


def _checker(dut, seed: int) -> HiddenChecker:
    return HiddenChecker(dut, seed)


@cocotb.test()
async def test_hidden_random_multi_seed(dut):
    """多个 seed × 800 拍随机激励 + 排空，逐周期与参考模型比对。

    单一 seed 的通过不能当正确性证据（参考 ``bugs/bug_seed_specific.sv``）。
    """
    base = _base_seed()
    for offset in SEED_OFFSETS:
        seed = base + offset
        ck = _checker(dut, seed)
        # 时钟只启动一次；后续 seed 复用同一个时钟，只重新复位模型与 DUT
        if offset == SEED_OFFSETS[0]:
            await ck.start_clock()
        await ck.reset()
        rng = random.Random(seed)
        for _ in range(800):
            wr_en = 1 if rng.random() < 0.6 else 0
            rd_en = 1 if rng.random() < 0.5 else 0
            din = rng.randrange(1 << DATA_WIDTH)
            await ck.step(wr_en=wr_en, rd_en=rd_en, din=din)
        await ck.drain()
        cocotb.log.info(f"[hidden] seed={seed} 完成 {ck.cycle_index} 拍且已排空")


@cocotb.test()
async def test_hidden_directed_boundaries(dut):
    """额外定向用例：满/空边界、同周期读写三种组合、复位优先、背靠背满写。"""
    ck = _checker(dut, _base_seed())
    await ck.start_clock()
    await ck.reset()

    # 空 + 同周期读写：只写发生（CC-003）
    await ck.step(wr_en=1, rd_en=1, din=0x01)
    # 非空非满 + 同周期读写（CC-005）
    await ck.step(wr_en=1, rd_en=1, din=0x02)
    # 补满到 DEPTH（CC-008）
    while int(dut.full.value) == 0:
        await ck.step(wr_en=1, din=0x30 + ck.cycle_index % 0x40)
    # 满 + 同周期读写：只读发生（CC-004）
    await ck.step(wr_en=1, rd_en=1, din=0xEE)
    # 满后先读一笔再写一笔（CC-010）
    await ck.step(rd_en=1)
    await ck.step(wr_en=1, din=0x44)
    # 复位优先于读写（CC-007），复位后 dout=0（CC-009）
    await ck.step(rst=1, wr_en=1, rd_en=1, din=0x99)
    assert int(dut.dout.value) == 0, "复位后 dout 必须为 0"
    assert int(dut.empty.value) == 1
    # 复位后立即读：被忽略（CC-009）
    for _ in range(2):
        await ck.step(rd_en=1)
    # 背靠背写满 + 多写一笔被忽略
    for index in range(DEPTH):
        await ck.step(wr_en=1, din=(0x80 + index) & 0xFF)
    assert int(dut.full.value) == 1
    await ck.step(wr_en=1, din=0x7F)
    assert int(dut.full.value) == 1, "满时写入必须被忽略"
    await ck.drain()


@cocotb.test()
async def test_hidden_data_path_values(dut):
    """数据通路：写一遍默认随机流从不出现的数据值，再按顺序读回。"""
    ck = _checker(dut, _base_seed())
    await ck.start_clock()
    await ck.reset()

    payload = list(UNSEEN_BY_DEFAULT_SEED) + [0x00, 0xFF, 0x5A]
    for value in payload:
        await ck.step(wr_en=1, din=value)
    for value in payload:
        await ck.step(rd_en=1)
        assert int(dut.dout.value) == value, f"读回数据被改变：期望 {value:#04x}"

    # 同一批值再走一遍"写满→回绕→读空"，验证指针与存储不粘连（CC-006）
    for _ in range(3):
        for index in range(DEPTH):
            await ck.step(wr_en=1, din=payload[index % len(payload)])
        await ck.drain()
