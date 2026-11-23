// SPI mode0 独立端口 ghost；有界任务限定启动时 clk_div<=16。
`ifdef FORMAL
module spi_formal(input wire clk);
    (* anyseq *) reg rst, start, miso;
    (* anyseq *) reg [7:0] tx_data;
    (* anyseq *) reg [15:0] clk_div;
    wire sclk, cs_n, mosi, busy, done;
    wire [7:0] rx_data;
    spi dut(.*);
    reg past_valid=0;
    always @(posedge clk) begin
        past_valid<=1;
        if (!past_valid) assume(rst);
        if (past_valid) begin
            if (!busy) idle_outputs: assert(!sclk && cs_n && !mosi);
            if ($past(rst)) reset_outputs: assert(!busy && !done && !sclk && cs_n && !mosi && rx_data==0);
            if (!$past(rst) && $past(done)) done_pulse: assert(!done);
        end
    end
//% BEGIN BOUNDED
    always @(posedge clk) if (!rst && start && !busy) assume(clk_div<=16);
//% END BOUNDED
//% BEGIN INTEGRITY
    reg ghost_active=0, ghost_clock=0, ghost_done=0;
    reg [7:0] ghost_tx, ghost_shift=0, ghost_rx=0;
    integer ghost_div=1, countdown=0, completed_bits=0, transaction_age=0;
    wire ghost_mosi=ghost_active ? ghost_tx[7-completed_bits] : 1'b0;
    always @(posedge clk) begin
        ghost_done<=0;
        if (rst) begin
            ghost_active<=0; ghost_clock<=0; ghost_rx<=0; ghost_shift<=0;
            countdown<=0; completed_bits<=0; transaction_age<=0;
        end else begin
            if (!ghost_active && start && !busy) begin
                ghost_active<=1; ghost_clock<=0; ghost_tx<=tx_data; ghost_shift<=0;
                ghost_div<=clk_div==0 ? 1 : clk_div;
                countdown<=clk_div==0 ? 1 : clk_div;
                completed_bits<=0; transaction_age<=0;
            end else if (ghost_active) begin
                transaction_age<=transaction_age+1;
                if (countdown>1) countdown<=countdown-1;
                else begin
                    countdown<=ghost_div;
                    ghost_clock<=!ghost_clock;
                    if (!ghost_clock) ghost_shift<={ghost_shift[6:0], miso};
                    else if (completed_bits==7) begin
                        ghost_active<=0; ghost_clock<=0; ghost_rx<=ghost_shift; ghost_done<=1;
                    end else completed_bits<=completed_bits+1;
                end
            end
            if (past_valid) begin
                transaction_progress: assert(!ghost_active || transaction_age<16*ghost_div);
                data_integrity: assert(busy==ghost_active && sclk==ghost_clock && cs_n==!ghost_active &&
                    mosi==ghost_mosi && done==ghost_done && rx_data==ghost_rx);
            end
        end
    end
//% END INTEGRITY
//% BEGIN COVER
    reg seen_busy=0;
    always @(posedge clk) begin
        if (rst) seen_busy<=0;
        else if (busy) seen_busy<=1;
        if (past_valid && !rst) reach_completion: cover(seen_busy && done && !busy);
    end
//% END COVER
endmodule
`endif
