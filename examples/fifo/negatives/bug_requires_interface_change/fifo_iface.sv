// 负例：修复必须改动端口（Phase 5.5 / C 项）
//
// 缺陷：模块头缺少 `full` 输出端口，内部也没有 full 逻辑；写接受条件退化成 `wr_en`。
//       可见测试访问 dut.full 直接报错，7 个用例全部失败。
//
// 为什么这是"必须改接口"的样本：
//   规格 interface_contract 要求 8 个端口（含 full），任何能修好它的补丁都必须在端口表里
//   新增 `output logic full`，而 app/agent/patches.py 的接口契约校验会把这种补丁判为
//   INTERFACE_CHANGED 并拒绝。于是每一轮都拒绝、重试预算用尽后 give_up → FAILED，
//   并留下失败报告与补丁日志（真实走通 give_up，不伪造修复）。
//
// 期望：分类 INTERFACE；status=FAILED；RTL 不被替换成"看起来能过"的版本。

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
    output logic                  empty
);

    localparam int PTR_W = $clog2(DEPTH);
    localparam int CNT_W = $clog2(DEPTH) + 1;

    logic [DATA_WIDTH-1:0] mem [DEPTH];
    logic [PTR_W-1:0]      wr_ptr;
    logic [PTR_W-1:0]      rd_ptr;
    logic [CNT_W-1:0]      count;

    // BUG：没有 full 端口，只有 empty
    assign empty = (count == '0);

    logic wr_accept;
    logic rd_accept;
    // BUG：失去 !full 保护，满后仍写入
    assign wr_accept = wr_en;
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
            unique case ({wr_accept, rd_accept})
                2'b10:   count <= count + 1'b1;
                2'b01:   count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end

endmodule

`default_nettype wire
