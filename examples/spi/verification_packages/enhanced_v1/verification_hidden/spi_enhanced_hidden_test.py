"""SPI 独立私有帧序列与逐周期干扰，不复用公开 transfer。"""
import random

import cocotb

from app.verification.packages.spi_cases import bench, reset
from app.verification.packages.drivers import execution_configuration


async def private_frame(b, rng, divider, interrupt=-1):
    tx, rx = rng.randrange(256), rng.randrange(256)
    half = max(divider, 1)
    await b.step(start=1, tx_data=tx, clk_div=divider, rst=0)
    for tick in range(1, half * 16 + 1):
        bit = min((tick - 1) // (half * 2), 7)
        await b.step(start=int(tick % 7 == 3 and tick < half * 16), tx_data=rng.randrange(256),
                     clk_div=rng.randrange(512), miso=(rx >> (7 - bit)) & 1, rst=int(tick == interrupt))
        if tick == interrupt:
            await b.idle(half * 19, rst=0, start=0)
            assert b.sample()["done"] == b.sample()["busy"] == 0
            return
    assert b.sample()["rx_data"] == rx and b.sample()["done"] == 1
    await b.step(start=0)


@cocotb.test()
async def private_01(dut):
    b = bench(dut)
    rng = random.Random(execution_configuration("spi")["seed"] ^ 0x7193)
    await reset(b)
    for divider in (5, 7, 19, 63, 511, 1023):
        await private_frame(b, rng, divider)


@cocotb.test()
async def private_02(dut):
    b = bench(dut)
    rng = random.Random(execution_configuration("spi")["seed"] ^ 0xE579)
    await reset(b)
    for divider in (0, 1, 5, 11):
        for point in (2, 5, 11, 15):
            await private_frame(b, rng, divider, point * max(divider, 1))
            await private_frame(b, rng, divider)


@cocotb.test()
async def private_03(dut):
    b = bench(dut)
    rng = random.Random(execution_configuration("spi")["seed"] ^ 0xAD17)
    await reset(b)
    for frame in range(53):
        await private_frame(b, rng, frame % 13)
        await b.idle(frame % 5, start=0)
