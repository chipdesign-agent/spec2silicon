// 端口级独立 ghost；不依赖候选内部寄存器或旧 SVA。
`ifdef FORMAL
module fifo_formal #(parameter DATA_WIDTH=8, DEPTH=16)(input wire clk);
    (* anyseq *) reg rst, wr_en, rd_en;
    (* anyseq *) reg [DATA_WIDTH-1:0] din;
    wire [DATA_WIDTH-1:0] dout;
    wire full, empty;
    fifo #(.DATA_WIDTH(DATA_WIDTH), .DEPTH(DEPTH)) dut(.*);
    reg past_valid = 0;
    integer occupancy = 0;
    wire write_accepted = wr_en && !full;
    wire read_accepted = rd_en && !empty;
    always @(posedge clk) begin
        past_valid <= 1;
        if (!past_valid) assume(rst);
        if (rst) occupancy <= 0;
        else case ({write_accepted, read_accepted})
            2'b10: occupancy <= occupancy + 1;
            2'b01: occupancy <= occupancy - 1;
            default: occupancy <= occupancy;
        endcase
        if (past_valid) begin
            if ($past(rst)) reset_outputs: assert(empty && !full && dout == 0);
            occupancy_flags: assert(occupancy >= 0 && occupancy <= DEPTH &&
                full == (occupancy == DEPTH) && empty == (occupancy == 0));
            if (!$past(rst) && !$past(read_accepted)) output_hold: assert(dout == $past(dout));
        end
    end
//% BEGIN INTEGRITY
    reg [DATA_WIDTH-1:0] ghost_memory [0:DEPTH-1];
    reg [DATA_WIDTH-1:0] expected_data;
    integer write_index = 0, read_index = 0;
    always @(posedge clk) begin
        if (rst) begin
            write_index <= 0;
            read_index <= 0;
            expected_data <= 0;
        end else begin
            if (write_accepted) begin
                ghost_memory[write_index] <= din;
                write_index <= (write_index == DEPTH-1) ? 0 : write_index+1;
            end
            if (read_accepted) begin
                expected_data <= ghost_memory[read_index];
                read_index <= (read_index == DEPTH-1) ? 0 : read_index+1;
            end
        end
        if (past_valid && !$past(rst) && $past(read_accepted))
            data_integrity: assert(dout == expected_data);
    end
//% END INTEGRITY
//% BEGIN COVER
    always @(posedge clk) if (past_valid && !rst) begin
        reach_full: cover(full);
        reach_read: cover(read_accepted);
    end
//% END COVER
endmodule
`endif
