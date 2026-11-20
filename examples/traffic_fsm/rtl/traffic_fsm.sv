// 红绿灯状态机（Phase 8b 最小设计集）
//
// 语义（固定，测试与突变检出率都以它为准）：
//   * 同步高有效复位：rst=1 的时钟沿后 state=GREEN(0)、hold=0、prev_state=0；
//   * tick=1 时推进计数器；tick=0 时 state/hold/prev_state 全部保持；
//   * GREEN 停留 4 拍（hold=0,1,2,3），随后 YELLOW；
//   * YELLOW 停留 2 拍（hold=0,1），随后 RED；
//   * RED 停留 5 拍（hold=0..4），随后回到 GREEN；完整周期 11 拍；
//   * prev_state 是上一拍的 state（顺序敏感：本拍写入 state 后采样旧值）；
//   * green/yellow/red 为组合输出，三者恒为一热。
`default_nettype none

module traffic_fsm (
    input  logic       clk,
    input  logic       rst,
    input  logic       tick,
    output logic [1:0] state,
    output logic [1:0] prev_state,
    output logic [2:0] hold,
    output logic       green,
    output logic       yellow,
    output logic       red
);

  localparam logic [1:0] S_GREEN  = 2'd0;
  localparam logic [1:0] S_YELLOW = 2'd1;
  localparam logic [1:0] S_RED    = 2'd2;

  logic [1:0] state_next;
  logic [2:0] hold_next;

  always_comb begin
    state_next = state;
    hold_next  = hold;
    case (state)
      S_GREEN: begin
        if (hold == 3'd3) begin
          state_next = S_YELLOW;
          hold_next  = 3'd0;
        end else begin
          hold_next = hold + 3'd1;
        end
      end
      S_YELLOW: begin
        if (hold == 3'd1) begin
          state_next = S_RED;
          hold_next  = 3'd0;
        end else begin
          hold_next = hold + 3'd1;
        end
      end
      S_RED: begin
        if (hold == 3'd4) begin
          state_next = S_GREEN;
          hold_next  = 3'd0;
        end else begin
          hold_next = hold + 3'd1;
        end
      end
      default: begin
        state_next = S_GREEN;
        hold_next  = 3'd0;
      end
    endcase
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      state      <= 2'd0;
      hold       <= 3'd0;
      prev_state <= 2'd0;
    end else if (tick) begin
      state      <= state_next;
      hold       <= hold_next;
      prev_state <= state;
    end
  end

  assign green  = (state == S_GREEN);
  assign yellow = (state == S_YELLOW);
  assign red    = (state == S_RED);

endmodule

`default_nettype wire
