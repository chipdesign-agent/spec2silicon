// Aster: single-issue, in-order RV32IM core.
// Instruction reads are combinational. Data transfers complete on valid && ready.
// Data addresses are word aligned; byte enables select little-endian lanes.
module aster_divider (
  input  logic clk, rst, start, consume,
  input  logic signed_mode, want_remainder,
  input  logic [31:0] dividend, divisor,
  output logic done,
  output logic [31:0] result
);
  logic busy, negate_q, negate_r, remainder_mode;
  logic [31:0] quotient, denominator;
  logic [32:0] remainder;
  logic [5:0] count;
  logic [32:0] shifted, reduced;
  logic [31:0] next_q;
  always_comb begin
    shifted = {remainder[31:0], quotient[31]};
    reduced = shifted - {1'b0, denominator};
    next_q = {quotient[30:0], !reduced[32]};
  end
  always_ff @(posedge clk) begin
    if (rst) begin
      busy <= 0; done <= 0; result <= 0; count <= 0;
      quotient <= 0; denominator <= 0; remainder <= 0;
      negate_q <= 0; negate_r <= 0; remainder_mode <= 0;
    end else begin
      if (consume) done <= 0;
      if (start && !busy && !done) begin
        if (divisor == 0) begin
          result <= want_remainder ? dividend : 32'hffffffff;
          done <= 1;
        end else begin
          quotient <= signed_mode && dividend[31] ? -dividend : dividend;
          denominator <= signed_mode && divisor[31] ? -divisor : divisor;
          negate_q <= signed_mode && (dividend[31] ^ divisor[31]);
          negate_r <= signed_mode && dividend[31];
          remainder_mode <= want_remainder;
          remainder <= 0; count <= 0; busy <= 1;
        end
      end else if (busy) begin
        quotient <= next_q;
        remainder <= reduced[32] ? shifted : reduced;
        count <= count + 1'b1;
        if (count == 31) begin
          result <= remainder_mode
            ? (negate_r ? -(reduced[32] ? shifted[31:0] : reduced[31:0])
                        :  (reduced[32] ? shifted[31:0] : reduced[31:0]))
            : (negate_q ? -next_q : next_q);
          busy <= 0; done <= 1;
        end
      end
    end
  end
endmodule

module aster_rv32im #(
  parameter logic [31:0] RESET_PC = 32'h00000000
) (
  input  logic clk, rst,
  output logic [31:0] imem_addr,
  input  logic [31:0] imem_rdata,
  output logic dmem_valid,
  input  logic dmem_ready,
  output logic [31:0] dmem_addr, dmem_wdata,
  output logic [3:0] dmem_wstrb,
  input  logic [31:0] dmem_rdata,
  output logic halted,
  output logic [31:0] trap_pc, trap_cause,
  output logic retire_valid,
  output logic [31:0] retire_pc, retire_data,
  output logic [4:0] retire_rd
);
  logic [31:0] regs [0:31];
  logic [31:0] pc;
  logic stopped;
  logic [15:0] btb_valid;
  logic [27:0] btb_tag [0:15];
  logic [31:0] btb_target [0:15];
  logic [1:0] btb_counter [0:15];
  logic [3:0] fetch_index, update_index;
  logic [31:0] predicted_pc;

  logic fd_valid, dx_valid, xm_valid, mw_valid;
  logic [31:0] fd_pc, fd_insn, fd_pred;
  logic [31:0] dx_pc, dx_insn, dx_pred, dx_a, dx_b;
  logic [31:0] xm_pc, xm_result, xm_store_data, xm_cause;
  logic [4:0] xm_rd;
  logic [2:0] xm_funct;
  logic [1:0] xm_offset;
  logic xm_write, xm_load, xm_store, xm_trap;
  logic [31:0] mw_pc, mw_data, mw_cause;
  logic [4:0] mw_rd;
  logic mw_write, mw_trap;
  logic [4:0] rs1, rs2, rd, fd_rs1, fd_rs2;
  logic [6:0] opcode, funct7;
  logic [2:0] funct3;
  logic [31:0] a, b, imm_i, imm_s, imm_b, imm_u, imm_j;
  logic [31:0] x_result, x_addr, x_next, x_cause;
  logic x_write, x_load, x_store, x_trap, x_control, x_taken, x_div;
  logic mem_wait, x_wait, load_hazard, redirect;
  logic div_done;
  logic [31:0] div_result;
  logic signed [32:0] mul_a, mul_b;
  logic signed [65:0] product;
  logic [31:0] load_shifted, mem_result;

  assign fetch_index = pc[5:2];
  assign update_index = dx_pc[5:2];
  assign imem_addr = pc;
  assign predicted_pc = btb_valid[fetch_index] && btb_tag[fetch_index] == pc[31:4]
                         && btb_counter[fetch_index][1] ? btb_target[fetch_index] : pc + 4;
  assign rs1 = dx_insn[19:15];
  assign rs2 = dx_insn[24:20];
  assign rd = dx_insn[11:7];
  assign fd_rs1 = fd_insn[19:15];
  assign fd_rs2 = fd_insn[24:20];
  assign opcode = dx_insn[6:0];
  assign funct3 = dx_insn[14:12];
  assign funct7 = dx_insn[31:25];
  assign imm_i = {{20{dx_insn[31]}}, dx_insn[31:20]};
  assign imm_s = {{20{dx_insn[31]}}, dx_insn[31:25], dx_insn[11:7]};
  assign imm_b = {{19{dx_insn[31]}}, dx_insn[31], dx_insn[7], dx_insn[30:25], dx_insn[11:8], 1'b0};
  assign imm_u = {dx_insn[31:12], 12'b0};
  assign imm_j = {{11{dx_insn[31]}}, dx_insn[31], dx_insn[19:12], dx_insn[20], dx_insn[30:21], 1'b0};

  // Forward the newest available result, with x0 permanently zero.
  always_comb begin
    a = rs1 == 0 ? 0 : dx_a;
    b = rs2 == 0 ? 0 : dx_b;
    if (mw_valid && mw_write && mw_rd != 0 && mw_rd == rs1) a = mw_data;
    if (mw_valid && mw_write && mw_rd != 0 && mw_rd == rs2) b = mw_data;
    if (xm_valid && xm_write && !xm_load && xm_rd != 0 && xm_rd == rs1) a = xm_result;
    if (xm_valid && xm_write && !xm_load && xm_rd != 0 && xm_rd == rs2) b = xm_result;
  end

  always_comb begin
    mul_a = $signed({((funct3 == 3'b001 || funct3 == 3'b010) && a[31]), a});
    mul_b = $signed({((funct3 == 3'b001) && b[31]), b});
    product = mul_a * mul_b;
  end
  assign x_div = opcode == 7'b0110011 && funct7 == 7'b0000001 && funct3[2];
  assign dmem_valid = xm_valid && (xm_load || xm_store);
  assign dmem_addr = {xm_result[31:2], 2'b00};
  assign dmem_wdata = xm_store_data << (8 * xm_offset);
  always_comb begin
    dmem_wstrb = 0;
    if (xm_valid && xm_store) begin
      case (xm_funct)
        3'b000: dmem_wstrb = 4'b0001 << xm_offset;
        3'b001: dmem_wstrb = 4'b0011 << xm_offset;
        3'b010: dmem_wstrb = 4'b1111;
        default: dmem_wstrb = 0;
      endcase
    end
    load_shifted = dmem_rdata >> (8 * xm_offset);
    mem_result = xm_result;
    if (xm_load) begin
      case (xm_funct)
        3'b000: mem_result = {{24{load_shifted[7]}}, load_shifted[7:0]};
        3'b001: mem_result = {{16{load_shifted[15]}}, load_shifted[15:0]};
        3'b010: mem_result = load_shifted;
        3'b100: mem_result = {24'b0, load_shifted[7:0]};
        3'b101: mem_result = {16'b0, load_shifted[15:0]};
        default: mem_result = 0;
      endcase
    end
  end

  always_comb begin
    x_result = 0; x_addr = 0; x_next = dx_pc + 4; x_cause = 2;
    x_write = 0; x_load = 0; x_store = 0; x_trap = 0;
    x_control = 0; x_taken = 0;
    case (opcode)
      7'b0110111: begin x_write = 1; x_result = imm_u; end
      7'b0010111: begin x_write = 1; x_result = dx_pc + imm_u; end
      7'b1101111: begin
        x_write = 1; x_result = dx_pc + 4; x_next = dx_pc + imm_j;
        x_control = 1; x_taken = 1;
      end
      7'b1100111: begin
        if (funct3 != 0) x_trap = 1;
        else begin
          x_write = 1; x_result = dx_pc + 4; x_next = (a + imm_i) & 32'hfffffffe;
          x_control = 1; x_taken = 1;
        end
      end
      7'b1100011: begin
        x_control = 1;
        case (funct3)
          3'b000: x_taken = a == b;
          3'b001: x_taken = a != b;
          3'b100: x_taken = $signed(a) < $signed(b);
          3'b101: x_taken = $signed(a) >= $signed(b);
          3'b110: x_taken = a < b;
          3'b111: x_taken = a >= b;
          default: x_trap = 1;
        endcase
        if (x_taken) x_next = dx_pc + imm_b;
      end
      7'b0000011: begin
        x_addr = a + imm_i;
        if (!(funct3 == 0 || funct3 == 1 || funct3 == 2 || funct3 == 4 || funct3 == 5))
          x_trap = 1;
        else if ((funct3[1:0] == 1 && x_addr[0]) || (funct3 == 2 && |x_addr[1:0])) begin
          x_trap = 1; x_cause = 4;
        end else begin x_load = 1; x_write = 1; x_result = x_addr; end
      end
      7'b0100011: begin
        x_addr = a + imm_s;
        if (funct3 > 2) x_trap = 1;
        else if ((funct3 == 1 && x_addr[0]) || (funct3 == 2 && |x_addr[1:0])) begin
          x_trap = 1; x_cause = 6;
        end else begin x_store = 1; x_result = x_addr; end
      end
      7'b0010011: begin
        x_write = 1;
        case (funct3)
          3'b000: x_result = a + imm_i;
          3'b010: x_result = {31'b0, $signed(a) < $signed(imm_i)};
          3'b011: x_result = {31'b0, a < imm_i};
          3'b100: x_result = a ^ imm_i;
          3'b110: x_result = a | imm_i;
          3'b111: x_result = a & imm_i;
          3'b001: begin x_result = a << dx_insn[24:20]; if (funct7 != 0) x_trap = 1; end
          3'b101: begin
            if (funct7 == 7'b0100000) x_result = $signed(a) >>> dx_insn[24:20];
            else if (funct7 == 0) x_result = a >> dx_insn[24:20];
            else x_trap = 1;
          end
        endcase
      end
      7'b0110011: begin
        x_write = 1;
        if (funct7 == 7'b0000001) begin
          case (funct3)
            3'b000: x_result = product[31:0];
            3'b001, 3'b010, 3'b011: x_result = product[63:32];
            default: x_result = div_result;
          endcase
        end else begin
          case ({funct7, funct3})
            10'b0000000_000: x_result = a + b;
            10'b0100000_000: x_result = a - b;
            10'b0000000_001: x_result = a << b[4:0];
            10'b0000000_010: x_result = {31'b0, $signed(a) < $signed(b)};
            10'b0000000_011: x_result = {31'b0, a < b};
            10'b0000000_100: x_result = a ^ b;
            10'b0000000_101: x_result = a >> b[4:0];
            10'b0100000_101: x_result = $signed(a) >>> b[4:0];
            10'b0000000_110: x_result = a | b;
            10'b0000000_111: x_result = a & b;
            default: x_trap = 1;
          endcase
        end
      end
      7'b0001111: begin if (funct3 != 0) x_trap = 1; end
      7'b1110011: begin
        x_trap = 1;
        if (dx_insn == 32'h00000073) x_cause = 11;
        else if (dx_insn == 32'h00100073) x_cause = 3;
      end
      default: x_trap = 1;
    endcase
    if (x_control && x_taken && |x_next[1:0]) begin x_trap = 1; x_cause = 0; end
    if (x_trap) begin x_write = 0; x_load = 0; x_store = 0; end
  end

  assign mem_wait = dmem_valid && !dmem_ready;
  assign x_wait = dx_valid && x_div && !div_done;
  // Conservative interlock may stall on an immediate field matching rd.
  assign load_hazard = fd_valid && dx_valid && x_load && rd != 0 && (rd == fd_rs1 || rd == fd_rs2);
  assign redirect = dx_valid && !x_trap && x_next != dx_pred;
  aster_divider divider (
    .clk(clk), .rst(rst), .start(dx_valid && x_div && !div_done && !mem_wait && !halted),
    .consume(dx_valid && x_div && div_done && !mem_wait && !halted),
    .signed_mode(!funct3[0]), .want_remainder(funct3[1]),
    .dividend(a), .divisor(b), .done(div_done), .result(div_result)
  );

  always_ff @(posedge clk) begin
    if (rst) begin
      pc <= RESET_PC; stopped <= 0; halted <= 0; trap_pc <= 0; trap_cause <= 0;
      fd_valid <= 0; dx_valid <= 0; xm_valid <= 0; mw_valid <= 0;
      fd_pc <= 0; fd_insn <= 0; fd_pred <= 0;
      dx_pc <= 0; dx_insn <= 0; dx_pred <= 0; dx_a <= 0; dx_b <= 0;
      xm_pc <= 0; xm_result <= 0; xm_store_data <= 0; xm_cause <= 0;
      xm_rd <= 0; xm_funct <= 0; xm_offset <= 0;
      xm_write <= 0; xm_load <= 0; xm_store <= 0; xm_trap <= 0;
      mw_pc <= 0; mw_data <= 0; mw_cause <= 0; mw_rd <= 0; mw_write <= 0; mw_trap <= 0;
      retire_valid <= 0; retire_pc <= 0; retire_data <= 0; retire_rd <= 0;
      btb_valid <= 0;
      for (int i = 0; i < 32; i++) regs[i] <= 0;
      for (int i = 0; i < 16; i++) begin
        btb_tag[i] <= 0; btb_target[i] <= 0; btb_counter[i] <= 0;
      end
    end else begin
      retire_valid <= 0;
      if (!halted && !mem_wait) begin
        if (mw_valid) begin
          retire_valid <= !mw_trap; retire_pc <= mw_pc;
          retire_rd <= mw_write ? mw_rd : 0; retire_data <= mw_data;
          if (mw_write && mw_rd != 0) regs[mw_rd] <= mw_data;
          if (mw_trap) begin halted <= 1; trap_pc <= mw_pc; trap_cause <= mw_cause; end
        end
        mw_valid <= xm_valid; mw_pc <= xm_pc; mw_data <= mem_result;
        mw_rd <= xm_rd; mw_write <= xm_write; mw_trap <= xm_trap; mw_cause <= xm_cause;
        if (x_wait) begin
          xm_valid <= 0;
        end else begin
          xm_valid <= dx_valid; xm_pc <= dx_pc; xm_result <= x_result;
          xm_store_data <= b; xm_rd <= rd; xm_funct <= funct3; xm_offset <= x_addr[1:0];
          xm_write <= x_write; xm_load <= x_load; xm_store <= x_store;
          xm_trap <= x_trap; xm_cause <= x_cause;
          if (dx_valid && x_control && !x_trap) begin
            btb_valid[update_index] <= 1;
            btb_tag[update_index] <= dx_pc[31:4];
            if (x_taken) btb_target[update_index] <= x_next;
            if (!btb_valid[update_index] || btb_tag[update_index] != dx_pc[31:4])
              btb_counter[update_index] <= x_taken ? 2'b10 : 2'b01;
            else if (x_taken && btb_counter[update_index] != 3)
              btb_counter[update_index] <= btb_counter[update_index] + 1'b1;
            else if (!x_taken && btb_counter[update_index] != 0)
              btb_counter[update_index] <= btb_counter[update_index] - 1'b1;
          end
          if (dx_valid && x_trap) begin
            stopped <= 1; fd_valid <= 0; dx_valid <= 0;
          end else if (redirect) begin
            pc <= x_next; fd_valid <= 0; dx_valid <= 0;
          end else if (load_hazard) begin
            dx_valid <= 0;
          end else begin
            dx_valid <= fd_valid && !stopped;
            dx_pc <= fd_pc; dx_insn <= fd_insn; dx_pred <= fd_pred;
            dx_a <= fd_rs1 == 0 ? 0 : (mw_valid && mw_write && mw_rd == fd_rs1
                    ? mw_data : regs[fd_rs1]);
            dx_b <= fd_rs2 == 0 ? 0 : (mw_valid && mw_write && mw_rd == fd_rs2
                    ? mw_data : regs[fd_rs2]);
            fd_valid <= !stopped;
            fd_pc <= pc; fd_insn <= imem_rdata; fd_pred <= predicted_pc;
            if (!stopped) pc <= predicted_pc;
          end
        end
      end
    end
  end
endmodule
