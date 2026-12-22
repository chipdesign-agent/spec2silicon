// 五通道解耦、单 outstanding、响应保持与错误响应不变量。
module axi_lite_sva(
    input logic ACLK, ARESETn, AWVALID, AWREADY, WVALID, WREADY, BVALID, BREADY,
    input logic ARVALID, ARREADY, RVALID, RREADY, aw_pending, w_pending,
    input logic [7:0] address, ARADDR,
    input logic [1:0] BRESP, RRESP,
    input logic [31:0] RDATA
);
    logic valid=0, started=0;
    function automatic logic legal(input logic [7:0] addr);
        return addr==0 || addr==4 || addr==8 || addr==12;
    endfunction
    always @(posedge ACLK) begin
`ifdef FORMAL
        // 首个时钟沿必须处于复位，等价于原 initial assume(!ARESETn)。
        if (!started) assume(!ARESETn);
        started<=1;
`endif
        if (!ARESETn) valid<=0;
        else begin
            valid<=1;
            A_AW_INDEPENDENT: assert(AWREADY == (!aw_pending && !BVALID));
            A_W_INDEPENDENT: assert(WREADY == (!w_pending && !BVALID));
            A_AR_READY: assert(ARREADY == !RVALID);
            A_B_CODE: assert(BRESP==0 || BRESP==2);
            A_R_CODE: assert(RRESP==0 || RRESP==2);
            if (valid && $past(ARESETn)) begin
                if ($past(BVALID && !BREADY))
                    A_B_STABLE: assert(BVALID && BRESP==$past(BRESP));
                if ($past(RVALID && !RREADY))
                    A_R_STABLE: assert(RVALID && RDATA==$past(RDATA) && RRESP==$past(RRESP));
                if ($past(aw_pending && w_pending && !BVALID)) begin
                    A_WRITE_RESPONSE: assert(BVALID && !aw_pending && !w_pending);
                    A_B_ERROR: assert(BRESP==($past(legal(address)) ? 2'b00 : 2'b10));
                end
                if ($past(ARVALID && ARREADY)) begin
                    A_READ_RESPONSE: assert(RVALID);
                    A_R_ERROR: assert(RRESP==($past(legal(ARADDR)) ? 2'b00 : 2'b10));
                    if (!$past(legal(ARADDR))) A_ILLEGAL_READ: assert(RDATA==0);
                end
                if ($past(AWVALID && AWREADY)) A_AW_CAPTURE: assert(aw_pending);
                if ($past(WVALID && WREADY)) A_W_CAPTURE: assert(w_pending);
            end
            C_AW_ALONE: cover(AWVALID && AWREADY && !WVALID);
            C_W_ALONE: cover(WVALID && WREADY && !AWVALID);
            C_PARALLEL: cover(BVALID && RVALID);
        end
    end
endmodule

bind axi_lite axi_lite_sva axi_lite_properties (
    .ACLK(ACLK), .ARESETn(ARESETn), .AWVALID(AWVALID), .AWREADY(AWREADY),
    .WVALID(WVALID), .WREADY(WREADY), .BVALID(BVALID), .BREADY(BREADY),
    .ARVALID(ARVALID), .ARREADY(ARREADY), .RVALID(RVALID), .RREADY(RREADY),
    .aw_pending(aw_pending), .w_pending(w_pending), .address(address), .ARADDR(ARADDR),
    .BRESP(BRESP), .RRESP(RRESP), .RDATA(RDATA)
);
