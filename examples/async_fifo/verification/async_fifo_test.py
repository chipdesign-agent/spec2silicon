"""可见用例：满空保护、数据顺序、双域延迟和回绕。"""
import os
import random

import cocotb

from app.verification.drivers import AsyncFifoDriver


@cocotb.test()
async def async_fifo_contract(dut):
    driver = AsyncFifoDriver(dut)
    await driver.reset()
    for _ in range(5):
        await driver.step(w=True, r=True, rd=1)
    for epoch in range(5):
        for value in range(20):
            await driver.step(w=True, r=False, wr=1, data=(value + epoch * 37) & 255)
        for _ in range(4):
            await driver.step(w=False, r=True)
        for _ in range(21):
            await driver.step(w=True, r=True, rd=1)
    rng = random.Random(int(os.environ.get("CDA_SEED", "20261112")))
    for cycle in range(1600):
        await driver.step(w=cycle % 2 == 0, r=cycle % 3 == 1,
                          wr=rng.randrange(2), rd=rng.randrange(2), data=rng.randrange(256))
    await driver.reset()
