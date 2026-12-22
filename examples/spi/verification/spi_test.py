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
    # 大分频配置：16 位 clk_div/divider/timer 的高位必须真实翻转；
    # 配置在 start 沿锁存后立即同步复位，不等完整帧（16*65535 拍），不削弱任何比较。
    await driver.reset()
    await driver.tick(start=1, tx_data=0x5A, clk_div=0xFFFF)
    await driver.tick(miso=1, clk_div=0xFFFF)
    await driver.tick(rst=1)
    await driver.tick()
