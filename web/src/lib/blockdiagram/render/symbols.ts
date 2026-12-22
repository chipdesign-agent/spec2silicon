/**
 * 符号库：渲染器只按 SymbolDef 画块，不写死外形。
 *
 * 两套风格：
 * - "card"      现状卡片：圆角矩形 + 标题栏，端口圆点贴在左右边缘。
 * - "schematic" 原理图：主体是标准门/Mux 轮廓或功能方框，端口名写在框内，
 *               引脚是从主体边缘伸到槽位边缘的短线（输入左、输出右）。
 *
 * 所有轮廓都用局部坐标（相对块左上角）的 PathCommand 表示，尺寸来自 metrics。
 */
import { blockHeight } from "../doc";
import type { PortDirection } from "../../rtlDesign";
import type { CanvasBlock, CanvasPort, GateKind, Point, Rect } from "../types";
import type { SymbolStyle } from "./types";
import { CANVAS_METRICS, type CanvasMetrics } from "./metrics";

export type SymbolShape = "box" | "gate" | "mux";

export type PathCommand =
  | { kind: "move"; x: number; y: number }
  | { kind: "line"; x: number; y: number }
  | { kind: "quad"; cx: number; cy: number; x: number; y: number }
  | { kind: "arc"; cx: number; cy: number; r: number; start: number; end: number; ccw: boolean }
  | { kind: "close" };

export interface SymbolDef {
  shape: SymbolShape;
  /** 门类型；方框与 Mux 为 null。 */
  gate: GateKind | null;
  /** 槽位（= 块在模型里的包围盒）。 */
  slot: { width: number; height: number };
  /** 主体矩形（局部坐标）。引脚从主体边缘画到槽位边缘。 */
  body: Rect;
  /** 主体轮廓；方框为空数组（用矩形/圆角矩形代替）。 */
  outline: PathCommand[];
  /** XOR 左侧重复弧等附加轮廓。 */
  outlineExtra: PathCommand[];
  /** 取反气泡圆心（局部坐标）；无气泡为 null。 */
  bubble: Point | null;
  /** 引脚长度（卡片风格为 0，原理图风格等于主体内缩量）。 */
  pinLength: number;
  /** 端口名是否写在主体内部。 */
  portInside: boolean;
  /** 卡片标题栏高度；原理图风格为 0。 */
  titleHeight: number;
  /** 需要画时钟三角的端口 id。 */
  clockPort: string | null;
  /** io 块的方向（画方向箭头）；其他块为 null。 */
  io: PortDirection | null;
}

const GATE_TOKENS: readonly GateKind[] = ["nand", "nor", "xor", "and", "or", "not"];
const CLOCK_PORT = /^(clk|clock)$|(^|_)clk($|_)/i;

/** 名字里出现独立门名（允许 `and2`、`xor_gate`）时推断门类型。 */
export function inferGate(name: string): GateKind | null {
  const tokens = name.toLowerCase().split(/[^a-z0-9]+/).filter((token) => token.length > 0);
  for (const token of tokens) {
    const base = token.replace(/\d+$/, "");
    const normalized = base.endsWith("_gate") ? base.slice(0, -5) : base;
    const gate = GATE_TOKENS.find((candidate) => candidate === normalized);
    if (gate !== undefined) {
      return gate;
    }
  }
  return null;
}

/** 显式 gate 只在 logic 块上生效；其他块永远画方框。 */
export function gateFor(block: CanvasBlock): GateKind | null {
  if (block.kind !== "logic") {
    return null;
  }
  return block.gate ?? inferGate(block.name);
}

export function findClockPort(block: CanvasBlock): string | null {
  for (const port of block.ports) {
    if (port.direction === "input" && CLOCK_PORT.test(port.name)) {
      return port.id;
    }
  }
  return null;
}

/** 端口/网名统一写成 name[msb:lsb]；单 bit 不加后缀。 */
export function portLabel(port: Pick<CanvasPort, "name" | "width" | "rtl">): string {
  if (port.rtl) return port.rtl.label;
  return port.width > 1 ? `${port.name}[${port.width - 1}:0]` : port.name;
}

const KIND_BADGE: Record<CanvasBlock["kind"], string> = {
  io: "IO",
  register: "REG",
  counter: "CNT",
  mux: "MUX",
  alu: "ALU",
  logic: "&",
  fifo: "FIFO",
  memory: "RAM",
};

export function kindBadge(kind: CanvasBlock["kind"]): string {
  return KIND_BADGE[kind];
}

