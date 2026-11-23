/**
 * 编辑操作 = 补丁（Op 列表），不是新快照。
 *
 * 每个 Op 都是自逆的：`invertOp` 只交换前后值或增删方向，所以撤销栈里
 * 每条记录只存"改了什么"，不存整张图。删除块/端口会把级联删掉的连线
 * 一并放进同一个 Op，撤销时一次性恢复。
 */
import {
  MAX_NAME_CHARS,
  MAX_WIDTH_BITS,
  MAX_DEPTH,
  clampWidth,
  type ModuleKind,
} from "../rtlDesign";
import {
  MAX_BLOCKS,
  MAX_NETS,
  MAX_PORTS_PER_BLOCK,
  cloneBlock,
  cloneNet,
  findBlock,
  findPort,
  isInScope,
  newBlock,
  nextNetId,
  nextPortId,
  uniqueBlockName,
} from "./doc";
import type {
  CanvasBlock,
  CanvasDoc,
  CanvasNet,
  CanvasPort,
  Clipboard,
  Point,
  PortRef,
} from "./types";

export type BlockPatch = Partial<
  Pick<CanvasBlock, "name" | "width" | "depth" | "note" | "collapsed" | "parent_id">
>;

export type Op =
  | { type: "add_blocks"; blocks: CanvasBlock[]; nets: CanvasNet[] }
  | { type: "remove_blocks"; blocks: CanvasBlock[]; nets: CanvasNet[] }
  | { type: "set_block"; block_id: string; before: BlockPatch; after: BlockPatch }
  | { type: "move_blocks"; moves: Array<{ block_id: string; before: Point; after: Point }> }
  | { type: "add_net"; net: CanvasNet }
  | { type: "remove_net"; net: CanvasNet }
  | { type: "add_port"; block_id: string; port: CanvasPort; nets: CanvasNet[] }
  | { type: "remove_port"; block_id: string; port: CanvasPort; nets: CanvasNet[] };

export function invertOp(op: Op): Op {
  switch (op.type) {
    case "add_blocks":
      return { type: "remove_blocks", blocks: op.blocks, nets: op.nets };
    case "remove_blocks":
      return { type: "add_blocks", blocks: op.blocks, nets: op.nets };
    case "set_block":
      return { type: "set_block", block_id: op.block_id, before: op.after, after: op.before };
    case "move_blocks":
      return {
        type: "move_blocks",
        moves: op.moves.map((move) => ({
          block_id: move.block_id,
          before: move.after,
          after: move.before,
        })),
      };
    case "add_net":
      return { type: "remove_net", net: op.net };
    case "remove_net":
      return { type: "add_net", net: op.net };
    case "add_port":
      return { type: "remove_port", block_id: op.block_id, port: op.port, nets: op.nets };
    case "remove_port":
      return { type: "add_port", block_id: op.block_id, port: op.port, nets: op.nets };
  }
}

/** 逆补丁 = 逆序 + 逐个取反；撤销时按这个顺序正向应用。 */
export function invertOps(ops: readonly Op[]): Op[] {
  return [...ops].reverse().map(invertOp);
}

function bumpCursor(doc: CanvasDoc, blockId: string, netId: string): void {
  const blockMatch = /^m(\d+)$/.exec(blockId);
  if (blockMatch !== null) {
    doc.cursor.block = Math.max(doc.cursor.block, Number(blockMatch[1]));
  }
  const netMatch = /^n(\d+)$/.exec(netId);
  if (netMatch !== null) {
    doc.cursor.net = Math.max(doc.cursor.net, Number(netMatch[1]));
  }
}

function insertBlock(doc: CanvasDoc, block: CanvasBlock): void {
  if (doc.blocks[block.id] !== undefined) {
    return;
  }
  doc.blocks[block.id] = cloneBlock(block);
  doc.block_order.push(block.id);
  bumpCursor(doc, block.id, "");
}

function insertNet(doc: CanvasDoc, net: CanvasNet): void {
  if (doc.nets[net.id] !== undefined) {
    return;
  }
  doc.nets[net.id] = cloneNet(net);
  doc.net_order.push(net.id);
  bumpCursor(doc, "", net.id);
}

function dropNet(doc: CanvasDoc, netId: string): void {
  if (doc.nets[netId] === undefined) {
    return;
  }
  delete doc.nets[netId];
  doc.net_order = doc.net_order.filter((id) => id !== netId);
}

