/**
 * 浏览器基准页：1k / 5k / 10k 块（线数约 2 倍）的真实绘制与索引耗时。
 *
 * 页面自身不做任何判定：把原始 JSON 写进 DOM（`<pre id="report">`）供人读取，
 * 同时挂到 `window.__BENCH__` 方便控制台取数。没有任何模拟/校验/形式结论。
 */
import { exportDoc } from "../lib/blockdiagram/doc";
import { invertOps, moveBlocksOps, applyOps } from "../lib/blockdiagram/ops";
import { layeredLayout } from "../lib/blockdiagram/layout";
import { buildSceneIndex } from "../lib/blockdiagram/spatial";
import { seededRandom } from "../lib/blockdiagram/random";
import type { CanvasDoc, Point, Rect } from "../lib/blockdiagram/types";
import { blocksBounds, visibleWorldRect } from "../lib/blockdiagram/viewport";
import { Canvas2DRenderer } from "../lib/blockdiagram/render/canvas2d";
import { readPalette } from "../lib/blockdiagram/render/palette";
import { emptyHover } from "../lib/blockdiagram/render/types";
import type { RenderScene, SymbolStyle } from "../lib/blockdiagram/render/types";
import { perOpMs, round, summarize, timeEach, timeOnce, type Sample } from "./measure";
import { BENCH_SIZES, makeScenario, parseScenario, type BenchSize } from "./scenario";

interface StyleReport {
  zoom: Record<string, Sample>;
  visible: Record<string, { blocks: number; nets: number }>;
  pan: Sample;
  zoomAnim: Sample;
  hitBlockUs: number;
  hitNetUs: number;
  hitPortUs: number;
  hits: { blocks: number; nets: number; ports: number; shots: number };
  boxSelect: Sample;
}

interface SizeReport {
  blocks: number;
  nets: number;
  gates: number;
  jsonBytes: number;
  generateMs: number;
  serializeMs: number;
  parseMs: number;
  indexMs: number;
  layout: { ms: number; cycles: number; width: number; height: number };
  undo: { moveOpsMs: number; applyMs: number; invertMs: number };
  styles: Record<SymbolStyle, StyleReport>;
}

interface BenchReport {
  environment: {
    at: string;
    userAgent: string;
    hardwareConcurrency: number;
    devicePixelRatio: number;
    headless: boolean;
    canvas: { width: number; height: number };
  };
  framesPerSample: number;
  sizes: SizeReport[];
  error?: string;
}

const CANVAS_WIDTH = 1600;
const CANVAS_HEIGHT = 900;

function framesParam(): number {
  const raw = new URLSearchParams(window.location.search).get("frames");
  const parsed = raw === null ? Number.NaN : Number.parseInt(raw, 10);
  return Number.isFinite(parsed) && parsed >= 1 ? Math.min(60, parsed) : 8;
}

function frameTime(renderer: Canvas2DRenderer, scene: RenderScene): number {
  renderer.setScene(scene);
  const start = performance.now();
  renderer.flush();
  return performance.now() - start;
}

function measureStyle(
  doc: CanvasDoc,
  index: ReturnType<typeof buildSceneIndex>,
  style: SymbolStyle,
  frames: number,
): StyleReport {
  const canvas = document.querySelector<HTMLCanvasElement>("#bench");
  if (canvas === null) {
    throw new Error("#bench canvas missing");
  }
  const renderer = new Canvas2DRenderer(canvas);
  renderer.setSize(CANVAS_WIDTH, CANVAS_HEIGHT, window.devicePixelRatio || 1);
  const palette = readPalette(canvas);
  const base = (viewport: { x: number; y: number; k: number }): RenderScene => ({
    doc,
    scopeId: null,
    index,
    viewport,
    selection: { blocks: [], net: null },
    hover: emptyHover(),
    issues: [],
    style,
    palette,
    showGrid: true,
    // 基准只测最小几何与 LOD 批量，关掉可选标签保持与 B4 之前可比。
    showNetNames: false,
  });

  const zoom: Record<string, Sample> = {};
  const visible: Record<string, { blocks: number; nets: number }> = {};
  for (const scale of [1, 0.4, 0.2, 0.05]) {
    const viewport = { x: 20, y: 20, k: scale };
    renderer.setScene(base(viewport));
    const world = visibleWorldRect(viewport, { width: CANVAS_WIDTH, height: CANVAS_HEIGHT });
    visible[String(scale)] = {
      blocks: index.blocks.queryRect(world).length,
      nets: index.nets.queryRect(world).length,
    };
    const samples = timeEach(frames, () => {
      renderer.invalidate();
      renderer.flush();
    });
    zoom[String(scale)] = summarize(samples);
  }

  const panSamples = timeEach(16, (index) => {
    const viewport = { x: 20 - index * 48, y: 20 - index * 12, k: 0.3 };
    frameTime(renderer, base(viewport));
  });

  const zoomSamples = timeEach(16, (index) => {
    const scale = round(0.9 - index * 0.045, 4);
    const viewport = { x: 20, y: 20, k: Math.max(0.05, scale) };
    frameTime(renderer, base(viewport));
  });

  // 命中测试在 0.05 缩放下进行：此时整张图基本都在视口内，测到的是真实查询路径。
  renderer.setScene(base({ x: 20, y: 20, k: 0.05 }));
  const rng = seededRandom(2026);
  const shots = 400;
  const pointAt = (): Point => ({ x: rng() * CANVAS_WIDTH, y: rng() * CANVAS_HEIGHT });
  let hits = { blocks: 0, nets: 0, ports: 0, shots };
  const blockStart = performance.now();
  for (let index = 0; index < shots; index += 1) {
    if (renderer.hitTestBlock(pointAt(), 6) !== null) {
      hits = { ...hits, blocks: hits.blocks + 1 };
    }
  }
  const blockTotal = performance.now() - blockStart;
  const netStart = performance.now();
  for (let index = 0; index < shots; index += 1) {
    if (renderer.hitTestNet(pointAt(), 4) !== null) {
      hits = { ...hits, nets: hits.nets + 1 };
    }
  }
  const netTotal = performance.now() - netStart;
  const portStart = performance.now();
  for (let index = 0; index < shots; index += 1) {
    if (renderer.hitTestPort(pointAt()) !== null) {
      hits = { ...hits, ports: hits.ports + 1 };
    }
  }
  const portTotal = performance.now() - portStart;

  // 框选：四叉树按 1/4 内容面积查询，20 次取分布。
  const content = blocksBounds(doc, null);
  const box: Rect = {
    x: content.x + content.width * 0.25,
    y: content.y + content.height * 0.25,
    width: content.width * 0.5,
    height: content.height * 0.5,
  };
  const boxSamples = timeEach(20, () => {
    index.blocks.queryRect(box);
  });

  renderer.dispose();
  return {
    zoom,
    visible,
    pan: summarize(panSamples),
    zoomAnim: summarize(zoomSamples),
    hitBlockUs: perOpMs(blockTotal, shots) * 1000,
    hitNetUs: perOpMs(netTotal, shots) * 1000,
    hitPortUs: perOpMs(portTotal, shots) * 1000,
    hits,
    boxSelect: summarize(boxSamples),
  };
}

