`default_nettype none
module axi_lite(
    input logic ACLK, ARESETn, AWVALID, WVALID, BREADY, ARVALID, RREADY,
    input logic [7:0] AWADDR, ARADDR,
    input logic [31:0] WDATA,
    input logic [3:0] WSTRB,
    output logic AWREADY, WREADY, BVALID, ARREADY, RVALID,
    output logic [1:0] BRESP, RRESP,
    output logic [31:0] RDATA
);
    logic aw_pending, w_pending;
    logic [7:0] address;
    logic [31:0] write_data, registers [0:3];
    logic [3:0] strobes;
    assign AWREADY=ARESETn && !aw_pending && !BVALID && WVALID;
    assign WREADY=ARESETn && !w_pending && !BVALID;
    assign ARREADY=ARESETn && !RVALID;
    function automatic logic legal(input logic [7:0] addr);
        return addr[7:4]==0 && addr[1:0]==0;
    endfunction
    always_ff @(posedge ACLK or negedge ARESETn) begin
        if (!ARESETn) begin
            aw_pending<=0; w_pending<=0; address<=0; write_data<=0; strobes<=0;
            BVALID<=0; BRESP<=0; RVALID<=0; RRESP<=0; RDATA<=0;
            for (int i=0;i<4;i++) registers[i]<=0;
        end else begin
            if (BVALID && BREADY) BVALID<=0;
            if (RVALID && RREADY) RVALID<=0;
            if (AWVALID && AWREADY) begin address<=AWADDR; aw_pending<=1; end
            if (WVALID && WREADY) begin write_data<=WDATA; strobes<=WSTRB; w_pending<=1; end
            if (aw_pending && w_pending && !BVALID) begin
                if (legal(address)) begin
                    for (int b=0;b<4;b++)
                        if (strobes[b]) registers[address[3:2]][b*8+:8]<=write_data[b*8+:8];
                end
                BRESP<=legal(address) ? 2'b00 : 2'b10;
                BVALID<=1; aw_pending<=0; w_pending<=0;
            end
            if (ARVALID && ARREADY) begin
                RVALID<=1;
                RRESP<=legal(ARADDR) ? 2'b00 : 2'b10;
                RDATA<=legal(ARADDR) ? registers[ARADDR[3:2]] : 32'd0;
            end
        end
    end
endmodule
`default_nettype wire