function dropBlock(doc: CanvasDoc, blockId: string): void {
  if (doc.blocks[blockId] === undefined) {
    return;
  }
  delete doc.blocks[blockId];
  doc.block_order = doc.block_order.filter((id) => id !== blockId);
  for (const netId of [...doc.net_order]) {
    const net = doc.nets[netId];
    if (net !== undefined && (net.from.block === blockId || net.to.block === blockId)) {
      dropNet(doc, netId);
    }
  }
}

function applyOp(doc: CanvasDoc, op: Op): void {
  switch (op.type) {
    case "add_blocks":
      for (const block of op.blocks) {
        insertBlock(doc, block);
      }
      for (const net of op.nets) {
        insertNet(doc, net);
      }
      return;
    case "remove_blocks":
      for (const net of op.nets) {
        dropNet(doc, net.id);
      }
      for (const block of op.blocks) {
        dropBlock(doc, block.id);
      }
      return;
    case "set_block": {
      const block = doc.blocks[op.block_id];
      if (block === undefined) {
        return;
      }
      doc.blocks[op.block_id] = { ...block, ...op.after };
      return;
    }
    case "move_blocks":
      for (const move of op.moves) {
        const block = doc.blocks[move.block_id];
        if (block !== undefined) {
          doc.blocks[move.block_id] = { ...block, x: move.after.x, y: move.after.y };
        }
      }
      return;
    case "add_net":
      insertNet(doc, op.net);
      return;
    case "remove_net":
      dropNet(doc, op.net.id);
      return;
    case "add_port": {
      const block = doc.blocks[op.block_id];
      if (block === undefined || block.ports.length >= MAX_PORTS_PER_BLOCK) {
        return;
      }
      if (block.ports.some((port) => port.id === op.port.id)) {
        return;
      }
      doc.blocks[op.block_id] = { ...block, ports: [...block.ports, { ...op.port }] };
      for (const net of op.nets) {
        insertNet(doc, net);
      }
      return;
    }
    case "remove_port": {
      const block = doc.blocks[op.block_id];
      if (block === undefined) {
        return;
      }
      for (const net of op.nets) {
        dropNet(doc, net.id);
      }
      for (const netId of [...doc.net_order]) {
        const net = doc.nets[netId];
        if (
          net !== undefined
          && ((net.from.block === op.block_id && net.from.port === op.port.id)
            || (net.to.block === op.block_id && net.to.port === op.port.id))
        ) {
          dropNet(doc, netId);
        }
      }
      doc.blocks[op.block_id] = {
        ...block,
        ports: block.ports.filter((port) => port.id !== op.port.id),
      };
      return;
    }
  }
}

/** 只复制被 Op 触及的结构（浅拷贝 map + 被改的块），未触及的对象保持引用不变。 */
export function applyOps(doc: CanvasDoc, ops: readonly Op[]): CanvasDoc {
  if (ops.length === 0) {
    return doc;
  }
  const next: CanvasDoc = {
    ...doc,
    blocks: { ...doc.blocks },
    nets: { ...doc.nets },
    block_order: [...doc.block_order],
    net_order: [...doc.net_order],
    cursor: { ...doc.cursor },
  };
  for (const op of ops) {
    applyOp(next, op);
  }
  return next;
}

// ------------------------------------------------------------------ 编辑构造

export interface AddBlockResult {
  ops: Op[];
  block: CanvasBlock | null;
  error: string | null;
}

export function addBlockOps(
  doc: CanvasDoc,
  scopeId: string | null,
  kind: ModuleKind,
  at: Point,
  options: { name?: string; width?: number; depth?: number; ioDirection?: "input" | "output" } = {},
): AddBlockResult {
  if (Object.keys(doc.blocks).length >= MAX_BLOCKS) {
    return { ops: [], block: null, error: `A diagram holds at most ${MAX_BLOCKS} blocks.` };
  }
  if (scopeId !== null) {
    const owner = doc.blocks[scopeId];
    if (owner === undefined) {
      return { ops: [], block: null, error: "This subgraph no longer exists." };
    }
  }
  const base = options.name ?? (kind === "io" ? (options.ioDirection === "output" ? "out" : "in") : kind);
  const name = uniqueBlockName(doc, scopeId, base);
  const block = newBlock(kind, name, at, {
    id: `m${doc.cursor.block + 1}`,
    ...(options.width === undefined ? {} : { width: options.width }),
    ...(options.depth === undefined ? {} : { depth: options.depth }),
    ...(options.ioDirection === undefined ? {} : { ioDirection: options.ioDirection }),
  });
  const scoped: CanvasBlock = { ...block, parent_id: scopeId };
  return { ops: [{ type: "add_blocks", blocks: [scoped], nets: [] }], block: scoped, error: null };
}