function undoReport(doc: CanvasDoc): SizeReport["undo"] {
  const ids = doc.block_order.slice(0, 25);
  const moves = ids.map((block_id, index) => ({ block_id, x: 40 + index * 12, y: 60 + index * 8 }));
  const moveStarted = performance.now();
  const ops = moveBlocksOps(doc, moves);
  const moveOpsMs = round(performance.now() - moveStarted);

  const applyStarted = performance.now();
  const moved = applyOps(doc, ops);
  const applyMs = round(performance.now() - applyStarted);

  const invertStarted = performance.now();
  const back = applyOps(moved, invertOps(ops));
  const invertMs = round(performance.now() - invertStarted);

  // 逆操作必须回到原坐标；否则宁可报错也不写进报告。
  for (const id of ids) {
    const before = doc.blocks[id];
    const after = back.blocks[id];
    if (before !== undefined && after !== undefined && (before.x !== after.x || before.y !== after.y)) {
      throw new Error(`undo did not restore ${id}`);
    }
  }
  return { moveOpsMs, applyMs, invertMs };
}

function runSize(size: BenchSize, frames: number): SizeReport {
  const generated = timeOnce(() => makeScenario(size));
  const scenario = generated.value;
  const jsonBytes = scenario.json.length;

  const serialized = timeOnce(() => exportDoc(scenario.doc));
  const parsed = timeOnce(() => parseScenario(serialized.value, size));
  const doc = parsed.value;
  const indexed = timeOnce(() => buildSceneIndex(doc, null));
  const layout = timeOnce(() => layeredLayout(doc, null));

  const styles: Record<SymbolStyle, StyleReport> = {
    card: measureStyle(doc, indexed.value, "card", frames),
    schematic: measureStyle(doc, indexed.value, "schematic", frames),
  };

  return {
    blocks: Object.keys(doc.blocks).length,
    nets: Object.keys(doc.nets).length,
    gates: scenario.gateCount,
    jsonBytes,
    generateMs: generated.ms,
    serializeMs: serialized.ms,
    parseMs: parsed.ms,
    indexMs: indexed.ms,
    layout: {
      ms: layout.ms,
      cycles: layout.value.cycles.length,
      width: layout.value.width,
      height: layout.value.height,
    },
    undo: undoReport(doc),
    styles,
  };
}

function writeReport(report: BenchReport): void {
  const target = document.querySelector<HTMLPreElement>("#report");
  const text = JSON.stringify(report, null, 2);
  if (target !== null) {
    target.textContent = text;
  }
  document.body.dataset["bench"] = "done";
  (window as unknown as { __BENCH__?: BenchReport }).__BENCH__ = report;
}

function main(): void {
  const frames = framesParam();
  const report: BenchReport = {
    environment: {
      at: new Date().toISOString(),
      userAgent: navigator.userAgent,
      hardwareConcurrency: navigator.hardwareConcurrency,
      devicePixelRatio: window.devicePixelRatio,
      headless: /HeadlessChrome/i.test(navigator.userAgent),
      canvas: { width: CANVAS_WIDTH, height: CANVAS_HEIGHT },
    },
    framesPerSample: frames,
    sizes: [],
  };
  try {
    for (const size of BENCH_SIZES) {
      report.sizes.push(runSize(size, frames));
      writeReport(report);
    }
  } catch (error) {
    report.error = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
    writeReport(report);
    console.error(error);
    return;
  }
  writeReport(report);
}

main();
