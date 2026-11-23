/**
 * 手绘 RTL 框图的模型契约：模板有真模块和真连线、本地检查只报图上的事实、
 * 持久化拒绝坏形状、连线方向/位宽规则不被绕过。
 */
import { describe, expect, it } from "vitest";

import {
  addressBits,
  connect,
  createModule,
  designStorageKey,
  emptyDesign,
  fifoStarterDesign,
  lintDesign,
  loadDesign,
  parseDesign,
  removeModule,
  saveDesign,
} from "./rtlDesign";

describe("fifoStarterDesign", () => {
  it("contains the FIFO storage, pointers, count and flag blocks", () => {
    const graph = fifoStarterDesign();
    const names = graph.modules.map((module) => module.name);
    for (const expected of [
      "storage_array",
      "write_ptr",
      "read_ptr",
      "count",
      "full_logic",
      "empty_logic",
      "dout_reg",
    ]) {
      expect(names).toContain(expected);
    }
    expect(graph.nets.length).toBeGreaterThan(20);
  });

  it("passes its own local checks (no errors and no unconnected pins)", () => {
    const issues = lintDesign(fifoStarterDesign());
    expect(issues).toEqual([]);
  });

  it("derives the memory address width from the depth", () => {
    expect(addressBits(16)).toBe(4);
    expect(addressBits(8)).toBe(3);
    expect(addressBits(3)).toBe(2);
    const memory = fifoStarterDesign().modules.find((module) => module.name === "storage_array");
    const waddr = memory?.ports.find((port) => port.name === "waddr");
    expect(waddr?.width).toBe(4);
  });
});

describe("connect", () => {
  it("only connects output to input and never duplicates a net", () => {
    const graph = emptyDesign("fifo");
    const source = createModule("register", "src", { x: 0, y: 0 }, { id: "m1" });
    const sink = createModule("register", "dst", { x: 300, y: 0 }, { id: "m2" });
    const withModules = { ...graph, modules: [source, sink] };

    const first = connect(
      withModules,
      { module: "m1", port: "p4" },
      { module: "m2", port: "p1" },
    );
    expect(first.error).toBeNull();
    expect(first.graph.nets).toHaveLength(1);

    const duplicate = connect(
      first.graph,
      { module: "m1", port: "p4" },
      { module: "m2", port: "p1" },
    );
    expect(duplicate.error).toMatch(/already exists/i);

    const backwards = connect(
      withModules,
      { module: "m2", port: "p1" },
      { module: "m1", port: "p4" },
    );
    expect(backwards.error).toMatch(/output port to an input port/i);
    expect(backwards.graph.nets).toHaveLength(0);
  });
});

describe("lintDesign", () => {
  it("reports a width mismatch and an undriven input", () => {
    const source = createModule("register", "wide", { x: 0, y: 0 }, { id: "m1", width: 8 });
    const sink = createModule("register", "narrow", { x: 300, y: 0 }, { id: "m2", width: 4 });
    const graph = { ...emptyDesign("fifo"), modules: [source, sink] };
    const wired = connect(graph, { module: "m1", port: "p4" }, { module: "m2", port: "p1" }).graph;
    const issues = lintDesign(wired);
    expect(issues.some((issue) => /Width mismatch/i.test(issue.message))).toBe(true);
    // 时钟与复位没有驱动，也要被点名，而不是默默放过。
    expect(issues.some((issue) => /narrow\.clk has no driver/.test(issue.message))).toBe(true);
  });

  it("reports duplicate block names", () => {
    const left = createModule("logic", "same", { x: 0, y: 0 }, { id: "m1" });
    const right = createModule("logic", "same", { x: 300, y: 0 }, { id: "m2" });
    const graph = { ...emptyDesign("fifo"), modules: [left, right] };
    expect(lintDesign(graph).some((issue) => /Duplicate block name/.test(issue.message))).toBe(true);
  });

  it("removing a module also removes its nets", () => {
    const graph = fifoStarterDesign();
    const next = removeModule(graph, "mem");
    expect(next.modules.some((module) => module.id === "mem")).toBe(false);
    expect(next.nets.some((net) => net.from_module === "mem" || net.to_module === "mem")).toBe(false);
  });
});

describe("persistence", () => {
  it("round-trips through a storage shim", () => {
    const store = new Map<string, string>();
    const shim = {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => {
        store.set(key, value);
      },
    };
    const graph = fifoStarterDesign();
    saveDesign(shim, graph);
    const loaded = loadDesign(shim, "fifo");
    expect(loaded?.modules).toHaveLength(graph.modules.length);
    expect(loaded?.nets).toHaveLength(graph.nets.length);
    expect(designStorageKey("fifo")).toBe("cda.rtlCanvas.v1.fifo");
  });

  it("rejects an unknown schema or a different design instead of repairing it", () => {
    expect(parseDesign({ schema: 2, design: "fifo", modules: [], nets: [] })).toBeNull();
    expect(parseDesign({ schema: 1, design: "fifo", modules: [{ id: 1 }], nets: [] })).toBeNull();

    const store = new Map<string, string>([
      [designStorageKey("fifo"), JSON.stringify(fifoStarterDesign())],
    ]);
    const shim = { getItem: (key: string) => store.get(key) ?? null };
    expect(loadDesign(shim, "uart")).toBeNull();
  });
});
