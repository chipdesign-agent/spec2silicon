"""独立 APB 私有数据和阶段序列，不复用公开场景枚举。"""
import random

import cocotb

from app.verification.packages.apb_cases import bench, reset
from app.verification.packages.drivers import execution_configuration


@cocotb.test()
async def private_01(dut):
    b = bench(dut)
    rng = random.Random(execution_configuration("apb")["seed"] ^ 0x71A3)
    await reset(b)
    for transaction in range(193):
        await b.step(PSEL=1, PENABLE=0, PWRITE=transaction % 2, PADDR=rng.randrange(32),
                     PWDATA=rng.getrandbits(32), PSTRB=rng.randrange(16), irq_set=rng.getrandbits(32))
        await b.step(PENABLE=1, irq_set=rng.getrandbits(32))
        await b.step(irq_set=rng.getrandbits(32))
        await b.step(PSEL=0, PENABLE=0, irq_set=0)
        await b.idle(transaction % 5, PSEL=0)


@cocotb.test()
async def private_02(dut):
    b = bench(dut)
    await reset(b)
    for index in range(47):
        await b.step(PSEL=1, PENABLE=0, PWRITE=1, PADDR=12,
                     PWDATA=(1 << (index % 32)), PSTRB=1 << (index % 4), irq_set=0xFFFFFFFF)
        await b.step(PENABLE=1, irq_set=1 << ((index + 11) % 32))
        await b.step(PSEL=0, PENABLE=0, irq_set=0)
        await b.step(PSEL=1, PENABLE=0, PWRITE=0, PADDR=12)
        await b.step(PENABLE=1)
        await b.step()
        await b.step(PSEL=0, PENABLE=0)


@cocotb.test()
async def private_03(dut):
    b = bench(dut)
    await reset(b)
    for phase in range(29):
        await b.step(PSEL=1, PENABLE=0, PWRITE=1, PADDR=8, PWDATA=phase * 0x731A97, PSTRB=15)
        if phase % 3:
            await b.step(PENABLE=1)
        await b.step(PRESETn=0, irq_set=0xFFFFFFFF)
        await b.step(PRESETn=1, PSEL=0, PENABLE=0, irq_set=0)
        await b.step(PSEL=1, PENABLE=0, PWRITE=0, PADDR=8)
        await b.step(PENABLE=1)
        assert b.sample()["PRDATA"] == 0
        await b.step()
        await b.step(PSEL=0, PENABLE=0)
