/**
 * 基准场景：复用阶段 1 的确定性随机块，再补上门外形与有向无环连线。
 *
 * 连线强制 `源索引 < 汇索引`，自动布局（拓扑分层）才有意义；
 * 仍然只测渲染/索引性能，不代表任何真实设计，也不产生任何仿真结论。
 */
import { exportDoc, parseDoc } from "../lib/blockdiagram/doc";
import { randomDoc, seededRandom, type Rng } from "../lib/blockdiagram/random";
import type { CanvasBlock, CanvasDoc, CanvasNet, GateKind, PortRef } from "../lib/blockdiagram/types";

export interface BenchSize {
  blocks: number;
  /** 每个块的平均连线数；验收要求线数约为块数的 2 倍。 */
  netsPerBlock: number;
}

export const BENCH_SIZES: readonly BenchSize[] = [
  { blocks: 1000, netsPerBlock: 2 },
  { blocks: 5000, netsPerBlock: 2 },
  { blocks: 10000, netsPerBlock: 2 },
];

export interface BenchScenario {
  doc: CanvasDoc;
  json: string;
  gateCount: number;
}

const GATES: readonly GateKind[] = ["and", "or", "not", "xor", "nand", "nor"];

function firstPort(block: CanvasBlock, direction: "input" | "output"): string | null {
  for (const port of block.ports) {
    if (port.direction === direction) {
      return port.id;
    }
  }
  return null;
}

/** 给部分 logic 块指定门外形，让符号库的门符号也进入基准与截图。 */
export function assignGates(doc: CanvasDoc, every = 5): { doc: CanvasDoc; gateCount: number } {
  const blocks: Record<string, CanvasBlock> = { ...doc.blocks };
  let gateCount = 0;
  let logicIndex = 0;
  for (const id of doc.block_order) {
    const block = blocks[id];
    if (block === undefined || block.kind !== "logic") {
      continue;
    }
    if (logicIndex % every === 0) {
      const gate = GATES[gateCount % GATES.length];
      if (gate !== undefined) {
        blocks[id] = { ...block, gate };
        gateCount += 1;
      }
    }
    logicIndex += 1;
  }
  return { doc: { ...doc, blocks }, gateCount };
}

/** 只连 `i -> j (j > i)`，保证无环；重复端口对跳过，不用随机图凑数。 */
export function addDagNets(doc: CanvasDoc, rng: Rng, netsPerBlock: number): CanvasDoc {
  const blocks = doc.block_order
    .map((id) => doc.blocks[id])
    .filter((block): block is CanvasBlock => block !== undefined);
  const nets: Record<string, CanvasNet> = {};
  const order: string[] = [];
  if (blocks.length < 2) {
    return { ...doc, nets, net_order: order, cursor: { ...doc.cursor, net: 0 } };
  }
  const target = blocks.length * netsPerBlock;
  const maxAttempts = Math.max(target, 1) * 12;
  const pairs = new Set<string>();
  for (let attempt = 0; attempt < maxAttempts && order.length < target; attempt += 1) {
    const sourceIndex = Math.floor(rng() * (blocks.length - 1));
    const sinkIndex = sourceIndex + 1 + Math.floor(rng() * (blocks.length - sourceIndex - 1));
    const source = blocks[sourceIndex];
    const sink = blocks[sinkIndex];
    if (source === undefined || sink === undefined) {
      continue;
    }
    const fromPort = firstPort(source, "output");
    const toPort = firstPort(sink, "input");
    if (fromPort === null || toPort === null) {
      continue;
    }
    const key = `${source.id}.${fromPort}>${sink.id}.${toPort}`;
    if (pairs.has(key)) {
      continue;
    }
    pairs.add(key);
    const netId = `n${order.length + 1}`;
    const from: PortRef = { block: source.id, port: fromPort };
    const to: PortRef = { block: sink.id, port: toPort };
    nets[netId] = { id: netId, scope_id: null, from, to };
    order.push(netId);
  }
  return { ...doc, nets, net_order: order, cursor: { ...doc.cursor, net: order.length } };
}

export function makeScenario(size: BenchSize, seed = 20261123): BenchScenario {
  const base = randomDoc(size.blocks, { seed, netsPerBlock: 0 });
  const gated = assignGates(base);
  const doc = addDagNets(gated.doc, seededRandom(seed ^ 0x9e3779b9), size.netsPerBlock);
  return { doc, json: exportDoc(doc), gateCount: gated.gateCount };
}

/**
 * 基准走真实解析路径；解析失败或数量对不上就直接抛错，
 * 不拿未校验对象继续测，避免"数字是真的、图是假的"。
 */
export function parseScenario(json: string, size: BenchSize): CanvasDoc {
  const doc = parseDoc(JSON.parse(json));
  if (doc === null) {
    throw new Error("bench scenario failed parseDoc validation");
  }
  const blockCount = Object.keys(doc.blocks).length;
  if (blockCount !== size.blocks) {
    throw new Error(`bench scenario expected ${size.blocks} blocks, parsed ${blockCount}`);
  }
  return doc;
}
