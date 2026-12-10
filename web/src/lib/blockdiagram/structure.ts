/**
 * IDE v1 结构文档（rtl-structure@1）与前端块图文档（CanvasDoc）的双向转换。
 *
 * 服务端是唯一权威，这里只做三件事：严格读入、可逆回写、提交前预检。
 *
 * 为什么要预检而不是靠服务端 422：前端编辑器的规则比服务端宽松（允许位宽不匹配
 * 建线、允许端点落在 owner 块自身的端口上、对象上限更高、字段上限更低），
 * 不预检的话用户点保存只能看到一句英文错误，而且我们可能已经改动了草稿。
 *
 * 编辑器表达不了的构造（external 块、inout 端口/顶层方向）一律记为 unsupported，
 * 页面据此进入只读模式，绝不静默丢弃后冒称已保存。字段上限差异（note、name、
 * width、每块端口数）不是服务端拒绝，而是「再次编辑会被前端 clamp」，
 * 单独记为 caveats，避免把两种完全不同的风险混成一坨告诉用户。
 */
import { MAX_NAME_CHARS, MAX_PORTS_PER_MODULE, MAX_WIDTH_BITS } from "../rtlDesign";
import type { ModuleKind, PortDirection } from "../rtlDesign";
import type { CanvasBlock, CanvasDoc, CanvasNet, CanvasPort, GateKind } from "./types";

export const STRUCTURE_SCHEMA = "rtl-structure@1" as const;

/** 与 app/design/structure.py 的 Field 约束一一对应，改服务端必须同步这里。 */
export const STRUCTURE_LIMITS = {
  blocks: 2000,
  nets: 5000,
  portsPerBlock: 256,
  nameChars: 128,
  noteChars: 4000,
  widthBits: 4096,
  depth: 65536,
  coordinate: 1_000_000,
  configurationKeys: 64,
  configurationBytes: 8192,
  documentBytes: 8 * 1024 * 1024,
  stableIdChars: 128,
} as const;

/** StableId = ^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$ */
const STABLE_ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
/** 块名与端口名都要求合法 Verilog 标识符。 */
const IDENTIFIER = /^[A-Za-z_][A-Za-z0-9_]*$/;
const DESIGN_ID = /^[0-9a-f]{32}$/;
const CHECKSUM = /^sha256:[0-9a-f]{64}$/;

const GATES: readonly GateKind[] = ["and", "or", "not", "xor", "nand", "nor"];

const STRUCTURE_KINDS = [
  "io",
  "register",
  "mux",
  "fifo",
  "alu",
  "logic",
  "counter",
  "memory",
  "external",
] as const;

export type StructureKind = (typeof STRUCTURE_KINDS)[number];

/** 编辑器目前只能画 input/output 两类端口与顶层方向；inout 走只读路径。 */
export type StructureDirection = "input" | "output" | "inout";

/** 编辑器可绘制的 kind（即 ModuleKind 的取值域）。 */
const EDITABLE_KINDS: readonly ModuleKind[] = [
  "io",
  "register",
  "mux",
  "fifo",
  "alu",
  "logic",
  "counter",
  "memory",
];

export interface StructurePort {
  id: string;
  name: string;
  direction: StructureDirection;
  width: number;
}

export interface StructureExternalSource {
  path: string;
  checksum: string;
  module: string;
}

export interface StructureBlock {
  id: string;
  parent_id: string | null;
  name: string;
  kind: StructureKind;
  x: number;
  y: number;
  width: number;
  depth: number | null;
  io_direction: StructureDirection | null;
  note: string;
  ports: StructurePort[];
  collapsed: boolean;
  gate: GateKind | null;
  configuration: Record<string, unknown>;
  external_source: StructureExternalSource | null;
}

export interface StructureEndpoint {
  block: string;
  port: string;
}

export interface StructureNet {
  id: string;
  scope_id: string | null;
  /** 服务端别名就是 from，这里不做二次改名，避免序列化时漏字段。 */
  from: StructureEndpoint;
  to: StructureEndpoint;
}

export interface StructureCursor {
  block: number;
  net: number;
}

export interface StructureDocument {
  schema: typeof STRUCTURE_SCHEMA;
  design_id: string;
  presence: "present" | "legacy_absent";
  blocks: Record<string, StructureBlock>;
  nets: Record<string, StructureNet>;
  block_order: string[];
  net_order: string[];
  cursor: StructureCursor;
}

