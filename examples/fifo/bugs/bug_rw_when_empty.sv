// 缺陷样本 #7：空时同周期读写处理错误
//
// 类别：RTL_LOGIC（FR-007 / CC-003）
// 预期：可见 cocotb 测试必须 FAIL（results.xml failures > 0）。
//
// 缺陷：读接受条件写成 rd_en && (!empty || wr_accept)，
//       于是“空 + 同周期 wr_en/rd_en”也被当成一次读：count 变成 0（应为 1）、
//       empty 仍为 1（应为 0）、rd_ptr 前进、dout 被 mem[rd_ptr] 覆盖。
//       只读（rd_en 且无写）的情形仍然是“空读被忽略”，所以这条缺陷只有
//       “同周期读写”的用例与随机比对能抓到。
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

    assign full  = (count == CNT_W'(DEPTH));
    assign empty = (count == '0);

    logic wr_accept;
    logic rd_accept;
    assign wr_accept = wr_en && !full;
    assign rd_accept = rd_en && (!empty || wr_accept);

    always_ff @(posedge clk) begin
        if (rst) begin
            wr_ptr <= '0;
            rd_ptr <= '0;
            count  <= '0;
            dout   <= '0;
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
