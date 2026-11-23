/**
 * 规范化文档的构造、查询、迁移与严格解析。
 *
 * 这里只操作纯数据：没有 React、没有画布、没有网络。
 * 旧 schema:1（嵌套 modules[]/nets[]）由此转换为 schema:2（按 id 索引），
 * 转换是只读的——原 localStorage 键不会被改写或删除。
 */
import {
  createModule,
  MAX_NAME_CHARS,
  MAX_PORTS_PER_MODULE,
  parseDesign,
  type DesignGraph,
  type ModuleKind,
  type PortDirection,
} from "../rtlDesign";
import type {
  CanvasBlock,
  CanvasDoc,
  CanvasNet,
  CanvasPort,
  Point,
  Rect,
} from "./types";

export const DOC_SCHEMA_VERSION = 2 as const;
export const MAX_BLOCKS = 10_000;
export const MAX_NETS = 20_000;
export const MAX_PORTS_PER_BLOCK = MAX_PORTS_PER_MODULE;
export const MAX_SCOPE_DEPTH = 8;
export const BLOCK_WIDTH = 190;
export const PORT_ROW_START = 42;
export const PORT_ROW_HEIGHT = 20;
export const GRID_STEP = 20;

const BLOCK_ID = /^m(\d+)$/;
const NET_ID = /^n(\d+)$/;
const PORT_ID = /^p(\d+)$/;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function numericId(pattern: RegExp, id: string): number {
  const match = pattern.exec(id);
  return match === null ? 0 : Number(match[1]);
}

export function blockHeight(block: Pick<CanvasBlock, "ports">): number {
  return Math.max(64, 48 + block.ports.length * PORT_ROW_HEIGHT);
}

export function portPosition(block: CanvasBlock, portId: string): Point | null {
  const index = block.ports.findIndex((port) => port.id === portId);
  if (index < 0) {
    return null;
  }
  const port = block.ports[index];
  if (port === undefined) {
    return null;
  }
  return {
    x: port.direction === "output" ? block.x + BLOCK_WIDTH : block.x,
    y: block.y + PORT_ROW_START + index * PORT_ROW_HEIGHT,
  };
}

export function blockBounds(block: CanvasBlock): Rect {
  return { x: block.x, y: block.y, width: BLOCK_WIDTH, height: blockHeight(block) };
}

export function findBlock(doc: CanvasDoc, blockId: string): CanvasBlock | null {
  return doc.blocks[blockId] ?? null;
}

export function findNet(doc: CanvasDoc, netId: string): CanvasNet | null {
  return doc.nets[netId] ?? null;
}

export function findPort(block: CanvasBlock, portId: string): CanvasPort | null {
  return block.ports.find((port) => port.id === portId) ?? null;
}

function orderedIds(order: readonly string[], table: Record<string, unknown>): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const id of order) {
    if (table[id] !== undefined && !seen.has(id)) {
      seen.add(id);
      result.push(id);
    }
  }
  for (const id of Object.keys(table)) {
    if (!seen.has(id)) {
      seen.add(id);
      result.push(id);
    }
  }
  return result;
}

/** 当前 scope 的块，按确定的绘制顺序返回。 */
export function listBlocks(doc: CanvasDoc, scopeId: string | null): CanvasBlock[] {
  const result: CanvasBlock[] = [];
  for (const id of orderedIds(doc.block_order, doc.blocks)) {
    const block = doc.blocks[id];
    if (block !== undefined && block.parent_id === scopeId) {
      result.push(block);
    }
  }
  return result;
}

export function listNets(doc: CanvasDoc, scopeId: string | null): CanvasNet[] {
  const result: CanvasNet[] = [];
  for (const id of orderedIds(doc.net_order, doc.nets)) {
    const net = doc.nets[id];
    if (net !== undefined && net.scope_id === scopeId) {
      result.push(net);
    }
  }
  return result;
}

export function childrenOf(doc: CanvasDoc, blockId: string): CanvasBlock[] {
  return listBlocks(doc, blockId);
}

export function hasChildren(doc: CanvasDoc, blockId: string): boolean {
  for (const id of Object.keys(doc.blocks)) {
    const block = doc.blocks[id];
    if (block !== undefined && block.parent_id === blockId) {
      return true;
    }
  }
  return false;
}

/** 祖先链（根在前，直接父在最后）；用于面包屑与深度限制。 */
export function ancestorPath(doc: CanvasDoc, scopeId: string | null): CanvasBlock[] {
  const path: CanvasBlock[] = [];
  let current = scopeId;
  const guard = new Set<string>();
  while (current !== null && !guard.has(current)) {
    guard.add(current);
    const block = doc.blocks[current];
    if (block === undefined) {
      break;
    }
    path.unshift(block);
    current = block.parent_id;
  }
  return path;
}

