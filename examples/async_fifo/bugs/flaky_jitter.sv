// Phase 11 flaky sample (section 11.3-4): one RTL, one seed, one testbench,
// results really vary from run to run, so the regression store must mark it
// flaky and refuse a baseline update.
// The planned route (reading an uninitialized reg as X) is NOT reproducible
// under the locked Verilator 5.050 recipe in COMPAT.md section 9.5: probes in
// scratch/tools/p11_randprobe*.sh show the default RNG is identical across
// processes and uninitialized regs fold to 0. Only an external wall-clock
// entropy source produces genuine instability, so that is what this sample
// uses. Neither the testbench nor the reference model is modified.
// Branch 0 reproduces rtl/async_fifo.sv, branch 1 reproduces
// bugs/full_compare.sv, and both behaviors were really measured in Phase 10.
`default_nettype none
module async_fifo #(parameter int DATA_WIDTH=8, DEPTH=16)(
    input logic wclk, rclk, wrst, rrst, wr_en, rd_en,
    input logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout,
    output logic full, empty
);
    localparam int AW=$clog2(DEPTH);
    logic [DATA_WIDTH-1:0] mem [0:DEPTH-1];
    logic [AW:0] wb, rb, wg, rg, wn, rn, wgn, rgn;
    (* async_reg="true" *) logic [AW:0] rq1, rq2, wq1, wq2;
    // Entropy source: wall-clock nanosecond LSB, read back via $readmemh.
    // Probes showed Verilator 5.050 defaults are fully deterministic, so
    // uninitialized reg / $urandom / $random / $urandom_range cannot
    // produce real instability here. Only this external source can.
    logic [31:0] jitter_mem [0:0];
    logic jitter_bit;
    initial begin
        jitter_bit = 1'b0;
        if ($system("date +%N > jitter.hex") == 0) begin
            $readmemh("jitter.hex", jitter_mem);
            jitter_bit = jitter_mem[0][0];
        end
    end
    assign wn=wb + {{AW{1'b0}}, (wr_en && !full)};
    assign rn=rb + {{AW{1'b0}}, (rd_en && !empty)};
    assign wgn=(wn >> 1)^wn;
    assign rgn=(rn >> 1)^rn;
    always_ff @(posedge wclk or posedge wrst) begin
        if (wrst) begin
            wb<='0; wg<='0; rq1<='0; rq2<='0; full<=1'b0;
        end else begin
            rq1<=rg; rq2<=rq1;
            if (wr_en && !full) mem[wb[AW-1:0]]<=din;
            wb<=wn; wg<=wgn;
            // 0 -> golden grey-code compare, 1 -> bugs/full_compare.sv compare
            full <= jitter_bit ? (wgn == {~rq2[AW], rq2[AW-1:0]}) : (wgn == {~rq2[AW:AW-1], rq2[AW-2:0]});
        end
    end
    always_ff @(posedge rclk or posedge rrst) begin
        if (rrst) begin
            rb<='0; rg<='0; wq1<='0; wq2<='0; empty<=1'b1; dout<='0;
        end else begin
            wq1<=wg; wq2<=wq1;
            if (rd_en && !empty) dout<=mem[rb[AW-1:0]];
            rb<=rn; rg<=rgn;
            empty<=(rgn == wq2);
        end
    end
endmodule
`default_nettype wire
