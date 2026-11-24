"""AXI-Lite 增强五通道场景；公开驱动不依赖候选内部信号。"""
from __future__ import annotations

import random
from itertools import product
from typing import Any

from app.verification.packages.axi_lite_model import AxiLiteModel
from app.verification.packages.collector import collector_for
from app.verification.packages.drivers import CycleBench, execution_configuration


def bench(dut: Any) -> CycleBench:
    return CycleBench(dut, model=AxiLiteModel(), clock="ACLK",
                      inputs={"ARESETn": 0, "AWVALID": 0, "AWADDR": 0, "WVALID": 0,
                              "WDATA": 0, "WSTRB": 0, "BREADY": 0, "ARVALID": 0,
                              "ARADDR": 0, "RREADY": 0},
                      outputs=("AWREADY", "WREADY", "BVALID", "BRESP", "ARREADY", "RVALID", "RDATA", "RRESP"))


async def reset(b: CycleBench) -> None:
    await b.step(ARESETn=0, AWVALID=0, WVALID=0, ARVALID=0, BREADY=0, RREADY=0)
    await b.step(ARESETn=1)


async def cache_write(b: CycleBench, address: int, data: int, strobe: int, order: str) -> None:
    if order not in {"aw_first", "w_first", "together"}:
        raise ValueError("未登记 AW/W 顺序")
    await b.step(AWADDR=address, WDATA=data, WSTRB=strobe,
                 AWVALID=int(order != "w_first"), WVALID=int(order != "aw_first"), BREADY=0)
    if order != "together":
        await b.idle(5, AWVALID=0, WVALID=0)
        await b.step(AWVALID=int(order == "w_first"), WVALID=int(order == "aw_first"))
    await b.step(AWVALID=0, WVALID=0)
    assert b.sample()["BVALID"] == 1


async def finish_write(b: CycleBench, stall: int = 0) -> tuple[int, dict[str, int]]:
    await b.idle(stall, BREADY=0, AWVALID=0, WVALID=0)
    event = b.cycle, b.sample()
    assert event[1]["BVALID"] == 1
    await b.step(BREADY=1)
    await b.step(BREADY=0)
    return event


async def write(b: CycleBench, address: int, data: int, strobe: int = 15,
                order: str = "together", stall: int = 0) -> tuple[int, dict[str, int]]:
    await cache_write(b, address, data, strobe, order)
    return await finish_write(b, stall)


async def read(b: CycleBench, address: int, stall: int = 0) -> tuple[int, dict[str, int]]:
    await b.step(ARVALID=1, ARADDR=address, RREADY=0)
    assert b.sample()["RVALID"] == 1
    await b.idle(stall, ARVALID=0, RREADY=0)
    event = b.cycle, b.sample()
    await b.step(ARVALID=0, RREADY=1)
    await b.step(RREADY=0)
    return event


