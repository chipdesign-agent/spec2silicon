"""FIFO 六组增强场景的实际周期驱动；所有输出逐沿对照独立队列。"""
from __future__ import annotations

import random
from itertools import product
from typing import Any

from app.verification.packages.collector import collector_for
from app.verification.packages.drivers import CycleBench, execution_configuration, pattern_values
from app.verification.packages.fifo_model import FifoModel


def bench(dut: Any) -> CycleBench:
    config = execution_configuration("fifo")
    parameters = config["parameters"]
    return CycleBench(dut, model=FifoModel(parameters["DATA_WIDTH"], parameters["DEPTH"]),
                      clock="clk", inputs={"rst": 1, "wr_en": 0, "rd_en": 0, "din": 0},
                      outputs=("dout", "full", "empty"))


async def reset(b: CycleBench) -> None:
    await b.step(rst=1, wr_en=0, rd_en=0)
    await b.step(rst=0, wr_en=0, rd_en=0)


async def fill(b: CycleBench, occupancy: str, rng: random.Random) -> None:
    count = {"empty": 0, "middle": b.model.depth // 2, "full": b.model.depth}[occupancy]
    for _ in range(count):
        await b.step(wr_en=1, rd_en=0, din=rng.randrange(256))
    await b.step(wr_en=0, rd_en=0)


async def drain(b: CycleBench) -> None:
    while b.model.queue:
        await b.step(wr_en=0, rd_en=1)
    await b.step(wr_en=0, rd_en=0)


async def run_scene(dut: Any, scene_id: str) -> None:
    config = execution_configuration("fifo")
    rng = random.Random(config["seed"] ^ 0xF1F0)
    b = bench(dut)
    collector = collector_for("fifo")
    collector.begin(scene_id)
    scene = collector.manifest.scene(scene_id)
    names = tuple(scene.bin_axes)
    for values in product(*(scene.bin_axes[name] for name in names)):
        axes = dict(zip(names, values, strict=False))
        await reset(b)
        event: tuple[int, dict[str, int]] | None = None
        if scene_id == "data":
            rounds = 1 if axes["round"] == "first" else 3
            for _ in range(rounds):
                for value in pattern_values(axes["pattern"], 8, b.model.depth, rng):
                    await b.step(wr_en=1, rd_en=0, din=value)
                await b.step(wr_en=0, rd_en=1)
                event = b.cycle, b.sample()
                await drain(b)
        elif scene_id == "boundary":
            await fill(b, axes["occupancy"], rng)
            operation = axes["operation"]
            await b.step(wr_en=int(operation in {"write", "both"}),
                         rd_en=int(operation in {"read", "both"}), din=rng.randrange(256))
            event = b.cycle, b.sample()
            await drain(b)
        elif scene_id == "timing":
            await fill(b, "full", rng)
            await b.step(wr_en=0, rd_en=1)
            await b.idle({"zero": 0, "one": 1, "three": 3}[axes["gap"]], wr_en=0, rd_en=0)
            await b.step(wr_en=1, rd_en=0, din=0xC7)
            event = b.cycle, b.sample()
            await drain(b)
        elif scene_id == "backpressure":
            rejected = axes["rejected"]
            await fill(b, "full" if rejected == "full_write" else "empty", rng)
            length = 1 if axes["length"] == "one" else b.model.depth * 3
            await b.idle(length, wr_en=int(rejected == "full_write"),
                         rd_en=int(rejected == "empty_read"), din=0xE3)
            event = b.cycle, b.sample()
            await drain(b)
        elif scene_id == "configuration":
            await b.step(wr_en=1, rd_en=0, din=0x93)
            await b.step(wr_en=0, rd_en=1)
            operation = axes["operation"]
            previous = b.model.dout
            await b.step(wr_en=int(operation == "write_only"), rd_en=int(operation == "rejected_read"), din=0x2C)
            assert b.sample()["dout"] == previous, "非接受读不允许改变 dout"
        elif scene_id == "reset":
            await fill(b, axes["occupancy"], rng)
            operation = axes["operation"]
            await b.step(rst=1, wr_en=int(operation in {"write", "both"}),
                         rd_en=int(operation in {"read", "both"}), din=255)
            event = b.cycle, b.sample()
            await b.step(rst=0, wr_en=0, rd_en=1)
            assert b.sample() == {"dout": 0, "full": 0, "empty": 1}
        else:
            raise ValueError("FIFO 场景未登记")
        if event is None:
            event = b.cycle, b.sample()
        collector.observe(axes=axes, cycle=event[0], observed=event[1])
    collector.end()
