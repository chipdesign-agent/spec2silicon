/**
 * 确定性随机图生成器：基准测试与压力验证共用。
 *
 * 生成的是"合法形状"的图（块 id 唯一、连线 output→input、无重复对），
 * 但语义上不代表任何真实设计；只为测量渲染与索引性能。
 */
import { BLOCK_WIDTH, emptyDoc, newBlock } from "./doc";
import type { ModuleKind } from "../rtlDesign";
import type { CanvasBlock, CanvasDoc, CanvasNet } from "./types";

export type Rng = () => number;

/** mulberry32：小、快、可复现。 */
export function seededRandom(seed: number): Rng {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const KINDS: ReadonlyArray<Exclude<ModuleKind, "io">> = [
  "register",
  "counter",
  "logic",
  "mux",
  "alu",
  "fifo",
  "memory",
];

const COLUMN_GAP = BLOCK_WIDTH + 90;
const ROW_GAP = 190;

export interface RandomGraphOptions {
  seed?: number;
  /** 每个块的近似连线数；默认 2（与验收要求"线数约为块数 2 倍"一致）。 */
  netsPerBlock?: number;
  design?: string;
}

function firstPort(block: CanvasBlock, direction: "input" | "output"): string | null {
  for (const port of block.ports) {
    if (port.direction === direction) {
      return port.id;
    }
  }
  return null;
}

export function randomDoc(blockCount: number, options: RandomGraphOptions = {}): CanvasDoc {
  const rng = seededRandom(options.seed ?? 1);
  const design = options.design ?? "bench";
  const netsPerBlock = options.netsPerBlock ?? 2;
  const doc = emptyDoc(design);
  const columns = Math.max(1, Math.ceil(Math.sqrt(blockCount * 1.5)));
  const blocks: CanvasBlock[] = [];

  for (let index = 0; index < blockCount; index += 1) {
    const kind = KINDS[Math.floor(rng() * KINDS.length)] ?? "logic";
    const column = index % columns;
    const row = Math.floor(index / columns);
    const block = newBlock(kind, `${kind}_${index + 1}`, {
      x: column * COLUMN_GAP,
      y: row * ROW_GAP,
    }, {
      id: `m${index + 1}`,
      width: kind === "memory" || kind === "fifo" ? 8 : 16,
      depth: 16,
    });
    doc.blocks[block.id] = block;
    doc.block_order.push(block.id);
    blocks.push(block);
  }
  doc.cursor.block = blockCount;

  if (blocks.length >= 2) {
    const pairs = new Set<string>();
    const target = blockCount * netsPerBlock;
    let netCounter = 0;
    let attempts = 0;
    const maxAttempts = target * 12;
    while (netCounter < target && attempts < maxAttempts) {
      attempts += 1;
      const source = blocks[Math.floor(rng() * blocks.length)];
      const sink = blocks[Math.floor(rng() * blocks.length)];
      if (source === undefined || sink === undefined || source.id === sink.id) {
        continue;
      }
      const fromPort = firstPort(source, "output");
      const toPort = firstPort(sink, "input");
      if (fromPort === null || toPort === null) {
        continue;
      }
      const pair = `${source.id}.${fromPort}>${sink.id}.${toPort}`;
      if (pairs.has(pair)) {
        continue;
      }
      pairs.add(pair);
      netCounter += 1;
      const net: CanvasNet = {
        id: `n${netCounter}`,
        scope_id: null,
        from: { block: source.id, port: fromPort },
        to: { block: sink.id, port: toPort },
      };
      doc.nets[net.id] = net;
      doc.net_order.push(net.id);
    }
    doc.cursor.net = netCounter;
  }

  return doc;
}
