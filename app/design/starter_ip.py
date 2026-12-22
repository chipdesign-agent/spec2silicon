"""Unqualified RTL starting points. Only the verification registry can grant a test package."""
from __future__ import annotations

from dataclasses import dataclass

from app.models.design_snapshot import DeclaredPort


@dataclass(frozen=True)
class Starter:
    title: str
    scope: str
    inputs: str
    outputs: str
    checks: tuple[str, ...]
    body: str

    def ports(self) -> tuple[DeclaredPort, ...]:
        result = []
        for direction, names in (("input", "clk rst " + self.inputs), ("output", self.outputs)):
            for field in names.split():
                name, _, width = field.partition(":")
                result.append(DeclaredPort(name=name, direction=direction, width=int(width or 1)))
        return tuple(result)

    def render(self, name: str) -> str:
        headers = []
        for port in self.ports():
            width = f"[{port.width - 1}:0] " if port.width > 1 else ""
            headers.append(f"    {port.direction} logic {width}{port.name}")
        return f"module {name} (\n" + ",\n".join(headers) + "\n);\n" + self.body + "endmodule\n"


STARTERS = {
    "axi4_router": Starter("AXI4 1×2 router",
        "AXI4 subset · 32-bit aligned INCR, no ID or sidebands, address bit 31 selects one of two targets. "
        "One outstanding per direction, shared forward payload, no burst across target boundary.",
        "awvalid awaddr:32 awlen:8 wvalid wdata:32 wstrb:4 wlast bready arvalid araddr:32 arlen:8 rready "
        "m_awready:2 m_wready:2 m_bvalid:2 m_bresp:4 m_arready:2 m_rvalid:2 m_rdata:64 m_rresp:4 m_rlast:2",
        "awready wready bvalid bresp:2 arready rvalid rdata:32 rresp:2 rlast "
        "m_awvalid:2 m_awaddr:32 m_awlen:8 m_wvalid:2 m_wdata:32 m_wstrb:4 m_wlast m_bready:2 "
        "m_arvalid:2 m_araddr:32 m_arlen:8 m_rready:2",
        ("Keep write target through B", "Keep read target through accepted RLAST",
         "Stall W until AW handshake", "Independent simultaneous read and write"), """
    typedef enum logic [1:0] {ADDR, DATA, RESP} write_t;
    write_t wr;
    logic rd, ws, rs;
    assign m_awaddr = awaddr;
    assign m_awlen = awlen;
    assign m_araddr = araddr;
    assign m_arlen = arlen;
    assign m_wdata = wdata;
    assign m_wstrb = wstrb;
    assign m_wlast = wlast;
    assign m_awvalid = !rst && wr == ADDR && awvalid ? (2'b01 << awaddr[31]) : 0;
    assign awready = !rst && wr == ADDR && m_awready[awaddr[31]];
    assign m_wvalid = !rst && wr == DATA && wvalid ? (2'b01 << ws) : 0;
    assign wready = !rst && wr == DATA && m_wready[ws];
    assign bvalid = !rst && wr == RESP && m_bvalid[ws];
    assign bresp = ws ? m_bresp[3:2] : m_bresp[1:0];
    assign m_bready = !rst && wr == RESP && bready ? (2'b01 << ws) : 0;
    assign m_arvalid = !rst && !rd && arvalid ? (2'b01 << araddr[31]) : 0;
    assign arready = !rst && !rd && m_arready[araddr[31]];
    assign m_rready = !rst && rd && rready ? (2'b01 << rs) : 0;
    assign rvalid = !rst && rd && m_rvalid[rs];
    assign rlast = m_rlast[rs];
    assign rdata = rs ? m_rdata[63:32] : m_rdata[31:0];
    assign rresp = rs ? m_rresp[3:2] : m_rresp[1:0];
    always_ff @(posedge clk) begin
        if (rst) begin wr <= ADDR; rd <= 0; ws <= 0; rs <= 0; end
        else begin
            if (awvalid && awready) begin ws <= awaddr[31]; wr <= DATA; end
            if (wvalid && wready && wlast) wr <= RESP;
            if (bvalid && bready) wr <= ADDR;
            if (arvalid && arready) begin rs <= araddr[31]; rd <= 1; end
            if (rvalid && rready && rlast) rd <= 0;
        end
    end
"""),
    "spi_flash_read": Starter("SPI Flash reader", "Mode 0 read only · 03h, 24-bit address, one byte, SCK = clk/2",
        "start address:24 miso", "busy done data:8 cs_n sck mosi",
        ("Check command MSB first", "Sample eight bits on rising edges", "Ignore start while busy"), """
    logic [31:0] command;
    logic [5:0] index;
    assign cs_n = !busy;
    assign mosi = command[31];
    always_ff @(posedge clk) begin
        if (rst) begin busy <= 0; done <= 0; sck <= 0; data <= 0; index <= 0; command <= 0; end
        else begin
            done <= 0;
            if (!busy && start) begin
                busy <= 1; command <= {8'h03, address}; index <= 0;
            end else if (busy && index == 40) begin busy <= 0; done <= 1; end
            else if (busy) begin
                sck <= !sck;
                if (sck) begin command <= command << 1; index <= index + 1; end
                else if (index >= 32) data <= {data[6:0], miso};
            end
        end
    end
"""),
    "ecc_ram": Starter("ECC memory wrapper",
        "256 × 8 single-port RAM · extended Hamming SECDED, registered read, no scrubbing. Write before read.",
        "we re addr:8 din:8", "dout:8 corrected uncorrectable",
        ("Read all byte values", "Inject each single-bit fault", "Detect all two-bit faults", "Write has priority"), """
    logic [12:0] mem [0:255];
    logic [12:0] word_in, word_out;
    logic [3:0] syndrome;
    logic odd;
    always_comb begin
        word_in = 0;
        {word_in[11:8], word_in[6:4], word_in[2]} = din;
        word_in[0] = ^(word_in[11:0] & 12'h555);
        word_in[1] = ^(word_in[11:0] & 12'h666);
        word_in[3] = ^(word_in[11:0] & 12'h878);
        word_in[7] = ^word_in[11:8];
        word_in[12] = ^word_in[11:0];
        word_out = mem[addr];
        syndrome = {^word_out[11:8], ^(word_out[11:0] & 12'h878),
                    ^(word_out[11:0] & 12'h666), ^(word_out[11:0] & 12'h555)};
        odd = ^word_out;
        if (odd && syndrome != 0 && syndrome <= 12)
            word_out[syndrome - 4'd1] = ~word_out[syndrome - 4'd1];
    end
    always_ff @(posedge clk) begin
        corrected <= 0; uncorrectable <= 0;
        if (rst) dout <= 0;
        else if (we) mem[addr] <= word_in;
        else if (re) begin
            corrected <= odd && syndrome <= 12;
            uncorrectable <= (!odd && syndrome != 0) || syndrome > 12;
            dout <= {word_out[11:8], word_out[6:4], word_out[2]};
        end
    end
"""),
    "gpio": Starter("GPIO", "32-bit GPIO · masked writes, synchronized input, external pad enable",
        "pin_in:32 wr_data:32 mask:32 write_out write_oe", "pin_out:32 pin_oe:32 sampled:32",
        ("Reset releases all pads", "Unmasked bits retain their values", "Input latency is two cycles"), """
    (* async_reg = "true" *) logic [31:0] sync1;
    always_ff @(posedge clk) begin
        if (rst) begin
            sync1 <= '0; sampled <= '0; pin_out <= '0; pin_oe <= '0;
        end else begin
            sync1 <= pin_in;
            sampled <= sync1;
            if (write_out) pin_out <= (pin_out & ~mask) | (wr_data & mask);
            if (write_oe) pin_oe <= (pin_oe & ~mask) | (wr_data & mask);
        end
    end
"""),
    "timer": Starter("Timer / Watchdog", "32-bit countdown · load or kick to arm, zero disables",
        "enable kick periodic reload:32", "count:32 expired",
        ("Kick wins over expiry", "One-shot stops at zero", "Periodic reload on expiry"), """
    always_ff @(posedge clk) begin
        if (rst) begin count <= 0; expired <= 0; end
        else begin
            expired <= 0;
            if (kick) count <= reload;
            else if (enable && count != 0) begin
                expired <= count == 1;
                count <= (count == 1 && periodic) ? reload : count - 1;
            end
        end
    end
"""),
    "irq_ctrl": Starter("Interrupt controller", "16 synchronous inputs · sticky pending, fixed priority",
        "events:16 enable:16 clear:16", "irq vector:4 pending:16",
        ("Event wins over clear", "Mask preserves pending", "Lowest active index wins"), """
    always_ff @(posedge clk) begin
        if (rst) pending <= 0;
        else pending <= (pending & ~clear) | events;
    end
    always_comb begin
        irq = |(pending & enable);
        vector = 0;
        for (int i = 15; i >= 0; i = i - 1)
            if (pending[i] && enable[i]) vector = i[3:0];
    end
"""),
    "pwm": Starter("PWM", "16-bit edge aligned PWM · period in clocks",
        "enable period:16 duty:16", "pwm_out",
        ("Zero duty stays low", "Full duty stays high", "Period zero disables output"), """
    logic [15:0] phase;
    always_ff @(posedge clk) begin
        if (rst || !enable || period == 0 || phase >= period - 16'd1) phase <= 0;
        else phase <= phase + 16'd1;
    end
    assign pwm_out = !rst && enable && period != 0 && phase < duty;
"""),
    "dual_port_ram": Starter("Dual-port RAM", "256 × 32 · one write, one synchronous read, shared clock",
        "we wa:8 wd:32 re ra:8", "rd:32",
        ("Collision returns old data", "Disabled reads hold output", "Reset does not clear memory"), """
    logic [31:0] mem [0:255];
    always_ff @(posedge clk) begin
        if (rst) rd <= 0;
        else begin
            if (re) rd <= mem[ra];
            if (we) mem[wa] <= wd;
        end
    end
"""),
    "arbiter": Starter("Round-robin arbiter", "Four requesters · combinational grant, rotate on accept",
        "req:4 accept", "grant:4",
        ("Grant is one-hot or zero", "Only requesting clients win", "Check fairness under saturation"), """
    logic [1:0] first, winner;
    always_comb begin
        grant = '0;
        winner = first;
        for (int i = 3; i >= 0; i = i - 1) begin
            if (req[first + i[1:0]]) winner = first + i[1:0];
        end
        if (|req) grant[winner] = 1;
    end
    always_ff @(posedge clk) begin
        if (rst) first <= 0;
        else if (accept && |grant) first <= winner + 2'd1;
    end
"""),
    "dma_copy": Starter("DMA copy", "Single outstanding word copy · aligned, non-overlapping, ready completes each beat",
        "start src:32 dst:32 words:16 ready rdata:32", "valid write addr:32 wdata:32 done",
        ("Zero length makes no transfer", "Hold address and data on stalls", "Last write completes before done"), """
    logic [31:0] rd_addr, wr_addr;
    logic [15:0] left;
    assign addr = write ? wr_addr : rd_addr;
    always_ff @(posedge clk) begin
        if (rst) begin
            valid <= 0; write <= 0; done <= 0; left <= 0;
            rd_addr <= 0; wr_addr <= 0; wdata <= 0;
        end else begin
            done <= 0;
            if (!valid && start) begin
                rd_addr <= src; wr_addr <= dst; left <= words;
                valid <= words != 0; done <= words == 0;
            end else if (valid && ready) begin
                write <= !write;
                if (!write) begin wdata <= rdata; rd_addr <= rd_addr + 4; end
                else begin
                    wr_addr <= wr_addr + 4; left <= left - 16'd1;
                    if (left == 1) begin valid <= 0; done <= 1; end
                end
            end
        end
    end
"""),
    "axi_lite_to_apb": Starter("AXI4-Lite → APB", "32-bit single-clock bridge · serialized transactions, write priority",
        "awvalid awaddr:32 awprot:3 wvalid wdata:32 wstrb:4 bready arvalid araddr:32 arprot:3 rready pready pslverr prdata:32",
        "awready wready bvalid bresp:2 arready rvalid rresp:2 rdata:32 psel penable paddr:32 pwrite pprot:3 pwdata:32 pstrb:4",
        ("AW and W may arrive in either order", "Hold APB during wait states", "Map slave error and hold stalled responses"), """
    logic have_aw, have_w;
    wire idle = !rst && !psel && !bvalid && !rvalid;
    assign awready = idle && !have_aw;
    assign wready = idle && !have_w;
    assign arready = idle && !have_aw && !have_w && !awvalid && !wvalid;
    always_ff @(posedge clk) begin
        if (rst) begin
            have_aw <= 0; have_w <= 0; bvalid <= 0; rvalid <= 0;
            psel <= 0; penable <= 0; paddr <= 0; pwrite <= 0;
            pprot <= 0; pwdata <= 0; pstrb <= 0; bresp <= 0; rresp <= 0; rdata <= 0;
        end else begin
            if (bready) bvalid <= 0;
            if (rready) rvalid <= 0;
            if (awvalid && awready) begin have_aw <= 1; paddr <= awaddr; pprot <= awprot; end
            if (wvalid && wready) begin have_w <= 1; pwdata <= wdata; pstrb <= wstrb; end
            if (idle && have_aw && have_w) begin
                psel <= 1; pwrite <= 1; have_aw <= 0; have_w <= 0;
            end else if (arvalid && arready) begin
                psel <= 1; pwrite <= 0; paddr <= araddr; pprot <= arprot; pstrb <= 0;
            end else if (psel && !penable) penable <= 1;
            else if (psel && penable && pready) begin
                psel <= 0; penable <= 0;
                if (pwrite) begin bvalid <= 1; bresp <= pslverr ? 2'b10 : 2'b00; end
                else begin rvalid <= 1; rdata <= prdata; rresp <= pslverr ? 2'b10 : 2'b00; end
            end
        end
    end
"""),
    "i2c_write": Starter("I²C write controller", "Single master · 7-bit address + one byte, external tick and open-drain pads",
        "start tick address:7 data:8 scl_in sda_in", "scl_low sda_low busy done nack",
        ("Require idle bus at start", "Wait for SCL high on stretch", "Stop after address or data NACK"), """
    typedef enum logic [3:0] {IDLE, START_BIT, LOW, RISE, HIGH, FALL, STOP_LOW, STOP_RISE, STOP_HIGH} state_t;
    state_t state;
    logic [15:0] bits;
    logic [3:0] idx;
    logic second;
    assign busy = state != IDLE;
    always_ff @(posedge clk) begin
        if (rst) begin
            state <= IDLE; scl_low <= 0; sda_low <= 0; done <= 0;
            nack <= 0; idx <= 0; bits <= 0; second <= 0;
        end else begin
            done <= 0;
            if (state == IDLE && start && scl_in && sda_in) begin
                bits <= {address, 1'b0, data}; second <= 0; idx <= 0;
                nack <= 0; sda_low <= 1; state <= START_BIT;
            end else if (tick) case (state)
                START_BIT: begin scl_low <= 1; state <= LOW; end
                LOW: begin sda_low <= idx != 8 && !bits[15]; state <= RISE; end
                RISE: begin scl_low <= 0; state <= HIGH; end
                HIGH: if (scl_in) begin
                    if (idx == 8) nack <= sda_in;
                    state <= FALL;
                end
                FALL: begin
                    scl_low <= 1;
                    if (idx != 8) begin bits <= bits << 1; idx <= idx + 4'd1; state <= LOW; end
                    else if (nack || second) state <= STOP_LOW;
                    else begin second <= 1; idx <= 0; state <= LOW; end
                end
                STOP_LOW: begin sda_low <= 1; state <= STOP_RISE; end
                STOP_RISE: begin scl_low <= 0; state <= STOP_HIGH; end
                STOP_HIGH: if (scl_in) begin sda_low <= 0; done <= 1; state <= IDLE; end
                default: state <= IDLE;
            endcase
        end
    end
"""),
}
