"""SPI mode0 六组场景；逐 clk 周期核对数据、边沿、锁存与完成时刻。"""
from __future__ import annotations

import random
from itertools import product
from typing import Any

from app.verification.packages.collector import collector_for
from app.verification.packages.drivers import CycleBench, execution_configuration, pattern_values
from app.verification.packages.spi_model import SpiModel


def bench(dut: Any) -> CycleBench:
    return CycleBench(dut, model=SpiModel(), clock="clk",
                      inputs={"rst": 1, "start": 0, "tx_data": 0, "clk_div": 1, "miso": 0},
                      outputs=("sclk", "cs_n", "mosi", "busy", "done", "rx_data"))


async def reset(b: CycleBench) -> None:
    await b.step(rst=1, start=0)
    await b.step(rst=0, start=0)


async def transfer(b: CycleBench, *, tx: int, rx: int, divider: int,
                   change: str = "none", busy_phase: str | None = None,
                   held: bool = False, reset_at: int | None = None,
                   edge: str | None = None, trailing_idle: bool = True) -> tuple[int, dict[str, int]]:
    if edge not in {None, "rising", "falling"}:
        raise ValueError("SPI 边沿不属于登记范围")
    half = max(divider, 1)
    if reset_at == 0:
        await b.step(rst=1, start=0, tx_data=tx, clk_div=divider)
        return b.cycle, b.sample()
    await b.step(rst=0, start=1, tx_data=tx, clk_div=divider)
    accepted = b.cycle
    injection = {"first": 1, "middle": 8 * half, "last": 15 * half}.get(busy_phase or "", -1)
    edge_event: tuple[int, dict[str, int]] | None = None
    for elapsed in range(1, 16 * half + 1):
        bit = min((elapsed - 1) // (2 * half), 7)
        changes = {"start": int(elapsed == injection or (held and injection <= elapsed < 16 * half)),
                   "miso": (rx >> (7 - bit)) & 1}
        if change in {"tx", "both"} and elapsed >= half:
            changes["tx_data"] = tx ^ 255
        if change in {"divider", "both"} and elapsed >= half:
            changes["clk_div"] = (divider + 17) & 65535
        if elapsed == reset_at:
            changes["rst"] = 1
        observed = await b.step(**changes)
        if elapsed == reset_at:
            assert observed == {"sclk": 0, "cs_n": 1, "mosi": 0, "busy": 0, "done": 0, "rx_data": 0}
            return b.cycle, observed
        assert observed["done"] == int(elapsed == 16 * half), "done 只能在完整第八下降沿产生"
        if elapsed % half == 0:
            actual_edge = "rising" if (elapsed // half) % 2 else "falling"
            if actual_edge == edge:
                edge_event = b.cycle, dict(observed)
    assert b.cycle - accepted == 16 * half
    assert b.sample()["rx_data"] == rx
    event = edge_event if edge is not None else (b.cycle, b.sample())
    if event is None:
        raise AssertionError("事务未采样到登记边沿")
    if trailing_idle:
        await b.step(start=0, rst=0)
        assert b.sample()["done"] == 0
    return event


async def run_scene(dut: Any, scene_id: str) -> None:
    rng = random.Random(execution_configuration("spi")["seed"] ^ 0x5A19)
    b = bench(dut)
    collector = collector_for("spi")
    collector.begin(scene_id)
    scene = collector.manifest.scene(scene_id)
    names = tuple(scene.bin_axes)
    for values in product(*(scene.bin_axes[name] for name in names)):
        axes = dict(zip(names, values, strict=False))
        await reset(b)
        tx, rx = rng.randrange(256), rng.randrange(256)
        divider = int(axes.get("divider", "3"))
        if scene_id == "data":
            event = (b.cycle, b.sample())
            for tx in pattern_values(axes["pattern"], 8, 8, rng):
                event = await transfer(b, tx=tx, rx=tx ^ 0x6D, divider=3)
        elif scene_id == "boundary":
            # 每笔在模型中逐沿检查 rising 采样与 falling 更新，两类各保留独立 trial。
            event = await transfer(b, tx=tx, rx=rx, divider=divider, edge=axes["edge"])
        elif scene_id == "timing":
            await transfer(b, tx=tx, rx=rx, divider=divider, trailing_idle=False)
            await b.idle({"zero": 0, "one": 1, "three": 3}[axes["gap"]], start=0)
            event = await transfer(b, tx=tx ^ 255, rx=rx ^ 255, divider=divider)
        elif scene_id == "backpressure":
            event = await transfer(b, tx=tx, rx=rx, divider=3, busy_phase=axes["phase"], held=axes["request"] == "held")
        elif scene_id == "configuration":
            event = await transfer(b, tx=tx, rx=rx, divider=divider, change=axes["change"])
        elif scene_id == "reset":
            phase = axes["phase"]
            phase_offsets = {
                "idle": 0, "first_rising": 1, "middle_falling": 8, "last_rising": 15, "complete": 16}
            at = phase_offsets[phase] * max(divider, 1)
            event = await transfer(b, tx=tx, rx=rx, divider=divider, reset_at=at)
            await b.idle(19 * max(divider, 1), rst=0, start=0)
            assert b.sample()["done"] == 0 and b.sample()["busy"] == 0
            await transfer(b, tx=tx ^ 255, rx=rx ^ 255, divider=divider)
        else:
            raise ValueError("SPI 场景未登记")
        collector.observe(axes=axes, cycle=event[0], observed=event[1])
    collector.end()
