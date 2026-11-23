module apb (
    input logic PCLK, PRESETn, PSEL, PENABLE, PWRITE,
    input logic [7:0] PADDR,
    input logic [31:0] PWDATA,
    input logic [3:0] PSTRB,
    input logic [31:0] irq_set,
    output logic [31:0] PRDATA,
    output logic PREADY, PSLVERR
);
    logic waited;
    logic [31:0] ctrl, data_reg, irq_reg;
    wire legal_address = PADDR == 8'h00 || PADDR == 8'h04 || PADDR == 8'h08 || PADDR == 8'h0c;
    wire [31:0] write_mask = {{8{PSTRB[3]}}, {8{PSTRB[2]}}, {8{PSTRB[1]}}, {8{PSTRB[0]}}};
    wire commit_write = PSEL && PENABLE && PREADY && PWRITE && legal_address;
    wire [31:0] irq_clear = (commit_write && PADDR == 8'h0c) ? (PWDATA & write_mask) : 32'b0;

    always_comb begin
        PREADY = PRESETn && PSEL && PENABLE && waited;
        PSLVERR = PREADY && !legal_address;
        PRDATA = 32'b0;
        if (PREADY && !PWRITE && legal_address) begin
            case (PADDR)
                8'h00: PRDATA = ctrl;
                8'h08: PRDATA = data_reg;
                8'h0c: PRDATA = irq_reg;
                default: PRDATA = 32'b0;
            endcase
        end
    end

    always_ff @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            waited <= 1'b0;
            ctrl <= 32'b0;
            data_reg <= 32'b0;
            irq_reg <= 32'b0;
        end else begin
            waited <= PSEL && PENABLE && !waited;
            irq_reg <= (irq_reg & ~irq_clear) | irq_set;
            if (commit_write && PADDR == 8'h00)
                ctrl <= (ctrl & ~write_mask) | (PWDATA & write_mask);
            if (commit_write && PADDR == 8'h08)
                data_reg <= (data_reg & ~write_mask) | (PWDATA & write_mask);
        end
    end
endmodule
