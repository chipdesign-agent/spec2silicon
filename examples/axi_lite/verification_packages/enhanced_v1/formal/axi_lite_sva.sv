// 独立端口级 AW/W/R ghost；safety 不施加 READY 公平性。
`ifdef FORMAL
module axi_lite_formal(input wire ACLK);
    (* anyseq *) reg ARESETn, AWVALID, WVALID, BREADY, ARVALID, RREADY;
    (* anyseq *) reg [7:0] AWADDR, ARADDR;
    (* anyseq *) reg [31:0] WDATA;
    (* anyseq *) reg [3:0] WSTRB;
    wire AWREADY, WREADY, BVALID, ARREADY, RVALID;
    wire [1:0] BRESP, RRESP;
    wire [31:0] RDATA;
    axi_lite dut(.*);
    reg past_valid=0;
    always @(posedge ACLK) begin
        past_valid <= 1;
        if (!past_valid) assume(!ARESETn);
        if (past_valid && ARESETn && $past(ARESETn)) begin
            if ($past(AWVALID && !AWREADY)) assume(AWVALID && AWADDR==$past(AWADDR));
            if ($past(WVALID && !WREADY)) assume(WVALID && WDATA==$past(WDATA) && WSTRB==$past(WSTRB));
            if ($past(ARVALID && !ARREADY)) assume(ARVALID && ARADDR==$past(ARADDR));
            if ($past(BVALID && !BREADY)) b_hold: assert(BVALID && BRESP==$past(BRESP));
            if ($past(RVALID && !RREADY)) r_hold: assert(RVALID && RDATA==$past(RDATA) && RRESP==$past(RRESP));
        end
        if (past_valid && !ARESETn) reset_outputs: assert(!AWREADY && !WREADY && !ARREADY && !BVALID && !RVALID);
    end
//% BEGIN BOUNDED
    integer b_wait=0, r_wait=0;
    always @(posedge ACLK) begin
        if (!ARESETn) begin b_wait<=0; r_wait<=0; end
        else begin
            b_wait <= BVALID && !BREADY ? b_wait+1 : 0;
            r_wait <= RVALID && !RREADY ? r_wait+1 : 0;
            assume(b_wait < 8 && r_wait < 8);
        end
    end
//% END BOUNDED
//% BEGIN INTEGRITY
    reg [31:0] ghost_registers [0:3];
    reg ghost_aw=0, ghost_w=0, ghost_b=0, ghost_r=0;
    reg [7:0] ghost_address;
    reg [31:0] ghost_wdata, ghost_rdata;
    reg [3:0] ghost_strobe;
    reg [1:0] ghost_bresp, ghost_rresp;
    wire [31:0] mask={{8{ghost_strobe[3]}}, {8{ghost_strobe[2]}}, {8{ghost_strobe[1]}}, {8{ghost_strobe[0]}}};
    integer index;
    always @(posedge ACLK) begin
        if (!ARESETn) begin
            ghost_aw<=0; ghost_w<=0; ghost_b<=0; ghost_r<=0;
            ghost_bresp<=0; ghost_rresp<=0; ghost_rdata<=0;
            for (index=0; index<4; index=index+1) ghost_registers[index]<=0;
        end else begin
            if (AWVALID && AWREADY) begin ghost_aw<=1; ghost_address<=AWADDR; end
            if (WVALID && WREADY) begin ghost_w<=1; ghost_wdata<=WDATA; ghost_strobe<=WSTRB; end
            if (ghost_aw && ghost_w && !ghost_b) begin
                ghost_aw<=0; ghost_w<=0; ghost_b<=1;
                ghost_bresp <= ghost_address[1:0]==0 && ghost_address<=12 ? 0 : 2;
                if (ghost_address[1:0]==0 && ghost_address<=12)
                    ghost_registers[ghost_address[3:2]] <=
                        (ghost_registers[ghost_address[3:2]] & ~mask) | (ghost_wdata & mask);
            end else if (ghost_b && BREADY) ghost_b<=0;
            if (ARVALID && ARREADY) begin
                ghost_r<=1;
                ghost_rresp <= ARADDR[1:0]==0 && ARADDR<=12 ? 0 : 2;
                ghost_rdata <= ARADDR[1:0]==0 && ARADDR<=12 ? ghost_registers[ARADDR[3:2]] : 0;
            end else if (ghost_r && RREADY) ghost_r<=0;
            if (past_valid) begin
                write_progress: assert(BVALID==ghost_b);
                read_progress: assert(RVALID==ghost_r);
                data_integrity: assert((!BVALID || BRESP==ghost_bresp) &&
                    (!RVALID || (RDATA==ghost_rdata && RRESP==ghost_rresp)));
            end
        end
    end
//% END INTEGRITY
//% BEGIN COVER
    always @(posedge ACLK) if (past_valid && ARESETn) begin
        reach_b: cover(BVALID && BREADY);
        reach_r: cover(RVALID && RREADY);
    end
//% END COVER
endmodule
`endif