/** 编辑器不编辑、但必须原样回写的块级字段，否则往返一次就丢配置。 */
export interface BlockExtras {
  configuration: Record<string, unknown>;
  external_source: StructureExternalSource | null;
}

export interface StructureRead {
  document: StructureDocument;
  /** null 表示这份结构当前不可编辑（见 unsupported）。 */
  doc: CanvasDoc | null;
  extras: Record<string, BlockExtras>;
  /** 阻塞项：任一条非空都必须只读，不能保存。 */
  unsupported: string[];
  /** 非阻塞项：可以编辑保存，但再次编辑该字段会被前端上限截断。 */
  caveats: string[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isInteger(value: unknown, min: number, max: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= max;
}

function isFiniteIn(value: unknown, bound: number): value is number {
  return typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= bound;
}

function isString(value: unknown): value is string {
  return typeof value === "string";
}

function sameStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}

function readDirection(value: unknown): StructureDirection | null {
  return value === "input" || value === "output" || value === "inout" ? value : null;
}

function readEndpoint(value: unknown): StructureEndpoint | null {
  if (!isRecord(value)) {
    return null;
  }
  const block = value["block"];
  const port = value["port"];
  if (!isString(block) || !STABLE_ID.test(block) || !isString(port) || !STABLE_ID.test(port)) {
    return null;
  }
  return { block, port };
}

function readPort(value: unknown): StructurePort | null {
  if (!isRecord(value)) {
    return null;
  }
  const id = value["id"];
  const name = value["name"];
  const direction = readDirection(value["direction"]);
  const width = value["width"];
  if (!isString(id) || !STABLE_ID.test(id)) {
    return null;
  }
  if (!isString(name) || !IDENTIFIER.test(name) || name.length > STRUCTURE_LIMITS.nameChars) {
    return null;
  }
  if (direction === null) {
    return null;
  }
  if (!isInteger(width, 1, STRUCTURE_LIMITS.widthBits)) {
    return null;
  }
  return { id, name, direction, width };
}

function readExternalSource(value: unknown): StructureExternalSource | null {
  if (!isRecord(value)) {
    return null;
  }
  const path = value["path"];
  const checksum = value["checksum"];
  const module = value["module"];
  if (!isString(path) || path.length === 0 || path.length > 240) {
    return null;
  }
  if (!isString(checksum) || !CHECKSUM.test(checksum)) {
    return null;
  }
  if (!isString(module) || !IDENTIFIER.test(module) || module.length > STRUCTURE_LIMITS.nameChars) {
    return null;
  }
  return { path, checksum, module };
}

/** 逐字段校验；任何一项不合格返回 null，由调用方整篇判为不可信而不是局部猜测。 */
function readBlock(value: unknown): StructureBlock | null {
  if (!isRecord(value)) {
    return null;
  }
  const id = value["id"];
  const parentId = value["parent_id"];
  const name = value["name"];
  const kind = value["kind"];
  const portsRaw = value["ports"];
  if (!isString(id) || !STABLE_ID.test(id)) {
    return null;
  }
  if (parentId !== null && !(isString(parentId) && STABLE_ID.test(parentId))) {
    return null;
  }
  if (!isString(name) || !IDENTIFIER.test(name) || name.length > STRUCTURE_LIMITS.nameChars) {
    return null;
  }
  if (!isString(kind) || !(STRUCTURE_KINDS as readonly string[]).includes(kind)) {
    return null;
  }
  const xRaw = value["x"];
  const yRaw = value["y"];
  if (!isFiniteIn(xRaw, STRUCTURE_LIMITS.coordinate) || !isFiniteIn(yRaw, STRUCTURE_LIMITS.coordinate)) {
    return null;
  }
  const widthRaw = value["width"];
  if (!isInteger(widthRaw, 1, STRUCTURE_LIMITS.widthBits)) {
    return null;
  }
  const depth = value["depth"];
  if (depth !== null && !isInteger(depth, 1, STRUCTURE_LIMITS.depth)) {
    return null;
  }
  const ioDirection = value["io_direction"];
  if (ioDirection !== null && readDirection(ioDirection) === null) {
    return null;
  }
  const note = value["note"];
  if (!isString(note) || note.length > STRUCTURE_LIMITS.noteChars) {
    return null;
  }
  if (!Array.isArray(portsRaw) || portsRaw.length > STRUCTURE_LIMITS.portsPerBlock) {
    return null;
  }
  const ports: StructurePort[] = [];
  for (const raw of portsRaw) {
    const port = readPort(raw);
    if (port === null) {
      return null;
    }
    ports.push(port);
  }
  const collapsed = value["collapsed"];
  if (typeof collapsed !== "boolean") {
    return null;
  }
  const gate = value["gate"];
  if (gate !== null && !(isString(gate) && (GATES as readonly string[]).includes(gate))) {
    return null;
  }
  const configuration = value["configuration"];
  if (!isRecord(configuration)) {
    return null;
  }
  const external = value["external_source"];
  if (external === undefined) {
    // 服务端总是显式输出 null；缺字段说明这份数据不是我们写出去的，按不可信处理。
    return null;
  }
  const externalSource = external === null ? null : readExternalSource(external);
  if (external !== null && externalSource === null) {
    return null;
  }
  return {
    id,
    parent_id: parentId ?? null,
    name,
    kind: kind as StructureKind,
    x: xRaw,
    y: yRaw,
    width: widthRaw,
    depth: depth ?? null,
    io_direction: (ioDirection ?? null) as StructureDirection | null,
    note,
    ports,
    collapsed,
    gate: (gate ?? null) as GateKind | null,
    configuration,
    external_source: externalSource,
  };
}

function readNet(value: unknown): StructureNet | null {
  if (!isRecord(value)) {
    return null;
  }
  const id = value["id"];
  if (!isString(id) || !STABLE_ID.test(id)) {
    return null;
  }
  const scopeId = value["scope_id"];
  if (scopeId !== null && !(isString(scopeId) && STABLE_ID.test(scopeId))) {
    return null;
  }
  const source = readEndpoint(value["from"]);
  const target = readEndpoint(value["to"]);
  if (source === null || target === null) {
    return null;
  }
  return { id, scope_id: scopeId ?? null, from: source, to: target };
}

function readObjectTable<T extends { id: string }>(
  value: unknown,
  parse: (raw: unknown) => T | null,
): Record<string, T> | null {
  if (!isRecord(value)) {
    return null;
  }
  const table: Record<string, T> = {};
  for (const [key, raw] of Object.entries(value)) {
    if (!STABLE_ID.test(key)) {
      return null;
    }
    const parsed = parse(raw);
    if (parsed === null || parsed.id !== key) {
      return null;
    }
    table[key] = parsed;
  }
  return table;
}

/** 与 doc.ts orderedIds 同语义：忽略无关 id、按对象键顺序补齐漏项、去重。 */
function exactOrder(order: readonly string[], table: Record<string, unknown>): string[] {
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

function toCanvasPort(port: StructurePort): CanvasPort {
  return {
    id: port.id,
    name: port.name,
    direction: port.direction === "output" ? "output" : "input",
    width: port.width,
  };
}

function toCanvasBlock(block: StructureBlock): CanvasBlock {
  const canvas: CanvasBlock = {
    id: block.id,
    parent_id: block.parent_id,
    name: block.name,
    // kind 已经过 STRUCTURE_KINDS 白名单；剩下的 8 种与 ModuleKind 完全一致。
    kind: block.kind as ModuleKind,
    x: block.x,
    y: block.y,
    width: block.width,
    ports: block.ports.map(toCanvasPort),
    collapsed: block.collapsed,
  };
  if (block.depth !== null) {
    canvas.depth = block.depth;
  }
  if (block.io_direction !== null && block.io_direction !== "inout") {
    canvas.io_direction = block.io_direction as PortDirection;
  }
  if (block.note !== "") {
    canvas.note = block.note;
  }
  if (block.gate !== null) {
    canvas.gate = block.gate;
  }
  return canvas;
}

function toCanvasNet(net: StructureNet): CanvasNet {
  return { id: net.id, scope_id: net.scope_id, from: { ...net.from }, to: { ...net.to } };
}

/**
 * 严格读入服务端返回的结构草稿。
 *
 * 返回 null 表示「这份数据不是我们认识的 rtl-structure@1」——页面必须显示错误，
 * 不能退化成空画布，否则用户会以为草稿丢了并直接覆盖。
 */
export function readStructure(value: unknown, options: { design: string }): StructureRead | null {
  if (!isRecord(value)) {
    return null;
  }
  if (value["schema"] !== STRUCTURE_SCHEMA) {
    return null;
  }
  const designId = value["design_id"];
  if (!isString(designId) || !DESIGN_ID.test(designId) || designId !== options.design) {
    return null;
  }
  const presence = value["presence"];
  if (presence !== "present" && presence !== "legacy_absent") {
    return null;
  }
  const blockTable = readObjectTable(value["blocks"], readBlock);
  if (blockTable === null) {
    return null;
  }
  const netTable = readObjectTable(value["nets"], readNet);
  if (netTable === null) {
    return null;
  }
  const blockOrderRaw = value["block_order"];
  const netOrderRaw = value["net_order"];
  if (!sameStringArray(blockOrderRaw) || !sameStringArray(netOrderRaw)) {
    return null;
  }
  const cursorRaw = value["cursor"];
  if (!isRecord(cursorRaw)) {
    return null;
  }
  const cursorBlock = cursorRaw["block"];
  const cursorNet = cursorRaw["net"];
  if (!isInteger(cursorBlock, 0, Number.MAX_SAFE_INTEGER) || !isInteger(cursorNet, 0, Number.MAX_SAFE_INTEGER)) {
    return null;
  }
  const cursor: StructureCursor = { block: cursorBlock, net: cursorNet };

  const blocks: Record<string, StructureBlock> = {};
  const nets: Record<string, StructureNet> = {};
  const extras: Record<string, BlockExtras> = {};
  const unsupported: string[] = [];
  const caveats: string[] = [];

  for (const [key, block] of Object.entries(blockTable)) {
    blocks[key] = block;
    extras[key] = { configuration: block.configuration, external_source: block.external_source };
    if (!(EDITABLE_KINDS as readonly string[]).includes(block.kind)) {
      unsupported.push(`Block "${block.name}" uses the "${block.kind}" kind, which this canvas cannot draw.`);
    }
    if (block.external_source !== null) {
      unsupported.push(
        `Block "${block.name}" is pinned to external source "${block.external_source.path}"; editing it here could break that binding.`,
      );
    }
    if (block.io_direction === "inout") {
      unsupported.push(`Block "${block.name}" declares an inout top-level direction, which this canvas cannot express.`);
    }
    const inoutPorts = block.ports.filter((port) => port.direction === "inout").map((port) => port.name);
    if (inoutPorts.length > 0) {
      unsupported.push(`Block "${block.name}" has inout ports (${inoutPorts.join(", ")}), which this canvas cannot express.`);
    }
    if (block.note.length > 200) {
      caveats.push(`Block "${block.name}" has a ${block.note.length}-character note; the inspector truncates it to 200 once you edit it.`);
    }
    if (block.name.length > MAX_NAME_CHARS) {
      caveats.push(`Block "${block.name}" has a ${block.name.length}-character name; the inspector truncates it to ${MAX_NAME_CHARS} once you edit it.`);
    }
    if (block.width > MAX_WIDTH_BITS) {
      caveats.push(`Block "${block.name}" is ${block.width} bits wide; the inspector clamps it to ${MAX_WIDTH_BITS} once you edit it.`);
    }
    if (block.ports.length > MAX_PORTS_PER_MODULE) {
      caveats.push(`Block "${block.name}" has ${block.ports.length} ports; the inspector refuses to add more than ${MAX_PORTS_PER_MODULE}.`);
    }
    if (!Number.isInteger(block.x) || !Number.isInteger(block.y)) {
      caveats.push(`Block "${block.name}" sits on fractional coordinates; dragging it snaps the position to the grid.`);
    }
  }

  for (const [key, net] of Object.entries(netTable)) {
    nets[key] = net;
  }

  const blockOrder = exactOrder(blockOrderRaw, blocks);
  const netOrder = exactOrder(netOrderRaw, nets);
  const document: StructureDocument = {
    schema: STRUCTURE_SCHEMA,
    design_id: designId,
    presence,
    blocks,
    nets,
    block_order: blockOrder,
    net_order: netOrder,
    cursor,
  };

  if (unsupported.length > 0) {
    return { document, doc: null, extras, unsupported, caveats };
  }

  const canvasBlocks: Record<string, CanvasBlock> = {};
  for (const id of blockOrder) {
    const block = blocks[id];
    if (block !== undefined) {
      canvasBlocks[id] = toCanvasBlock(block);
    }
  }
  const canvasNets: Record<string, CanvasNet> = {};
  for (const id of netOrder) {
    const net = nets[id];
    if (net !== undefined) {
      canvasNets[id] = toCanvasNet(net);
    }
  }
  const doc: CanvasDoc = {
    schema: 2,
    design: options.design,
    blocks: canvasBlocks,
    nets: canvasNets,
    block_order: blockOrder,
    net_order: netOrder,
    cursor,
  };
  return { document, doc, extras, unsupported, caveats };
}

function toStructurePort(port: CanvasPort): StructurePort {
  return { id: port.id, name: port.name, direction: port.direction, width: port.width };
}

/**
 * 画布块 → 结构块。
 *
 * configuration / external_source 不是画布能编辑的字段，必须从读入时的侧表原样回写；
 * 侧表缺失说明这个块是本次会话新建的，默认空配置而不是猜一个。
 */
function toStructureBlock(block: CanvasBlock, extras: Record<string, BlockExtras>): StructureBlock {
  const extra = extras[block.id];
  return {
    id: block.id,
    parent_id: block.parent_id,
    name: block.name,
    kind: block.kind,
    x: block.x,
    y: block.y,
    width: block.width,
    depth: block.depth ?? null,
    io_direction: block.io_direction ?? null,
    note: block.note ?? "",
    ports: block.ports.map(toStructurePort),
    collapsed: block.collapsed,
    gate: block.gate ?? null,
    configuration: extra?.configuration ?? {},
    external_source: extra?.external_source ?? null,
  };
}

/** 画布 → 结构文档。presence 固定 present：正在写真实画布就不该报 legacy_absent。 */
export function docToStructure(
  doc: CanvasDoc,
  options: { designId: string; extras: Record<string, BlockExtras> },
): StructureDocument {
  const blocks: Record<string, StructureBlock> = {};
  for (const [id, block] of Object.entries(doc.blocks)) {
    blocks[id] = toStructureBlock(block, options.extras);
  }
  const nets: Record<string, StructureNet> = {};
  for (const [id, net] of Object.entries(doc.nets)) {
    nets[id] = { id: net.id, scope_id: net.scope_id, from: { ...net.from }, to: { ...net.to } };
  }
  return {
    schema: STRUCTURE_SCHEMA,
    design_id: options.designId,
    presence: "present",
    blocks,
    nets,
    block_order: exactOrder(doc.block_order, blocks),
    net_order: exactOrder(doc.net_order, nets),
    cursor: { block: doc.cursor.block, net: doc.cursor.net },
  };
}

const encoder = new TextEncoder();

/** UTF-8 字节数；与服务端 len(model_dump_json(...)) 同口径。 */
function jsonBytes(value: unknown): number {
  const encoded = JSON.stringify(value);
  return encoded === undefined ? 0 : encoder.encode(encoded).length;
}

/**
 * 提交前预检：返回服务端会拒绝这份结构的逐条原因。
 *
 * 空数组只意味着这份文档能过 StructureDocument 的字段与一致性校验，
 * 不代替服务端校验；它的价值是在用户点保存之前就把问题定位到具体块/线上。
 */
export function structureProblems(
  doc: CanvasDoc,
  options: { designId: string; extras?: Record<string, BlockExtras> } = { designId: "" },
): string[] {
  const problems: string[] = [];
  const blocks = doc.blocks;
  const nets = doc.nets;
  const blockIds = Object.keys(blocks);
  const netIds = Object.keys(nets);

  if (blockIds.length > STRUCTURE_LIMITS.blocks) {
    problems.push(`Structure has ${blockIds.length} blocks; the server accepts at most ${STRUCTURE_LIMITS.blocks}.`);
  }
  if (netIds.length > STRUCTURE_LIMITS.nets) {
    problems.push(`Structure has ${netIds.length} nets; the server accepts at most ${STRUCTURE_LIMITS.nets}.`);
  }
  if (jsonBytes(docToStructure(doc, { designId: options.designId, extras: options.extras ?? {} })) > STRUCTURE_LIMITS.documentBytes) {
    problems.push("Structure document exceeds 8 MiB.");
  }

  for (const id of blockIds) {
    const block = blocks[id];
    if (block === undefined) {
      continue;
    }
    const label = `Block "${block.name || id}"`;
    if (!STABLE_ID.test(id)) {
      problems.push(`${label}: id "${id}" is not a stable id.`);
    }
    if (!IDENTIFIER.test(block.name) || block.name.length > STRUCTURE_LIMITS.nameChars) {
      problems.push(`${label}: name must match [A-Za-z_][A-Za-z0-9_]* and be at most ${STRUCTURE_LIMITS.nameChars} characters.`);
    }
    if (!Number.isInteger(block.width) || block.width < 1 || block.width > STRUCTURE_LIMITS.widthBits) {
      problems.push(`${label}: width must be between 1 and ${STRUCTURE_LIMITS.widthBits}.`);
    }
    if (block.depth !== undefined && !Number.isInteger(block.depth)) {
      problems.push(`${label}: depth must be an integer.`);
    }
    if (block.depth !== undefined && (block.depth < 1 || block.depth > STRUCTURE_LIMITS.depth)) {
      problems.push(`${label}: depth must be between 1 and ${STRUCTURE_LIMITS.depth}.`);
    }
    if (block.kind === "io" && block.io_direction === undefined) {
      problems.push(`${label}: an io block must declare its top-level direction.`);
    }
    if ((block.note?.length ?? 0) > STRUCTURE_LIMITS.noteChars) {
      problems.push(`${label}: note exceeds ${STRUCTURE_LIMITS.noteChars} characters.`);
    }
    if (!Number.isFinite(block.x) || !Number.isFinite(block.y) || Math.abs(block.x) > STRUCTURE_LIMITS.coordinate || Math.abs(block.y) > STRUCTURE_LIMITS.coordinate) {
      problems.push(`${label}: coordinates must be finite and stay within ±${STRUCTURE_LIMITS.coordinate}.`);
    }
    if (block.parent_id !== null && blocks[block.parent_id] === undefined) {
      problems.push(`${label}: parent block "${block.parent_id}" is missing.`);
    }
    if (block.ports.length > STRUCTURE_LIMITS.portsPerBlock) {
      problems.push(`${label}: ${block.ports.length} ports exceed the ${STRUCTURE_LIMITS.portsPerBlock} limit.`);
    }
    const portIds = new Set<string>();
    const portNames = new Set<string>();
    for (const port of block.ports) {
      if (!STABLE_ID.test(port.id)) {
        problems.push(`${label}: port id "${port.id}" is not a stable id.`);
      }
      if (!IDENTIFIER.test(port.name) || port.name.length > STRUCTURE_LIMITS.nameChars) {
        problems.push(`${label}: port name "${port.name}" must match [A-Za-z_][A-Za-z0-9_]*.`);
      }
      if (!Number.isInteger(port.width) || port.width < 1 || port.width > STRUCTURE_LIMITS.widthBits) {
        problems.push(`${label}.${port.name}: port width must be between 1 and ${STRUCTURE_LIMITS.widthBits}.`);
      }
      if (portIds.has(port.id)) {
        problems.push(`${label}: duplicate port id "${port.id}".`);
      }
      if (portNames.has(port.name)) {
        problems.push(`${label}: duplicate port name "${port.name}".`);
      }
      portIds.add(port.id);
      portNames.add(port.name);
    }
    const extra = options.extras?.[id];
    if (extra !== undefined && Object.keys(extra.configuration).length > STRUCTURE_LIMITS.configurationKeys) {
      problems.push(`${label}: configuration has more than ${STRUCTURE_LIMITS.configurationKeys} keys.`);
    }
    if (extra !== undefined && jsonBytes(extra.configuration) > STRUCTURE_LIMITS.configurationBytes) {
      problems.push(`${label}: configuration exceeds ${STRUCTURE_LIMITS.configurationBytes / 1024} KiB.`);
    }
    // 画布的 ModuleKind 里没有 external，所以侧表一旦带着 external_source 回写就必然违反
    // 服务端 (kind == "external") == (external_source is not None) 这条一致性规则。
    if (extra?.external_source != null) {
      problems.push(`${label}: only an external block may carry an external source.`);
    }
  }

  // 同层级重名：服务端按 parent_id 分组检查，这里保持同样口径。
  const namesByParent = new Map<string | null, Set<string>>();
  for (const id of blockIds) {
    const block = blocks[id];
    if (block === undefined) {
      continue;
    }
    const siblings = namesByParent.get(block.parent_id) ?? new Set<string>();
    if (siblings.has(block.name)) {
      problems.push(`Block name "${block.name}" is used twice under the same parent.`);
    }
    siblings.add(block.name);
    namesByParent.set(block.parent_id, siblings);
  }

  // 层级成环：把每个块的祖先链走一遍，遇到回到集合内的 id 就是环。
  for (const id of blockIds) {
    const path = new Set<string>();
    let current: string | null = id;
    while (current !== null) {
      if (path.has(current)) {
        problems.push(`Hierarchy containing block "${current}" has a cycle.`);
        break;
      }
      path.add(current);
      current = blocks[current]?.parent_id ?? null;
    }
  }

  const portOf = (blockId: string, portId: string): CanvasPort | undefined =>
    blocks[blockId]?.ports.find((port) => port.id === portId);

  const driven = new Set<string>();
  for (const id of netIds) {
    const net = nets[id];
    if (net === undefined) {
      continue;
    }
    const label = `Net "${id}"`;
    if (!STABLE_ID.test(id)) {
      problems.push(`${label}: id is not a stable id.`);
    }
    const sourceBlock = blocks[net.from.block];
    const targetBlock = blocks[net.to.block];
    const source = portOf(net.from.block, net.from.port);
    const target = portOf(net.to.block, net.to.port);
    if (sourceBlock === undefined || source === undefined) {
      problems.push(`${label}: source endpoint ${net.from.block}.${net.from.port} no longer exists.`);
      continue;
    }
    if (targetBlock === undefined || target === undefined) {
      problems.push(`${label}: target endpoint ${net.to.block}.${net.to.port} no longer exists.`);
      continue;
    }
    if (sourceBlock.parent_id !== net.scope_id || targetBlock.parent_id !== net.scope_id) {
      problems.push(
        `${label}: crosses a hierarchy boundary (${sourceBlock.name} / ${targetBlock.name}); connect through an io block in the same scope instead.`,
      );
    }
    if (net.from.block === net.to.block && net.from.port === net.to.port) {
      problems.push(`${label}: a port cannot drive itself.`);
    }
    if (source.direction === "input") {
      problems.push(`${label}: source port ${sourceBlock.name}.${source.name} must be an output.`);
    }
    if (target.direction === "output") {
      problems.push(`${label}: target port ${targetBlock.name}.${target.name} must be an input.`);
    }
    if (source.width !== target.width) {
      problems.push(
        `${label}: width mismatch ${sourceBlock.name}.${source.name} (${source.width}) -> ${targetBlock.name}.${target.name} (${target.width}).`,
      );
    }
    const key = `${net.to.block}.${net.to.port}`;
    if (driven.has(key)) {
      problems.push(`${label}: target port ${targetBlock.name}.${target.name} is driven more than once.`);
    }
    driven.add(key);
  }

  // 绘制顺序必须恰好覆盖所有对象：编辑器重排时一般不会漏，漏了就是 bug，早报早好。
  for (const [order, table, field] of [
    [doc.block_order, blocks, "block"],
    [doc.net_order, nets, "net"],
  ] as const) {
    const keys = new Set(Object.keys(table));
    const listed = new Set(order);
    if (listed.size !== order.length) {
      problems.push(`${field}_order lists the same id twice.`);
    }
    for (const id of keys) {
      if (!listed.has(id)) {
        problems.push(`${field}_order is missing "${id}".`);
      }
    }
    for (const id of listed) {
      if (!keys.has(id)) {
        problems.push(`${field}_order refers to unknown "${id}".`);
      }
    }
  }

  if (options.designId !== "" && !DESIGN_ID.test(options.designId)) {
    problems.push(`design_id "${options.designId}" must be 32 lowercase hex characters.`);
  }
  return problems;
}
