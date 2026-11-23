module axi_lite (
    input logic ACLK, ARESETn,
    input logic AWVALID,
    output logic AWREADY,
    input logic [7:0] AWADDR,
    input logic WVALID,
    output logic WREADY,
    input logic [31:0] WDATA,
    input logic [3:0] WSTRB,
    output logic BVALID,
    input logic BREADY,
    output logic [1:0] BRESP,
    input logic ARVALID,
    output logic ARREADY,
    input logic [7:0] ARADDR,
    output logic RVALID,
    input logic RREADY,
    output logic [31:0] RDATA,
    output logic [1:0] RRESP
);
    logic aw_pending, w_pending;
    logic [7:0] aw_saved;
    logic [31:0] w_saved;
    logic [3:0] strobes_saved;
    logic [31:0] registers [0:3];
    wire [31:0] write_mask = {{8{strobes_saved[3]}}, {8{strobes_saved[2]}}, {8{strobes_saved[1]}}, {8{strobes_saved[0]}}};
    wire valid_write_address = aw_saved[7:4] == 0 && aw_saved[1:0] == 0;
    wire valid_read_address = ARADDR[7:4] == 0 && ARADDR[1:0] == 0;
    wire commit_write = aw_pending && w_pending && !BVALID;
    assign AWREADY = ARESETn && !aw_pending && !BVALID;
    assign WREADY = ARESETn && !w_pending && !BVALID;
    assign ARREADY = ARESETn && !RVALID;

    always_ff @(posedge ACLK or negedge ARESETn) begin
        if (!ARESETn) begin
            aw_pending <= 1'b0;
            w_pending <= 1'b0;
            aw_saved <= '0;
            w_saved <= '0;
            strobes_saved <= '0;
            BVALID <= 1'b0;
            RVALID <= 1'b0;
            BRESP <= '0;
            RRESP <= '0;
            RDATA <= '0;
            for (integer index = 0; index < 4; index = index + 1) registers[index] <= '0;
        end else begin
            if (AWVALID && AWREADY) begin
                aw_pending <= 1'b1;
                aw_saved <= AWADDR;
            end
            if (WVALID && WREADY) begin
                w_pending <= 1'b1;
                w_saved <= WDATA;
                strobes_saved <= WSTRB;
            end
            if (commit_write) begin
                aw_pending <= 1'b0;
                w_pending <= 1'b0;
                BVALID <= 1'b1;
                BRESP <= valid_write_address ? 2'b00 : 2'b10;
                if (valid_write_address)
                    registers[aw_saved[3:2]] <= (registers[aw_saved[3:2]] & ~write_mask) | (w_saved & write_mask);
            end else if (BVALID && BREADY) begin
                BVALID <= 1'b0;
            end
            if (ARVALID && ARREADY) begin
                RVALID <= 1'b1;
                RRESP <= valid_read_address ? 2'b00 : 2'b10;
                RDATA <= valid_read_address ? registers[ARADDR[3:2]] : 32'b0;
            end else if (RVALID && RREADY) begin
                RVALID <= 1'b0;
            end
        end
    end
endmodule
