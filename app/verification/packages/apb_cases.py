"""APB 增强地址、strobes、等待、IRQ 优先与复位场景。"""
from __future__ import annotations

import random
from itertools import product
from typing import Any

from app.verification.packages.apb_model import ApbModel
from app.verification.packages.collector import collector_for
from app.verification.packages.drivers import CycleBench, execution_configuration


def bench(dut: Any) -> CycleBench:
    return CycleBench(dut, model=ApbModel(), clock="PCLK", combinational=True,
                      inputs={"PRESETn": 0, "PSEL": 0, "PENABLE": 0, "PWRITE": 0,
                              "PADDR": 0, "PWDATA": 0, "PSTRB": 0, "irq_set": 0},
                      outputs=("PREADY", "PSLVERR", "PRDATA"))


async def reset(b: CycleBench) -> None:
    await b.step(PRESETn=0, PSEL=0, PENABLE=0, irq_set=0)
    await b.step(PRESETn=1, PSEL=0, PENABLE=0)


async def transfer(b: CycleBench, *, address: int, write: int, data: int = 0,
                   strobe: int = 15, irq_set: int = 0,
                   trailing_idle: bool = True) -> tuple[int, dict[str, int]]:
    await b.step(PSEL=1, PENABLE=0, PADDR=address, PWRITE=write, PWDATA=data, PSTRB=strobe, irq_set=0)
    assert b.sample()["PREADY"] == 0
    await b.step(PENABLE=1)
    event = b.cycle, b.sample()
    assert event[1]["PREADY"] == 1, "恰好一个等待周期后必须完成"
    await b.step(irq_set=irq_set)
    if trailing_idle:
        await b.step(PSEL=0, PENABLE=0, irq_set=0)
    return event


async def run_scene(dut: Any, scene_id: str) -> None:
    b = bench(dut)
    rng = random.Random(execution_configuration("apb")["seed"] ^ 0xAB47)
    collector = collector_for("apb")
    collector.begin(scene_id)
    scene = collector.manifest.scene(scene_id)
    names = tuple(scene.bin_axes)
    addresses = {"ctrl": 0, "status": 4, "data": 8, "irq": 12}
    for values in product(*(scene.bin_axes[name] for name in names)):
        axes = dict(zip(names, values, strict=False))
        await reset(b)
        if scene_id == "data":
            address = addresses[axes["address"]]
            await b.step(irq_set=0xF3E5A78D)
            await transfer(b, address=address, write=1, data=rng.getrandbits(32), strobe=15)
            await transfer(b, address=address, write=1, data=rng.getrandbits(32), strobe=int(axes["strobe"]))
            event = await transfer(b, address=address, write=0)
            assert event[1]["PRDATA"] == b.model.registers[address]
        elif scene_id == "boundary":
            await b.step(irq_set=0xFFFFFFFF)
            set_bits = {"none": 0, "disjoint": 0x80000000, "overlap": 0xF}[axes["set"]]
            phase = axes["phase"]
            await b.step(
                PSEL=1, PENABLE=0, PWRITE=1, PADDR=12, PWDATA=15, PSTRB=15,
                irq_set=set_bits if phase == "idle" else 0)
            await b.step(PENABLE=1, irq_set=set_bits if phase == "wait" else 0)
            await b.step(irq_set=set_bits if phase == "complete" else 0)
            await b.step(PSEL=0, PENABLE=0, irq_set=0)
            event = await transfer(b, address=12, write=0)
        elif scene_id == "timing":
            direction = int(axes["direction"] == "write")
            await transfer(b, address=8, write=direction, data=0x91E7C3A5, trailing_idle=False)
            await b.idle({"zero": 0, "one": 1, "three": 3}[axes["gap"]], PSEL=0, PENABLE=0)
            event = await transfer(b, address=8, write=direction, data=0x685AF2B4)
        elif scene_id == "backpressure":
            write = int(axes["direction"] == "write")
            await transfer(b, address=8, write=1, data=0x11335577)
            await b.step(PSEL=1, PENABLE=0, PWRITE=write, PADDR=8, PWDATA=0xDEADBEEF, PSTRB=15)
            if axes["cancel"] == "wait":
                # 等待 access 的沿前撤销，不能让第一个等待沿之后再提交。
                await b.step(PENABLE=1)
            await b.step(PSEL=0, PENABLE=0)
            event = b.cycle, b.sample()
            read = await transfer(b, address=8, write=0)
            assert read[1]["PRDATA"] == 0x11335577
        elif scene_id == "configuration":
            address = {"unaligned": 1, "out_of_range": 0x20, "status": 4}[axes["address"]]
            snapshot = dict(b.model.registers)
            event = await transfer(b, address=address, write=int(axes["direction"] == "write"), data=0xFFFFFFFF)
            assert b.model.registers == snapshot
            assert event[1]["PSLVERR"] == int(address not in {0, 4, 8, 12})
            assert event[1]["PRDATA"] == 0
        elif scene_id == "reset":
            await transfer(b, address=8, write=1, data=0x76543210)
            phase = axes["phase"]
            if phase != "idle":
                await b.step(
                    PSEL=1, PENABLE=0, PWRITE=int(axes["direction"] == "write"), PADDR=8,
                    PWDATA=0xFEDCBA98, PSTRB=15)
            if phase == "wait":
                await b.drive(PENABLE=1)
            elif phase == "complete":
                await b.step(PENABLE=1)
                assert b.sample()["PREADY"] == 1
            await b.step(PRESETn=0)
            event = b.cycle, b.sample()
            await b.step(PRESETn=1, PSEL=0, PENABLE=0)
            read = await transfer(b, address=8, write=0)
            assert read[1]["PRDATA"] == 0
        else:
            raise ValueError("APB 场景未登记")
        collector.observe(axes=axes, cycle=event[0], observed=event[1])
    collector.end()
