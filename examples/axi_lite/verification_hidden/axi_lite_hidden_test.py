"""独立随机事务和长背压序列；不进入公开调试上下文。"""
from __future__ import annotations

import os
import random

import cocotb

from app.verification.drivers import AxiLiteDriver


@cocotb.test()
async def randomized_channels(dut: object) -> None:
    rng = random.Random(int(os.environ.get("CDA_SEED", "20261112")) ^ 0xA417)
    driver = AxiLiteDriver(dut)
    await driver.reset()
    for transaction in range(96):
        address = rng.choice((0, 4, 8, 12, 5, 20, 252))
        await driver.write(address, rng.getrandbits(32), strobes=rng.randrange(16),
                           aw_delay=rng.randrange(12), w_delay=rng.randrange(12),
                           stall=rng.randrange(18))
        await driver.read(rng.choice((0, 4, 8, 12, address)), stall=rng.randrange(18))
        if transaction % 13 == 0:
            await driver.tick(AWVALID=1, AWADDR=rng.choice((0, 4, 8, 12)))
            await driver.reset()
            await driver.write(8, rng.getrandbits(32), aw_delay=9, stall=17)
    # 响应阻塞时继续保持各 VALID，待消费后才允许下一次地址/数据握手。
    await driver.tick(AWVALID=1, AWADDR=4, WVALID=1, WDATA=0xBC91E207, ARVALID=1, ARADDR=8)
    await driver.tick()
    for _ in range(23):
        result = await driver.tick(AWVALID=1, AWADDR=12, WVALID=1, WDATA=0x3472AD59,
                                   ARVALID=1, ARADDR=0)
        driver.require(result["AWREADY"] == result["WREADY"] == result["ARREADY"] == 0)
    await driver.tick(BREADY=1, RREADY=1, AWVALID=1, AWADDR=12, WVALID=1,
                      WDATA=0x3472AD59, ARVALID=1, ARADDR=0)
    await driver.tick(AWVALID=1, AWADDR=12, WVALID=1, WDATA=0x3472AD59, ARVALID=1, ARADDR=0)
    await driver.tick()
    await driver.tick(BREADY=1, RREADY=1)
    driver.require(await driver.read(12) == (0x3472AD59, 0))
    await driver.reset()
    for address in (0, 4, 8, 12):
        driver.require(await driver.read(address) == (0, 0))
