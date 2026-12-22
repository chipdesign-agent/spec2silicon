"""FIFO 的 cocotb 测试（周期级比对 Reference Model）。

证据规则（AGENTS.md 红线 1）：
* 本文件不产生任何"PASS"字符串；通过与否只由 cocotb 生成的 ``results.xml`` 计数决定；
* 每个时钟沿都把 DUT 输出与 :class:`app.models.reference.fifo_model.FifoModel` 比对，
  模型按 ``examples/fifo/spec.yaml`` 独立实现，不读取 RTL；
* 测试用例数量固定为 7 个（``EXPECTED_TEST_COUNT``），集成测试据此核对 results.xml 的 tests 字段。

固定随机种子（环境变量 ``FIFO_SEED``，默认 20261112），并可选把操作轨迹写入
``FIFO_TRACE_FILE``，用于验证"同一 seed 两次运行产生相同轨迹"。
"""

from __future__ import annotations

import functools
import hashlib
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
from app.tools.eda.failure_window import FailureRecorder  # noqa: E402
from app.verification.cycle_recorder import CycleTraceRecorder  # noqa: E402

DATA_WIDTH = 8
DEPTH = 16
CLK_PERIOD_NS = 10

#: §11.2-1 要求的失败现场信号：端口 + count / wr_ptr / rd_ptr 三个内部寄存器。
#: 内部信号由 cocotb 的 ``--vpi --public-flat-rw`` 暴露，实测可读（2026-12-13）。
WINDOW_SIGNALS = ("wr_en", "rd_en", "din", "dout", "full", "empty",
                  "count", "wr_ptr", "rd_ptr")

#: 当前用例创建的 Checker；失败时由 ``_capturing`` 统一落盘两份证据。
_ACTIVE: list[Checker] = []

#: 必须与结果文件中的 tests 计数一致，改动测试时同步更新
EXPECTED_TEST_COUNT = 7

DEFAULT_SEED = 20261112


def _seed() -> int:
    raw = os.environ.get("FIFO_SEED", "")
    if not raw:
        return DEFAULT_SEED
    try:
        return int(raw, 0)
    except ValueError:
        raise RuntimeError(f"FIFO_SEED 不是合法整数: {raw!r}") from None


class Checker:
    """驱动一个时钟沿并与参考模型逐拍比对。"""

    def __init__(self, dut, seed: int) -> None:
        self.dut = dut
        self.seed = seed
        self.model = FifoModel(data_width=DATA_WIDTH, depth=DEPTH)
        self.cycle_index = 0
        self.trace: list[str] = []
        self.recorder = FailureRecorder(WINDOW_SIGNALS)
        self.cycle_trace = CycleTraceRecorder()

    def _observed(self) -> dict[str, int]:
        """当前可读的窗口信号；读不到的信号不进周期轨迹（schema 2 不接受 None）。"""
        observed: dict[str, int] = {}
        for name in WINDOW_SIGNALS:
            try:
                observed[name] = int(getattr(self.dut, name).value)
            except (AttributeError, ValueError):
                continue
        return observed

    def capture_evidence(self, *, assertion: bool = True) -> None:
        """两份证据各自落盘；已存在时不覆盖（保留首个失败）。"""
        self.recorder.capture(assertion=assertion)
        self.cycle_trace.capture()

    async def start_clock(self) -> None:
        # 注意：cocotb.start_soon() 返回 Task，**不能 await**（时钟永不结束，await 会挂死）
        cocotb.start_soon(Clock(self.dut.clk, CLK_PERIOD_NS, unit="ns").start())
        await Timer(1, unit="ns")

    async def reset(self) -> None:
        # 复位期间同时拉高读写，验证"复位优先"（CC-007）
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

        # 采样必须发生在判定之前：失败窗口要以失败那一拍结尾。
        self.recorder.sample(d)
        self.cycle_trace.record(
            {"rst": rst, "wr_en": wr_en, "rd_en": rd_en, "din": din & ((1 << DATA_WIDTH) - 1)},
            self._observed(),
        )

        self.trace.append(
            f"c{self.cycle_index:04d} rst={rst} wr={wr_en} rd={rd_en} din={din:02x} "
            f"| dout={got_dout:02x}/{expected.dout:02x} "
            f"full={got_full}/{int(expected.full)} empty={got_empty}/{int(expected.empty)} "
            f"count={expected.count} wr_acc={int(expected.wr_accepted)} "
            f"rd_acc={int(expected.rd_accepted)}"
        )
        self.cycle_index += 1

        if got != want:
            self.capture_evidence(assertion=False)
            raise AssertionError(
                f"周期 {self.cycle_index - 1} 输出不匹配（seed={self.seed}）: "
                f"dout/full/empty 期望 {want}，实际 {got}；输入 rst={rst} wr_en={wr_en} "
                f"rd_en={rd_en} din={din:#04x}；模型 count={expected.count}。\n"
                f"最近 5 个周期:\n" + "\n".join(self.trace[-5:])
            )

        await NextTimeStep()

    def trace_digest(self) -> str:
        payload = ("\n".join(self.trace) + "\n").encode("utf-8")
        return "sha256:" + hashlib.sha256(payload).hexdigest()

    def dump_trace(self) -> None:
        path = os.environ.get("FIFO_TRACE_FILE")
        if not path:
            return
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(self.trace) + "\n", encoding="utf-8")
        cocotb.log.info(f"操作轨迹已写入 {target}（{len(self.trace)} 个周期）")


