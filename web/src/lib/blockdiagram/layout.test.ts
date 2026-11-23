import { describe, expect, it } from "vitest";
import { blockHeight, emptyDoc } from "./doc";
import { addBlockOps, applyOps, connectOps } from "./ops";
import { layeredLayout, layoutMoves } from "./layout";
import type { CanvasBlock, CanvasDoc, CanvasNet, Point } from "./types";
import type { ModuleKind } from "../rtlDesign";

interface AddOptions {
  ioDirection?: "input" | "output";
}

function add(doc: CanvasDoc, kind: ModuleKind, name: string, at: Point, options: AddOptions = {}) {
  const result = addBlockOps(doc, null, kind, at, {
    name,
    ...(options.ioDirection === undefined ? {} : { ioDirection: options.ioDirection }),
  });
  expect(result.error).toBeNull();
  if (result.block === null) {
    throw new Error("block was not created");
  }
  return { doc: applyOps(doc, result.ops), block: result.block };
}

function connect(doc: CanvasDoc, from: CanvasBlock, fromPort: string, to: CanvasBlock, toPort: string): CanvasDoc {
  const fromRef = from.ports.find((port) => port.name === fromPort);
  const toRef = to.ports.find((port) => port.name === toPort);
  expect(fromRef).toBeDefined();
  expect(toRef).toBeDefined();
  const result = connectOps(
    doc,
    null,
    { block: from.id, port: fromRef?.id ?? "" },
    { block: to.id, port: toRef?.id ?? "" },
  );
  expect(result.error).toBeNull();
  return applyOps(doc, result.ops);
}

function chain(): { doc: CanvasDoc; ids: Record<string, string> } {
  let doc = emptyDoc("layout-demo");
  const first = add(doc, "io", "clk_in", { x: 900, y: 900 }, { ioDirection: "input" });
  doc = first.doc;
  const a = add(doc, "logic", "first", { x: 620, y: 700 });
  doc = a.doc;
  const b = add(doc, "logic", "second", { x: 310, y: 120 });
  doc = b.doc;
  const c = add(doc, "register", "third", { x: 40, y: 400 });
  doc = c.doc;
  const out = add(doc, "io", "result", { x: 5, y: 5 }, { ioDirection: "output" });
  doc = out.doc;
  doc = connect(doc, first.block, "clk_in", a.block, "a");
  doc = connect(doc, a.block, "y", b.block, "a");
  doc = connect(doc, b.block, "y", c.block, "d");
  doc = connect(doc, c.block, "q", out.block, "result");
  return {
    doc,
    ids: { ioIn: first.block.id, a: a.block.id, b: b.block.id, c: c.block.id, ioOut: out.block.id },
  };
}

function netsOf(doc: CanvasDoc): CanvasNet[] {
  return doc.net_order.map((id) => doc.nets[id]).filter((net): net is CanvasNet => net !== undefined);
}

describe("layeredLayout", () => {
  it("按信号流分层：输入在左、输出在右", () => {
    const { doc, ids } = chain();
    const plan = layeredLayout(doc, null, { origin: { x: 100, y: 50 } });
    expect(plan.cycles).toEqual([]);
    expect(plan.layers[ids["ioIn"] ?? ""]).toBe(0);
    expect(plan.layers[ids["a"] ?? ""]).toBeLessThan(plan.layers[ids["b"] ?? ""] ?? -1);
    expect(plan.layers[ids["b"] ?? ""]).toBeLessThan(plan.layers[ids["c"] ?? ""] ?? -1);
    const outLayer = plan.layers[ids["ioOut"] ?? ""] ?? -1;
    const maxLayer = Math.max(...Object.values(plan.layers));
    expect(outLayer).toBe(maxLayer);
    const x = (id: string): number => plan.positions[id]?.x ?? Number.NaN;
    expect(x(ids["ioIn"] ?? "")).toBeLessThan(x(ids["a"] ?? ""));
    expect(x(ids["a"] ?? "")).toBeLessThan(x(ids["b"] ?? ""));
    expect(x(ids["b"] ?? "")).toBeLessThan(x(ids["c"] ?? ""));
    expect(x(ids["c"] ?? "")).toBeLessThan(x(ids["ioOut"] ?? ""));
    expect(plan.width).toBeGreaterThan(0);
    expect(plan.height).toBeGreaterThan(0);
    for (const point of Object.values(plan.positions)) {
      expect(point.y).toBeGreaterThanOrEqual(50);
    }
  });

  it("同层按 y 再按名字稳定排序，结果可重复", () => {
    let doc = emptyDoc("ties");
    const first = add(doc, "logic", "beta", { x: 400, y: 300 });
    doc = first.doc;
    const second = add(doc, "logic", "alpha", { x: 400, y: 300 });
    doc = second.doc;
    const plan = layeredLayout(doc, null);
    expect(plan.layers[first.block.id]).toBe(plan.layers[second.block.id]);
    expect(plan.positions[second.block.id]?.y).toBeLessThan(plan.positions[first.block.id]?.y ?? 0);
    expect(layeredLayout(doc, null)).toEqual(plan);
  });

  it("环不丢块：记录 cycles 并给出合法坐标", () => {
    let doc = emptyDoc("cycle");
    const a = add(doc, "logic", "loop_a", { x: 0, y: 0 });
    doc = a.doc;
    const b = add(doc, "logic", "loop_b", { x: 0, y: 200 });
    doc = b.doc;
    doc = connect(doc, a.block, "y", b.block, "a");
    doc = connect(doc, b.block, "y", a.block, "a");
    const plan = layeredLayout(doc, null);
    expect(plan.cycles.sort()).toEqual([a.block.id, b.block.id].sort());
    for (const block of Object.values(doc.blocks)) {
      expect(Number.isFinite(plan.positions[block.id]?.x)).toBe(true);
      expect(Number.isFinite(plan.positions[block.id]?.y)).toBe(true);
    }
  });

  it("空图返回空计划", () => {
    const plan = layeredLayout(emptyDoc("empty"), null);
    expect(plan).toEqual({ positions: {}, layers: {}, cycles: [], width: 0, height: 0 });
  });

  it("只移动当前 scope 的块，不动 owner 边界", () => {
    let doc = emptyDoc("nested");
    const owner = add(doc, "logic", "owner", { x: 0, y: 0 });
    doc = owner.doc;
    const child = addBlockOps(doc, owner.block.id, "register", { x: 700, y: 700 }, { name: "child" });
    expect(child.error).toBeNull();
    doc = applyOps(doc, child.ops);
    const plan = layeredLayout(doc, owner.block.id);
    expect(plan.positions[owner.block.id]).toBeUndefined();
    expect(plan.positions[child.block?.id ?? ""]).toBeDefined();
    const moves = layoutMoves(plan);
    expect(moves).toHaveLength(1);
    expect(moves[0]?.block_id).toBe(child.block?.id);
  });

  it("布局坐标落在网格友好的整数上，块高度为模型高度", () => {
    const { doc } = chain();
    const plan = layeredLayout(doc, null);
    for (const [id, point] of Object.entries(plan.positions)) {
      expect(Number.isInteger(point.x)).toBe(true);
      expect(Number.isInteger(point.y)).toBe(true);
      const block = doc.blocks[id];
      expect(block).toBeDefined();
      if (block !== undefined) {
        expect(blockHeight(block)).toBeGreaterThanOrEqual(64);
      }
    }
    expect(netsOf(doc).length).toBe(4);
  });
});
