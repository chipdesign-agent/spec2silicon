/**
 * 块与连线的几何：引脚锚点、连线形状、点到线的距离。
 *
 * 卡片风格用贝塞尔（与 `spatial.netGeometry` 同一套控制点），
 * 原理图风格用正交折线（主体边缘 → 槽位边缘的引脚 → 三段式路由）。
 * 渲染与命中测试都走这里，避免"画出来的线和点得到的线不是一条"。
 */
import { blockHeight, findBlock } from "../doc";
import type { CanvasBlock, CanvasDoc, CanvasNet, CanvasPort, Point, Rect } from "../types";
import { CANVAS_METRICS, type CanvasMetrics } from "./metrics";
import { orthogonalRoute, routeMidX, distanceToPolyline } from "./routing";
import { symbolFor, type SymbolDef } from "./symbols";
import type { SymbolStyle } from "./types";

export interface PinAnchor {
  /** 主体边缘：引脚起点。 */
  edge: Point;
  /** 槽位边缘：连线端点（命中与拖线吸附都用这个）。 */
  pin: Point;
}

export interface AnchorOptions {
  metrics?: CanvasMetrics;
  symbol?: SymbolDef;
}

export function slotRect(block: CanvasBlock, metrics: CanvasMetrics = CANVAS_METRICS): Rect {
  return { x: block.x, y: block.y, width: metrics.blockWidth, height: blockHeight(block) };
}

function portRowY(block: CanvasBlock, index: number, metrics: CanvasMetrics): number {
  return block.y + metrics.portRowStart + index * metrics.portRowHeight;
}

export function portAnchor(
  block: CanvasBlock,
  portId: string,
  style: SymbolStyle,
  options: AnchorOptions = {},
): PinAnchor | null {
  const metrics = options.metrics ?? CANVAS_METRICS;
  const pin = pinPoint(block, portId, metrics);
  if (pin === null) {
    return null;
  }
  if (style === "card") {
    return { edge: pin, pin };
  }
  const port = block.ports.find((item) => item.id === portId);
  if (port === undefined) {
    return null;
  }
  const def = options.symbol ?? symbolFor(block, style, metrics);
  const edgeX = port.direction === "output"
    ? block.x + def.body.x + def.body.width
    : block.x + def.body.x;
  return { edge: { x: edgeX, y: pin.y }, pin };
}

/**
 * 引脚外端（槽位边缘）：与风格无关，输入在左、输出在右。
 * 连线端点与“极小缩放退化直线”都走这里，不构建 SymbolDef，避免重复分配。
 */
export function pinPoint(
  block: CanvasBlock,
  portId: string,
  metrics: CanvasMetrics = CANVAS_METRICS,
): Point | null {
  const index = block.ports.findIndex((port) => port.id === portId);
  if (index < 0) {
    return null;
  }
  const port = block.ports[index];
  if (port === undefined) {
    return null;
  }
  const x = port.direction === "output" ? block.x + metrics.blockWidth : block.x;
  return { x, y: portRowY(block, index, metrics) };
}

export type WireShape =
  | { kind: "bezier"; from: Point; c1: Point; c2: Point; to: Point }
  | { kind: "polyline"; points: Point[] };

export function wireEnds(
  doc: CanvasDoc,
  net: CanvasNet,
  metrics: CanvasMetrics = CANVAS_METRICS,
): { from: Point; to: Point } | null {
  const fromBlock = findBlock(doc, net.from.block);
  const toBlock = findBlock(doc, net.to.block);
  if (fromBlock === null || toBlock === null) {
    return null;
  }
  const from = pinPoint(fromBlock, net.from.port, metrics);
  const to = pinPoint(toBlock, net.to.port, metrics);
  if (from === null || to === null) {
    return null;
  }
  return { from, to };
}

export interface WireShapeOptions {
  /** 竖直段通道偏移（世界单位），来自 `channelOffsets`。 */
  offset?: number;
}

export function wireShape(
  doc: CanvasDoc,
  net: CanvasNet,
  style: SymbolStyle,
  metrics: CanvasMetrics = CANVAS_METRICS,
  options: WireShapeOptions = {},
): WireShape | null {
  const ends = wireEnds(doc, net, metrics);
  if (ends === null) {
    return null;
  }
  if (style === "card") {
    const bend = Math.max(30, Math.abs(ends.to.x - ends.from.x) / 2);
    return {
      kind: "bezier",
      from: ends.from,
      c1: { x: ends.from.x + bend, y: ends.from.y },
      c2: { x: ends.to.x - bend, y: ends.to.y },
      to: ends.to,
    };
  }
  return {
    kind: "polyline",
    points: orthogonalRoute(ends.from, ends.to, { gap: metrics.routeGap, offset: options.offset }),
  };
}

