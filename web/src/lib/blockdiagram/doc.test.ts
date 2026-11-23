/**
 * 规范化文档契约：schema:1 迁移只读、层级引用必须成树、投影回旧格式不伪造连接。
 */
import { describe, expect, it } from "vitest";

import { fifoStarterDesign } from "../rtlDesign";
import {
  ancestorPath,
  blockBounds,
  docFromLegacy,
  emptyDoc,
  hasChildren,
  listBlocks,
  newBlock,
  nextBlockId,
  nextNetId,
  parseDoc,
  portPosition,
  scopeToLegacy,
  uniqueBlockName,
} from "./doc";
import { randomDoc } from "./random";

describe("docFromLegacy", () => {
  it("migrates the FIFO template into indexed blocks and nets", () => {
    const legacy = fifoStarterDesign();
    const doc = docFromLegacy(legacy);
    expect(Object.keys(doc.blocks)).toHaveLength(legacy.modules.length);
    expect(Object.keys(doc.nets)).toHaveLength(legacy.nets.length);
    expect(doc.block_order).toHaveLength(legacy.modules.length);
    for (const block of Object.values(doc.blocks)) {
      expect(block.parent_id).toBeNull();
      expect(block.collapsed).toBe(false);
    }
    expect(nextBlockId(doc)).toBe("m1");
    const maxNetId = Math.max(0, ...legacy.nets.map((net) => Number(/^n(\d+)$/.exec(net.id)?.[1] ?? 0)));
    expect(nextNetId(doc)).toBe(`n${maxNetId + 1}`);
  });

  it("projects a scope back to schema:1 without inventing cross-scope nets", () => {
    const legacy = fifoStarterDesign();
    const doc = docFromLegacy(legacy);
    const projected = scopeToLegacy(doc, null);
    expect(projected.modules).toHaveLength(legacy.modules.length);
    expect(projected.nets).toHaveLength(legacy.nets.length);
    expect(projected.modules[0]).toEqual(legacy.modules[0]);

    const [firstNet] = Object.values(doc.nets);
    expect(firstNet).toBeDefined();
    const scoped = { ...doc, nets: { ...doc.nets } };
    if (firstNet !== undefined) {
      scoped.nets[firstNet.id] = { ...firstNet, scope_id: "m1" };
    }
    expect(scopeToLegacy(scoped, null).nets).toHaveLength(legacy.nets.length - 1);
  });
});

describe("hierarchy", () => {
  function twoLevelDoc() {
    const doc = emptyDoc("fifo");
    const parent = newBlock("logic", "container", { x: 0, y: 0 }, { id: "m1" });
    const child = { ...newBlock("register", "inner", { x: 20, y: 20 }, { id: "m2" }), parent_id: "m1" };
    const root = newBlock("register", "outer", { x: 300, y: 0 }, { id: "m3" });
    return {
      ...doc,
      blocks: { m1: parent, m2: child, m3: root },
      block_order: ["m1", "m2", "m3"],
      cursor: { block: 3, net: 0 },
    };
  }

  it("lists only the current scope and resolves ancestors", () => {
    const doc = twoLevelDoc();
    expect(listBlocks(doc, null).map((block) => block.id)).toEqual(["m1", "m3"]);
    expect(listBlocks(doc, "m1").map((block) => block.id)).toEqual(["m2"]);
    expect(hasChildren(doc, "m1")).toBe(true);
    expect(hasChildren(doc, "m3")).toBe(false);
    expect(ancestorPath(doc, "m2").map((block) => block.id)).toEqual(["m1", "m2"]);
    expect(ancestorPath(doc, "m1").map((block) => block.id)).toEqual(["m1"]);
    expect(ancestorPath(doc, null)).toEqual([]);
    expect(nextBlockId(doc)).toBe("m4");
  });

  it("rejects a cycle, an io parent and a bad schema", () => {
    const doc = twoLevelDoc();
    const cyclic = {
      ...doc,
      blocks: {
        ...doc.blocks,
        m1: { ...doc.blocks["m1"]!, parent_id: "m2" },
      },
    };
    expect(parseDoc(cyclic)).toBeNull();
    const ioParent = {
      ...doc,
      blocks: {
        ...doc.blocks,
        m1: { ...doc.blocks["m1"]!, kind: "io" as const },
      },
    };
    expect(parseDoc(ioParent)).toBeNull();
    expect(parseDoc({ ...doc, schema: 1 })).toBeNull();
    expect(parseDoc(JSON.parse(JSON.stringify(doc)))).not.toBeNull();
  });
});

describe("geometry and naming", () => {
  it("derives port anchors from the port row and direction", () => {
    const block = newBlock("register", "r", { x: 100, y: 50 }, { id: "m1", width: 8 });
    const input = block.ports.find((port) => port.direction === "input");
    const output = block.ports.find((port) => port.direction === "output");
    expect(input).toBeDefined();
    expect(output).toBeDefined();
    if (input === undefined || output === undefined) {
      return;
    }
    expect(portPosition(block, input.id)?.x).toBe(100);
    expect(portPosition(block, output.id)?.x).toBe(290);
    expect(blockBounds(block).width).toBe(190);
  });

  it("suffixes duplicate names inside the same scope", () => {
    const doc = emptyDoc("fifo");
    const block = newBlock("register", "dup", { x: 0, y: 0 }, { id: "m1" });
    const withBlock = {
      ...doc,
      blocks: { m1: block },
      block_order: ["m1"],
      cursor: { block: 1, net: 0 },
    };
    expect(uniqueBlockName(withBlock, null, "dup")).toBe("dup_2");
    expect(uniqueBlockName(withBlock, "m1", "dup")).toBe("dup");
  });
});

describe("randomDoc", () => {
  it("is deterministic and produces about two nets per block", () => {
    const first = randomDoc(200, { seed: 7 });
    const second = randomDoc(200, { seed: 7 });
    expect(Object.keys(first.blocks)).toHaveLength(200);
    expect(Object.keys(first.nets).length).toBeGreaterThanOrEqual(300);
    expect(Object.keys(first.nets).length).toBeLessThanOrEqual(400);
    expect(scopeToLegacy(first, null)).toEqual(scopeToLegacy(second, null));
    for (const net of Object.values(first.nets)) {
      expect(net.from.block).not.toBe(net.to.block);
    }
  });
});
