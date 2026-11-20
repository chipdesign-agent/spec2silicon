// mode0 时序、帧长、配置锁存与 MSB-first 不变量。
module spi_sva(
    input logic clk, rst, start, busy, done, sclk, cs_n, mosi,
    input logic [7:0] tx_data, rx_data,
    input logic [15:0] clk_div, divider, timer,
    input logic [3:0] bit_count
);
    logic past_valid=0, initialized=0;
    logic [7:0] expected_tx=0;
    always @(posedge clk) begin
        past_valid<=1;
        if (rst) begin initialized<=1; expected_tx<=0; end
        else if (!busy && start) expected_tx<=tx_data;
        else if (busy && timer==0 && sclk) expected_tx<={expected_tx[6:0], 1'b0};
`ifdef FORMAL
        if (!past_valid) assume(rst);
`endif
        if (past_valid && $past(rst))
            A_RESET: assert(!busy && !done && !sclk && cs_n && !mosi && rx_data==0);
        if (initialized && past_valid && !$past(rst)) begin
            A_CS: assert(cs_n==!busy);
            A_IDLE: assert(busy || (!sclk && !mosi));
            if (busy) begin
                A_MSB: assert(mosi==expected_tx[7]);
                A_COUNT: assert(bit_count<8 && divider>0 && timer<divider);
            end
            if ($past(busy)) begin
                A_DIV_LOCKED: assert(divider==$past(divider));
                if ($past(timer)>0) begin
                    A_HALF_HOLD: assert(sclk==$past(sclk) && busy);
                    A_TIMER_TICK: assert(timer==$past(timer)-1'b1);
                end
            end
            if ($past(!busy && start)) begin
                A_LATCH_DIV: assert(divider==($past(clk_div)==0 ? 16'd1 : $past(clk_div)));
                A_START: assert(busy && !sclk && bit_count==0);
            end
            if (done) A_FRAME_LENGTH: assert(!busy && $past(busy && sclk && timer==0 && bit_count==7));
            if ($past(done)) A_DONE_PULSE: assert(!done);
            if (!done) A_RX_HOLD: assert(rx_data==$past(rx_data));
            C_FRAME: cover(done);
        end
    end
endmodule

bind spi spi_sva spi_properties (
    .clk(clk), .rst(rst), .start(start), .busy(busy), .done(done), .sclk(sclk), .cs_n(cs_n),
    .mosi(mosi), .tx_data(tx_data), .rx_data(rx_data), .clk_div(clk_div), .divider(divider),
    .timer(timer), .bit_count({1'b0, bit_count})
);
