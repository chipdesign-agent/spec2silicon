`default_nettype none
module uart #(parameter int BIT_CYCLES=868)(
    input logic clk, rst, tx_start, parity_en, parity_odd, rx,
    input logic [7:0] tx_data,
    output logic tx, tx_busy,
    output logic [7:0] rx_data,
    output logic rx_valid, parity_error, framing_error
);
    logic [10:0] tx_frame;
    logic [3:0] tx_left;
    int unsigned tx_timer;
    (* async_reg="true" *) logic rx_meta, rx_sync;
    logic [2:0] state;
    logic [3:0] subtick;
    logic [2:0] bit_index;
    logic [7:0] received;
    logic use_parity, odd_parity, parity_bad;
    int unsigned phase;
    assign tx=tx_busy ? tx_frame[0] : 1'b1;
    always_ff @(posedge clk) begin
        if (rst) begin
            tx_busy<=0; tx_frame<='1; tx_left<=0; tx_timer<=0;
        end else if (!tx_busy) begin
            if (tx_start) begin
                tx_frame<=parity_en ? {1'b1, (^tx_data)^parity_odd, tx_data, 1'b0}
                                   : {2'b11, tx_data, 1'b0};
                tx_left<=parity_en ? 11 : 10;
                tx_timer<=BIT_CYCLES-2; tx_busy<=1;
            end
        end else if (tx_timer==0) begin
            tx_timer<=BIT_CYCLES-2;
            tx_frame<={1'b1, tx_frame[10:1]};
            tx_left<=tx_left-1'b1;
            if (tx_left==1) tx_busy<=0;
        end else tx_timer<=tx_timer-1;
    end
    always_ff @(posedge clk) begin
        if (rst) begin
            rx_meta<=1; rx_sync<=1; state<=0; phase<=0; subtick<=0;
            bit_index<=0; received<=0; use_parity<=0; odd_parity<=0;
            parity_bad<=0; rx_data<=0; rx_valid<=0; parity_error<=0; framing_error<=0;
        end else begin
            rx_meta<=rx; rx_sync<=rx_meta;
            rx_valid<=0; parity_error<=0; framing_error<=0;
            if (state==0) begin
                phase<=0; subtick<=0;
                if (!rx_sync) begin
                    state<=1; use_parity<=parity_en; odd_parity<=parity_odd;
                    parity_bad<=0; received<=0; bit_index<=0;
                end
            end else if (phase+16 >= BIT_CYCLES) begin
                phase<=phase+16-BIT_CYCLES;
                subtick<=subtick+1'b1;
                case (state)
                    1: if (subtick==7) begin
                        subtick<=0;
                        if (rx_sync) state<=0;
                        else state<=2;
                    end
                    2: if (subtick==15) begin
                        received[bit_index]<=rx_sync;
                        bit_index<=bit_index+1'b1;
                        if (bit_index==7) state<=use_parity ? 3 : 4;
                    end
                    3: if (subtick==15) begin
                        parity_bad<=rx_sync != ((^received)^odd_parity);
                        state<=4;
                    end
                    4: if (subtick==15) begin
                        framing_error<=!rx_sync; parity_error<=parity_bad;
                        if (rx_sync && !parity_bad) begin rx_data<=received; rx_valid<=1; end
                        state<=0;
                    end
                    default: state<=0;
                endcase
            end else phase<=phase+16;
        end
    end
endmodule
`default_nettype wire
