# Aster RV32IM

An educational single-issue, in-order, five-stage RISC-V core. The RTL includes
forwarding, a load-use interlock, a 16-entry branch target predictor, an iterative
divider, byte enables and a ready/valid data interface. Instruction memory is
combinational. Data responses are word-aligned and little-endian.

The core halts on illegal instructions, misalignment, ECALL and EBREAK. It does
not implement privileged execution, interrupts, caches, MMU, coherent memory or
a multicore fabric. It is an original RTL playground and is not a commercial
CPU implementation or a production signoff design.

With Verilator, cocotb and Make installed, run `make -C examples/aster_rv32im`.
Inspect the generated `results.xml` for test and failure counts. The tests
exercise forwarding, branches, byte memory, wait states and signed multiply
and divide cases. ORFS uses the same single source file and top
`aster_rv32im`, with clock `clk`.