export function deleteBlocksOps(doc: CanvasDoc, blockIds: readonly string[]): Op[] {
  const ids = new Set(blockIds);
  const blocks: CanvasBlock[] = [];
  for (const id of ids) {
    const block = doc.blocks[id];
    if (block !== undefined) {
      blocks.push(cloneBlock(block));
    }
  }
  if (blocks.length === 0) {
    return [];
  }
  const nets: CanvasNet[] = [];
  for (const netId of doc.net_order) {
    const net = doc.nets[netId];
    if (net !== undefined && (ids.has(net.from.block) || ids.has(net.to.block))) {
      nets.push(cloneNet(net));
    }
  }
  return [{ type: "remove_blocks", blocks, nets }];
}

export function moveBlocksOps(
  doc: CanvasDoc,
  moves: ReadonlyArray<{ block_id: string; x: number; y: number }>,
): Op[] {
  const changes: Array<{ block_id: string; before: Point; after: Point }> = [];
  for (const move of moves) {
    const block = doc.blocks[move.block_id];
    if (block === undefined) {
      continue;
    }
    const x = Math.max(0, Math.round(move.x));
    const y = Math.max(0, Math.round(move.y));
    if (x === block.x && y === block.y) {
      continue;
    }
    changes.push({ block_id: move.block_id, before: { x: block.x, y: block.y }, after: { x, y } });
  }
  return changes.length === 0 ? [] : [{ type: "move_blocks", moves: changes }];
}

function normalizePatch(patch: BlockPatch): BlockPatch {
  const clean: BlockPatch = {};
  if (patch.name !== undefined) {
    clean.name = patch.name.slice(0, MAX_NAME_CHARS);
  }
  if (patch.width !== undefined) {
    clean.width = Math.min(MAX_WIDTH_BITS, clampWidth(patch.width));
  }
  if (patch.depth !== undefined) {
    clean.depth = Math.min(MAX_DEPTH, Math.max(1, Math.trunc(patch.depth)));
  }
  if (patch.note !== undefined) {
    clean.note = patch.note.slice(0, 200);
  }
  if (patch.collapsed !== undefined) {
    clean.collapsed = patch.collapsed;
  }
  if (patch.parent_id !== undefined) {
    clean.parent_id = patch.parent_id;
  }
  return clean;
}

/** 只把真正变化的字段放进补丁；输入框连续输入由 history 的 coalesceKey 合并。 */
export function patchBlockOps(doc: CanvasDoc, blockId: string, patch: BlockPatch): Op[] {
  const block = doc.blocks[blockId];
  if (block === undefined) {
    return [];
  }
  const normalized = normalizePatch(patch);
  const before: BlockPatch = {};
  const after: BlockPatch = {};
  for (const key of Object.keys(normalized) as Array<keyof BlockPatch>) {
    const nextValue = normalized[key];
    if (nextValue === undefined) {
      continue;
    }
    const currentValue = block[key];
    if (currentValue !== nextValue) {
      (before as Record<string, unknown>)[key] = currentValue;
      (after as Record<string, unknown>)[key] = nextValue;
    }
  }
  if (Object.keys(after).length === 0) {
    return [];
  }
  return [{ type: "set_block", block_id: blockId, before, after }];
}

export function addPortOps(
  doc: CanvasDoc,
  blockId: string,
  port: { name: string; direction: "input" | "output"; width: number },
): { ops: Op[]; error: string | null } {
  const block = doc.blocks[blockId];
  if (block === undefined) {
    return { ops: [], error: "That block no longer exists." };
  }
  if (block.ports.length >= MAX_PORTS_PER_BLOCK) {
    return { ops: [], error: `A block holds at most ${MAX_PORTS_PER_BLOCK} ports.` };
  }
  const name = port.name.trim().slice(0, MAX_NAME_CHARS);
  if (name === "") {
    return { ops: [], error: "A port needs a name." };
  }
  const created: CanvasPort = {
    id: nextPortId(block),
    name,
    direction: port.direction,
    width: clampWidth(port.width),
  };
  return {
    ops: [{ type: "add_port", block_id: blockId, port: created, nets: [] }],
    error: null,
  };
}

