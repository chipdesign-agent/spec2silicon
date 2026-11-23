"""增强私有时序与数据，旧隐藏资产只读；不生成公开 functional bins。"""
import random

import cocotb

from app.verification.packages.async_fifo_cases import AsyncBench
from app.verification.packages.drivers import execution_configuration


@cocotb.test()
async def private_01(dut):
    b = AsyncBench(dut)
    rng = random.Random(execution_configuration("async_fifo")["seed"] ^ 0x71B9)
    await b.reset("read_first")
    for tick in range(b.model.depth * 73):
        await b.tick(write_edge=tick % 5 == 0, read_edge=tick % 3 == 1, delay=2,
                     wr_en=int(rng.random() < 0.79), rd_en=int(rng.random() < 0.68),
                     din=rng.randrange(1 << b.width))
    await b.drain()


@cocotb.test()
async def private_02(dut):
    b = AsyncBench(dut)
    rng = random.Random(execution_configuration("async_fifo")["seed"] ^ 0xC615)
    await b.reset()
    for epoch in range(7):
        await b.fill(b.model.depth - epoch % 3, rng)
        for tick in range(17):
            await b.tick(write_edge=tick % 7 == 0, read_edge=tick % 2 == 0,
                         wr_en=1, rd_en=1, din=(tick * 131 + epoch) & ((1 << b.width) - 1))
        await b.reset("write_first" if epoch % 2 else "read_first")
        await b.fill(b.model.depth, rng)
        await b.drain()


@cocotb.test()
async def private_03(dut):
    b = AsyncBench(dut)
    await b.reset()
    for epoch in range(11):
        for index in range(b.model.depth + 9):
            await b.tick(write_edge=True, read_edge=False, wr_en=1, rd_en=0,
                         din=((epoch + 1) * 257 ^ index * 37) & ((1 << b.width) - 1))
        for index in range(b.model.depth + 13):
            await b.tick(write_edge=False, read_edge=True, wr_en=0, rd_en=1, delay=5)
        await b.drain()
