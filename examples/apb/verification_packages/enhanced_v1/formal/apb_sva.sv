// 依据登记 APB 规格的独立端口模型；不读取候选寄存器。
`ifdef FORMAL
module apb_formal(input wire PCLK);
    (* anyseq *) reg PRESETn, PSEL, PENABLE, PWRITE;
    (* anyseq *) reg [7:0] PADDR;
    (* anyseq *) reg [31:0] PWDATA, irq_set;
    (* anyseq *) reg [3:0] PSTRB;
    wire [31:0] PRDATA;
    wire PREADY, PSLVERR;
    apb dut(.*);
    reg past_valid=0;
    wire legal_address=PADDR==0 || PADDR==4 || PADDR==8 || PADDR==12;
    always @(posedge PCLK) begin
        past_valid <= 1;
        if (!past_valid) assume(!PRESETn);
        if (past_valid && PRESETn && $past(PRESETn && PSEL && PENABLE && !PREADY) && PSEL)
            assume(PENABLE && PWRITE==$past(PWRITE) && PADDR==$past(PADDR) &&
                   PWDATA==$past(PWDATA) && PSTRB==$past(PSTRB));
        if (past_valid) begin
            response_phase: assert((!PREADY || (PRESETn && PSEL && PENABLE)) &&
                                   (!PSLVERR || PREADY));
            if (!PRESETn) reset_outputs: assert(!PREADY && !PSLVERR && PRDATA==0);
        end
    end
//% BEGIN INTEGRITY
    reg [31:0] ghost_ctrl=0, ghost_data=0, ghost_irq=0;
    wire commit=PSEL && PENABLE && PREADY && PWRITE && legal_address;
    wire [31:0] mask={{8{PSTRB[3]}}, {8{PSTRB[2]}}, {8{PSTRB[1]}}, {8{PSTRB[0]}}};
    reg [31:0] expected_read;
    always @* begin
        expected_read=0;
        if (PREADY && !PWRITE && legal_address) case(PADDR)
            0: expected_read=ghost_ctrl;
            8: expected_read=ghost_data;
            12: expected_read=ghost_irq;
            default: expected_read=0;
        endcase
    end
    always @(posedge PCLK) begin
        if (!PRESETn) begin
            ghost_ctrl <= 0;
            ghost_data <= 0;
            ghost_irq <= 0;
        end else begin
            if (commit && PADDR==0) ghost_ctrl <= (ghost_ctrl & ~mask) | (PWDATA & mask);
            if (commit && PADDR==8) ghost_data <= (ghost_data & ~mask) | (PWDATA & mask);
            ghost_irq <= (ghost_irq & ~((commit && PADDR==12) ? (PWDATA & mask) : 32'b0)) | irq_set;
        end
        if (past_valid && PRESETn) register_integrity: assert(PRDATA==expected_read &&
            PSLVERR==(PREADY && !legal_address));
    end
//% END INTEGRITY
//% BEGIN COVER
    always @(posedge PCLK) if (past_valid && PRESETn)
        reach_completion: cover(PSEL && PENABLE && PREADY && legal_address);
//% END COVER
endmodule
`endif
