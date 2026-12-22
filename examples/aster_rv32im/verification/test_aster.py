"""Instruction-level checks using a separate memory and expected register results."""
import random

import cocotb
from cocotb.triggers import Timer

MASK = 0xFFFFFFFF


def i_type(imm: int, rs: int, funct: int, rd: int, opcode: int = 0x13) -> int:
    return ((imm & 0xFFF) << 20) | (rs << 15) | (funct << 12) | (rd << 7) | opcode


def r_type(funct7: int, rs2: int, rs1: int, funct: int, rd: int) -> int:
    return (funct7 << 25) | (rs2 << 20) | (rs1 << 15) | (funct << 12) | (rd << 7) | 0x33


def store(imm: int, rs2: int, rs1: int, funct: int) -> int:
    return ((imm >> 5 & 0x7F) << 25) | (rs2 << 20) | (rs1 << 15) | (funct << 12) | ((imm & 31) << 7) | 0x23


def branch(imm: int, rs2: int, rs1: int, funct: int) -> int:
    return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 63) << 25) | (rs2 << 20) | (rs1 << 15) | (funct << 12) | (((imm >> 1) & 15) << 8) | (((imm >> 11) & 1) << 7) | 0x63


async def execute(dut, program: list[int], expected: list[tuple[int, int, int]]) -> None:
    memory: dict[int, int] = {}
    dut.clk.value = 0
    dut.rst.value = 1
    dut.imem_rdata.value = 0x00000013
    dut.dmem_ready.value = 0
    dut.dmem_rdata.value = 0
    for _ in range(3):
        await Timer(5, unit="ns")
        dut.clk.value = 1
        await Timer(5, unit="ns")
        dut.clk.value = 0
    dut.rst.value = 0
    retired = []
    for cycle in range(12000):
        address = int(dut.imem_addr.value)
        dut.imem_rdata.value = program[address // 4] if address % 4 == 0 and address // 4 < len(program) else 0x00000013
        ready = cycle % 4 != 0
        dut.dmem_ready.value = int(ready)
        await Timer(2, unit="ns")
        data_address = int(dut.dmem_addr.value)
        dut.dmem_rdata.value = memory.get(data_address, 0)
        await Timer(2, unit="ns")
        if ready and int(dut.dmem_valid.value):
            mask = int(dut.dmem_wstrb.value)
            data = int(dut.dmem_wdata.value)
            word = memory.get(data_address, 0)
            for lane in range(4):
                if mask & (1 << lane):
                    word = (word & ~(255 << (lane * 8))) | (data & (255 << (lane * 8)))
            memory[data_address] = word
        dut.clk.value = 1
        await Timer(5, unit="ns")
        if int(dut.retire_valid.value) and int(dut.retire_rd.value):
            retired.append((int(dut.retire_pc.value), int(dut.retire_rd.value), int(dut.retire_data.value)))
        if int(dut.halted.value):
            assert int(dut.trap_cause.value) == 3
            assert retired == expected
            return
        dut.clk.value = 0
        await Timer(1, unit="ns")
    raise AssertionError("Core did not halt")


@cocotb.test()
async def forwarding_memory_and_branch(dut):
    program = [
        i_type(128, 0, 0, 1), i_type(-7, 0, 0, 2),
        store(1, 2, 1, 0), i_type(1, 1, 0, 3, 0x03),
        i_type(1, 3, 0, 4), branch(8, 2, 3, 0),
        i_type(99, 0, 0, 4), i_type(2, 4, 0, 5), 0x00100073,
    ]
    await execute(dut, program, [(0, 1, 128), (4, 2, MASK - 6), (12, 3, MASK - 6),
                                 (16, 4, MASK - 5), (28, 5, MASK - 3)])


@cocotb.test()
async def multiply_divide_edges(dut):
    rng = random.Random(81723)
    program: list[int] = []
    expected: list[tuple[int, int, int]] = []
    pairs = [(-7, 3), (7, -3), (-7, -3), (1, 0), (0, 0)]
    pairs += [(rng.randint(-1000, 1000), rng.randint(-1000, 1000)) for _ in range(12)]
    for a, b in pairs:
        for rd, value in ((1, a), (2, b)):
            expected.append((len(program) * 4, rd, value & MASK))
            program.append(i_type(value, 0, 0, rd))
        quotient = -1 if b == 0 else (abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1)
        remainder = a if b == 0 else a - quotient * b
        for op, result in ((0, a * b), (1, (a * b) >> 32), (4, quotient), (6, remainder)):
            expected.append((len(program) * 4, 3, result & MASK))
            program.append(r_type(1, 2, 1, op, 3))
    program.append(0x00100073)
    await execute(dut, program, expected)
