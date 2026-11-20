"""独立 APB 评估：地址别名、撤销、复位和置位优先。"""
import os
import random

import cocotb

from app.verification.drivers import ApbDriver


@cocotb.test()
async def apb_evaluation(dut):
    driver = ApbDriver(dut)
    rng = random.Random(int(os.environ.get("CDA_SEED", "20261112")) ^ 0x49E2)
    await driver.tick(PRESETn=0)
    for address in range(256):
        await driver.transfer(address, write=True, data=rng.getrandbits(32), strobes=rng.randrange(16))
        await driver.transfer(address)
    for address in (0, 8, 12):
        await driver.tick(PSEL=1, PWRITE=1, PADDR=address, PWDATA=0xFFFFFFFF)
        await driver.tick(PSEL=1, PENABLE=1, PWRITE=1, PADDR=address, PWDATA=0xFFFFFFFF)
        await driver.tick()
        await driver.transfer(address)
        await driver.tick(PSEL=1, PWRITE=1, PADDR=address)
        await driver.tick(PRESETn=0, PSEL=1, PENABLE=1, PWRITE=1, PADDR=address)
        await driver.transfer(address)
    for bit in range(32):
        await driver.tick(irq_set=1 << bit)
        await driver.transfer(12, write=True, data=0xFFFFFFFF, strobes=1 << (bit // 8), irq_set=1 << bit)
        await driver.transfer(12)