export function removePortOps(doc: CanvasDoc, blockId: string, portId: string): Op[] {
  const block = doc.blocks[blockId];
  if (block === undefined) {
    return [];
  }
  const port = findPort(block, portId);
  if (port === null) {
    return [];
  }
  const nets: CanvasNet[] = [];
  for (const netId of doc.net_order) {
    const net = doc.nets[netId];
    if (
      net !== undefined
      && ((net.from.block === blockId && net.from.port === portId)
        || (net.to.block === blockId && net.to.port === portId))
    ) {
      nets.push(cloneNet(net));
    }
  }
  return [{ type: "remove_port", block_id: blockId, port, nets }];
}

export function toggleCollapsedOps(doc: CanvasDoc, blockId: string): Op[] {
  const block = doc.blocks[blockId];
  if (block === undefined) {
    return [];
  }
  return patchBlockOps(doc, blockId, { collapsed: !block.collapsed });
}

export function deleteNetOps(doc: CanvasDoc, netId: string): Op[] {
  const net = doc.nets[netId];
  return net === undefined ? [] : [{ type: "remove_net", net: cloneNet(net) }];
}

// -------------------------------------------------------------------- 连线

export interface ConnectionCheck {
  ok: boolean;
  /** 归一化后的 output → input 端点；ok 为 false 时可能是尽力而为的结果。 */
  from: PortRef | null;
  to: PortRef | null;
  reason: string | null;
  widthMismatch: boolean;
}

/** 悬停高亮与落笔共用同一套判定，避免"能高亮却连不上"。 */
export function connectionCheck(
  doc: CanvasDoc,
  scopeId: string | null,
  a: PortRef,
  b: PortRef,
): ConnectionCheck {
  const blockA = findBlock(doc, a.block);
  const blockB = findBlock(doc, b.block);
  if (blockA === null || blockB === null) {
    return { ok: false, from: null, to: null, reason: "That block no longer exists.", widthMismatch: false };
  }
  if (blockA.id === blockB.id) {
    return { ok: false, from: null, to: null, reason: "A net must connect two different blocks.", widthMismatch: false };
  }
  const portA = findPort(blockA, a.port);
  const portB = findPort(blockB, b.port);
  if (portA === null || portB === null) {
    return { ok: false, from: null, to: null, reason: "That port no longer exists.", widthMismatch: false };
  }
  if (portA.direction === portB.direction) {
    return {
      ok: false,
      from: null,
      to: null,
      reason: "Connect an output port to an input port.",
      widthMismatch: false,
    };
  }
  const from = portA.direction === "output" ? a : b;
  const to = portA.direction === "output" ? b : a;
  const outPort = portA.direction === "output" ? portA : portB;
  const inPort = portA.direction === "output" ? portB : portA;
  if (!isInScope(doc, scopeId, from.block) || !isInScope(doc, scopeId, to.block)) {
    return { ok: false, from, to, reason: "Both ports must live in the diagram you are editing.", widthMismatch: false };
  }
  if (Object.keys(doc.nets).length >= MAX_NETS) {
    return { ok: false, from, to, reason: `A diagram holds at most ${MAX_NETS} nets.`, widthMismatch: false };
  }
  for (const net of Object.values(doc.nets)) {
    if (
      net.from.block === from.block
      && net.from.port === from.port
      && net.to.block === to.block
      && net.to.port === to.port
    ) {
      return { ok: false, from, to, reason: "That connection already exists.", widthMismatch: false };
    }
  }
  return { ok: true, from, to, reason: null, widthMismatch: outPort.width !== inPort.width };
}

