/**
 * 四叉树空间索引：视口裁剪、框选、块命中、连线命中共用。
 *
 * 增量更新：编辑只对受影响的块/线做 remove+insert，不整树重建；
 * 只有载入/切换子图时才 buildSceneIndex 全量建一次。
 */
import { blockBounds, findBlock, portPosition } from "./doc";
import type { Op } from "./ops";
import type { CanvasDoc, CanvasNet, Rect } from "./types";

export interface Aabb {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface SpatialEntry {
  id: string;
  bounds: Aabb;
}

export interface QuadtreeOptions {
  capacity?: number;
  maxDepth?: number;
}

interface Located<T extends SpatialEntry> {
  node: QuadtreeNode<T>;
  item: T;
}

class QuadtreeNode<T extends SpatialEntry> {
  readonly bounds: Aabb;
  readonly depth: number;
  readonly items: T[] = [];
  children: QuadtreeNode<T>[] | null = null;

  constructor(bounds: Aabb, depth: number) {
    this.bounds = bounds;
    this.depth = depth;
  }
}

function intersects(a: Aabb, b: Aabb): boolean {
  return (
    a.x <= b.x + b.width
    && a.x + a.width >= b.x
    && a.y <= b.y + b.height
    && a.y + a.height >= b.y
  );
}

function contains(outer: Aabb, inner: Aabb): boolean {
  return (
    inner.x >= outer.x
    && inner.y >= outer.y
    && inner.x + inner.width <= outer.x + outer.width
    && inner.y + inner.height <= outer.y + outer.height
  );
}

function quadrants(bounds: Aabb): Aabb[] {
  const halfW = bounds.width / 2;
  const halfH = bounds.height / 2;
  return [
    { x: bounds.x, y: bounds.y, width: halfW, height: halfH },
    { x: bounds.x + halfW, y: bounds.y, width: halfW, height: halfH },
    { x: bounds.x, y: bounds.y + halfH, width: halfW, height: halfH },
    { x: bounds.x + halfW, y: bounds.y + halfH, width: halfW, height: halfH },
  ];
}

export class Quadtree<T extends SpatialEntry> {
  private readonly capacity: number;
  private readonly maxDepth: number;
  private root: QuadtreeNode<T>;
  private readonly located = new Map<string, Located<T>>();

  constructor(bounds: Aabb, options: QuadtreeOptions = {}) {
    this.capacity = options.capacity ?? 16;
    this.maxDepth = options.maxDepth ?? 8;
    this.root = new QuadtreeNode<T>(bounds, 0);
  }

  get size(): number {
    return this.located.size;
  }

  has(id: string): boolean {
    return this.located.has(id);
  }

  insert(item: T): void {
    if (this.located.has(item.id)) {
      this.remove(item.id);
    }
    let node = this.root;
    // 完全落在某个子象限里才下沉；跨边界或超出根范围的项留在上层。
    while (node.children !== null) {
      const child = node.children.find((candidate) => contains(candidate.bounds, item.bounds));
      if (child === undefined) {
        break;
      }
      node = child;
    }
    node.items.push(item);
    this.located.set(item.id, { node, item });
    this.split(node);
  }

  remove(id: string): boolean {
    const found = this.located.get(id);
    if (found === undefined) {
      return false;
    }
    const index = found.node.items.findIndex((item) => item.id === id);
    if (index >= 0) {
      found.node.items.splice(index, 1);
    }
    this.located.delete(id);
    return true;
  }

  update(item: T): void {
    this.remove(item.id);
    this.insert(item);
  }

  rebuild(items: Iterable<T>): void {
    this.root = new QuadtreeNode<T>(this.root.bounds, 0);
    this.located.clear();
    for (const item of items) {
      this.insert(item);
    }
  }

  queryRect(rect: Aabb, out: T[] = []): T[] {
    this.visit(this.root, rect, out);
    return out;
  }

  /** 点查询带世界单位 slack（例如 6 / zoom 得到屏幕 6px 的容差）。 */
  queryPoint(x: number, y: number, slack = 0, out: T[] = []): T[] {
    return this.queryRect({ x: x - slack, y: y - slack, width: slack * 2, height: slack * 2 }, out);
  }

  /** 当前所有条目的合并包围盒；小地图与 fit 用。 */
  contentBounds(): Aabb | null {
    let minX = Number.POSITIVE_INFINITY;
    let minY = Number.POSITIVE_INFINITY;
    let maxX = Number.NEGATIVE_INFINITY;
    let maxY = Number.NEGATIVE_INFINITY;
    let seen = false;
    for (const { item } of this.located.values()) {
      seen = true;
      minX = Math.min(minX, item.bounds.x);
      minY = Math.min(minY, item.bounds.y);
      maxX = Math.max(maxX, item.bounds.x + item.bounds.width);
      maxY = Math.max(maxY, item.bounds.y + item.bounds.height);
    }
    if (!seen) {
      return null;
    }
    return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
  }

