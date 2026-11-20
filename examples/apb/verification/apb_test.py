"""APB 可见寄存器及协议回归。"""
import os
import random

import cocotb

from app.verification.drivers import ApbDriver


@cocotb.test()
async def apb_contract(dut):
    driver = ApbDriver(dut)
    await driver.tick(PRESETn=0)
    for address in (0, 4, 8, 12, 1, 16, 255):
        await driver.transfer(address)
    for strobes in range(16):
        await driver.transfer(0, write=True, data=0xAABBCCDD, strobes=strobes)
        await driver.transfer(0)
        await driver.transfer(8, write=True, data=0x10203040, strobes=strobes)
        await driver.transfer(8)
    await driver.tick(irq_set=0xFFFFFFFF)
    await driver.transfer(12, write=True, data=0xFFFFFFFF, strobes=5, irq_set=1)
    await driver.transfer(12)
    rng = random.Random(int(os.environ.get("CDA_SEED", "20261112")))
    for _ in range(160):
        address = rng.choice((0, 4, 8, 12, 3, 64))
        await driver.transfer(address, write=True, data=rng.getrandbits(32), strobes=rng.randrange(16))
        await driver.transfer(address)
    await driver.tick(PRESETn=0)
    for address in (0, 4, 8, 12):
        await driver.transfer(address)
