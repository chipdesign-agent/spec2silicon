`default_nettype none
module async_fifo #(parameter int DATA_WIDTH=8, DEPTH=16)(
    input logic wclk, rclk, wrst, rrst, wr_en, rd_en,
    input logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout,
    output logic full, empty
);
    localparam int AW=$clog2(DEPTH);
    logic [DATA_WIDTH-1:0] mem [0:DEPTH-1];
    logic [AW:0] wb, rb, wg, rg, wn, rn, wgn, rgn;
    (* async_reg="true" *) logic [AW:0] rq1, rq2, wq1, wq2;
    assign wn=wb + {{AW{1'b0}}, (wr_en && !full)};
    assign rn=rb + {{AW{1'b0}}, (rd_en && !empty)};
    assign wgn=(wn >> 1)^wn;
    assign rgn=(rn >> 1)^rn;
    always_ff @(posedge wclk or posedge wrst) begin
        if (wrst) begin
            wb<='0; wg<='0; rq1<='0; rq2<='0; full<=1'b0;
        end else begin
            rq1<=rg; rq2<=rq1;
            if (wr_en && !full) mem[wb[AW-1:0]]<=din;
            wb<=wn; wg<=wgn;
            full <= (wgn == {~rq2[AW:AW-1], rq2[AW-2:0]});
        end
    end
    always_ff @(posedge rclk or posedge rrst) begin
        if (rrst) begin
            rb<='0; rg<='0; wq1<='0; wq2<='0; empty<=1'b1; dout<='0;
        end else begin
            wq1<=wg; wq2<=wq1;
            if (rd_en && !empty) dout<=mem[rb[AW-1:0]];
            rb<=rn; rg<=rgn;
            empty<=(rgn == wq2);
        end
    end
endmodule
`default_nettype wire
