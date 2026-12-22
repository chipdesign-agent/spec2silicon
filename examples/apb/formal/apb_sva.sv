// 一拍等待、寄存器字节写与 IRQ 置位优先不变量。
module apb_sva(
    input logic PCLK, PRESETn, PSEL, PENABLE, PWRITE, PREADY, PSLVERR, waiting,
    input logic [7:0] PADDR,
    input logic [31:0] PWDATA, PRDATA, irq_set, ctrl, data_reg, irq,
    input logic [3:0] PSTRB
);
    logic valid=0, started=0;
    wire legal=(PADDR==0 || PADDR==4 || PADDR==8 || PADDR==12);
    wire [31:0] byte_mask={{8{PSTRB[3]}}, {8{PSTRB[2]}}, {8{PSTRB[1]}}, {8{PSTRB[0]}}};
    always @(posedge PCLK) begin
`ifdef FORMAL
        // 首个时钟沿必须处于复位，等价于原 initial assume(!PRESETn)。
        if (!started) assume(!PRESETn);
        started<=1;
`endif
        if (!PRESETn) valid<=0;
        else begin
            valid<=1;
            A_READY: assert(PREADY == (PSEL && PENABLE && waiting));
            A_ERROR: assert(PSLVERR == (PREADY && !legal));
            if (!PREADY || PWRITE || !legal || PADDR==4) A_READ_ZERO: assert(PRDATA==0);
            if (valid && $past(PRESETn)) begin
                A_WAIT: assert(waiting == $past(PSEL && PENABLE && !PREADY));
                if ($past(PREADY && PWRITE && PADDR==0))
                    A_CTRL_WRITE: assert(ctrl == (($past(ctrl) & ~$past(byte_mask)) | ($past(PWDATA) & $past(byte_mask))));
                else A_CTRL_HOLD: assert(ctrl == $past(ctrl));
                if ($past(PREADY && PWRITE && PADDR==8))
                    A_DATA_WRITE: assert(data_reg == (($past(data_reg) & ~$past(byte_mask)) | ($past(PWDATA) & $past(byte_mask))));
                else A_DATA_HOLD: assert(data_reg == $past(data_reg));
                if ($past(PREADY && PWRITE && PADDR==12))
                    A_IRQ_W1C: assert(irq == (($past(irq) & ~($past(PWDATA) & $past(byte_mask))) | $past(irq_set)));
                else A_IRQ_SET: assert(irq == ($past(irq) | $past(irq_set)));
            end
            C_TRANSFER: cover(PREADY && !PSLVERR);
            C_ERROR: cover(PSLVERR);
        end
    end
endmodule

bind apb apb_sva apb_properties (
    .PCLK(PCLK), .PRESETn(PRESETn), .PSEL(PSEL), .PENABLE(PENABLE), .PWRITE(PWRITE),
    .PREADY(PREADY), .PSLVERR(PSLVERR), .waiting(waiting), .PADDR(PADDR), .PWDATA(PWDATA),
    .PRDATA(PRDATA), .PSTRB(PSTRB), .irq_set(irq_set), .ctrl(ctrl), .data_reg(data_reg), .irq(irq)
);
