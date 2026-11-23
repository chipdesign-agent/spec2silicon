"""新包独立私有数据与时序；只暴露不透明标识，不复用公开场景循环。"""
import random

import cocotb

from app.verification.packages.drivers import CycleBench, execution_configuration
from app.verification.packages.fifo_model import FifoModel


def private_bench(dut):
    config = execution_configuration("fifo")
    return CycleBench(dut, model=FifoModel(**{"data_width": config["parameters"]["DATA_WIDTH"],
                                             "depth": config["parameters"]["DEPTH"]}),
                      clock="clk", inputs={"rst": 1, "wr_en": 0, "rd_en": 0, "din": 0},
                      outputs=("dout", "full", "empty"))


@cocotb.test()
async def private_01(dut):
    b = private_bench(dut)
    rng = random.Random(execution_configuration("fifo")["seed"] ^ 0xD7E9)
    await b.step(rst=1)
    for cycle in range(1536):
        await b.step(rst=0, wr_en=int(rng.random() < 0.63), rd_en=int(rng.random() < 0.48),
                     din=rng.randrange(256))
    while b.model.queue:
        await b.step(wr_en=0, rd_en=1)


@cocotb.test()
async def private_02(dut):
    b = private_bench(dut)
    await b.step(rst=1)
    for epoch in range(9):
        for index in range(31):
            await b.step(rst=0, wr_en=1, rd_en=int(index % 7 == 2), din=(epoch * 43 + index * 19) & 255)
        await b.step(rst=1, wr_en=1, rd_en=1)
        await b.step(rst=0, wr_en=0, rd_en=1)
        assert b.sample()["dout"] == 0


@cocotb.test()
async def private_03(dut):
    b = private_bench(dut)
    await b.step(rst=1)
    for wave in range(13):
        for index in range(23):
            await b.step(rst=0, wr_en=1, rd_en=0, din=(index ^ (wave * 17)) & 255)
        for index in range(41):
            await b.step(wr_en=int(index % 5 == 1), rd_en=1, din=(255 - index - wave) & 255)
        await b.idle(wave % 4 + 1, wr_en=0, rd_en=0)