async def run_scene(dut: Any, scene_id: str) -> None:
    b = bench(dut)
    rng = random.Random(execution_configuration("axi_lite")["seed"] ^ 0xA714)
    collector = collector_for("axi_lite")
    collector.begin(scene_id)
    scene = collector.manifest.scene(scene_id)
    names = tuple(scene.bin_axes)
    stalls = {"zero": 0, "one": 1, "long": 23}
    for values in product(*(scene.bin_axes[name] for name in names)):
        axes = dict(zip(names, values, strict=False))
        await reset(b)
        if scene_id == "data":
            address = int(axes["address"])
            await write(b, address, rng.getrandbits(32))
            await write(b, address, rng.getrandbits(32), int(axes["strobe"]))
            event = await read(b, address)
            assert event[1]["RDATA"] == b.model.registers[address]
        elif scene_id == "boundary":
            await write(b, 0, 0x1749ABCD)
            await write(b, 4, 0xB3279651)
            address = 0 if axes["address"] == "same" else 4
            await b.step(AWVALID=1, AWADDR=0, WVALID=1, WDATA=0xDCEFA198, WSTRB=15)
            if axes["read"] == "on_commit":
                await b.step(AWVALID=0, WVALID=0, ARVALID=1, ARADDR=address, RREADY=0)
                expected = 0x1749ABCD if address == 0 else 0xB3279651
            else:
                await b.step(AWVALID=0, WVALID=0)
                await b.step(ARVALID=1, ARADDR=address, RREADY=0)
                expected = 0xDCEFA198 if address == 0 else 0xB3279651
            event = b.cycle, b.sample()
            assert event[1]["RDATA"] == expected
            await b.step(ARVALID=0, BREADY=1, RREADY=1)
        elif scene_id == "timing":
            await cache_write(b, 8, rng.getrandbits(32), 15, axes["order"])
            # 同时产生读写响应，各自按独立长度反压，期间逐拍检查稳定性。
            await b.step(ARVALID=1, ARADDR=8, RREADY=0)
            await b.step(ARVALID=0)
            for tick in range(max(stalls[axes["b_stall"]], stalls[axes["r_stall"]]) + 1):
                await b.step(BREADY=int(tick >= stalls[axes["b_stall"]]),
                             RREADY=int(tick >= stalls[axes["r_stall"]]))
            event = b.cycle, b.sample()
            assert event[1]["BVALID"] == 0 and event[1]["RVALID"] == 0
        elif scene_id == "backpressure":
            response = axes["response"]
            if response in {"b", "both"}:
                await cache_write(b, 0, 0x9CB7ED31, 15, "aw_first")
            if response in {"r", "both"}:
                await b.step(ARVALID=1, ARADDR=0, RREADY=0)
            length = 1 if axes["length"] == "one" else 37
            event = b.cycle, b.sample()
            for _ in range(length):
                await b.step(AWVALID=int(response in {"b", "both"}), AWADDR=4,
                             WVALID=int(response in {"b", "both"}), WDATA=0xBADCAFE, WSTRB=15,
                             ARVALID=int(response in {"r", "both"}), ARADDR=8, BREADY=0, RREADY=0)
            await b.step(AWVALID=0, WVALID=0, ARVALID=0, BREADY=1, RREADY=1)
            assert b.model.registers[4] == 0
        elif scene_id == "configuration":
            await write(b, 0, 0xA7891234)
            request = axes["request"]
            address = {"unaligned": 1, "out_of_range": 0x20, "zero_strobe": 0}[request]
            snapshot = dict(b.model.registers)
            if axes["direction"] == "write":
                event = await write(b, address, 0xFFFFFFFF, 0 if request == "zero_strobe" else 15, "w_first")
                assert event[1]["BRESP"] == int(request != "zero_strobe") * 2
                assert b.model.registers == snapshot
            else:
                event = await read(b, address)
                assert event[1]["RRESP"] == int(request != "zero_strobe") * 2
                assert b.model.registers == snapshot
        elif scene_id == "reset":
            phase = axes["phase"]
            if phase == "aw_cached":
                await b.step(AWVALID=1, AWADDR=4)
                await b.step(AWVALID=0)
            elif phase == "w_cached":
                await b.step(WVALID=1, WDATA=0x78564321, WSTRB=15)
                await b.step(WVALID=0)
            elif phase in {"b_wait", "both_wait"}:
                await cache_write(b, 4, 0x78564321, 15, axes["order"])
            if phase in {"r_wait", "both_wait"}:
                await b.step(ARVALID=1, ARADDR=4)
            await b.step(ARESETn=0, AWVALID=1, WVALID=1, ARVALID=1)
            event = b.cycle, b.sample()
            assert all(event[1][name] == 0 for name in ("AWREADY", "WREADY", "ARREADY", "BVALID", "RVALID"))
            await b.step(ARESETn=1, AWVALID=0, WVALID=0, ARVALID=0)
            await b.idle(7)
            assert not b.model.bvalid and not b.model.rvalid
            recovered = await read(b, 4)
            assert recovered[1]["RDATA"] == 0
            await write(b, 4, 0x24681357, order=axes["order"])
        else:
            raise ValueError("AXI-Lite 场景未登记")
        collector.observe(axes=axes, cycle=event[0], observed=event[1])
    collector.end()