def _checker(dut) -> Checker:
    seed = _seed()
    cocotb.log.info(f"FIFO 随机种子 seed={seed}（FIFO_SEED 可覆盖）")
    checker = Checker(dut, seed)
    _ACTIVE.append(checker)
    return checker


def _capturing(test):
    """用例失败时确保失败现场与周期轨迹都落盘，再原样抛出同一个 AssertionError。

    断言语句本身一字未改：本装饰器只在异常路径上补证据，不改变任何判定逻辑，
    也不改变用例名（``functools.wraps`` 保留 ``__name__``，results.xml 的 test id 不变）。
    """

    @functools.wraps(test)
    async def wrapper(dut):
        _ACTIVE.clear()
        try:
            return await test(dut)
        except AssertionError:
            for checker in _ACTIVE:
                checker.capture_evidence()
            raise

    return wrapper


@cocotb.test()
@_capturing
async def test_reset_behavior(dut):
    """CC-007 / CC-009：复位优先于读写，复位后立即读被忽略且 dout=0。"""
    ck = _checker(dut)
    await ck.start_clock()
    await ck.reset()

    assert int(dut.empty.value) == 1, "复位后 empty 必须为 1"
    assert int(dut.full.value) == 0, "复位后 full 必须为 0"
    assert int(dut.dout.value) == 0, "复位后 dout 必须为 0"

    # 复位后立即读：empty=1，读被忽略，dout 保持 0
    await ck.step(rd_en=1)
    assert int(dut.dout.value) == 0, "空读不得改变 dout"
    assert int(dut.empty.value) == 1, "空读不得改变 empty"
    ck.dump_trace()


@cocotb.test()
@_capturing
async def test_write_then_read_preserves_order(dut):
    """FR-003：写入 5 笔后按写入顺序读出，且 dout 为寄存器输出。"""
    ck = _checker(dut)
    await ck.start_clock()
    await ck.reset()

    payload = [0x10 + i for i in range(5)]
    for value in payload:
        await ck.step(wr_en=1, din=value)

    assert int(dut.empty.value) == 0
    assert int(dut.full.value) == 0

    for value in payload:
        await ck.step(rd_en=1)
        assert int(dut.dout.value) == value, f"读出顺序错误：期望 {value:#04x}"

    assert int(dut.empty.value) == 1, "读空后 empty 必须为 1"
    ck.dump_trace()


@cocotb.test()
@_capturing
async def test_full_flag_and_overflow_write(dut):
    """CC-001 / CC-008 / CC-010：写满后置 full，额外写入被忽略，读一笔后写恢复。"""
    ck = _checker(dut)
    await ck.start_clock()
    await ck.reset()

    for i in range(DEPTH):
        await ck.step(wr_en=1, din=i)
    assert int(dut.full.value) == 1, "写满 DEPTH 笔后 full 必须为 1"

    # 满时写入必须被忽略（不覆盖、不报错）
    await ck.step(wr_en=1, din=0xEE)
    assert int(dut.full.value) == 1, "满时写入不得清掉 full"

    # 读一笔 → full 撤销
    await ck.step(rd_en=1)
    assert int(dut.full.value) == 0
    assert int(dut.dout.value) == 0x00, "第一笔读出的应是 0x00"

    # 再写一笔 → 重新满
    await ck.step(wr_en=1, din=0xAA)
    assert int(dut.full.value) == 1, "读一笔再写一笔后应回到满"

    # 排空并检查顺序：0x01..0x0F 后跟 0xAA（0xEE 那次写被忽略）
    expected = list(range(1, DEPTH)) + [0xAA]
    for value in expected:
        await ck.step(rd_en=1)
        assert int(dut.dout.value) == value, f"排空顺序错误：期望 {value:#04x}"
    assert int(dut.empty.value) == 1
    ck.dump_trace()


