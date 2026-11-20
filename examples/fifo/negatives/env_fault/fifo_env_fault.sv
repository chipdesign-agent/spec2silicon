// 同步 FIFO（非 FWFT）— 按 examples/fifo/spec.yaml 的 golden 语义实现
//
// 语义要点（与 spec.yaml 的 FR-001..FR-009 一一对应）：
//   FR-001 读/写指针各 4 位（DEPTH=16），count 5 位
//   FR-002 full = (count == DEPTH)，empty = (count == 0)
//   FR-003 dout 为寄存器输出；读被接受的那个沿之后才更新
//   FR-004 写接受条件 wr_en && !full
//   FR-005 读接受条件 rd_en && !empty
//   FR-009 同步高有效复位优先于读写，复位后 dout=0
//
// 注意：本文件是"被测设计"，不得为了通过测试而修改；Reference Model 独立实现。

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

    // FR-002：由 count 直接派生，无额外延迟
    assign full  = (count == CNT_W'(DEPTH));
    assign empty = (count == '0);

    // FR-004 / FR-005：接受条件
    logic wr_accept;
    logic rd_accept;
    assign wr_accept = wr_en && !full;
    assign rd_accept = rd_en && !empty;

    always_ff @(posedge clk) begin
        if (rst) begin
            // FR-009 / CC-007：复位优先，读写都不发生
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
                // FR-003：非 FWFT，dout 在此沿之后才更新
                dout   <= mem[rd_ptr];
                rd_ptr <= rd_ptr + 1'b1;
            end

            // FR-006/007/008：count 的净变化只取决于两个接受信号
            unique case ({wr_accept, rd_accept})
                2'b10:   count <= count + 1'b1;
                2'b01:   count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end

endmodule

`default_nettype wire
