// 故意缺陷样本 #6：同周期读写时 count 仍加一
//
// 缺陷：count 净变化写成 if (wr_accept) +1 else if (rd_accept) -1，
//       同周期读写同时发生时只算了“写”，count 一次加一：
//       既违反 FR-006（非空非满同周期读写 count 不变），
//       也让满状态下的同周期读写从 DEPTH 溢出（违反 FR-008/CC-004）。
// 预期：cocotb 测试必须 FAIL（test_simultaneous_read_write 与随机比对都会报）。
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
    assign rd_accept = rd_en && !empty;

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
            // BUG：同周期读写只算写，count 应该保持不变
            if (wr_accept) begin
                count <= count + 1'b1;
            end else if (rd_accept) begin
                count <= count - 1'b1;
            end
        end
    end

endmodule

`default_nettype wire