function andShape(w: number, h: number): PathCommand[] {
  const straight = Math.max(1, w - h / 2);
  return [
    { kind: "move", x: 0, y: 0 },
    { kind: "line", x: straight, y: 0 },
    { kind: "arc", cx: straight, cy: h / 2, r: h / 2, start: -Math.PI / 2, end: Math.PI / 2, ccw: false },
    { kind: "line", x: 0, y: h },
    { kind: "close" },
  ];
}

function orShape(w: number, h: number): PathCommand[] {
  return [
    { kind: "move", x: 0, y: 0 },
    { kind: "quad", cx: w * 0.3, cy: h / 2, x: 0, y: h },
    { kind: "quad", cx: w * 0.58, cy: h, x: w, y: h / 2 },
    { kind: "quad", cx: w * 0.58, cy: 0, x: 0, y: 0 },
    { kind: "close" },
  ];
}

function xorBackArc(w: number, h: number, offset: number): PathCommand[] {
  return [
    { kind: "move", x: -offset, y: 0 },
    { kind: "quad", cx: w * 0.3 - offset, cy: h / 2, x: -offset, y: h },
  ];
}

function notShape(w: number, h: number): PathCommand[] {
  return [
    { kind: "move", x: 0, y: 0 },
    { kind: "line", x: w, y: h / 2 },
    { kind: "line", x: 0, y: h },
    { kind: "close" },
  ];
}

function muxShape(w: number, h: number): PathCommand[] {
  return [
    { kind: "move", x: 0, y: 0 },
    { kind: "line", x: w, y: h * 0.22 },
    { kind: "line", x: w, y: h * 0.78 },
    { kind: "line", x: 0, y: h },
    { kind: "close" },
  ];
}

export function symbolFor(
  block: CanvasBlock,
  style: SymbolStyle,
  metrics: CanvasMetrics = CANVAS_METRICS,
): SymbolDef {
  const slot = { width: metrics.blockWidth, height: blockHeight(block) };
  const clockPort = findClockPort(block);
  const io = block.kind === "io" ? block.io_direction ?? null : null;
  if (style === "card") {
    return {
      shape: "box",
      gate: null,
      slot,
      body: { x: 0, y: 0, width: slot.width, height: slot.height },
      outline: [],
      outlineExtra: [],
      bubble: null,
      pinLength: 0,
      portInside: false,
      titleHeight: metrics.titleHeight,
      clockPort,
      io,
    };
  }
  const gate = gateFor(block);
  const radius = metrics.bubbleRadius;
  if (gate !== null) {
    const w = Math.min(metrics.gateWidth, slot.width - metrics.pinLength * 2);
    const h = Math.max(24, slot.height - metrics.gateInset * 2);
    const body: Rect = {
      x: (slot.width - w) / 2,
      y: (slot.height - h) / 2,
      width: w,
      height: h,
    };
    const negated = gate === "nand" || gate === "nor" || gate === "not";
    const bubble = negated ? { x: body.x + w + radius + 1, y: body.y + h / 2 } : null;
    let outline: PathCommand[];
    if (gate === "and" || gate === "nand") {
      outline = andShape(w, h);
    } else if (gate === "not") {
      outline = notShape(w, h);
    } else {
      outline = orShape(w, h);
    }
    return {
      shape: "gate",
      gate,
      slot,
      body,
      outline,
      outlineExtra: gate === "xor" ? xorBackArc(w, h, 5) : [],
      bubble,
      pinLength: body.x,
      portInside: false,
      titleHeight: 0,
      clockPort,
      io,
    };
  }
  if (block.kind === "mux") {
    const w = Math.min(metrics.muxWidth, slot.width - metrics.pinLength * 2);
    const h = Math.max(24, slot.height - metrics.gateInset);
    const body: Rect = {
      x: (slot.width - w) / 2,
      y: (slot.height - h) / 2,
      width: w,
      height: h,
    };
    return {
      shape: "mux",
      gate: null,
      slot,
      body,
      outline: muxShape(w, h),
      outlineExtra: [],
      bubble: null,
      pinLength: body.x,
      portInside: true,
      titleHeight: 0,
      clockPort,
      io,
    };
  }
  const inset = metrics.pinLength;
  return {
    shape: "box",
    gate: null,
    slot,
    body: { x: inset, y: 0, width: Math.max(8, slot.width - inset * 2), height: slot.height },
    outline: [],
    outlineExtra: [],
    bubble: null,
    pinLength: inset,
    portInside: true,
    titleHeight: 0,
    clockPort,
    io,
  };
}
