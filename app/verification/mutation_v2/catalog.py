"""六设计各八条固定变换，只作用于 enhanced_v1 新 Golden。"""
from __future__ import annotations

from app.errors import ConfigurationError
from app.models.workflow_contracts import content_digest
from app.verification.mutation_v2.models import MUTATION_CLASSES, MutationPlan, MutationTransform
from app.verification.packages.catalog import select_parameters

# 顺序是接受、数据、边界、复位、时序、输出保持、配置/拒绝保持、并发。
# 无配置端口的 FIFO 不编造接口，第七类仅破坏非读/拒绝操作的保持语义。
_TRANSFORMS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "fifo": (
        ("boundary", "wire write_accepted = wr_en && !full;", "wire write_accepted = wr_en;"),
        ("data", "memory[wr_ptr] <= din;", "memory[wr_ptr] <= din ^ 1'b1;"),
        ("boundary", "assign full = count == DEPTH;", "assign full = count == DEPTH - 1;"),
        ("reset", "dout <= '0;", "dout <= '1;"),
        ("timing", "wr_ptr <= wr_ptr + 1'b1;", "wr_ptr <= wr_ptr + 2'd2;"),
        ("backpressure", "rd_ptr <= rd_ptr + 1'b1;\n            end",
         "rd_ptr <= rd_ptr + 1'b1;\n            end else dout <= '0;"),
        ("configuration", "case ({write_accepted, read_accepted})",
         "if (write_accepted && !read_accepted) dout <= din;\n            case ({write_accepted, read_accepted})"),
        ("boundary", "default: count <= count;", "default: count <= count + (write_accepted && read_accepted);"),
    ),
    "async_fifo": (
        ("boundary", "wire write_accepted = wr_en && !full;", "wire write_accepted = wr_en;"),
        ("data", "memory[write_binary[ADDR_BITS-1:0]] <= din;", "memory[write_binary[ADDR_BITS-1:0]] <= din ^ 1'b1;"),
        ("boundary", "{~read_sync2[ADDR_BITS:ADDR_BITS-1], read_sync2[ADDR_BITS-2:0]}",
         "{~read_sync2[ADDR_BITS], read_sync2[ADDR_BITS-1:0]}"),
        ("reset", "dout <= '0;", "dout <= '1;"),
        ("timing", "read_sync2 <= read_sync1;", "read_sync2 <= read_gray;"),
        ("backpressure", "if (read_accepted) dout <= memory[read_binary[ADDR_BITS-1:0]];",
         "if (read_accepted) dout <= memory[read_binary[ADDR_BITS-1:0]];\n            else dout <= '0;"),
        ("configuration", "read_next = read_binary + read_accepted;", "read_next = read_binary + rd_en;"),
        ("timing", "wire read_accepted = rd_en && !empty;", "wire read_accepted = rd_en && !empty && !wr_en;"),
    ),
    "apb": (
        ("timing", "wire commit_write = PSEL && PENABLE && PREADY && PWRITE && legal_address;",
         "wire commit_write = PSEL && PENABLE && PWRITE && legal_address;"),
        ("data", "8'h08: PRDATA = data_reg;", "8'h08: PRDATA = data_reg ^ 32'b1;"),
        ("boundary", "PADDR == 8'h00 || PADDR == 8'h04", "PADDR == 8'h00 || PADDR == 8'h01 || PADDR == 8'h04"),
        ("reset", "ctrl <= 32'b0;", "ctrl <= 32'b1;"),
        ("timing", "waited <= PSEL && PENABLE && !waited;", "waited <= PSEL;"),
        ("backpressure", "PSLVERR = PREADY && !legal_address;", "PSLVERR = !legal_address;"),
        ("configuration", "wire commit_write = PSEL && PENABLE && PREADY && PWRITE && legal_address;",
         "wire commit_write = PSEL && PENABLE && PREADY && legal_address;"),
        ("timing", "irq_reg <= (irq_reg & ~irq_clear) | irq_set;", "irq_reg <= (irq_reg | irq_set) & ~irq_clear;"),
    ),
    "axi_lite": (
        ("timing", "wire commit_write = aw_pending && w_pending && !BVALID;",
         "wire commit_write = (aw_pending || w_pending) && !BVALID;"),
        ("data", "w_saved <= WDATA;", "w_saved <= WDATA ^ 32'b1;"),
        ("boundary", "wire valid_write_address = aw_saved[7:4] == 0 && aw_saved[1:0] == 0;",
         "wire valid_write_address = aw_saved[7:4] == 0;"),
        ("reset", "RVALID <= 1'b0;\n            BRESP <= '0;", "RVALID <= 1'b1;\n            BRESP <= '0;"),
        ("timing", "wire commit_write = aw_pending && w_pending && !BVALID;",
         "wire commit_write = aw_pending && w_pending && !BVALID && AWVALID;"),
        ("backpressure", "end else if (BVALID && BREADY) begin", "end else if (BVALID) begin"),
        ("configuration", "strobes_saved <= WSTRB;", "strobes_saved <= 4'b1111;"),
        ("timing", "assign ARREADY = ARESETn && !RVALID;", "assign ARREADY = ARESETn && !RVALID && !commit_write;"),
    ),
    "uart": (
        ("backpressure", "end else if (!tx_busy) begin", "end else if (!tx_busy || tx_start) begin"),
        ("data", "rx_data <= rx_shift;", "rx_data <= rx_shift ^ 8'b1;"),
        ("boundary", "if (rx_sync2 && (!rx_parity_saved || rx_parity_sample == ((^rx_shift) ^ rx_odd_saved))) begin",
         "if (!rx_parity_saved || rx_parity_sample == ((^rx_shift) ^ rx_odd_saved)) begin"),
        ("reset", "tx_frame <= '1;", "tx_frame <= '0;"),
        ("timing", "tx_remaining <= tx_remaining - 1;", "tx_remaining <= tx_remaining - 2;"),
        ("backpressure", "rx_sync2 <= rx_sync1;\n            rx_valid <= 1'b0;",
         "rx_sync2 <= rx_sync1;\n            rx_valid <= rx_valid;"),
        ("configuration", "else if (rx_parity_saved && rx_symbol == 9) begin",
         "else if (parity_en && rx_symbol == 9) begin"),
        ("timing", "if (!rx_active) begin", "if (!rx_active && !tx_busy) begin"),
    ),
    "spi": (
        ("backpressure", "if (!busy) begin", "if (!busy || start) begin"),
        ("data", "receive_shift <= {receive_shift[6:0], miso};", "receive_shift <= {receive_shift[6:0], !miso};"),
        ("boundary", "if (falling_edges == 7) begin", "if (falling_edges == 6) begin"),
        ("reset", "cs_n <= 1'b1;\n            mosi <= 1'b0;", "cs_n <= 1'b0;\n            mosi <= 1'b0;"),
        ("timing", "ticks_left <= ticks_left - 1'b1;", "ticks_left <= ticks_left - 2'd2;"),
        ("backpressure", "end else begin\n            done <= 1'b0;", "end else begin\n            done <= done;"),
        ("configuration", "ticks_left <= divider_saved;", "ticks_left <= clk_div == 0 ? 16'd1 : clk_div;"),
        ("timing", "if (!sclk) begin", "if (!sclk && !start) begin"),
    ),
}


def registered_plan(design: str, parameters: dict[str, int]) -> MutationPlan:
    if design not in _TRANSFORMS:
        raise ConfigurationError("未登记增强变异设计")
    selected = select_parameters(design, "enhanced-v1", parameters)
    transforms = tuple(MutationTransform(
        id=f"{design}_enhanced_m{index:02d}", category=category, scene=scene,
        path=f"{design}.sv", before=before, after=after,
        precondition_checksum=content_digest(before.encode("utf-8")),
    ) for index, (category, (scene, before, after)) in enumerate(
        zip(MUTATION_CLASSES, _TRANSFORMS[design], strict=True), 1,
    ))
    return MutationPlan(design=design, parameters=selected, transforms=transforms)
