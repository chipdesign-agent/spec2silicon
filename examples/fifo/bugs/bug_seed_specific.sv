// 缺陷样本 #10：只在特定随机种子下暴露
//
// 类别：RTL_LOGIC（FR-001 数据通路）
// 预期：可见 cocotb 测试在**默认 seed 20261112** 下 PASS，换 seed（如 20261114）才 FAIL。
//       这一条由 out/p55_seedverify.sh 用真实 Verilator 逐个 seed 证明，不是文档声称。
//
// 缺陷：写入 din == 8'h83 时把数据取反后存进 mem。
//       默认 seed 的 600 拍随机激励里从未写过 0x83（186/256 个值被出现过，0x83 不在其中），
//       定向用例用的 din 也都不是 0x83，所以默认 seed 下可见测试全过；
//       其它 seed（20261113/20261114/1111/2222/3333/424242/7777/1234）都会写到 0x83 并读回。
// 结论意义：单一 seed 的 PASS 不能当正确性证据——这正是 Phase 5.5 隐藏测试集存在的原因。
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
                mem[wr_ptr] <= (din == DATA_WIDTH'(8'h83)) ? ~din : din;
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
