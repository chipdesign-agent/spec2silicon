/**
 * 自动布局：按信号流分层，输入在左、输出在右。
 *
 * 第一版是简单拓扑分层（Kahn + 最长路径），环用有限次松弛兜底；
 * 算法是纯函数、输入输出都可结构化克隆，放在 Worker 里跑（见 worker/protocol.ts）。
 * 后续引入 ELK 只需要替换本文件的实现，调用方签名不变。
 */
import { blockHeight, listBlocks, listNets } from "./doc";
import { CANVAS_METRICS } from "./render/metrics";
import type { CanvasBlock, CanvasDoc, Point } from "./types";

export interface LayoutOptions {
  columnGap?: number;
  rowGap?: number;
  origin?: Point;
}

export interface LayoutPlan {
  positions: Record<string, Point>;
  /** 归一化后的层号（0 = 最左）。 */
  layers: Record<string, number>;
  /** 参与环、无法拓扑排序的块（已用松弛兜底分配层号）。 */
  cycles: string[];
  width: number;
  height: number;
}

interface Relation {
  successors: Map<string, Set<string>>;
  predecessors: Map<string, Set<string>>;
}

function buildRelations(doc: CanvasDoc, scopeId: string | null, ids: ReadonlySet<string>): Relation {
  const successors = new Map<string, Set<string>>();
  const predecessors = new Map<string, Set<string>>();
  for (const id of ids) {
    successors.set(id, new Set<string>());
    predecessors.set(id, new Set<string>());
  }
  for (const net of listNets(doc, scopeId)) {
    const from = net.from.block;
    const to = net.to.block;
    if (from === to || from === scopeId || to === scopeId) {
      continue;
    }
    if (!ids.has(from) || !ids.has(to)) {
      continue;
    }
    successors.get(from)?.add(to);
    predecessors.get(to)?.add(from);
  }
  return { successors, predecessors };
}

function assignLayers(
  ids: readonly string[],
  relation: Relation,
): { layers: Map<string, number>; cycles: string[] } {
  const indegree = new Map<string, number>();
  for (const id of ids) {
    indegree.set(id, relation.predecessors.get(id)?.size ?? 0);
  }
  const layers = new Map<string, number>();
  const queue: string[] = [];
  for (const id of ids) {
    if ((indegree.get(id) ?? 0) === 0) {
      layers.set(id, 0);
      queue.push(id);
    }
  }
  const resolved = new Set<string>();
  while (queue.length > 0) {
    const id = queue.shift();
    if (id === undefined) {
      continue;
    }
    resolved.add(id);
    const layer = layers.get(id) ?? 0;
    for (const next of relation.successors.get(id) ?? []) {
      layers.set(next, Math.max(layers.get(next) ?? 0, layer + 1));
      const remaining = (indegree.get(next) ?? 1) - 1;
      indegree.set(next, remaining);
      if (remaining === 0) {
        queue.push(next);
      }
    }
  }
  const cycleIds = ids.filter((id) => !resolved.has(id));
  if (cycleIds.length === 0) {
    return { layers, cycles: [] };
  }
  // 环：把环内前驱当作 0 层，最多松弛 n 轮，保证有界且可重复。
  const pending = new Set(cycleIds);
  for (const id of cycleIds) {
    layers.set(id, Math.max(0, layers.get(id) ?? 0));
  }
  for (let pass = 0; pass <= cycleIds.length; pass += 1) {
    let changed = false;
    for (const id of cycleIds) {
      let best = layers.get(id) ?? 0;
      for (const predecessor of relation.predecessors.get(id) ?? []) {
        if (!pending.has(predecessor)) {
          continue;
        }
        best = Math.max(best, (layers.get(predecessor) ?? 0) + 1);
      }
      if (best !== (layers.get(id) ?? 0)) {
        layers.set(id, best);
        changed = true;
      }
    }
    if (!changed) {
      break;
    }
  }
  return { layers, cycles: cycleIds };
}

