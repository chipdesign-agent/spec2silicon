"""UART 独立私有串行时序；不复用公开 frame 场景。"""
import random

import cocotb

from app.verification.packages.uart_cases import bench, reset
from app.verification.packages.drivers import execution_configuration
from app.verification.packages.uart_model import frame_bits


async def private_stream(b, data, enabled, odd, corrupt=False, interrupt=-1):
    bits = list(frame_bits(data, enabled, odd))
    if corrupt:
        bits[-1] = 0
        if enabled:
            bits[-2] ^= 1
    tick = 0
    pulses = 0
    for symbol, bit in enumerate(bits):
        for offset in range(b.model.bit_cycles):
            observed = await b.step(rst=int(tick == interrupt), rx=bit, tx_start=int(tick == 0),
                                    tx_data=data ^ 0x71, parity_en=enabled if tick < b.model.bit_cycles else 1 - enabled,
                                    parity_odd=odd if tick < b.model.bit_cycles else 1 - odd)
            pulses += observed["rx_valid"]
            if tick == interrupt:
                await b.idle(b.model.bit_cycles * 2, rst=0, rx=1, tx_start=0)
                assert b.sample()["tx_busy"] == 0 and b.sample()["rx_data"] == 0
                return
            tick += 1
    for _ in range(7):
        pulses += (await b.step(rx=1, tx_start=0))["rx_valid"]
    assert pulses == int(not corrupt)


@cocotb.test()
async def private_01(dut):
    b = bench(dut)
    rng = random.Random(execution_configuration("uart")["seed"] ^ 0x7195)
    await reset(b)
    for index in range(19):
        await private_stream(b, rng.randrange(256), index % 2, (index // 2) % 2)


@cocotb.test()
async def private_02(dut):
    b = bench(dut)
    rng = random.Random(execution_configuration("uart")["seed"] ^ 0xD795)
    await reset(b)
    for index in range(13):
        await private_stream(b, rng.randrange(256), 1, index % 2)
        previous = b.sample()["rx_data"]
        await private_stream(b, rng.randrange(256), 1, index % 2, corrupt=True)
        assert b.sample()["rx_data"] == previous


@cocotb.test()
async def private_03(dut):
    b = bench(dut)
    rng = random.Random(execution_configuration("uart")["seed"] ^ 0xE7A1)
    await reset(b)
    for point in (1, 3, 6, 9, 10):
        await private_stream(b, rng.randrange(256), 1, 1, interrupt=point * b.model.bit_cycles + 1)
        await private_stream(b, rng.randrange(256), 1, 0)
