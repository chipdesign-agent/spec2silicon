import { describe, expect, it } from "vitest";

import { findSignalLines, findSignalOccurrences, signalLeaf, signalScope } from "./signalLines";

/** 真实 fifo.sv 的声明风格（端口 + 内部 reg/wire + mem 数组）。 */
const RTL = [
  "module fifo (",
  "    input  logic       clk,",
  "    input  logic       rst,",
  "    input  logic       wr_en,",
  "    input  logic       rd_en,",
  "    input  logic [7:0] din,",
  "    output logic [7:0] dout,",
  "    output logic       full,",
  "    output logic       empty",
  ");",
  "    logic [3:0] wr_ptr;",
  "    logic [3:0] rd_ptr;",
  "    logic [7:0] mem [0:15];",
  "    // logic [7:0] din;  <- 注释掉的不算",
  "    assign dout_next = din;",
  "    always_ff @(posedge clk) begin",
  "        din_extra <= din;",
  "    end",
  "endmodule",
  "",
];

describe("signalLeaf / signalScope", () => {
  it("strips scope prefix and bit-select", () => {
    expect(signalLeaf("fifo.mem[3]")).toBe("mem");
    expect(signalLeaf("$rootio.din[7:0]")).toBe("din");
    expect(signalLeaf("clk")).toBe("clk");
  });

  it("reports the scope only when the name is qualified", () => {
    expect(signalScope("fifo.mem[3]")).toBe("fifo");
    expect(signalScope("$rootio.clk")).toBe("$rootio");
    expect(signalScope("clk")).toBeNull();
  });
});

describe("findSignalLines", () => {
  it("finds port declarations across multiple lines", () => {
    expect(findSignalLines(RTL, "$rootio.din[7:0]").map((m) => m.line)).toEqual([6]);
    expect(findSignalLines(RTL, "fifo.clk").map((m) => m.line)).toEqual([2]);
  });

  it("ignores commented-out declarations", () => {
    const lines = findSignalLines(RTL, "din");
    expect(lines.map((m) => m.line)).not.toContain(14);
  });

  it("requires a declaration keyword before the identifier", () => {
    // assign dout_next = din; 里 din 出现在关键字之后但没有声明关键字
    const assignOnly = ["    assign dout = din;"];
    expect(findSignalLines(assignOnly, "din")).toEqual([]);
  });

  it("does not match near-miss identifiers", () => {
    // din_extra 不能被当作 din
    const lines = findSignalLines(RTL, "din");
    expect(lines.map((m) => m.text)).not.toContain("        din_extra <= din;");
  });

  it("rejects names that are not plain identifiers", () => {
    expect(findSignalLines(RTL, "1bad")).toEqual([]);
    expect(findSignalLines(RTL, "a.b.c[")).toEqual([]);
  });

  it("respects the limit and keeps file order", () => {
    const many = Array.from({ length: 9 }, (_, i) => `  logic flag_${i};`).concat([
      "  logic flag;",
      "  logic flag;",
      "  logic flag;",
      "  logic flag;",
      "  logic flag;",
      "  logic flag;",
      "  logic flag;",
    ]);
    const found = findSignalLines(many, "flag", 3);
    expect(found).toHaveLength(3);
    expect(found.map((m) => m.line)).toEqual([10, 11, 12]);
  });
});

describe("findSignalOccurrences", () => {
  it("returns every whole-word occurrence with 1-based columns", () => {
    const lines = ["assign dout = din;", "always_ff @(posedge clk) din <= dout_next;"];
    const scan = findSignalOccurrences(lines, "fifo.din");

    expect(scan.total).toBe(2);
    expect(scan.lines).toEqual([1, 2]);
    expect(scan.truncated).toBe(false);
    expect(scan.occurrences).toEqual([
      { line: 1, start: 15, end: 18, declaration: false },
      { line: 2, start: 26, end: 29, declaration: false },
    ]);
  });

  it("skips line comments, block comments and string literals", () => {
    const lines = [
      "// din in a line comment",
      "/* din starts a block comment",
      "   din still inside */",
      "logic din;",
      '$display("din");',
      "assign din = 1'b0;",
    ];
    const scan = findSignalOccurrences(lines, "din");

    expect(scan.lines).toEqual([4, 6]);
    expect(scan.total).toBe(2);
  });

  it("flags declaration lines with the same rule as findSignalLines", () => {
    const scan = findSignalOccurrences(RTL, "din");

    expect(scan.declarationLines).toEqual([6]);
    expect(scan.occurrences.find((hit) => hit.line === 6)?.declaration).toBe(true);
    expect(scan.occurrences.find((hit) => hit.line === 17)?.declaration).toBe(false);
  });

  it("does not count near-miss identifiers", () => {
    const scan = findSignalOccurrences(["din_extra <= din;"], "din");

    expect(scan.total).toBe(1);
    expect(scan.occurrences[0]).toMatchObject({ start: 14, end: 17 });
  });

  it("caps highlighted lines but still reports the true total", () => {
    const lines = ["din;", "din;", "din;"];
    const scan = findSignalOccurrences(lines, "din", { maxLines: 1, maxOccurrences: 1 });

    expect(scan.total).toBe(3);
    expect(scan.lines).toEqual([1]);
    expect(scan.occurrences).toHaveLength(1);
    expect(scan.truncated).toBe(true);
  });

  it("rejects names that are not plain identifiers", () => {
    const scan = findSignalOccurrences(RTL, "1bad");

    expect(scan.total).toBe(0);
    expect(scan.occurrences).toEqual([]);
  });
});
