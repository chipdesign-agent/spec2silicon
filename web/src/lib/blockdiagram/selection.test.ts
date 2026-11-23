/**
 * 选择与框选契约：additive 切换、删除后清理失效选择、框选按包围盒相交。
 */
import { describe, expect, it } from "vitest";

import { fifoStarterDesign } from "../rtlDesign";
import { BLOCK_WIDTH, blockHeight, docFromLegacy, emptyDoc, listBlocks, newBlock } from "./doc";
import {
  EMPTY_SELECTION,
  blocksInRect,
  hasSelection,
  isSelected,
  primaryBlockId,
  pruneSelection,
  selectBlock,
  selectBlockIds,
  selectNet,
  selectOnlyBlock,
  selectionBounds,
} from "./selection";
import type { CanvasDoc } from "./types";

function threeBlocks(): CanvasDoc {
  const doc = emptyDoc("fifo");
  const blocks = {
    m1: newBlock("register", "a", { x: 0, y: 0 }, { id: "m1" }),
    m2: newBlock("register", "b", { x: 400, y: 0 }, { id: "m2" }),
    m3: newBlock("register", "c", { x: 0, y: 400 }, { id: "m3" }),
  };
  return {
    ...doc,
    blocks,
    block_order: ["m1", "m2", "m3"],
    cursor: { block: 3, net: 0 },
  };
}

describe("selection state", () => {
  it("replaces, toggles and dedupes block selection", () => {
    let selection = selectOnlyBlock("m1");
    expect(isSelected(selection, "m1")).toBe(true);
    selection = selectBlock(selection, "m2", true);
    expect(selection.blocks).toEqual(["m1", "m2"]);
    selection = selectBlock(selection, "m1", true);
    expect(selection.blocks).toEqual(["m2"]);
    selection = selectBlockIds(selection, ["m3", "m3", "m2"], true);
    expect(selection.blocks).toEqual(["m2", "m3"]);
    expect(primaryBlockId(selection)).toBe("m3");
    expect(hasSelection(selection)).toBe(true);
    expect(selectNet("n1")).toEqual({ blocks: [], net: "n1" });
    expect(hasSelection(EMPTY_SELECTION)).toBe(false);
  });

  it("drops selections that no longer exist after undo or delete", () => {
    const doc = threeBlocks();
    const selection = selectBlockIds(selectOnlyBlock("m1"), ["m2", "m3"], true);
    const pruned = pruneSelection(doc, selection);
    expect(pruned).toBe(selection);
    const { m2: _removed, ...rest } = doc.blocks;
    const afterDelete: CanvasDoc = { ...doc, blocks: rest };
    expect(pruneSelection(afterDelete, selection).blocks).toEqual(["m1", "m3"]);
    expect(pruneSelection(afterDelete, { blocks: [], net: "n9" }).net).toBeNull();
    expect(pruneSelection(afterDelete, { blocks: ["m2"], net: null }).blocks).toEqual([]);
  });
});

describe("selection geometry", () => {
  it("computes the union bounds of the selected blocks", () => {
    const doc = threeBlocks();
    const bounds = selectionBounds(doc, selectBlockIds(EMPTY_SELECTION, ["m1", "m2"]));
    expect(bounds).toEqual({ x: 0, y: 0, width: 400 + BLOCK_WIDTH, height: blockHeight(doc.blocks["m1"]!) });
    expect(selectionBounds(doc, EMPTY_SELECTION)).toBeNull();
  });

  it("box-selects only intersecting blocks in the current scope", () => {
    const doc = threeBlocks();
    expect(blocksInRect(doc, null, { x: -10, y: -10, width: 100, height: 100 })).toEqual(["m1"]);
    expect(blocksInRect(doc, null, { x: -10, y: -10, width: 1500, height: 1500 })).toEqual([
      "m1",
      "m2",
      "m3",
    ]);
    expect(blocksInRect(doc, null, { x: 600, y: 600, width: 50, height: 50 })).toEqual([]);
  });

  it("selects a readable slice of the FIFO template", () => {
    const doc = docFromLegacy(fifoStarterDesign());
    const all = listBlocks(doc, null);
    const first = all[0];
    const last = all[all.length - 1];
    expect(first).toBeDefined();
    expect(last).toBeDefined();
    if (first === undefined || last === undefined) {
      return;
    }
    const rect = {
      x: Math.min(first.x, last.x) - 10,
      y: Math.min(first.y, last.y) - 10,
      width: 100_000,
      height: 100_000,
    };
    expect(blocksInRect(doc, null, rect)).toHaveLength(all.length);
  });
});
