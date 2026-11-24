"""异步 FIFO 双域事件驱动与频比/相位/流量交叉，不判断物理 CDC 安全。"""
from __future__ import annotations

import random
from collections import deque
from itertools import product
from typing import Any

from cocotb.triggers import Timer

from app.verification.packages.async_fifo_model import AsyncFifoModel
from app.verification.packages.collector import collector_for
from app.verification.packages.drivers import execution_configuration, pattern_values


class AsyncBench:
    def __init__(self, dut: Any) -> None:
        config = execution_configuration("async_fifo")
        self.dut = dut
        self.width = config["parameters"]["DATA_WIDTH"]
        self.model = AsyncFifoModel(self.width, config["parameters"]["DEPTH"])
        self.cycle = 0
        self.queue: deque[int] = deque()
        self.inputs = {"wrst": 1, "rrst": 1, "wr_en": 0, "rd_en": 0, "din": 0}
        dut.wclk.value = dut.rclk.value = 0
        for name, value in self.inputs.items():
            getattr(dut, name).value = value

    def sample(self) -> dict[str, int]:
        return {name: int(getattr(self.dut, name).value) for name in ("dout", "full", "empty")}

    async def tick(self, write_edge: bool = True, read_edge: bool = True,
                   delay: int = 3, **changes: int) -> dict[str, int]:
        if not set(changes) <= set(self.inputs):
            raise ValueError("异步 FIFO 驱动输入未登记")
        self.dut.wclk.value = self.dut.rclk.value = 0
        self.inputs.update(changes)
        for name, value in self.inputs.items():
            getattr(self.dut, name).value = value
        if type(delay) is not int or delay < 1:
            raise ValueError("双域沿间隔必须大于固定采样稳定时间")
        await Timer(delay * 1000 - 100, unit="ps")
        self.model.reset(wrst=self.inputs["wrst"], rrst=self.inputs["rrst"])
        if self.inputs["wrst"] and self.inputs["rrst"]:
            self.queue.clear()
        if self.cycle > 0:
            assert self.sample() == self.model.outputs, "异步复位或沿前输出不匹配"
        accepted_read = bool(read_edge and not self.inputs["rrst"] and self.inputs["rd_en"] and not self.model.empty)
        accepted_write = bool(write_edge and not self.inputs["wrst"] and self.inputs["wr_en"] and not self.model.full)
        expected_data = self.queue.popleft() if accepted_read else None
        if accepted_write:
            self.queue.append(self.inputs["din"] & ((1 << self.width) - 1))
        expected = self.model.tick(write_edge=write_edge, read_edge=read_edge, **self.inputs)
        self.dut.wclk.value = int(write_edge)
        self.dut.rclk.value = int(read_edge)
        self.cycle += 1
        await Timer(100, unit="ps")
        observed = self.sample()
        assert observed == expected, f"双域事件{self.cycle}：实际{observed}，期望{expected}"
        if accepted_read:
            assert observed["dout"] == expected_data, "跨域数据丢失、重复或乱序"
        return observed

    async def reset(self, release: str = "together") -> None:
        await self.tick(wrst=1, rrst=1, wr_en=0, rd_en=0)
        if release == "write_first":
            for _ in range(5):
                await self.tick(wrst=0, rrst=1)
        elif release == "read_first":
            for _ in range(5):
                await self.tick(wrst=1, rrst=0)
        elif release != "together":
            raise ValueError("未登记共同复位释放方式")
        await self.tick(wrst=0, rrst=0)
        for _ in range(4):
            await self.tick()

    async def fill(self, count: int, rng: random.Random) -> None:
        for _ in range(count):
            await self.tick(write_edge=True, read_edge=False, wr_en=1, rd_en=0,
                            din=rng.randrange(1 << self.width))
        for _ in range(4):
            await self.tick(wr_en=0, rd_en=0)

    async def drain(self) -> None:
        for _ in range(self.model.depth + 12):
            await self.tick(wr_en=0, rd_en=1)
        assert not self.queue and self.sample()["empty"] == 1
        await self.tick(rd_en=0)


