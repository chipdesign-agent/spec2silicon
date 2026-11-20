`default_nettype none
module spi(
    input logic clk, rst, start, miso,
    input logic [7:0] tx_data,
    input logic [15:0] clk_div,
    output logic sclk, cs_n, mosi, busy, done,
    output logic [7:0] rx_data
);
    logic [7:0] tx_shift, rx_shift;
    logic [15:0] divider, timer;
    logic [2:0] bit_count;
    assign cs_n=!busy;
    assign mosi=busy ? tx_shift[7] : 1'b0;
    always_ff @(posedge clk) begin
        if (rst) begin
            sclk<=0; busy<=0; done<=0; rx_data<=0;
            tx_shift<=0; rx_shift<=0; divider<=1; timer<=0; bit_count<=0;
        end else begin
            done<=0;
            if (!busy) begin
                sclk<=0;
                if (start) begin
                    busy<=1; tx_shift<=tx_data; rx_shift<=0; bit_count<=0;
                    divider<=clk_div==0 ? 16'd1 : clk_div;
                    timer<=clk_div==0 ? 16'd0 : clk_div-1'b1;
                end
            end else if (timer==0) begin
                timer<=divider-1'b1;
                sclk<=!sclk;
                if (!sclk) rx_shift<={rx_shift[6:0], miso};
                else if (bit_count==6) begin
                    rx_data<=rx_shift; busy<=0; done<=1;
                end else begin
                    bit_count<=bit_count+1'b1;
                    tx_shift<={tx_shift[6:0], 1'b0};
                end
            end else timer<=timer-1'b1;
        end
    end
endmodule
`default_nettype wire
