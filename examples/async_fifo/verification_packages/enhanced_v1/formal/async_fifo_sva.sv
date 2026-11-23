// 双时钟端口 ghost；共同初始复位、错开释放，有界离散推进，不构成 CDC 签核。
`ifdef FORMAL
module async_fifo_formal #(parameter DATA_WIDTH=8, DEPTH=16)(input wire wclk, rclk);
    (* anyseq *) reg wrst, rrst, wr_en, rd_en;
    (* anyseq *) reg [DATA_WIDTH-1:0] din;
    wire [DATA_WIDTH-1:0] dout;
    wire full, empty;
    async_fifo #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) dut(.*);
    reg past_valid=0, previous_wclk=0, previous_rclk=0;
    reg saw_write_reset=0, saw_read_reset=0;
    integer write_idle=0, read_idle=0, occupancy=0;
    wire write_edge=wclk && !previous_wclk;
    wire read_edge=rclk && !previous_rclk;
    wire recovered=!wrst && !rrst && saw_write_reset && saw_read_reset;
    wire accepted_write=recovered && write_edge && wr_en && !full;
    wire accepted_read=recovered && read_edge && rd_en && !empty;
    always @($global_clock) begin
        past_valid <= 1;
        previous_wclk <= wclk;
        previous_rclk <= rclk;
        if (!past_valid) assume(wrst && rrst && !wclk && !rclk);
        if (past_valid) begin
            assume(!wrst || $past(wrst));
            assume(!rrst || $past(rrst));
        end
        assume(!(write_edge && read_edge));
        write_idle <= write_edge ? 0 : write_idle+1;
        read_idle <= read_edge ? 0 : read_idle+1;
        assume(write_idle < 8 && read_idle < 8);
        if (wrst && write_edge) saw_write_reset <= 1;
        if (rrst && read_edge) saw_read_reset <= 1;
        if (!wrst || !rrst) assume(saw_write_reset && saw_read_reset);
        if (wrst || rrst) assume(!wr_en && !rd_en);
        if (wrst && rrst) occupancy <= 0;
        else case ({accepted_write, accepted_read})
            2'b10: occupancy <= occupancy+1;
            2'b01: occupancy <= occupancy-1;
            default: occupancy <= occupancy;
        endcase
        if (past_valid && recovered) begin
            if (accepted_write) write_capacity: assert(occupancy < DEPTH);
            if (accepted_read) read_available: assert(occupancy > 0);
        end
        if (past_valid && $past(wrst && rrst) && saw_read_reset)
            reset_outputs: assert(dout == 0 && empty);
    end
//% BEGIN INTEGRITY
    reg [DATA_WIDTH-1:0] ghost_memory [0:DEPTH-1];
    reg [DATA_WIDTH-1:0] expected_data;
    reg pending_read=0;
    integer write_index=0, read_index=0;
    always @($global_clock) begin
        pending_read <= accepted_read;
        if (wrst && rrst) begin
            write_index <= 0;
            read_index <= 0;
            expected_data <= 0;
        end else begin
            if (accepted_write) begin
                ghost_memory[write_index] <= din;
                write_index <= write_index == DEPTH-1 ? 0 : write_index+1;
            end
            if (accepted_read) begin
                expected_data <= ghost_memory[read_index];
                read_index <= read_index == DEPTH-1 ? 0 : read_index+1;
            end
        end
        if (past_valid && pending_read && recovered)
            data_integrity: assert(dout == expected_data);
    end
//% END INTEGRITY
//% BEGIN COVER
    always @($global_clock) if (past_valid && recovered) begin
        reach_write: cover(accepted_write);
        reach_read: cover(accepted_read);
    end
//% END COVER
endmodule
`endif
