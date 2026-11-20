// 4 路 round-robin 仲裁器（Phase 8b 最小设计集）
//
// 语义（固定，测试与突变检出率都以它为准）：
//   * 同步高有效复位：rst=1 的时钟沿后 ptr=0、grant=0；
//   * 组合仲裁：按 ptr 起始的固定轮转顺序挑出第一个请求位；
//   * grant 为寄存器输出：拍沿后给出本拍请求的仲裁结果（一热或全零）；
//   * ptr 寄存器指向"下一次优先"的请求者：被授权者的下一位；
//   * 无请求时 grant=0、active=0，ptr 保持不变；
//   * active = |grant（组合）。
`default_nettype none

module rr_arbiter (
    input  logic       clk,
    input  logic       rst,
    input  logic [3:0] req,
    output logic [3:0] grant,
    output logic       active,
    output logic [1:0] ptr
);

  logic [3:0] grant_next;
  logic [1:0] ptr_next;

  always_comb begin
    grant_next = 4'b0000;
    ptr_next   = ptr;
    case (ptr)
      2'd0: begin
        if (req[0]) begin
          grant_next = 4'b0001;
          ptr_next   = 2'd1;
        end else if (req[1]) begin
          grant_next = 4'b0010;
          ptr_next   = 2'd2;
        end else if (req[2]) begin
          grant_next = 4'b0100;
          ptr_next   = 2'd3;
        end else if (req[3]) begin
          grant_next = 4'b1000;
          ptr_next   = 2'd0;
        end
      end
      2'd1: begin
        if (req[1]) begin
          grant_next = 4'b0010;
          ptr_next   = 2'd2;
        end else if (req[2]) begin
          grant_next = 4'b0100;
          ptr_next   = 2'd3;
        end else if (req[3]) begin
          grant_next = 4'b1000;
          ptr_next   = 2'd0;
        end else if (req[0]) begin
          grant_next = 4'b0001;
          ptr_next   = 2'd1;
        end
      end
      2'd2: begin
        if (req[2]) begin
          grant_next = 4'b0100;
          ptr_next   = 2'd3;
        end else if (req[3]) begin
          grant_next = 4'b1000;
          ptr_next   = 2'd0;
        end else if (req[0]) begin
          grant_next = 4'b0001;
          ptr_next   = 2'd1;
        end else if (req[1]) begin
          grant_next = 4'b0010;
          ptr_next   = 2'd2;
        end
      end
      default: begin
        if (req[3]) begin
          grant_next = 4'b1000;
          ptr_next   = 2'd0;
        end else if (req[0]) begin
          grant_next = 4'b0001;
          ptr_next   = 2'd1;
        end else if (req[1]) begin
          grant_next = 4'b0010;
          ptr_next   = 2'd2;
        end else if (req[2]) begin
          grant_next = 4'b0100;
          ptr_next   = 2'd3;
        end
      end
    endcase
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      grant <= 4'b0000;
      ptr   <= 2'd0;
    end else begin
      grant <= grant_next;
      ptr   <= ptr_next;
    end
  end

  assign active = |grant;

endmodule

`default_nettype wire
