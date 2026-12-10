/**
 * analysis.ts 纯函数契约：所有结论只来自模型字段与 lint 结果，且每条都能回指 block / net。
 * 这些行是底部 Local Checks 与 AI 「本地事实」区的唯一数据来源，不测试 UI。
 */
import { describe, expect, it } from "vitest";

import { fifoStarterDesign } from "../rtlDesign";
import {
  checkSummary,
  findingsFromIssues,
  issueTitle,
  netWidths,
  portFacts,
  scopeStats,
  unconnectedPorts,
  widthTable,
} from "./analysis";
import { docFromLegacy, emptyDoc } from "./doc";
import { lintDoc } from "./lint";
import { addBlockOps, applyOps, connectOps } from "./ops";
import type { CanvasBlock, CanvasDoc, CanvasIssue } from "./types";

function portId(block: CanvasBlock, direction: "input" | "output", index = 0): string {
  const ports = block.ports.filter((port) => port.direction === direction);
  const port = ports[index];
  if (port === undefined) {
    throw new Error(`missing ${direction} port`);
  }
  return port.id;
}

function withRegisters(first: number, second: number): CanvasDoc {
  let doc = emptyDoc("fifo");
  for (const width of [first, second]) {
    const result = addBlockOps(doc, null, "register", { x: width, y: 0 }, { width });
    doc = applyOps(doc, result.ops);
  }
  return doc;
}

describe("scopeStats", () => {
  it("counts the FIFO template by kind and keeps issue counts separate", () => {
    const doc = docFromLegacy(fifoStarterDesign());
    const issues = lintDoc(doc);
    const stats = scopeStats(doc, null, issues);

    expect(stats.blocks).toBe(Object.keys(doc.blocks).length);
    expect(stats.nets).toBe(Object.keys(doc.nets).length);
    expect(stats.registers).toBeGreaterThan(0);
    expect(stats.memories).toBeGreaterThan(0);
    expect(stats.errors).toBe(0);
    expect(stats.warnings).toBe(0);
  });

  it("counts severities from the issues it is given, not from the diagram", () => {
    const stats = scopeStats(emptyDoc("fifo"), null, [
      {
        id: "e1",
        severity: "error",
        code: "name-empty",
        message: "Block 1 has no name",
        scope_id: null,
        block_id: "b1",
      },
      {
        id: "w1",
        severity: "warning",
        code: "input-open",
        message: "1 input has no driver",
        scope_id: null,
        block_id: "b1",
      },
      { id: "i1", severity: "info", code: "empty-scope", message: "Scope is empty", scope_id: null, block_id: null },
    ]);
    expect(stats.blocks).toBe(0);
    expect(stats.errors).toBe(1);
    expect(stats.warnings).toBe(1);
  });
});

describe("checkSummary", () => {
  it("returns all four check families even when everything passes", () => {
    const rows = checkSummary([]);
    expect(rows.map((row) => row.id)).toEqual(["names", "widths", "direction", "connectivity"]);
    expect(rows.every((row) => row.status === "passed" && row.count === 0)).toBe(true);
  });

  it("escalates a family to error and appends the scope row only when empty", () => {
    const mismatch: CanvasIssue = {
      id: "n1",
      severity: "error",
      code: "net-width",
      message: "8-bit output drives 16-bit input",
      scope_id: null,
      block_id: "b2",
      net_id: "n1",
    };
    const rows = checkSummary([mismatch]);
    expect(rows.find((row) => row.id === "widths")).toMatchObject({ status: "error", count: 1 });
    expect(rows.some((row) => row.id === "scope")).toBe(false);

    const empty = checkSummary([
      { id: "s1", severity: "info", code: "empty-scope", message: "Scope is empty", scope_id: null, block_id: null },
    ]);
    expect(empty.find((row) => row.id === "scope")).toMatchObject({ status: "info", count: 1 });
  });
});

describe("findings", () => {
  it("maps issues to locatable findings with stable titles", () => {
    const issues: CanvasIssue[] = [
      {
        id: "n7",
        severity: "error",
        code: "net-width",
        message: "8-bit output drives 16-bit input",
        scope_id: null,
        block_id: "b2",
        port_id: "p3",
        net_id: "n7",
      },
    ];
    const [finding] = findingsFromIssues(issues);
    expect(finding).toMatchObject({ id: "n7", blockId: "b2", netId: "n7", portId: "p3", title: "Width mismatch" });
    expect(issueTitle("input-open")).toBe("Undriven inputs");
  });
});

describe("port facts", () => {
  it("marks ports as connected only when a net touches them", () => {
    const doc = withRegisters(8, 16);
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      throw new Error("expected two registers");
    }
    const wired = applyOps(
      doc,
      connectOps(doc, null, { block: source.id, port: portId(source, "output") }, {
        block: sink.id,
        port: portId(sink, "input"),
      }).ops,
    );

    const facts = portFacts(wired, null);
    const connected = facts.filter((fact) => fact.connected);
    expect(connected.map((fact) => fact.portId).sort()).toEqual(
      [portId(source, "output"), portId(sink, "input")].sort(),
    );
    expect(connected.every((fact) => fact.blockId === source.id || fact.blockId === sink.id)).toBe(true);
  });

  it("groups unconnected ports per block so a click can locate the block", () => {
    const doc = withRegisters(8, 16);
    const rows = unconnectedPorts(portFacts(doc, null));
    expect(rows).toHaveLength(2);
    for (const row of rows) {
      const block = doc.blocks[row.blockId];
      expect(block).toBeDefined();
      expect(row.ports).toHaveLength(block?.ports.length ?? 0);
    }
  });
});

describe("widthTable", () => {
  it("flags same-name ports with different widths and sorts by name", () => {
    const doc = withRegisters(8, 16);
    const rows = widthTable(portFacts(doc, null));
    const names = rows.map((row) => row.name);
    expect(names).toEqual([...names].sort((left, right) => left.localeCompare(right)));

    const d = rows.find((row) => row.name === "d");
    expect(d?.conflict).toBe(true);
    expect(d?.widths).toEqual([8, 16]);
  });

  it("respects the row limit", () => {
    const doc = docFromLegacy(fifoStarterDesign());
    expect(widthTable(portFacts(doc, null), 3)).toHaveLength(3);
  });
});

describe("netWidths", () => {
  it("reports the two ends and the mismatch flag without inventing widths", () => {
    const doc = withRegisters(8, 16);
    const [source, sink] = Object.values(doc.blocks);
    if (source === undefined || sink === undefined) {
      throw new Error("expected two registers");
    }
    const net = {
      from: { block: source.id, port: portId(source, "output") },
      to: { block: sink.id, port: portId(sink, "input") },
    };
    expect(netWidths(doc, net)).toEqual({ from: 8, to: 16, mismatch: true });
    expect(netWidths(doc, { from: net.from, to: { block: "missing", port: "p" } })).toBeNull();
  });
});