async def traffic(b: AsyncBench, rng: random.Random, *, ratio: str, phase: str,
                  mode: str) -> tuple[int, dict[str, int]]:
    write_period, read_period = {"write_fast": (6, 14), "equal": (10, 10), "read_fast": (14, 6)}[ratio]
    next_write = 0
    next_read = {"aligned": 0, "offset": 3, "near_edge": 1}[phase]
    time = 0
    for event in range(b.model.depth * 40):
        instant = min(next_write, next_read)
        write_edge, read_edge = instant == next_write, instant == next_read
        if mode == "continuous":
            wr_en = rd_en = 1
        elif mode == "burst":
            wr_en, rd_en = int(event % 23 < 17), int(event % 19 >= 5)
        elif mode == "gapped":
            wr_en, rd_en = int(rng.random() < 0.67), int(rng.random() < 0.59)
        else:
            raise ValueError("未登记流量")
        await b.tick(write_edge, read_edge, delay=max(instant - time, 1), wr_en=wr_en,
                     rd_en=rd_en, din=rng.randrange(1 << b.width))
        time = instant
        if write_edge:
            next_write += write_period
        if read_edge:
            next_read += read_period
    event = b.cycle, b.sample()
    await b.drain()
    return event


async def run_scene(dut: Any, scene_id: str) -> None:
    rng = random.Random(execution_configuration("async_fifo")["seed"] ^ 0xA5F1)
    b = AsyncBench(dut)
    collector = collector_for("async_fifo")
    collector.begin(scene_id)
    scene = collector.manifest.scene(scene_id)
    names = tuple(scene.bin_axes)
    for values in product(*(scene.bin_axes[name] for name in names)):
        axes = dict(zip(names, values, strict=False))
        await b.reset()
        if scene_id == "data":
            rounds = 1 if axes["wrap"] == "first" else 5
            for _ in range(rounds):
                for value in pattern_values(axes["pattern"], b.width, b.model.depth, rng):
                    await b.tick(write_edge=True, read_edge=False, wr_en=1, rd_en=0, din=value)
                await b.drain()
            event = b.cycle, b.sample()
        elif scene_id == "boundary":
            if axes["transition"] == "empty_release":
                await b.tick(write_edge=True, read_edge=False, wr_en=1, rd_en=0, din=1)
                for edge in range({"one": 1, "two": 2, "three": 3}[axes["remote_edges"]]):
                    await b.tick(write_edge=False, read_edge=True, wr_en=0, rd_en=0)
                    assert b.sample()["empty"] == int(edge < 2)
            else:
                await b.fill(b.model.depth, rng)
                await b.tick(write_edge=False, read_edge=True, wr_en=0, rd_en=1)
                for edge in range({"one": 1, "two": 2, "three": 3}[axes["remote_edges"]]):
                    await b.tick(write_edge=True, read_edge=False, wr_en=0, rd_en=0)
                    assert b.sample()["full"] == int(edge < 2)
            event = b.cycle, b.sample()
            await b.drain()
        elif scene_id == "timing":
            event = await traffic(b, rng, ratio=axes["ratio"], phase=axes["phase"], mode=axes["traffic"])
        elif scene_id == "backpressure":
            blocked = axes["blocked"]
            if blocked in {"full_write", "read_pause"}:
                await b.fill(b.model.depth, rng)
                for _ in range(b.model.depth * 3):
                    await b.tick(write_edge=True, read_edge=False, wr_en=1, rd_en=0, din=0)
            elif blocked == "empty_read":
                for _ in range(29):
                    await b.tick(write_edge=False, read_edge=True, wr_en=0, rd_en=1)
            else:
                await b.fill(b.model.depth, rng)
                for _ in range(b.model.depth + 7):
                    await b.tick(write_edge=False, read_edge=True, wr_en=0, rd_en=1)
            event = b.cycle, b.sample()
            await b.drain()
        elif scene_id == "configuration":
            await b.fill(1, rng)
            await b.drain()
            previous = b.sample()["dout"]
            operation = axes["operation"]
            await b.tick(wr_en=int(operation == "remote_write"), rd_en=int(operation == "rejected_read"), din=0x69)
            assert b.sample()["dout"] == previous
            event = b.cycle, b.sample()
            await b.drain()
        elif scene_id == "reset":
            await b.fill({"empty": 0, "nonempty": b.model.depth // 2, "full": b.model.depth}[axes["occupancy"]], rng)
            await b.reset(axes["release"])
            event = b.cycle, b.sample()
            assert event[1] == {"dout": 0, "full": 0, "empty": 1}
            await b.fill(b.model.depth, rng)
            await b.drain()
        else:
            raise ValueError("异步 FIFO 场景未登记")
        collector.observe(axes=axes, cycle=event[0], observed=event[1])
    collector.end()