export function blockDepth(doc: CanvasDoc, blockId: string): number {
  return ancestorPath(doc, blockId).length;
}

/** 某块是否属于这个 scope；owner 自己（边界引脚）也算。 */
export function isInScope(doc: CanvasDoc, scopeId: string | null, blockId: string): boolean {
  if (blockId === scopeId) {
    return true;
  }
  const block = doc.blocks[blockId];
  return block !== undefined && block.parent_id === scopeId;
}

export function emptyDoc(design: string): CanvasDoc {
  return {
    schema: DOC_SCHEMA_VERSION,
    design,
    blocks: {},
    nets: {},
    block_order: [],
    net_order: [],
    cursor: { block: 0, net: 0 },
  };
}

export function loadDesignGraph(value: unknown, design: string): DesignGraph | null {
  const parsed = parseDesign(value);
  return parsed !== null && parsed.design === design ? parsed : null;
}

/** schema:1 → schema:2。所有既有块都落在根图，id 原样保留。 */
export function docFromLegacy(graph: DesignGraph): CanvasDoc {
  const blocks: Record<string, CanvasBlock> = {};
  const nets: Record<string, CanvasNet> = {};
  const blockOrder: string[] = [];
  let blockCursor = 0;
  let netCursor = 0;
  for (const module of graph.modules) {
    if (blocks[module.id] !== undefined) {
      continue;
    }
    blocks[module.id] = {
      id: module.id,
      parent_id: null,
      name: module.name,
      kind: module.kind,
      x: module.x,
      y: module.y,
      width: module.width,
      ...(module.depth === undefined ? {} : { depth: module.depth }),
      ...(module.io_direction === undefined ? {} : { io_direction: module.io_direction }),
      ...(module.note === undefined ? {} : { note: module.note }),
      ports: module.ports.map((port) => ({ ...port })),
      collapsed: false,
    };
    blockOrder.push(module.id);
    blockCursor = Math.max(blockCursor, numericId(BLOCK_ID, module.id));
  }
  const netOrder: string[] = [];
  for (const net of graph.nets) {
    if (nets[net.id] !== undefined) {
      continue;
    }
    nets[net.id] = {
      id: net.id,
      scope_id: null,
      from: { block: net.from_module, port: net.from_port },
      to: { block: net.to_module, port: net.to_port },
    };
    netOrder.push(net.id);
    netCursor = Math.max(netCursor, numericId(NET_ID, net.id));
  }
  return {
    schema: DOC_SCHEMA_VERSION,
    design: graph.design,
    blocks,
    nets,
    block_order: blockOrder,
    net_order: netOrder,
    cursor: { block: blockCursor, net: netCursor },
  };
}

/**
 * 当前 scope 投影成 schema:1，供既有 AI 建议接口使用。
 *
 * 请求格式不变：modules/nets 仍是原来的字段。跨层边界线（端点落在 owner 块上）
 * 无法用 schema:1 表达，会被略去——这里不发明连接，也不把边界引脚伪装成块。
 */
export function scopeToLegacy(doc: CanvasDoc, scopeId: string | null): DesignGraph {
  const inScope = new Set(listBlocks(doc, scopeId).map((block) => block.id));
  return {
    schema: 1,
    design: doc.design,
    modules: listBlocks(doc, scopeId).map((block) => ({
      id: block.id,
      name: block.name,
      kind: block.kind,
      x: block.x,
      y: block.y,
      width: block.width,
      ...(block.depth === undefined ? {} : { depth: block.depth }),
      ...(block.io_direction === undefined ? {} : { io_direction: block.io_direction }),
      ...(block.note === undefined ? {} : { note: block.note }),
      ports: block.ports.map((port) => ({ ...port })),
    })),
    nets: listNets(doc, scopeId)
      .filter((net) => inScope.has(net.from.block) && inScope.has(net.to.block))
      .map((net) => ({
        id: net.id,
        from_module: net.from.block,
        from_port: net.from.port,
        to_module: net.to.block,
        to_port: net.to.port,
      })),
  };
}