function compareBlocks(a: CanvasBlock, b: CanvasBlock): number {
  if (a.y !== b.y) {
    return a.y - b.y;
  }
  if (a.name !== b.name) {
    return a.name < b.name ? -1 : 1;
  }
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

export function layeredLayout(
  doc: CanvasDoc,
  scopeId: string | null,
  options: LayoutOptions = {},
): LayoutPlan {
  const columnGap = options.columnGap ?? 100;
  const rowGap = options.rowGap ?? 40;
  const origin = options.origin ?? { x: 0, y: 0 };
  const blocks = listBlocks(doc, scopeId);
  if (blocks.length === 0) {
    return { positions: {}, layers: {}, cycles: [], width: 0, height: 0 };
  }
  const ids = new Set(blocks.map((block) => block.id));
  const relation = buildRelations(doc, scopeId, ids);
  const { layers, cycles } = assignLayers([...ids], relation);

  // 输出端：io 输出块与"驱动 owner 边界输出"的块统一推到最右列。
  const sinkIds = new Set<string>();
  for (const block of blocks) {
    if (block.kind === "io" && block.io_direction !== "input") {
      sinkIds.add(block.id);
    }
  }
  for (const net of listNets(doc, scopeId)) {
    if (net.to.block === scopeId && ids.has(net.from.block)) {
      sinkIds.add(net.from.block);
    }
  }
  let maxLayer = 0;
  for (const layer of layers.values()) {
    maxLayer = Math.max(maxLayer, layer);
  }
  const sinkLayer = maxLayer + 1;
  for (const id of sinkIds) {
    if (layers.has(id)) {
      layers.set(id, sinkLayer);
    }
  }
  // io 输入块固定在 0 层；其余块整体右移，保证"输入左"。
  for (const block of blocks) {
    if (block.kind === "io" && block.io_direction === "input") {
      layers.set(block.id, 0);
    }
  }

  // 归一化层号：空层不占列。
  const usedLayers = [...new Set(layers.values())].sort((a, b) => a - b);
  const normalized = new Map<number, number>();
  usedLayers.forEach((layer, index) => normalized.set(layer, index));

  const columns = new Map<number, CanvasBlock[]>();
  for (const block of blocks) {
    const layer = normalized.get(layers.get(block.id) ?? 0) ?? 0;
    const column = columns.get(layer);
    if (column === undefined) {
      columns.set(layer, [block]);
    } else {
      column.push(block);
    }
  }
  const layerIndexes = [...columns.keys()].sort((a, b) => a - b);
  const heights = new Map<number, number>();
  let tallest = 0;
  for (const layer of layerIndexes) {
    const column = (columns.get(layer) ?? []).slice().sort(compareBlocks);
    let height = 0;
    column.forEach((block, index) => {
      if (index > 0) {
        height += rowGap;
      }
      height += blockHeight(block);
    });
    heights.set(layer, height);
    tallest = Math.max(tallest, height);
  }

  const positions: Record<string, Point> = {};
  const resultLayers: Record<string, number> = {};
  let right = origin.x;
  for (const layer of layerIndexes) {
    const column = (columns.get(layer) ?? []).slice().sort(compareBlocks);
    const x = Math.round(origin.x + layer * (CANVAS_METRICS.blockWidth + columnGap));
    let y = origin.y + (tallest - (heights.get(layer) ?? 0)) / 2;
    for (const block of column) {
      positions[block.id] = { x, y: Math.round(y) };
      resultLayers[block.id] = layer;
      y += blockHeight(block) + rowGap;
    }
    right = Math.max(right, x + CANVAS_METRICS.blockWidth);
  }
  return {
    positions,
    layers: resultLayers,
    cycles,
    width: right - origin.x,
    height: tallest,
  };
}

export function layoutMoves(
  plan: LayoutPlan,
): Array<{ block_id: string; x: number; y: number }> {
  return Object.entries(plan.positions).map(([block_id, point]) => ({
    block_id,
    x: point.x,
    y: point.y,
  }));
}
