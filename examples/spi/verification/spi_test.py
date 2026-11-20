"""SPI 可见回归：分频、位序、忙时请求与同步复位。"""
import cocotb

from app.verification.serial_drivers import SpiDriver


@cocotb.test()
async def spi_contract(dut):
    driver = SpiDriver(dut)
    await driver.reset()
    for divider in (0, 1, 2, 5, 16):
        for value in (0, 255, 128, 1, 85, 170):
            await driver.exchange(value, value ^ 0xC3, divider)
    await driver.tick(start=1, tx_data=255, clk_div=3)
    for _ in range(7):
        await driver.tick(miso=1)
    await driver.reset()
    await driver.exchange(0xA1, 0x5E, 1)
