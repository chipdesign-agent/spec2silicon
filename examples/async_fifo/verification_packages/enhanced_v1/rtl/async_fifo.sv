module async_fifo #(
    parameter integer DATA_WIDTH = 8,
    parameter integer DEPTH = 16
) (
    input logic wclk, rclk, wrst, rrst, wr_en, rd_en,
    input logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout,
    output logic full, empty
);
    localparam integer ADDR_BITS = $clog2(DEPTH);
    logic [DATA_WIDTH-1:0] memory [0:DEPTH-1];
    logic [ADDR_BITS:0] write_binary, read_binary, write_gray, read_gray;
    (* async_reg = "true" *) logic [ADDR_BITS:0] read_sync1, read_sync2;
    (* async_reg = "true" *) logic [ADDR_BITS:0] write_sync1, write_sync2;
    wire write_accepted = wr_en && !full;
    wire read_accepted = rd_en && !empty;
    wire [ADDR_BITS:0] write_next = write_binary + write_accepted;
    wire [ADDR_BITS:0] read_next = read_binary + read_accepted;
    wire [ADDR_BITS:0] write_gray_next = (write_next >> 1) ^ write_next;
    wire [ADDR_BITS:0] read_gray_next = (read_next >> 1) ^ read_next;
    wire [ADDR_BITS:0] full_target = {~read_sync2[ADDR_BITS:ADDR_BITS-1], read_sync2[ADDR_BITS-2:0]};

    always_ff @(posedge wclk or posedge wrst) begin
        if (wrst) begin
            write_binary <= '0;
            write_gray <= '0;
            read_sync1 <= '0;
            read_sync2 <= '0;
            full <= 1'b0;
        end else begin
            read_sync1 <= read_gray;
            read_sync2 <= read_sync1;
            write_binary <= write_next;
            write_gray <= write_gray_next;
            full <= write_gray_next == full_target;
            if (write_accepted) memory[write_binary[ADDR_BITS-1:0]] <= din;
        end
    end

    always_ff @(posedge rclk or posedge rrst) begin
        if (rrst) begin
            read_binary <= '0;
            read_gray <= '0;
            write_sync1 <= '0;
            write_sync2 <= '0;
            empty <= 1'b1;
            dout <= '0;
        end else begin
            write_sync1 <= write_gray;
            write_sync2 <= write_sync1;
            read_binary <= read_next;
            read_gray <= read_gray_next;
            empty <= read_gray_next == write_sync2;
            if (read_accepted) dout <= memory[read_binary[ADDR_BITS-1:0]];
        end
    end
endmodule
