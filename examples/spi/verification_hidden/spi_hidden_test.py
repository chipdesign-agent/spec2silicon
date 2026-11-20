"""独立 SPI 评估向量，覆盖非对称字节、长分频与各边沿复位。"""
import os
import random

import cocotb

from app.verification.serial_drivers import SpiDriver


@cocotb.test()
async def spi_evaluation(dut):
    driver = SpiDriver(dut)
    await driver.reset()
    rng = random.Random(int(os.environ.get("CDA_SEED", "20261112")) ^ 0x13B7)
    for _ in range(120):
        await driver.exchange(rng.randrange(256), rng.randrange(256), rng.choice((1, 3, 7, 31, 257)))
    for delay in range(16):
        await driver.tick(start=1, tx_data=0x96, clk_div=1)
        for _ in range(delay):
            await driver.tick(miso=1)
        await driver.reset()
        await driver.exchange(0x69, 0xB3, 2)