/** midX 落桶容差：差异小于它的竖直段视为同一条共享走线。 */
const CHANNEL_BUCKET = 4;

/**
 * 平行重叠走线的通道偏移（世界单位，net id → dx，未列出的按 0 处理）。
 *
 * 只处理 schematic 的三段式路由：竖直段固定在 midX，两条线 midX 相同就会重叠。
 * 按 midX 分桶后桶内按 `net_order` 定序，居中分配 `(i - (n-1)/2) * channelStep`。
 * 单线不分配（避免无互不冲突的线也被挪动），同水平/同垂直与 card 风格也直接跳过。
 * 只是固定步长错道，不做避障，也不会让线绕开块。
 */
export function channelOffsets(
  doc: CanvasDoc,
  style: SymbolStyle,
  metrics: CanvasMetrics = CANVAS_METRICS,
): Map<string, number> {
  const result = new Map<string, number>();
  if (style !== "schematic") {
    return result;
  }
  const order = new Map<string, number>();
  for (const id of doc.net_order) {
    if (doc.nets[id] !== undefined) {
      order.set(id, order.size);
    }
  }
  for (const id of Object.keys(doc.nets)) {
    if (!order.has(id)) {
      order.set(id, order.size);
    }
  }
  const buckets = new Map<number, Array<{ id: string; order: number }>>();
  for (const [id, net] of Object.entries(doc.nets)) {
    const ends = wireEnds(doc, net, metrics);
    if (ends === null) {
      continue;
    }
    if (Math.abs(ends.from.y - ends.to.y) < 0.5 || Math.abs(ends.from.x - ends.to.x) < 0.5) {
      continue;
    }
    const key = Math.round(routeMidX(ends.from, ends.to, metrics.routeGap) / CHANNEL_BUCKET);
    const list = buckets.get(key) ?? [];
    list.push({ id, order: order.get(id) ?? 0 });
    buckets.set(key, list);
  }
  for (const list of buckets.values()) {
    if (list.length < 2) {
      continue;
    }
    list.sort((a, b) => a.order - b.order);
    for (const [index, entry] of list.entries()) {
      const offset = (index - (list.length - 1) / 2) * metrics.channelStep;
      if (offset !== 0) {
        result.set(entry.id, offset);
      }
    }
  }
  return result;
}

export function netPorts(
  doc: CanvasDoc,
  net: CanvasNet,
): { from: CanvasPort; to: CanvasPort } | null {
  const fromBlock = findBlock(doc, net.from.block);
  const toBlock = findBlock(doc, net.to.block);
  if (fromBlock === null || toBlock === null) {
    return null;
  }
  const from = fromBlock.ports.find((port) => port.id === net.from.port);
  const to = toBlock.ports.find((port) => port.id === net.to.port);
  if (from === undefined || to === undefined) {
    return null;
  }
  return { from, to };
}

/** 悬停连线时的提示文字：网名 + 位宽（报源端口名，比 “q[3:0]” 更直接说明是哪张网）。 */
export function netTitle(doc: CanvasDoc, net: CanvasNet): string | null {
  if (net.rtl) return `${net.rtl.label} · ${net.rtl.width}-bit`;
  const ports = netPorts(doc, net);
  if (ports === null) {
    return null;
  }
  const bits = Math.max(ports.from.width, ports.to.width);
  return `${ports.from.name} · ${bits}-bit`;
}

function bezierPoint(shape: Extract<WireShape, { kind: "bezier" }>, t: number): Point {
  const mt = 1 - t;
  const a = mt * mt * mt;
  const b = 3 * mt * mt * t;
  const c = 3 * mt * t * t;
  const d = t * t * t;
  return {
    x: a * shape.from.x + b * shape.c1.x + c * shape.c2.x + d * shape.to.x,
    y: a * shape.from.y + b * shape.c1.y + c * shape.c2.y + d * shape.to.y,
  };
}