  private split(node: QuadtreeNode<T>): void {
    if (node.children !== null || node.items.length <= this.capacity || node.depth >= this.maxDepth) {
      return;
    }
    const children = quadrants(node.bounds).map(
      (bounds) => new QuadtreeNode<T>(bounds, node.depth + 1),
    );
    node.children = children;
    const retained: T[] = [];
    for (const item of node.items) {
      const child = children.find((candidate) => contains(candidate.bounds, item.bounds));
      if (child === undefined) {
        retained.push(item);
        continue;
      }
      child.items.push(item);
      this.located.set(item.id, { node: child, item });
    }
    node.items.length = 0;
    node.items.push(...retained);
    for (const child of children) {
      this.split(child);
    }
  }

  private visit(node: QuadtreeNode<T>, rect: Aabb, out: T[]): void {
    if (!intersects(node.bounds, rect) && node.depth > 0) {
      return;
    }
    for (const item of node.items) {
      if (intersects(item.bounds, rect)) {
        out.push(item);
      }
    }
    if (node.children !== null) {
      for (const child of node.children) {
        this.visit(child, rect, out);
      }
    }
  }
}

// ------------------------------------------------------------------ 场景索引

export interface IndexedBlock extends SpatialEntry {
  id: string;
  bounds: Aabb;
}

export interface IndexedNet extends SpatialEntry {
  id: string;
  bounds: Aabb;
}

export interface SceneIndex {
  blocks: Quadtree<IndexedBlock>;
  nets: Quadtree<IndexedNet>;
  /** block id → 直接相连的 net id，移动块时只刷新这些线。 */
  adjacency: Map<string, Set<string>>;
}

const ROOT_MARGIN = 4000;

function rootBounds(doc: CanvasDoc, scopeId: string | null): Aabb {
  let minX = 0;
  let minY = 0;
  let maxX = 2000;
  let maxY = 1200;
  for (const netId of doc.net_order) {
    const net = doc.nets[netId];
    if (net === undefined || net.scope_id !== scopeId) {
      continue;
    }
    const bounds = netBounds(doc, net);
    if (bounds === null) {
      continue;
    }
    minX = Math.min(minX, bounds.x);
    minY = Math.min(minY, bounds.y);
    maxX = Math.max(maxX, bounds.x + bounds.width);
    maxY = Math.max(maxY, bounds.y + bounds.height);
  }
  for (const block of Object.values(doc.blocks)) {
    if (block.parent_id !== scopeId) {
      continue;
    }
    minX = Math.min(minX, block.x);
    minY = Math.min(minY, block.y);
    maxX = Math.max(maxX, block.x + 190);
    maxY = Math.max(maxY, block.y + 200);
  }
  return {
    x: minX - ROOT_MARGIN,
    y: minY - ROOT_MARGIN,
    width: maxX - minX + ROOT_MARGIN * 2,
    height: maxY - minY + ROOT_MARGIN * 2,
  };
}

export interface NetGeometry {
  from: { x: number; y: number };
  to: { x: number; y: number };
  c1: { x: number; y: number };
  c2: { x: number; y: number };
}

/** 与渲染器共用同一套贝塞尔控制点，命中框与画出来的线一致。 */
export function netGeometry(doc: CanvasDoc, net: CanvasNet): NetGeometry | null {
  const fromBlock = findBlock(doc, net.from.block);
  const toBlock = findBlock(doc, net.to.block);
  if (fromBlock === null || toBlock === null) {
    return null;
  }
  const from = portPosition(fromBlock, net.from.port);
  const to = portPosition(toBlock, net.to.port);
  if (from === null || to === null) {
    return null;
  }
  const bend = Math.max(30, Math.abs(to.x - from.x) / 2);
  return {
    from,
    to,
    c1: { x: from.x + bend, y: from.y },
    c2: { x: to.x - bend, y: to.y },
  };
}

export function netBounds(doc: CanvasDoc, net: CanvasNet): Aabb | null {
  const geometry = netGeometry(doc, net);
  if (geometry === null) {
    return null;
  }
  const xs = [geometry.from.x, geometry.to.x, geometry.c1.x, geometry.c2.x];
  const ys = [geometry.from.y, geometry.to.y, geometry.c1.y, geometry.c2.y];
  const minX = Math.min(...xs);
  const minY = Math.min(...ys);
  return { x: minX, y: minY, width: Math.max(...xs) - minX, height: Math.max(...ys) - minY };
}

function indexNet(doc: CanvasDoc, net: CanvasNet): IndexedNet | null {
  const bounds = netBounds(doc, net);
  return bounds === null ? null : { id: net.id, bounds };
}

function linkAdjacency(index: SceneIndex, net: CanvasNet): void {
  for (const blockId of [net.from.block, net.to.block]) {
    let set = index.adjacency.get(blockId);
    if (set === undefined) {
      set = new Set<string>();
      index.adjacency.set(blockId, set);
    }
    set.add(net.id);
  }
}

function unlinkAdjacency(index: SceneIndex, net: CanvasNet): void {
  for (const blockId of [net.from.block, net.to.block]) {
    index.adjacency.get(blockId)?.delete(net.id);
  }
}

export function buildSceneIndex(doc: CanvasDoc, scopeId: string | null): SceneIndex {
  const index: SceneIndex = {
    blocks: new Quadtree<IndexedBlock>(rootBounds(doc, scopeId)),
    nets: new Quadtree<IndexedNet>(rootBounds(doc, scopeId)),
    adjacency: new Map<string, Set<string>>(),
  };
  for (const block of Object.values(doc.blocks)) {
    if (block.parent_id === scopeId) {
      index.blocks.insert({ id: block.id, bounds: blockBounds(block) });
    }
  }
  for (const net of Object.values(doc.nets)) {
    if (net.scope_id !== scopeId) {
      continue;
    }
    const entry = indexNet(doc, net);
    if (entry !== null) {
      index.nets.insert(entry);
      linkAdjacency(index, net);
    }
  }
  return index;
}

function refreshBlock(index: SceneIndex, doc: CanvasDoc, blockId: string, scopeId: string | null): void {
  const block = doc.blocks[blockId];
  if (block === undefined || block.parent_id !== scopeId) {
    index.blocks.remove(blockId);
  } else {
    index.blocks.update({ id: blockId, bounds: blockBounds(block) });
  }
  const netIds = index.adjacency.get(blockId);
  if (netIds === undefined) {
    return;
  }
  for (const netId of [...netIds]) {
    const net = doc.nets[netId];
    if (net === undefined || net.scope_id !== scopeId) {
      index.nets.remove(netId);
      netIds.delete(netId);
      continue;
    }
    const entry = indexNet(doc, net);
    if (entry === null) {
      index.nets.remove(netId);
    } else {
      index.nets.update(entry);
    }
  }
}

/**
 * 应用编辑后增量同步索引；复杂度与"被改的块 + 与之相连的线"成正比。
 * 调用方必须在 doc 已更新为 next 之后调用。
 */
export function syncSceneIndex(
  index: SceneIndex,
  doc: CanvasDoc,
  ops: readonly Op[],
  scopeId: string | null,
): void {
  const dirtyBlocks = new Set<string>();
  for (const op of ops) {
    switch (op.type) {
      case "add_blocks":
        for (const block of op.blocks) {
          if (block.parent_id === scopeId) {
            index.blocks.insert({ id: block.id, bounds: blockBounds(block) });
          }
        }
        for (const net of op.nets) {
          if (net.scope_id !== scopeId) {
            continue;
          }
          const entry = indexNet(doc, net);
          if (entry !== null) {
            index.nets.insert(entry);
            linkAdjacency(index, net);
          }
        }
        break;
      case "remove_blocks":
        for (const net of op.nets) {
          index.nets.remove(net.id);
          unlinkAdjacency(index, net);
        }
        for (const block of op.blocks) {
          index.blocks.remove(block.id);
          index.adjacency.delete(block.id);
        }
        break;
      case "set_block":
      case "move_blocks":
      case "add_port":
      case "remove_port":
        if (op.type === "move_blocks") {
          for (const move of op.moves) {
            dirtyBlocks.add(move.block_id);
          }
        } else {
          dirtyBlocks.add(op.block_id);
        }
        break;
      case "add_net": {
        if (op.net.scope_id !== scopeId) {
          break;
        }
        const entry = indexNet(doc, op.net);
        if (entry !== null) {
          index.nets.insert(entry);
          linkAdjacency(index, op.net);
        }
        break;
      }
      case "remove_net":
        index.nets.remove(op.net.id);
        unlinkAdjacency(index, op.net);
        break;
    }
  }
  for (const blockId of dirtyBlocks) {
    refreshBlock(index, doc, blockId, scopeId);
  }
}

export function rectFromPoints(a: { x: number; y: number }, b: { x: number; y: number }): Rect {
  return {
    x: Math.min(a.x, b.x),
    y: Math.min(a.y, b.y),
    width: Math.abs(a.x - b.x),
    height: Math.abs(a.y - b.y),
  };
}
