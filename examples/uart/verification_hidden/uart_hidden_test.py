"""独立 UART 评估序列，不向公开上下文暴露。"""
import os
import random

import cocotb

from app.models.reference.uart_model import UartModel
from app.verification.serial_drivers import UartDriver


@cocotb.test()
async def uart_evaluation(dut):
    driver = UartDriver(dut)
    await driver.reset()
    rng = random.Random(int(os.environ.get("CDA_SEED", "20261112")) ^ 0x78A2)
    for value in [1 << bit for bit in range(8)]:
        await driver.exchange(value, parity=True, odd=bool(value & 5))
    for period in (860, 868, 876):
        for _ in range(4):
            value = rng.randrange(256)
            await driver.receive(UartModel.encode(value), period=period, idle_bits=0)
    for odd in (False, True):
        bits = list(UartModel.encode(0xE1, parity=True, odd=odd))
        bits[9] ^= 1
        bits[-1] = 0
        await driver.receive(tuple(bits), parity=True, odd=odd)
    for _ in range(1000):
        await driver.tick(rx=0)
    await driver.reset()
    await driver.exchange(0xC7)
