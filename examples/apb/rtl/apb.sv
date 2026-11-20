`default_nettype none
module apb(
    input logic PCLK, PRESETn, PSEL, PENABLE, PWRITE,
    input logic [7:0] PADDR,
    input logic [31:0] PWDATA, irq_set,
    input logic [3:0] PSTRB,
    output logic [31:0] PRDATA,
    output logic PREADY, PSLVERR
);
    logic waiting, legal;
    logic [31:0] ctrl, data_reg, irq, mask;
    assign legal=(PADDR==8'h00 || PADDR==8'h04 || PADDR==8'h08 || PADDR==8'h0c);
    assign PREADY=PRESETn && PSEL && PENABLE && waiting;
    assign PSLVERR=PREADY && !legal;
    always_comb begin
        mask='0;
        for (int i=0;i<4;i++) mask[i*8+:8]={8{PSTRB[i]}};
        PRDATA='0;
        if (PREADY && !PWRITE && legal) begin
            case (PADDR)
                8'h00: PRDATA=ctrl;
                8'h08: PRDATA=data_reg;
                8'h0c: PRDATA=irq;
                default: PRDATA='0;
            endcase
        end
    end
    always_ff @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            waiting<=1'b0; ctrl<='0; data_reg<='0; irq<='0;
        end else begin
            waiting<=PSEL && PENABLE && !PREADY;
            irq<=irq | irq_set;
            if (PREADY && PWRITE && legal) begin
                case (PADDR)
                    8'h00: ctrl<=(ctrl & ~mask) | (PWDATA & mask);
                    8'h08: data_reg<=(data_reg & ~mask) | (PWDATA & mask);
                    8'h0c: irq<=(irq & ~(PWDATA & mask)) | irq_set;
                    default: begin end
                endcase
            end
        end
    end
endmodule
`default_nettype wire
