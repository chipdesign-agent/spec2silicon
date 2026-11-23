/**
 * 空间索引契约：视口裁剪、点命中（含屏幕容差换算）、删除与移动后的增量同步。
 */
import { describe, expect, it } from "vitest";

import { blockBounds, emptyDoc, listBlocks } from "./doc";
import { applyOps, deleteBlocksOps, moveBlocksOps } from "./ops";
import { randomDoc } from "./random";
import {
  buildSceneIndex,
  netBounds,
  rectFromPoints,
  syncSceneIndex,
} from "./spatial";
import type { CanvasDoc } from "./types";

function blockCenter(doc: CanvasDoc, blockId: string, scopeId: string | null = null): { x: number; y: number } {
  const block = listBlocks(doc, scopeId).find((item) => item.id === blockId);
  if (block === undefined) {
    throw new Error(`missing block ${blockId}`);
  }
  const bounds = blockBounds(block);
  return { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 };
}

describe("scene index", () => {
  it("indexes every block and net of the current scope", () => {
    const doc = randomDoc(120, { seed: 3 });
    const index = buildSceneIndex(doc, null);
    expect(index.blocks.size).toBe(120);
    expect(index.nets.size).toBe(Object.keys(doc.nets).length);
    const [first] = Object.values(doc.nets);
    expect(first).toBeDefined();
    if (first === undefined) {
      return;
    }
    expect(index.adjacency.get(first.from.block)?.has(first.id)).toBe(true);
    const bounds = index.blocks.contentBounds();
    expect(bounds).not.toBeNull();
    expect(bounds?.width).toBeGreaterThan(0);
  });

  it("returns only blocks intersecting the viewport rectangle", () => {
    const doc = randomDoc(200, { seed: 5 });
    const index = buildSceneIndex(doc, null);
    const all = listBlocks(doc, null);
    const target = all[0];
    expect(target).toBeDefined();
    if (target === undefined) {
      return;
    }
    const bounds = blockBounds(target);
    const window = { x: bounds.x - 10, y: bounds.y - 10, width: bounds.width + 20, height: bounds.height + 20 };
    const visible = index.blocks.queryRect(window);
    expect(visible.map((entry) => entry.id)).toContain(target.id);
    for (const entry of visible) {
      const block = all.find((item) => item.id === entry.id);
      expect(block).toBeDefined();
      if (block === undefined) {
        continue;
      }
      const other = blockBounds(block);
      expect(other.x <= window.x + window.width && other.x + other.width >= window.x).toBe(true);
    }
    const empty = index.blocks.queryRect({ x: -10_000, y: -10_000, width: 10, height: 10 });
    expect(empty).toHaveLength(0);
  });

  it("hits a block by point with a screen-space slack", () => {
    const doc = randomDoc(30, { seed: 9 });
    const index = buildSceneIndex(doc, null);
    const target = listBlocks(doc, null)[3];
    if (target === undefined) {
      return;
    }
    const center = blockCenter(doc, target.id);
    const bounds = blockBounds(target);
    const outside = { x: bounds.x + bounds.width + 40, y: center.y };
    expect(index.blocks.queryPoint(center.x, center.y).map((entry) => entry.id)).toContain(target.id);
    expect(index.blocks.queryPoint(outside.x, outside.y, 0)).toHaveLength(0);
    expect(index.blocks.queryPoint(outside.x, outside.y, 45).map((entry) => entry.id)).toContain(target.id);
  });

  it("updates a moved block in place instead of rebuilding the tree", () => {
    const doc = randomDoc(40, { seed: 11 });
    const index = buildSceneIndex(doc, null);
    const target = listBlocks(doc, null)[0];
    if (target === undefined) {
      return;
    }
    const before = blockCenter(doc, target.id);
    const ops = moveBlocksOps(doc, [{ block_id: target.id, x: target.x + 900, y: target.y + 700 }]);
    const next = applyOps(doc, ops);
    syncSceneIndex(index, next, ops, null);
    const after = blockCenter(next, target.id);
    expect(index.blocks.size).toBe(40);
    expect(index.blocks.queryPoint(before.x, before.y).map((entry) => entry.id)).not.toContain(target.id);
    expect(index.blocks.queryPoint(after.x, after.y).map((entry) => entry.id)).toContain(target.id);
  });

  it("removes a deleted block and its nets from the index", () => {
    const doc = randomDoc(40, { seed: 13 });
    const index = buildSceneIndex(doc, null);
    const target = listBlocks(doc, null)[0];
    if (target === undefined) {
      return;
    }
    const attached = [...(index.adjacency.get(target.id) ?? [])];
    expect(attached.length).toBeGreaterThan(0);
    const ops = deleteBlocksOps(doc, [target.id]);
    const next = applyOps(doc, ops);
    syncSceneIndex(index, next, ops, null);
    expect(index.blocks.size).toBe(39);
    for (const netId of attached) {
      expect(index.nets.has(netId)).toBe(false);
    }
    expect(index.adjacency.has(target.id)).toBe(false);
  });

  it("keeps net bounds consistent with the drawn control points", () => {
    const doc = randomDoc(10, { seed: 17 });
    const [net] = Object.values(doc.nets);
    if (net === undefined) {
      return;
    }
    const bounds = netBounds(doc, net);
    expect(bounds).not.toBeNull();
    expect(bounds?.width).toBeGreaterThanOrEqual(0);
    expect(bounds?.height).toBeGreaterThanOrEqual(0);
    const index = buildSceneIndex(doc, null);
    const hit = index.nets.queryPoint(
      (bounds?.x ?? 0) + (bounds?.width ?? 0) / 2,
      (bounds?.y ?? 0) + (bounds?.height ?? 0) / 2,
      4,
    );
    expect(hit.length).toBeGreaterThan(0);
  });

  it("normalizes a drag rectangle in any direction", () => {
    const rect = rectFromPoints({ x: 30, y: 40 }, { x: 10, y: 10 });
    expect(rect).toEqual({ x: 10, y: 10, width: 20, height: 30 });
    const index = buildSceneIndex(emptyDoc("fifo"), null);
    expect(index.blocks.contentBounds()).toBeNull();
  });
});
