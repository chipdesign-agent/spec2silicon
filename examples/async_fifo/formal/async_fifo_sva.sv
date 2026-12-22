// 双时钟数字不变量；不将目的域 Gray 跳变限制为单比特，也不证明亚稳态安全。
// yosys-slang 0.68 不支持 $global_clock/$rose/$onehot0，故按等价的显式时钟块 + $past +
// 位运算写法表达同一批不变量与同一批环境约束（不减少任何 assert/cover）。
module async_fifo_sva #(
    parameter int DATA_WIDTH=8, DEPTH=16, AW=$clog2(DEPTH), PW=AW+1
)(
    input logic wclk, rclk, wrst, rrst, wr_en, rd_en, full, empty,
    input logic [DATA_WIDTH-1:0] dout,
    input logic [AW:0] wb, rb, wg, rg, rq1, rq2, wq1, wq2
);
    logic wvalid=0, rvalid=0, wstarted=0, rstarted=0;
`ifdef FORMAL
    // 每个时钟域的首个沿都要求两域同时处于复位，
    // 等价于原 always @($global_clock) 中的 epoch 约束（slang/yosys-slang 无 global clocking）。
`endif
    always @(posedge wclk) begin
`ifdef FORMAL
        if (!wstarted) assume(wrst && rrst);
        // 新 epoch 同时断言复位，解除复位允许两域错开。
        else if ((wrst && !$past(wrst)) || (rrst && !$past(rrst))) assume(wrst && rrst);
        wstarted <= 1;
`endif
        if (wrst) wvalid <= 0;
        else begin
            wvalid <= 1;
            if (wvalid && $past(!wrst)) begin
                A_W_GRAY: assert(wg == ((wb >> 1) ^ wb));
                A_W_SINGLE_STEP: assert(((wg ^ $past(wg)) & ((wg ^ $past(wg)) - 1'b1)) == 0);
                A_W_ACCEPT: assert(wb == PW'($past(wb) + ($past(wr_en) && !$past(full))));
                A_R_SYNC1: assert(rq1 == $past(rg));
                A_R_SYNC2: assert(rq2 == $past(rq1));
                A_FULL: assert(full == (wg == {$past(rq2[AW:AW-1]) ^ 2'b11, $past(rq2[AW-2:0])}));
            end
            C_WRITE: cover(wr_en && !full);
            C_FULL: cover(full);
            C_WRITE_WRAP: cover(wr_en && !full && wb[AW-1:0] == DEPTH-1);
        end
    end
    always @(posedge rclk) begin
`ifdef FORMAL
        if (!rstarted) assume(wrst && rrst);
        else if ((rrst && !$past(rrst)) || (wrst && !$past(wrst))) assume(wrst && rrst);
        rstarted <= 1;
`endif
        if (rrst) rvalid <= 0;
        else begin
            rvalid <= 1;
            if (rvalid && $past(!rrst)) begin
                A_R_GRAY: assert(rg == ((rb >> 1) ^ rb));
                A_R_SINGLE_STEP: assert(((rg ^ $past(rg)) & ((rg ^ $past(rg)) - 1'b1)) == 0);
                A_R_ACCEPT: assert(rb == PW'($past(rb) + ($past(rd_en) && !$past(empty))));
                A_W_SYNC1: assert(wq1 == $past(wg));
                A_W_SYNC2: assert(wq2 == $past(wq1));
                A_EMPTY: assert(empty == (rg == $past(wq2)));
                if (!$past(rd_en && !empty)) A_DOUT_HOLD: assert(dout == $past(dout));
            end
            C_READ: cover(rd_en && !empty);
            C_READ_WRAP: cover(rd_en && !empty && rb[AW-1:0] == DEPTH-1);
        end
    end
endmodule

bind async_fifo async_fifo_sva #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) async_fifo_properties (
    .wclk(wclk), .rclk(rclk), .wrst(wrst), .rrst(rrst), .wr_en(wr_en), .rd_en(rd_en),
    .full(full), .empty(empty), .dout(dout), .wb(wb), .rb(rb), .wg(wg), .rg(rg),
    .rq1(rq1), .rq2(rq2), .wq1(wq1), .wq2(wq2)
);
