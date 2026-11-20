// 两级 valid/ready 握手流水线（Phase 8b 最小设计集）
//
// 语义（固定，测试与突变检出率都以它为准）：
//   * 同步高有效复位：rst=1 的时钟沿后两级 valid=0、数据=0；
//   * s1_ready = out_ready || !s1_valid；s0_ready = s1_ready || !s0_valid；
//   * in_ready = s0_ready；out_valid = s1_valid；out_data = s1_data；
//   * 接收条件：s0_ready && in_valid（同拍允许"旧数据上移 + 新数据入 s0"）；
//   * s1 在 s1_ready 时装入 s0 的旧值（顺序敏感：先写 s0 再读旧 s0_data）；
//   * occupancy = s0_valid + s1_valid（2 位），空 0、满 2。
`default_nettype none

module handshake_pipe (
    input  logic       clk,
    input  logic       rst,
    input  logic       in_valid,
    input  logic [7:0] in_data,
    input  logic       out_ready,
    output logic       in_ready,
    output logic       out_valid,
    output logic [7:0] out_data,
    output logic [1:0] occupancy
);

  logic       s0_valid;
  logic       s1_valid;
  logic [7:0] s0_data;
  logic [7:0] s1_data;
  logic       s0_ready;
  logic       s1_ready;

  always_comb begin
    s1_ready = out_ready || !s1_valid;
    s0_ready = s1_ready || !s0_valid;
  end

  assign in_ready  = s0_ready;
  assign out_valid = s1_valid;
  assign out_data  = s1_data;
  assign occupancy = {1'b0, s0_valid} + {1'b0, s1_valid};

  always_ff @(posedge clk) begin
    if (rst) begin
      s0_valid <= 1'b0;
      s1_valid <= 1'b0;
      s0_data  <= 8'h00;
      s1_data  <= 8'h00;
    end else begin
      if (s0_ready && in_valid) begin
        s0_valid <= 1'b1;
        s0_data  <= in_data;
      end else if (s0_valid && s1_ready) begin
        s0_valid <= 1'b0;
      end
      if (s1_ready) begin
        s1_valid <= s0_valid;
        s1_data  <= s0_data;
      end
    end
  end

endmodule

`default_nettype wire
