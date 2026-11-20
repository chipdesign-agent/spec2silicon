"""独立评估序列，仅供隐藏回归，不进入调试 prompt。"""
import os
import random

import cocotb

from app.verification.drivers import AsyncFifoDriver


@cocotb.test()
async def async_fifo_evaluation(dut):
    driver = AsyncFifoDriver(dut)
    rng = random.Random(int(os.environ.get("CDA_SEED", "20261112")) ^ 0x6A07)
    for write_period, read_period in ((1, 7), (7, 1), (3, 5)):
        await driver.reset()
        for cycle in range(2500):
            await driver.step(w=cycle % write_period == 0, r=cycle % read_period == 0,
                wr=int(cycle % 127 < 100), rd=int(cycle % 113 > 17), data=rng.getrandbits(8))
        for _ in range(120):
            await driver.step(w=True, r=True, rd=1)
        for value in (0, 255, 128, 1, 85, 170) * 9:
            await driver.step(w=True, r=False, wr=1, data=value)
        for _ in range(90):
            await driver.step(w=True, r=True, rd=1)
