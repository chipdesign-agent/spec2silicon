module spi (
    input logic clk, rst, start,
    input logic [7:0] tx_data,
    input logic [15:0] clk_div,
    input logic miso,
    output logic sclk, cs_n, mosi, busy, done,
    output logic [7:0] rx_data
);
    logic [7:0] transmit_saved, receive_shift;
    logic [15:0] divider_saved, ticks_left;
    logic [3:0] falling_edges;

    always_ff @(posedge clk) begin
        if (rst) begin
            sclk <= 1'b0;
            cs_n <= 1'b1;
            mosi <= 1'b0;
            busy <= 1'b0;
            done <= 1'b0;
            rx_data <= 8'b0;
            transmit_saved <= 8'b0;
            receive_shift <= 8'b0;
            divider_saved <= 16'd1;
            ticks_left <= 16'd1;
            falling_edges <= 4'b0;
        end else begin
            done <= 1'b0;
            if (!busy) begin
                if (start) begin
                    busy <= 1'b1;
                    cs_n <= 1'b0;
                    sclk <= 1'b0;
                    mosi <= tx_data[7];
                    transmit_saved <= tx_data;
                    receive_shift <= '0;
                    divider_saved <= clk_div == 0 ? 16'd1 : clk_div;
                    ticks_left <= clk_div == 0 ? 16'd1 : clk_div;
                    falling_edges <= '0;
                end
            end else if (ticks_left > 1) begin
                ticks_left <= ticks_left - 1'b1;
            end else begin
                ticks_left <= divider_saved;
                if (!sclk) begin
                    sclk <= 1'b1;
                    receive_shift <= {receive_shift[6:0], miso};
                end else begin
                    sclk <= 1'b0;
                    if (falling_edges == 7) begin
                        busy <= 1'b0;
                        cs_n <= 1'b1;
                        mosi <= 1'b0;
                        done <= 1'b1;
                        rx_data <= receive_shift;
                    end else begin
                        falling_edges <= falling_edges + 1'b1;
                        transmit_saved <= {transmit_saved[6:0], 1'b0};
                        mosi <= transmit_saved[6];
                    end
                end
            end
        end
    end
endmodule
