"""UART 可见回归：精确位周期、全双工、奇偶与帧错误。"""
import cocotb

from app.models.reference.uart_model import UartModel
from app.verification.serial_drivers import UartDriver


@cocotb.test()
async def uart_contract(dut):
    driver = UartDriver(dut)
    await driver.reset()
    for value in (0, 255, 85, 128):
        await driver.exchange(value)
    for odd in (False, True):
        await driver.exchange(0x93, parity=True, odd=odd)
        bits = list(UartModel.encode(0x36, parity=True, odd=odd))
        bits[9] ^= 1
        await driver.receive(tuple(bits), parity=True, odd=odd)
    broken_stop = (*UartModel.encode(0xA5)[:-1], 0)
    await driver.receive(broken_stop)
    driver.events.clear()
    for _ in range(80):
        await driver.tick(rx=0)
    for _ in range(1800):
        await driver.tick(rx=1)
    driver.require(not driver.events)
    await driver.exchange(0x5A)
    await driver.tick(tx_start=1, tx_data=0xFF)
    await driver.reset()
    await driver.exchange(0x81)
