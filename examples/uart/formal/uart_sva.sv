// 保留真实 BIT_CYCLES；短深度 BMC 只检查有界不变量，不等同完整帧证明。
module uart_sva #(parameter int BIT_CYCLES=868)(
    input logic clk, rst, tx_start, tx, tx_busy, rx_valid, parity_error, framing_error,
    input logic parity_bad, rx_sync, odd_parity,
    input logic [7:0] rx_data, received,
    input logic [2:0] state,
    input logic [3:0] subtick,
    input int unsigned tx_timer, phase
);
    logic past_valid=0, initialized=0;
    always @(posedge clk) begin
        past_valid<=1;
        if (rst) initialized<=1;
`ifdef FORMAL
        if (!past_valid) assume(rst);
`endif
        if (past_valid && $past(rst)) begin
            A_RESET: assert(tx && !tx_busy && !rx_valid && rx_data==0 && !parity_error && !framing_error);
        end
        if (initialized && past_valid && !$past(rst)) begin
            A_TX_TIMER_RANGE: assert(tx_timer < BIT_CYCLES);
            A_PHASE_RANGE: assert(phase < BIT_CYCLES);
            A_STATE_RANGE: assert(state <= 4);
            A_VALID_FRAME: assert(!rx_valid || (!parity_error && !framing_error));
            if (!tx_busy) A_IDLE_HIGH: assert(tx);
            if ($past(tx_busy) && $past(tx_timer)>0) begin
                A_TX_HOLD: assert(tx_busy && tx==$past(tx));
                A_TX_TICK: assert(tx_timer==$past(tx_timer)-1);
            end
            if ($past((!tx_busy && tx_start) || (tx_busy && tx_timer==0)))
                A_TX_RELOAD: assert(tx_timer==BIT_CYCLES-1);
            if (!rx_valid) A_RX_HOLD: assert(rx_data==$past(rx_data));
            if ($past(state==3 && phase+16>=BIT_CYCLES && subtick==15))
                A_PARITY: assert(parity_bad == ($past(rx_sync) != ((^$past(received)) ^ $past(odd_parity))));
            if ($past(rx_valid || parity_error || framing_error))
                A_EVENT_PULSE: assert(!rx_valid && !parity_error && !framing_error);
            C_TX: cover(tx_busy);
            C_RX: cover(rx_valid);
        end
    end
endmodule

bind uart uart_sva #(.BIT_CYCLES(BIT_CYCLES)) uart_properties (
    .clk(clk), .rst(rst), .tx_start(tx_start), .tx(tx), .tx_busy(tx_busy), .rx_valid(rx_valid),
    .parity_error(parity_error), .framing_error(framing_error), .parity_bad(parity_bad),
    .rx_sync(rx_sync), .odd_parity(odd_parity), .rx_data(rx_data), .received(received),
    .state(state), .subtick(subtick), .tx_timer(tx_timer), .phase(phase)
);