export function connectOps(
  doc: CanvasDoc,
  scopeId: string | null,
  a: PortRef,
  b: PortRef,
): { ops: Op[]; net: CanvasNet | null; error: string | null; widthMismatch: boolean } {
  const check = connectionCheck(doc, scopeId, a, b);
  if (!check.ok || check.from === null || check.to === null) {
    return { ops: [], net: null, error: check.reason, widthMismatch: false };
  }
  const net: CanvasNet = {
    id: nextNetId(doc),
    scope_id: scopeId,
    from: { ...check.from },
    to: { ...check.to },
  };
  return {
    ops: [{ type: "add_net", net }],
    net,
    error: null,
    widthMismatch: check.widthMismatch,
  };
}

// ---------------------------------------------------------------- 复制/粘贴

export function copyBlocks(doc: CanvasDoc, blockIds: readonly string[]): Clipboard {
  const ids = new Set(blockIds);
  const blocks: CanvasBlock[] = [];
  for (const id of ids) {
    const block = doc.blocks[id];
    if (block !== undefined) {
      blocks.push(cloneBlock(block));
    }
  }
  const nets: CanvasNet[] = [];
  for (const netId of doc.net_order) {
    const net = doc.nets[netId];
    if (net !== undefined && ids.has(net.from.block) && ids.has(net.to.block)) {
      nets.push(cloneNet(net));
    }
  }
  return { blocks, nets };
}

export interface PasteResult {
  ops: Op[];
  blockIds: string[];
  error: string | null;
}

/**
 * 粘贴到指定 scope：块与内部连线都重新分配 id，位置整体偏移。
 * parent_id 若在剪贴板内部则一起重映射，否则落到目标 scope。
 */
export function pasteClipboard(
  doc: CanvasDoc,
  scopeId: string | null,
  clipboard: Clipboard,
  offset: Point = { x: 24, y: 24 },
): PasteResult {
  if (clipboard.blocks.length === 0) {
    return { ops: [], blockIds: [], error: null };
  }
  if (Object.keys(doc.blocks).length + clipboard.blocks.length > MAX_BLOCKS) {
    return { ops: [], blockIds: [], error: `A diagram holds at most ${MAX_BLOCKS} blocks.` };
  }
  // 先给所有块分配新 id，再翻译 parent_id：只有父块也在剪贴板里才保留嵌套。
  const idMap = new Map<string, string>();
  let cursor = doc.cursor.block;
  for (const source of clipboard.blocks) {
    cursor += 1;
    idMap.set(source.id, `m${cursor}`);
  }
  const blocks: CanvasBlock[] = clipboard.blocks.map((source) => {
    const parent = source.parent_id === null ? scopeId : (idMap.get(source.parent_id) ?? scopeId);
    return {
      ...cloneBlock(source),
      id: idMap.get(source.id) as string,
      parent_id: parent,
      x: Math.max(0, Math.round(source.x + offset.x)),
      y: Math.max(0, Math.round(source.y + offset.y)),
      ports: source.ports.map((port) => ({ ...port })),
    };
  });
  const nets: CanvasNet[] = [];
  let netCursor = doc.cursor.net;
  for (const source of clipboard.nets) {
    const fromBlock = idMap.get(source.from.block);
    const toBlock = idMap.get(source.to.block);
    if (fromBlock === undefined || toBlock === undefined) {
      continue;
    }
    netCursor += 1;
    nets.push({
      id: `n${netCursor}`,
      scope_id: scopeId,
      from: { block: fromBlock, port: source.from.port },
      to: { block: toBlock, port: source.to.port },
    });
  }
  return {
    ops: [{ type: "add_blocks", blocks, nets }],
    blockIds: blocks.map((block) => block.id),
    error: null,
  };
}

export function duplicateBlocks(
  doc: CanvasDoc,
  scopeId: string | null,
  blockIds: readonly string[],
): PasteResult {
  return pasteClipboard(doc, scopeId, copyBlocks(doc, blockIds), { x: 24, y: 24 });
}

/** 拖动时把一组块吸附到网格；offset 保持相对位置，不改变间距。 */
export function snapMoves(
  moves: ReadonlyArray<{ block_id: string; x: number; y: number }>,
  step: number,
): Array<{ block_id: string; x: number; y: number }> {
  if (step <= 1) {
    return moves.map((move) => ({ ...move }));
  }
  return moves.map((move) => ({
    block_id: move.block_id,
    x: Math.max(0, Math.round(move.x / step) * step),
    y: Math.max(0, Math.round(move.y / step) * step),
  }));
}

