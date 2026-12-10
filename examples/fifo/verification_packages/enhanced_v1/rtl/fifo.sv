module fifo #(
    parameter integer DATA_WIDTH = 8,
    parameter integer DEPTH = 16
) (
    input logic clk, rst, wr_en, rd_en,
    input logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout,
    output logic full, empty
);
    // 保留 golden 语义不变：count 为 ADDR_BITS+1 位，与 32 位 integer 比较在语法上
    // 需要零扩展，Verilator 5.050 默认把 WIDTHEXPAND 当致命错误（`%Error: Exiting due to
    // 1 warning(s)`），导致 golden 与已登记变体都进不了仿真。已登记的八条变换片段必须
    // 逐字节保留（precondition 只允许精确匹配），因此修正点只能放在本文件：把该警告在此
    // 模块作用域内降为非致命。静态检查阶段仍用 `-Wall -Wno-fatal` 独立报出位宽问题。
    /* verilator lint_off WIDTHEXPAND */
    localparam integer ADDR_BITS = $clog2(DEPTH);
    logic [DATA_WIDTH-1:0] memory [0:DEPTH-1];
    logic [ADDR_BITS-1:0] wr_ptr, rd_ptr;
    logic [ADDR_BITS:0] count;
    wire write_accepted = wr_en && !full;
    wire read_accepted = rd_en && !empty;
    assign full = count == DEPTH;
    assign empty = count == 0;

    always_ff @(posedge clk) begin
        if (rst) begin
            wr_ptr <= '0;
            rd_ptr <= '0;
            count <= '0;
            dout <= '0;
        end else begin
            if (write_accepted) begin
                memory[wr_ptr] <= din;
                wr_ptr <= wr_ptr + 1'b1;
            end
            if (read_accepted) begin
                dout <= memory[rd_ptr];
                rd_ptr <= rd_ptr + 1'b1;
            end
            case ({write_accepted, read_accepted})
                2'b10: count <= count + 1'b1;
                2'b01: count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end
    /* verilator lint_on WIDTHEXPAND */
endmodule
