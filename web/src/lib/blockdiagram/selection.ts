/**
 * 选择状态（单选 / 多选 / 连线选中）与选择相关的纯函数。
 * selection 不进 history：撤销只回滚图，不回滚"当前看哪里"。
 */
import { BLOCK_WIDTH, blockHeight, listBlocks } from "./doc";
import type { CanvasBlock, CanvasDoc, Rect, Selection } from "./types";

export const EMPTY_SELECTION: Selection = { blocks: [], net: null };

export function isSelected(selection: Selection, blockId: string): boolean {
  return selection.blocks.includes(blockId);
}

export function primaryBlockId(selection: Selection): string | null {
  return selection.blocks[selection.blocks.length - 1] ?? null;
}

export function hasSelection(selection: Selection): boolean {
  return selection.blocks.length > 0 || selection.net !== null;
}

export function selectOnlyBlock(blockId: string): Selection {
  return { blocks: [blockId], net: null };
}

export function selectNet(netId: string): Selection {
  return { blocks: [], net: netId };
}

/** additive=true 时切换该块；否则替换为单块选择。 */
export function selectBlock(selection: Selection, blockId: string, additive = false): Selection {
  if (!additive) {
    return selectOnlyBlock(blockId);
  }
  const exists = selection.blocks.includes(blockId);
  return {
    blocks: exists
      ? selection.blocks.filter((id) => id !== blockId)
      : [...selection.blocks, blockId],
    net: null,
  };
}

export function selectBlockIds(selection: Selection, blockIds: readonly string[], additive = false): Selection {
  const next = additive ? [...selection.blocks, ...blockIds] : [...blockIds];
  return { blocks: [...new Set(next)], net: null };
}

export function clearSelection(): Selection {
  return EMPTY_SELECTION;
}

/** 文档变化后（删除、撤销、切换子图）清掉已经不存在的选择。 */
export function pruneSelection(doc: CanvasDoc, selection: Selection): Selection {
  const blocks = selection.blocks.filter((id) => doc.blocks[id] !== undefined);
  const net = selection.net !== null && doc.nets[selection.net] !== undefined ? selection.net : null;
  if (blocks.length === selection.blocks.length && net === selection.net) {
    return selection;
  }
  return { blocks, net };
}

export function selectionBounds(doc: CanvasDoc, selection: Selection): Rect | null {
  const blocks: CanvasBlock[] = [];
  for (const id of selection.blocks) {
    const block = doc.blocks[id];
    if (block !== undefined) {
      blocks.push(block);
    }
  }
  if (blocks.length === 0) {
    return null;
  }
  let minX = Number.POSITIVE_INFINITY;
  let minY = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let maxY = Number.NEGATIVE_INFINITY;
  for (const block of blocks) {
    minX = Math.min(minX, block.x);
    minY = Math.min(minY, block.y);
    maxX = Math.max(maxX, block.x + BLOCK_WIDTH);
    maxY = Math.max(maxY, block.y + blockHeight(block));
  }
  return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
}

/** 框选：返回与矩形相交的块（用块的外接矩形，不做像素级判定）。 */
export function blocksInRect(doc: CanvasDoc, scopeId: string | null, rect: Rect): string[] {
  const result: string[] = [];
  for (const block of listBlocks(doc, scopeId)) {
    const height = blockHeight(block);
    const overlaps =
      block.x <= rect.x + rect.width
      && block.x + BLOCK_WIDTH >= rect.x
      && block.y <= rect.y + rect.height
      && block.y + height >= rect.y;
    if (overlaps) {
      result.push(block.id);
    }
  }
  return result;
}