/** 折线按弧长取中点；贝塞尔取 t=0.5（足够放斜杠与位宽标签）。 */
export function wireMidpoint(shape: WireShape): Point {
  if (shape.kind === "bezier") {
    return bezierPoint(shape, 0.5);
  }
  let total = 0;
  const lengths: number[] = [];
  for (let index = 1; index < shape.points.length; index += 1) {
    const a = shape.points[index - 1];
    const b = shape.points[index];
    const length = a === undefined || b === undefined ? 0 : Math.hypot(b.x - a.x, b.y - a.y);
    lengths.push(length);
    total += length;
  }
  let travelled = 0;
  for (let index = 0; index < lengths.length; index += 1) {
    const length = lengths[index] ?? 0;
    const a = shape.points[index];
    const b = shape.points[index + 1];
    if (a === undefined || b === undefined) {
      continue;
    }
    if (travelled + length >= total / 2 && length > 0) {
      const ratio = (total / 2 - travelled) / length;
      return { x: a.x + (b.x - a.x) * ratio, y: a.y + (b.y - a.y) * ratio };
    }
    travelled += length;
  }
  return shape.points[0] ?? { x: 0, y: 0 };
}

/** 该点附近线段的方向（画总线斜杠用）；退化时返回水平。 */
export function wireDirection(shape: WireShape, at: Point): Point {
  if (shape.kind === "bezier") {
    return { x: shape.to.x - shape.from.x, y: shape.to.y - shape.from.y };
  }
  let best = { x: 1, y: 0 };
  let bestDistance = Number.POSITIVE_INFINITY;
  for (let index = 1; index < shape.points.length; index += 1) {
    const a = shape.points[index - 1];
    const b = shape.points[index];
    if (a === undefined || b === undefined) {
      continue;
    }
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const lengthSq = dx * dx + dy * dy;
    if (lengthSq === 0) {
      continue;
    }
    let t = ((at.x - a.x) * dx + (at.y - a.y) * dy) / lengthSq;
    t = Math.min(1, Math.max(0, t));
    const distance = Math.hypot(at.x - (a.x + t * dx), at.y - (a.y + t * dy));
    if (distance < bestDistance) {
      bestDistance = distance;
      best = { x: dx, y: dy };
    }
  }
  return best;
}

const BEZIER_SAMPLES = 20;

/** 按弧长取折线上任意位置（0..1）：总线名只在没有块覆盖的位置落笔。 */
export function wirePointAt(shape: WireShape, t: number): Point {
  const points = wirePoints(shape);
  if (points.length === 0) {
    return { x: 0, y: 0 };
  }
  const target = Math.min(1, Math.max(0, t));
  const lengths: number[] = [];
  let total = 0;
  for (let index = 1; index < points.length; index += 1) {
    const a = points[index - 1];
    const b = points[index];
    const length = a === undefined || b === undefined ? 0 : Math.hypot(b.x - a.x, b.y - a.y);
    lengths.push(length);
    total += length;
  }
  if (total === 0) {
    return points[0] ?? { x: 0, y: 0 };
  }
  const goal = total * target;
  let travelled = 0;
  for (let index = 0; index < lengths.length; index += 1) {
    const length = lengths[index] ?? 0;
    const a = points[index];
    const b = points[index + 1];
    if (a === undefined || b === undefined) {
      continue;
    }
    if (length > 0 && travelled + length >= goal) {
      const ratio = (goal - travelled) / length;
      return { x: a.x + (b.x - a.x) * ratio, y: a.y + (b.y - a.y) * ratio };
    }
    travelled += length;
  }
  return points[points.length - 1] ?? { x: 0, y: 0 };
}

export function wirePoints(shape: WireShape): Point[] {
  if (shape.kind === "polyline") {
    return shape.points;
  }
  const points: Point[] = [];
  for (let index = 0; index <= BEZIER_SAMPLES; index += 1) {
    points.push(bezierPoint(shape, index / BEZIER_SAMPLES));
  }
  return points;
}

/** 折线总长（世界单位）：网名标签只给长线/扇出显示，短线不写名字。 */
export function wireLength(shape: WireShape): number {
  const points = wirePoints(shape);
  let total = 0;
  for (let index = 1; index < points.length; index += 1) {
    const a = points[index - 1];
    const b = points[index];
    if (a === undefined || b === undefined) {
      continue;
    }
    total += Math.hypot(b.x - a.x, b.y - a.y);
  }
  return total;
}

export function distanceToWire(shape: WireShape, point: Point): number {
  if (shape.kind === "polyline") {
    return distanceToPolyline(point, shape.points);
  }
  return distanceToPolyline(point, wirePoints(shape));
}
