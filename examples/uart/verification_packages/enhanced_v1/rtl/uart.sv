module uart #(
    parameter integer BIT_CYCLES = 868
) (
    input logic clk, rst, tx_start,
    input logic [7:0] tx_data,
    input logic parity_en, parity_odd, rx,
    output logic tx, tx_busy,
    output logic [7:0] rx_data,
    output logic rx_valid, parity_error, framing_error
);
    logic [10:0] tx_frame;
    logic [3:0] tx_symbol, tx_symbols;
    integer tx_remaining;
    (* async_reg = "true" *) logic rx_sync1, rx_sync2;
    logic rx_active, rx_parity_saved, rx_odd_saved, rx_parity_sample;
    logic [7:0] rx_shift;
    logic [3:0] rx_symbol, sample_phase;
    integer sample_accumulator;
    wire sample_tick = sample_accumulator + 16 >= BIT_CYCLES;
    assign tx = tx_busy ? tx_frame[tx_symbol] : 1'b1;

    always_ff @(posedge clk) begin
        if (rst) begin
            tx_frame <= '1;
            tx_symbol <= '0;
            tx_symbols <= 4'd10;
            tx_remaining <= 0;
            tx_busy <= 1'b0;
        end else if (!tx_busy) begin
            if (tx_start) begin
                tx_frame <= parity_en ? {1'b1, (^tx_data) ^ parity_odd, tx_data, 1'b0}
                                      : {2'b11, tx_data, 1'b0};
                tx_symbols <= parity_en ? 4'd11 : 4'd10;
                tx_symbol <= '0;
                tx_remaining <= BIT_CYCLES - 1;
                tx_busy <= 1'b1;
            end
        end else if (tx_remaining != 0) begin
            tx_remaining <= tx_remaining - 1;
        end else if (tx_symbol == tx_symbols - 1'b1) begin
            tx_busy <= 1'b0;
        end else begin
            tx_symbol <= tx_symbol + 1'b1;
            tx_remaining <= BIT_CYCLES - 1;
        end
    end

    always_ff @(posedge clk) begin
        if (rst) begin
            rx_sync1 <= 1'b1;
            rx_sync2 <= 1'b1;
            rx_active <= 1'b0;
            rx_parity_saved <= 1'b0;
            rx_odd_saved <= 1'b0;
            rx_parity_sample <= 1'b0;
            rx_shift <= '0;
            rx_symbol <= '0;
            sample_phase <= '0;
            sample_accumulator <= 0;
            rx_data <= '0;
            rx_valid <= 1'b0;
            parity_error <= 1'b0;
            framing_error <= 1'b0;
        end else begin
            rx_sync1 <= rx;
            rx_sync2 <= rx_sync1;
            rx_valid <= 1'b0;
            parity_error <= 1'b0;
            framing_error <= 1'b0;
            if (!rx_active) begin
                sample_accumulator <= 0;
                sample_phase <= '0;
                rx_symbol <= '0;
                if (!rx_sync2) begin
                    rx_active <= 1'b1;
                    rx_shift <= '0;
                    rx_parity_saved <= parity_en;
                    rx_odd_saved <= parity_odd;
                    rx_parity_sample <= 1'b0;
                end
            end else begin
                sample_accumulator <= sample_tick ? sample_accumulator + 16 - BIT_CYCLES
                                                  : sample_accumulator + 16;
                if (sample_tick) begin
                    sample_phase <= sample_phase + 1'b1;
                    if (sample_phase == 7) begin
                        rx_symbol <= rx_symbol + 1'b1;
                        if (rx_symbol == 0) begin
                            if (rx_sync2) rx_active <= 1'b0;
                        end else if (rx_symbol <= 8) begin
                            rx_shift[rx_symbol - 1'b1] <= rx_sync2;
                        end else if (rx_parity_saved && rx_symbol == 9) begin
                            rx_parity_sample <= rx_sync2;
                        end else begin
                            rx_active <= 1'b0;
                            parity_error <= rx_parity_saved && (rx_parity_sample != ((^rx_shift) ^ rx_odd_saved));
                            framing_error <= !rx_sync2;
                            if (rx_sync2 && (!rx_parity_saved || rx_parity_sample == ((^rx_shift) ^ rx_odd_saved))) begin
                                rx_data <= rx_shift;
                                rx_valid <= 1'b1;
                            end
                        end
                    end
                end
            end
        end
    end
endmodule
