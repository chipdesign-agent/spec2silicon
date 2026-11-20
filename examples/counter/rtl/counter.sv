// 8 位向上计数器（Phase 8b 最小设计集）
//
// 语义（固定，测试与突变检出率都以它为准）：
//   * 同步高有效复位：rst=1 的时钟沿后 count=0、prev_count=0，复位优先于 load/en；
//   * load 优先于 en：load=1 时 count 装入 load_val，en 被忽略；
//   * en=1 且 load=0 时 count 加 1，0xFF 之后回绕到 0x00；
//   * prev_count 是上一拍的 count（顺序敏感：本拍写入 count 后才采样旧值）；
//   * at_max 组合输出：count == 0xFF；
//   * wrap 组合输出：en=1 且 count == 0xFF（本拍再计数就会回绕）。
`default_nettype none

module counter (
    input  logic       clk,
    input  logic       rst,
    input  logic       en,
    input  logic       load,
    input  logic [7:0] load_val,
    output logic [7:0] count,
    output logic [7:0] prev_count,
    output logic       at_max,
    output logic       wrap
);

  logic [7:0] count_next;

  always_comb begin
    if (load) begin
      count_next = load_val;
    end else if (en) begin
      count_next = count + 8'd1;
    end else begin
      count_next = count;
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      count      <= 8'h00;
      prev_count <= 8'h00;
    end else begin
      count      <= count_next;
      prev_count <= count;
    end
  end

  assign at_max = (count == 8'hFF);
  assign wrap   = en && (count == 8'hFF);

endmodule

`default_nettype wire
