"""HX24 trace smoke only; this is not an x86 ISA verification suite."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


@cocotb.test()
async def debug_pc_reset_idle_and_nop_trace(dut):
    """Check reset, one accepted NOP and idle hold while recording the real PC bus."""
    dut.clk.value = 0
    dut.rst_n.value = 0
    dut.p_issue_valid.value = 0
    dut.p_opcode.value = 0
    dut.p_rd.value = 0
    dut.p_rs.value = 0
    dut.p_immediate.value = 0
    dut.e_issue_valid.value = 0
    dut.e_opcode.value = 0
    dut.e_rd.value = 0
    dut.e_rs.value = 0
    dut.e_immediate.value = 0
    dut.p_mem_req.value = 0
    dut.p_mem_write.value = 0
    dut.p_mem_addr.value = 0
    dut.p_mem_wdata.value = 0
    dut.e_mem_req.value = 0
    dut.e_mem_write.value = 0
    dut.e_mem_addr.value = 0
    dut.e_mem_wdata.value = 0
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())

    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.p_debug_pc.value) == 0
    assert int(dut.p_retired.value) == 0

    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    dut.p_issue_valid.value = 1
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.p_debug_pc.value) & 0xFFFF_FFFF == 4
    assert int(dut.p_retired.value) & 1 == 1

    await FallingEdge(dut.clk)
    dut.p_issue_valid.value = 0
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.p_debug_pc.value) & 0xFFFF_FFFF == 4
    assert int(dut.p_retired.value) == 0