@cocotb.test()
@_capturing
async def test_read_when_empty_holds_dout(dut):
    """CC-002：空时读被忽略，dout 保持原值。"""
    ck = _checker(dut)
    await ck.start_clock()
    await ck.reset()

    await ck.step(wr_en=1, din=0x77)
    await ck.step(rd_en=1)
    assert int(dut.dout.value) == 0x77

    for _ in range(3):
        await ck.step(rd_en=1)
        assert int(dut.dout.value) == 0x77, "空读不得改变 dout"
        assert int(dut.empty.value) == 1, "空读后仍应 empty"
    ck.dump_trace()


@cocotb.test()
@_capturing
async def test_simultaneous_read_write(dut):
    """CC-003 / CC-004 / CC-005：同周期读写的三种边界。"""
    ck = _checker(dut)
    await ck.start_clock()
    await ck.reset()

    # 空 + 同周期读写：只写发生，dout 不变（CC-003）
    await ck.step(wr_en=1, rd_en=1, din=0x11)
    assert int(dut.empty.value) == 0, "空时同周期读写应写入 1 笔"
    assert int(dut.dout.value) == 0, "空时同周期读写不得更新 dout"

    # 非空非满 + 同周期读写：count 不变，dout 更新为被读出数据（CC-005）
    await ck.step(wr_en=1, din=0x22)
    await ck.step(wr_en=1, rd_en=1, din=0x33)
    assert int(dut.dout.value) == 0x11, "同周期读写应读出最早的 0x11"
    assert int(dut.empty.value) == 0

    # 补满到 DEPTH，再验证"满 + 同周期读写"：只读发生（CC-004）
    await ck.step(rd_en=1)  # 取出 0x22
    fill_guard = 0
    while int(dut.full.value) == 0:
        await ck.step(wr_en=1, din=0x40 + ck.cycle_index % 0x40)
        fill_guard += 1
        assert fill_guard <= 4 * DEPTH, "补满阶段超过预期周期数，RTL 行为异常"
    assert int(dut.full.value) == 1

    await ck.step(wr_en=1, rd_en=1, din=0x99)
    assert int(dut.full.value) == 0, "满时同周期读写后 count 应减少 1"
    ck.dump_trace()


@cocotb.test()
@_capturing
async def test_wrap_around_multiple_rounds(dut):
    """CC-006：连续多轮写满再排空，指针正确回绕且顺序一致。"""
    ck = _checker(dut)
    await ck.start_clock()
    await ck.reset()

    for round_index in range(3):
        payload = [((round_index << 4) + i) & 0xFF for i in range(DEPTH)]
        for value in payload:
            await ck.step(wr_en=1, din=value)
        assert int(dut.full.value) == 1, f"第 {round_index} 轮应写满"
        for value in payload:
            await ck.step(rd_en=1)
            assert int(dut.dout.value) == value, f"第 {round_index} 轮回绕后顺序错误"
        assert int(dut.empty.value) == 1
    ck.dump_trace()


@cocotb.test()
@_capturing
async def test_random_against_reference_model(dut):
    """固定 seed 的随机激励，逐周期与参考模型比对（可复现）。"""
    ck = _checker(dut)
    await ck.start_clock()
    await ck.reset()

    rng = random.Random(ck.seed)
    for _ in range(600):
        wr_en = 1 if rng.random() < 0.55 else 0
        rd_en = 1 if rng.random() < 0.45 else 0
        din = rng.randrange(1 << DATA_WIDTH)
        await ck.step(wr_en=wr_en, rd_en=rd_en, din=din)

    # 排空并验证剩余数据顺序（加上安全上限，避免异常 RTL 让循环永不结束）
    drain_guard = 0
    while int(dut.empty.value) == 0:
        await ck.step(rd_en=1)
        drain_guard += 1
        assert drain_guard <= 8 * DEPTH, "排空阶段超过预期周期数，RTL 行为异常"
    assert int(dut.empty.value) == 1

    cocotb.log.info(f"随机测试轨迹摘要 {ck.trace_digest()}（seed={ck.seed}）")
    ck.dump_trace()
