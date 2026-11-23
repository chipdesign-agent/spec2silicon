"""独立 AXI-Lite 私有驱动，保留全部三条不透明登记项。"""
import random

import cocotb

from app.verification.packages.axi_lite_cases import bench, reset
from app.verification.packages.drivers import execution_configuration


@cocotb.test()
async def private_01(dut):
    b = bench(dut)
    rng = random.Random(execution_configuration("axi_lite")["seed"] ^ 0x71A9)
    await reset(b)
    for tick in range(1837):
        await b.step(AWVALID=int(rng.random() < 0.53), AWADDR=rng.randrange(28),
                     WVALID=int(rng.random() < 0.71), WDATA=rng.getrandbits(32), WSTRB=rng.randrange(16),
                     ARVALID=int(rng.random() < 0.47), ARADDR=rng.randrange(28),
                     BREADY=int(tick % 19 == 7), RREADY=int(tick % 23 == 11))
    await b.idle(13, AWVALID=0, WVALID=0, ARVALID=0, BREADY=1, RREADY=1)


@cocotb.test()
async def private_02(dut):
    b = bench(dut)
    await reset(b)
    for transaction in range(41):
        await b.step(AWVALID=1, AWADDR=(transaction % 4) * 4, WVALID=0, BREADY=0)
        await b.idle(transaction % 9 + 1, AWVALID=0, WVALID=0, ARVALID=0)
        await b.step(WVALID=1, WDATA=(transaction + 1) * 0x7193AC, WSTRB=transaction % 16,
                     ARVALID=1, ARADDR=(transaction % 4) * 4, RREADY=0)
        await b.step(WVALID=0, ARVALID=0)
        await b.idle(31, BREADY=0, RREADY=0)
        await b.step(BREADY=1, RREADY=1)
        await b.step(BREADY=0, RREADY=0)


@cocotb.test()
async def private_03(dut):
    b = bench(dut)
    await reset(b)
    for epoch in range(29):
        await b.step(WVALID=1, WDATA=0x791ABCDE ^ epoch, WSTRB=15, AWVALID=epoch % 2,
                     AWADDR=8, ARVALID=1, ARADDR=12, BREADY=0, RREADY=0)
        await b.idle(epoch % 7 + 1, WVALID=0, AWVALID=0, ARVALID=0)
        await b.step(ARESETn=0, AWVALID=1, WVALID=1, ARVALID=1)
        await b.step(ARESETn=1, AWVALID=0, WVALID=0, ARVALID=0)
        await b.idle(5)
        assert b.sample()["BVALID"] == b.sample()["RVALID"] == 0
        await b.step(ARVALID=1, ARADDR=8)
        assert b.sample()["RDATA"] == 0
        await b.step(ARVALID=0, RREADY=1)
        await b.step(RREADY=0)
