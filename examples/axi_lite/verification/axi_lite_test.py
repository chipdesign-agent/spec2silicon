"""AXI-Lite 公开规范序列；只与独立事务模型对照。"""
from __future__ import annotations

import cocotb

from app.verification.drivers import AxiLiteDriver


@cocotb.test()
async def protocol_and_registers(dut: object) -> None:
    driver = AxiLiteDriver(dut)
    await driver.reset()
    for address in (0, 4, 8, 12):
        driver.require(await driver.read(address) == (0, 0))
        for aw_delay, w_delay in ((0, 5), (7, 0), (0, 0)):
            await driver.write(address, 0x12345678, aw_delay=aw_delay, w_delay=w_delay, stall=5)
            for strobes in (0, 1, 2, 4, 8, 5, 10, 15):
                await driver.write(address, 0xA5C39E71, strobes=strobes)
                await driver.read(address, stall=4)
    for address in (1, 2, 3, 13, 16, 128, 255):
        driver.require(await driver.write(address, 0xFFFFFFFF, stall=2) == 2)
        driver.require(await driver.read(address, stall=3) == (0, 2))
    # 读地址握手与已缓存写事务提交同沿：读响应必须保留写前值。
    await driver.write(0, 0x11223344)
    await driver.tick(AWVALID=1, AWADDR=0, WVALID=1, WDATA=0xDEADBEEF)
    await driver.tick(ARVALID=1, ARADDR=0)
    for _ in range(6):
        result = await driver.tick()
        driver.require(result["BVALID"] == result["RVALID"] == 1)
        driver.require(result["RDATA"] == 0x11223344)
    await driver.tick(BREADY=1, RREADY=1)
    driver.require(await driver.read(0) == (0xDEADBEEF, 0))
    # 两种半事务与响应阻塞期间复位都丢弃旧事务。
    for inputs in ({"AWVALID": 1, "AWADDR": 8}, {"WVALID": 1, "WDATA": 99},
                   {"AWVALID": 1, "WVALID": 1, "WDATA": 99, "ARVALID": 1}):
        await driver.tick(**inputs)
        await driver.tick()
        await driver.reset()
        for address in (0, 4, 8, 12):
            driver.require(await driver.read(address) == (0, 0))
