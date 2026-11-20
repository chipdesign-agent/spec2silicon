// 独立 bind 属性，不修改 FIFO 主体；形式与仿真使用同一份检查器。
module fifo_sva #(
    parameter int DATA_WIDTH = 8,
    parameter int DEPTH = 16,
    parameter int PW = $clog2(DEPTH)
)(
    input logic clk, rst, wr_en, rd_en, full, empty,
    input logic wr_accept, rd_accept,
    input logic [DATA_WIDTH-1:0] dout,
    input logic [PW:0] count,
    input logic [PW-1:0] wr_ptr, rd_ptr
);
    logic past_valid = 1'b0;
    logic initialized = 1'b0;
    always @(posedge clk) begin
        past_valid <= 1'b1;
        if (rst) initialized <= 1'b1;
`ifdef FORMAL
        if (!past_valid) assume(rst);
`endif
        if (initialized) begin
            A_COUNT_RANGE: assert(count <= DEPTH);
            A_FULL_EMPTY_EXCL: assert(!(full && empty));
            A_FULL_DEFINITION: assert(full == (count == DEPTH));
            A_EMPTY_DEFINITION: assert(empty == (count == 0));
            A_WRITE_ACCEPT: assert(wr_accept == (wr_en && !full));
            A_READ_ACCEPT: assert(rd_accept == (rd_en && !empty));
            A_NO_WRITE_WHEN_FULL: assert(!full || !wr_accept);
            A_NO_READ_WHEN_EMPTY: assert(!empty || !rd_accept);
        end
        if (past_valid && $past(rst)) begin
            A_RESET: assert(count == 0 && empty && !full && dout == 0
                            && wr_ptr == 0 && rd_ptr == 0);
        end
        if (past_valid && initialized && !$past(rst)) begin
            case ({$past(wr_accept), $past(rd_accept)})
                2'b10: A_COUNT_INC: assert(count == $past(count) + 1'b1);
                2'b01: A_COUNT_DEC: assert(count == $past(count) - 1'b1);
                default: A_COUNT_HOLD: assert(count == $past(count));
            endcase
            if (!$past(rd_accept)) begin
                A_DOUT_HOLD: assert(dout == $past(dout));
                A_READ_PTR_HOLD: assert(rd_ptr == $past(rd_ptr));
            end
            if (!$past(wr_accept)) A_WRITE_PTR_HOLD: assert(wr_ptr == $past(wr_ptr));
            if ($past(wr_accept)) A_WRITE_PTR_STEP: assert(wr_ptr == PW'($past(wr_ptr) + 1'b1));
            if ($past(rd_accept)) A_READ_PTR_STEP: assert(rd_ptr == PW'($past(rd_ptr) + 1'b1));
        end
        if (initialized && !rst) begin
            C_FULL: cover(full);
            C_EMPTY: cover(empty);
            C_RW: cover(wr_accept && rd_accept);
            C_WRITE_WRAP: cover(wr_accept && wr_ptr == DEPTH-1);
            C_READ_WRAP: cover(rd_accept && rd_ptr == DEPTH-1);
        end
    end
endmodule

bind fifo fifo_sva #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) fifo_properties (
    .clk(clk), .rst(rst), .wr_en(wr_en), .rd_en(rd_en), .full(full), .empty(empty),
    .wr_accept(wr_accept), .rd_accept(rd_accept), .dout(dout), .count(count),
    .wr_ptr(wr_ptr), .rd_ptr(rd_ptr)
);
