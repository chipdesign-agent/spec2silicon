"""UART 六组参数化独立新增公开 test，小参数不替代868 配置。"""
import cocotb

from app.verification.packages.uart_cases import run_scene


@cocotb.test()
async def test_data(dut):
    await run_scene(dut, "data")


@cocotb.test()
async def test_boundary(dut):
    await run_scene(dut, "boundary")


@cocotb.test()
async def test_timing(dut):
    await run_scene(dut, "timing")


@cocotb.test()
async def test_backpressure(dut):
    await run_scene(dut, "backpressure")


@cocotb.test()
async def test_configuration(dut):
    await run_scene(dut, "configuration")


@cocotb.test()
async def test_reset(dut):
    await run_scene(dut, "reset")
