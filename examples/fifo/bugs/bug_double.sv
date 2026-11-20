// 缺陷样本 #9：两处独立缺陷（多补丁块场景）
//
// 类别：RTL_LOGIC（FR-002 / FR-009）
// 预期：可见 cocotb 测试必须 FAIL（results.xml failures > 0）。
//
// 缺陷 A：full 用 count == DEPTH-1 判定，提前一拍置满（少存一笔）。
// 缺陷 B：复位分支漏掉 dout <= '0，复位后 dout 保留旧值。
// 两处互不相关，正确修复必须命中两处——用于验证“多补丁块”与 locate_hit 的区间覆盖。
// 红线 4：不得通过修改测试或 Reference Model 让它通过。

`default_nettype none

module fifo #(
    parameter int DATA_WIDTH = 8,
    parameter int DEPTH      = 16
) (
    input  logic                  clk,
    input  logic                  rst,
    input  logic                  wr_en,
    input  logic                  rd_en,
    input  logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout,
    output logic                  full,
    output logic                  empty
);

    localparam int PTR_W = $clog2(DEPTH);
    localparam int CNT_W = $clog2(DEPTH) + 1;

    logic [DATA_WIDTH-1:0] mem [DEPTH];
    logic [PTR_W-1:0]      wr_ptr;
    logic [PTR_W-1:0]      rd_ptr;
    logic [CNT_W-1:0]      count;

    assign full  = (count == CNT_W'(DEPTH - 1));
    assign empty = (count == '0);

    logic wr_accept;
    logic rd_accept;
    assign wr_accept = wr_en && !full;
    assign rd_accept = rd_en && !empty;

    always_ff @(posedge clk) begin
        if (rst) begin
            wr_ptr <= '0;
            rd_ptr <= '0;
            count  <= '0;
        end else begin
            if (wr_accept) begin
                mem[wr_ptr] <= din;
                wr_ptr      <= wr_ptr + 1'b1;
            end

            if (rd_accept) begin
                dout   <= mem[rd_ptr];
                rd_ptr <= rd_ptr + 1'b1;
            end

            unique case ({wr_accept, rd_accept})
                2'b10:   count <= count + 1'b1;
                2'b01:   count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end

endmodule

`default_nettype wire