export function docBounds(doc: CanvasDoc, scopeId: string | null): Rect {
  const blocks = listBlocks(doc, scopeId);
  if (blocks.length === 0) {
    return { x: 0, y: 0, width: 1200, height: 800 };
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

export function nextBlockId(doc: CanvasDoc): string {
  return `m${doc.cursor.block + 1}`;
}

export function nextNetId(doc: CanvasDoc): string {
  return `n${doc.cursor.net + 1}`;
}

export function nextPortId(block: Pick<CanvasBlock, "ports">): string {
  let max = 0;
  for (const port of block.ports) {
    max = Math.max(max, numericId(PORT_ID, port.id));
  }
  return `p${max + 1}`;
}

/** 同 scope 内不重名；不做跨层比较（子图可以复用父图的名字）。 */
export function uniqueBlockName(doc: CanvasDoc, scopeId: string | null, base: string): string {
  const used = new Set(listBlocks(doc, scopeId).map((block) => block.name.toLowerCase()));
  let candidate = base.slice(0, MAX_NAME_CHARS);
  let index = 1;
  while (used.has(candidate.toLowerCase())) {
    index += 1;
    const suffix = `_${index}`;
    candidate = `${base.slice(0, MAX_NAME_CHARS - suffix.length)}${suffix}`;
  }
  return candidate;
}

export interface NewBlockOptions {
  width?: number;
  depth?: number;
  ioDirection?: PortDirection;
  note?: string;
  id?: string;
  name?: string;
}

/** 用既有 createModule 生成端口模板，再套上 v2 的层级字段。 */
export function newBlock(
  kind: ModuleKind,
  name: string,
  at: Point,
  options: NewBlockOptions = {},
): CanvasBlock {
  const module = createModule(kind, name, at, {
    ...(options.id === undefined ? {} : { id: options.id }),
    ...(options.width === undefined ? {} : { width: options.width }),
    ...(options.depth === undefined ? {} : { depth: options.depth }),
    ...(options.ioDirection === undefined ? {} : { ioDirection: options.ioDirection }),
    ...(options.note === undefined ? {} : { note: options.note }),
  });
  return {
    ...module,
    parent_id: null,
    ports: module.ports.map((port) => ({ ...port })),
    collapsed: false,
  };
}

export function cloneBlock(block: CanvasBlock): CanvasBlock {
  return {
    ...block,
    ports: block.ports.map((port) => ({ ...port })),
  };
}

export function cloneNet(net: CanvasNet): CanvasNet {
  return { ...net, from: { ...net.from }, to: { ...net.to } };
}

// ------------------------------------------------------------------ 严格解析

function readPort(value: unknown): CanvasPort | null {
  if (!isRecord(value)) {
    return null;
  }
  const id = value["id"];
  const name = value["name"];
  const direction = value["direction"];
  const width = value["width"];
  if (
    typeof id !== "string"
    || typeof name !== "string"
    || (direction !== "input" && direction !== "output")
    || typeof width !== "number"
    || !Number.isFinite(width)
  ) {
    return null;
  }
  return { id, name, direction, width: Math.max(1, Math.trunc(width)) };
}

function readBlock(value: unknown, key: string): CanvasBlock | null {
  if (!isRecord(value)) {
    return null;
  }
  const id = value["id"];
  const name = value["name"];
  const kind = value["kind"];
  const x = value["x"];
  const y = value["y"];
  const width = value["width"];
  const parentId = value["parent_id"];
  const portsRaw = value["ports"];
  if (
    id !== key
    || typeof name !== "string"
    || typeof kind !== "string"
    || typeof x !== "number"
    || typeof y !== "number"
    || typeof width !== "number"
    || !Number.isFinite(x)
    || !Number.isFinite(y)
    || !Number.isFinite(width)
    || (parentId !== null && typeof parentId !== "string")
    || !Array.isArray(portsRaw)
    || portsRaw.length > MAX_PORTS_PER_BLOCK
  ) {
    return null;
  }
  const ports: CanvasPort[] = [];
  for (const raw of portsRaw) {
    const port = readPort(raw);
    if (port === null) {
      return null;
    }
    ports.push(port);
  }
  const block: CanvasBlock = {
    id,
    parent_id: parentId,
    name,
    kind: kind as ModuleKind,
    x: Math.max(0, Math.round(x)),
    y: Math.max(0, Math.round(y)),
    width: Math.max(1, Math.trunc(width)),
    ports,
    collapsed: value["collapsed"] === true,
  };
  const depth = value["depth"];
  if (typeof depth === "number" && Number.isFinite(depth)) {
    block.depth = Math.max(1, Math.trunc(depth));
  }
  const ioDirection = value["io_direction"];
  if (ioDirection === "input" || ioDirection === "output") {
    block.io_direction = ioDirection;
  }
  const note = value["note"];
  if (typeof note === "string") {
    block.note = note.slice(0, 200);
  }
  const gate = value["gate"];
  if (gate === "and" || gate === "or" || gate === "not" || gate === "xor" || gate === "nand" || gate === "nor") {
    block.gate = gate;
  }
  return block;
}

function readNet(value: unknown, key: string): CanvasNet | null {
  if (!isRecord(value)) {
    return null;
  }
  if (value["id"] !== key) {
    return null;
  }
  const scopeId = value["scope_id"];
  const from = value["from"];
  const to = value["to"];
  if ((scopeId !== null && typeof scopeId !== "string") || !isRecord(from) || !isRecord(to)) {
    return null;
  }
  if (typeof from["block"] !== "string" || typeof from["port"] !== "string") {
    return null;
  }
  if (typeof to["block"] !== "string" || typeof to["port"] !== "string") {
    return null;
  }
  return {
    id: key,
    scope_id: scopeId,
    from: { block: from["block"], port: from["port"] },
    to: { block: to["block"], port: to["port"] },
  };
}

/**
 * 只接受本版本 schema 的完整文档；任何形状不对都整张拒绝，不做部分修复。
 * 层级引用必须能回到根，且不能成环；深度受 MAX_SCOPE_DEPTH 限制。
 */
export function parseDoc(value: unknown): CanvasDoc | null {
  if (!isRecord(value) || value["schema"] !== DOC_SCHEMA_VERSION) {
    return null;
  }
  const design = value["design"];
  const blocksRaw = value["blocks"];
  const netsRaw = value["nets"];
  const cursorRaw = value["cursor"];
  if (typeof design !== "string" || !isRecord(blocksRaw) || !isRecord(netsRaw)) {
    return null;
  }
  const blockKeys = Object.keys(blocksRaw);
  const netKeys = Object.keys(netsRaw);
  if (blockKeys.length > MAX_BLOCKS || netKeys.length > MAX_NETS) {
    return null;
  }
  const blocks: Record<string, CanvasBlock> = {};
  for (const key of blockKeys) {
    const block = readBlock(blocksRaw[key], key);
    if (block === null) {
      return null;
    }
    blocks[key] = block;
  }
  for (const block of Object.values(blocks)) {
    let current: string | null = block.parent_id;
    const guard = new Set<string>([block.id]);
    let depth = 0;
    while (current !== null) {
      if (guard.has(current)) {
        return null;
      }
      guard.add(current);
      const parent: CanvasBlock | undefined = blocks[current];
      if (parent === undefined || parent.kind === "io") {
        return null;
      }
      depth += 1;
      if (depth > MAX_SCOPE_DEPTH) {
        return null;
      }
      current = parent.parent_id;
    }
  }
  const nets: Record<string, CanvasNet> = {};
  for (const key of netKeys) {
    const net = readNet(netsRaw[key], key);
    if (net === null) {
      return null;
    }
    if (net.scope_id !== null && blocks[net.scope_id] === undefined) {
      return null;
    }
    nets[key] = net;
  }
  let blockCursor = 0;
  let netCursor = 0;
  if (isRecord(cursorRaw)) {
    const blockValue = cursorRaw["block"];
    const netValue = cursorRaw["net"];
    if (typeof blockValue === "number" && Number.isFinite(blockValue)) {
      blockCursor = Math.max(0, Math.trunc(blockValue));
    }
    if (typeof netValue === "number" && Number.isFinite(netValue)) {
      netCursor = Math.max(0, Math.trunc(netValue));
    }
  }
  for (const id of blockKeys) {
    blockCursor = Math.max(blockCursor, numericId(BLOCK_ID, id));
  }
  for (const id of netKeys) {
    netCursor = Math.max(netCursor, numericId(NET_ID, id));
  }
  const orderRaw = value["block_order"];
  const netOrderRaw = value["net_order"];
  const blockOrder = orderedIds(Array.isArray(orderRaw) ? orderRaw.filter((id): id is string => typeof id === "string") : [], blocks);
  const netOrder = orderedIds(Array.isArray(netOrderRaw) ? netOrderRaw.filter((id): id is string => typeof id === "string") : [], nets);
  return {
    schema: DOC_SCHEMA_VERSION,
    design,
    blocks,
    nets,
    block_order: blockOrder,
    net_order: netOrder,
    cursor: { block: blockCursor, net: netCursor },
  };
}

/** 导出给用户/后端用的紧凑 JSON：只包含画布事实，不含任何运行证据。 */
export function exportDoc(doc: CanvasDoc): string {
  return JSON.stringify(doc, null, 2);
}

/** 迁移失败时的提示里要带原数据规模，但不泄露任何本机路径。 */
export function describeRawDraft(value: unknown): string {
  if (!isRecord(value)) {
    return "unknown shape";
  }
  const modules = Array.isArray(value["modules"]) ? value["modules"].length : 0;
  const nets = Array.isArray(value["nets"]) ? value["nets"].length : 0;
  const schema = typeof value["schema"] === "number" ? value["schema"] : "?";
  return `schema ${String(schema)}, ${modules} blocks, ${nets} nets`;
}
