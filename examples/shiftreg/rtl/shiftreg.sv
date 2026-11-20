// 8 位左移寄存器（Phase 8b 最小设计集）
//
// 语义（固定，测试与突变检出率都以它为准）：
//   * 同步高有效复位：rst=1 的时钟沿后 q=0、msb_d=0；
//   * load 优先于 en：load=1 时 q 并行装入 din；
//   * en=1 且 load=0 时左移一位，sin 从低位串入（{q[6:0], sin}）；
//   * 都不有效时 q 保持；
//   * msb_d 是上一拍的 q[7]（顺序敏感：本拍写入 q 后采样旧值）；
//   * msb = q[7]、all_ones = (q == 8'hFF)、any_set = |q 均为组合输出。
`default_nettype none

module shiftreg (
    input  logic       clk,
    input  logic       rst,
    input  logic       load,
    input  logic       en,
    input  logic [7:0] din,
    input  logic       sin,
    output logic [7:0] q,
    output logic       msb,
    output logic       msb_d,
    output logic       all_ones,
    output logic       any_set
);

  logic [7:0] q_next;

  always_comb begin
    if (load) begin
      q_next = din;
    end else if (en) begin
      q_next = {q[6:0], sin};
    end else begin
      q_next = q;
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      q     <= 8'h00;
      msb_d <= 1'b0;
    end else begin
      q     <= q_next;
      msb_d <= q[7];
    end
  end

  assign msb      = q[7];
  assign all_ones = (q == 8'hFF);
  assign any_set  = |q;

endmodule

`default_nettype wire
