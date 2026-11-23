// UART 端口范围：TX 数据/锁存配置/完整位周期及 RX 脉冲；不是全部接收器证明。
`ifdef FORMAL
module uart_formal #(parameter BIT_CYCLES=868)(input wire clk);
    (* anyseq *) reg rst, tx_start, parity_en, parity_odd, rx;
    (* anyseq *) reg [7:0] tx_data;
    wire tx, tx_busy, rx_valid, parity_error, framing_error;
    wire [7:0] rx_data;
    uart #(.BIT_CYCLES(BIT_CYCLES)) dut(.*);
    reg past_valid=0;
    always @(posedge clk) begin
        past_valid<=1;
        if (!past_valid) assume(rst);
        if (past_valid) begin
            if ($past(rst)) reset_outputs: assert(tx && !tx_busy && !rx_valid &&
                !parity_error && !framing_error && rx_data==0);
            if (!$past(rst) && $past(rx_valid)) rx_pulse: assert(!rx_valid);
        end
    end
//% BEGIN INTEGRITY
    reg ghost_active=0;
    reg [10:0] ghost_frame;
    integer ghost_length=0, ghost_bit=0, bit_countdown=0, active_age=0;
    always @(posedge clk) begin
        if (rst) begin
            ghost_active<=0; ghost_bit<=0; bit_countdown<=0; active_age<=0;
        end else begin
            if (!ghost_active && tx_start && !tx_busy) begin
                ghost_frame <= parity_en ? {1'b1, ((^tx_data)^parity_odd), tx_data, 1'b0} :
                                           {1'b1, 1'b1, tx_data, 1'b0};
                ghost_length <= parity_en ? 11 : 10;
                ghost_active<=1; ghost_bit<=0; bit_countdown<=BIT_CYCLES-1; active_age<=0;
            end else if (ghost_active) begin
                active_age<=active_age+1;
                if (bit_countdown==0) begin
                    bit_countdown<=BIT_CYCLES-1;
                    if (ghost_bit==ghost_length-1) ghost_active<=0;
                    else ghost_bit<=ghost_bit+1;
                end else bit_countdown<=bit_countdown-1;
            end
            if (past_valid) begin
                tx_progress: assert(!ghost_active || active_age < 11*BIT_CYCLES);
                data_integrity: assert(tx_busy==ghost_active && tx==(ghost_active ? ghost_frame[ghost_bit] : 1'b1));
            end
        end
    end
//% END INTEGRITY
//% BEGIN COVER
    reg seen_tx=0;
    always @(posedge clk) begin
        if (rst) seen_tx<=0;
        else if (tx_busy) seen_tx<=1;
        if (past_valid && !rst) begin
            reach_tx_completion: cover(seen_tx && !tx_busy);
            reach_rx: cover(rx_valid);
        end
    end
//% END COVER
endmodule
`endif
