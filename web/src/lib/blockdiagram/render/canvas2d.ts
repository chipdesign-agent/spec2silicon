/**
 * Canvas 2D 渲染器：唯一与像素打交道的模块。
 *
 * - 屏幕空间绘制：`screen = world * k + offset`，线宽/字号/端口直径固定为屏幕像素；
 * - rAF 合批 + 脏区域裁剪；`invalidate(region)` 的 region 是世界坐标；
 * - devicePixelRatio 由 `setSize` 传入，内部缩放画布而不改世界坐标；
 * - LOD：完整块 → 省略端口/文字 → 色块；连线在极小时退化为直线；
 * - 颜色全部来自 `palette`（运行时从 CSS 变量读取），本文件没有色值字面量。
 *
 * 命中测试与绘制共用 `geometry.ts` 的锚点/路径，保证"看到哪就点到哪"。
 */
import type { CanvasBlock, CanvasDoc, CanvasIssue, CanvasNet, Point, Rect } from "../types";
import { rectFromPoints } from "../spatial";
import { LOD, lodFor, screenToWorld, visibleWorldRect, worldToScreen } from "../viewport";
import { channelOffsets, distanceToWire, netPorts, portAnchor, wireDirection, wireEnds, wireLength, wirePointAt, wirePoints, wireShape, type WireShape } from "./geometry";
import { CANVAS_METRICS, type CanvasMetrics } from "./metrics";
import { junctionPoints } from "./routing";
import { kindBadge, portLabel, symbolFor, type PathCommand, type SymbolDef } from "./symbols";
import { emptyHover } from "./types";
import type { HoverState, Palette, PortHit, RenderScene, Renderer, SymbolStyle } from "./types";

const CLOCK_NAME = /^(clk|clock)$|(^|_)clk($|_)/i;
const RESET_NAME = /^(rst|reset|rst_n|resetn|arst)$|(^|_)(rst|reset)(_n)?($|_)/i;

/** 总线宽/网名标签延迟到块之后绘制，避免被块体或块名截断。 */
interface WireLabel {
  shape: WireShape;
  label: string;
  alpha: number;
  /** 落笔位置（世界坐标），已避开块体。 */
  at: Point;
  /** 总线：画斜杠 + 位宽；单线：只写网名。 */
  bus: boolean;
}

export interface Canvas2DOptions {
  metrics?: CanvasMetrics;
  /** 注入帧调度便于测试；默认使用全局 requestAnimationFrame。 */
  requestFrame?: (callback: FrameRequestCallback) => number;
  cancelFrame?: (handle: number) => void;
}

function defaultRequestFrame(): ((callback: FrameRequestCallback) => number) | null {
  if (typeof requestAnimationFrame === "function") {
    return (callback) => requestAnimationFrame(callback);
  }
  return null;
}

function defaultCancelFrame(): ((handle: number) => void) | null {
  if (typeof cancelAnimationFrame === "function") {
    return (handle) => cancelAnimationFrame(handle);
  }
  return null;
}

function unionRect(a: Rect | null, b: Rect): Rect {
  if (a === null) {
    return { ...b };
  }
  const minX = Math.min(a.x, b.x);
  const minY = Math.min(a.y, b.y);
  const maxX = Math.max(a.x + a.width, b.x + b.width);
  const maxY = Math.max(a.y + a.height, b.y + b.height);
  return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
}

/** 两个世界坐标矩形是否相交（标签避让用，不考虑边界相接）。 */
function rectsOverlap(a: Rect, b: Rect): boolean {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

function isClockName(name: string): boolean {
  return CLOCK_NAME.test(name);
}

function isResetName(name: string): boolean {
  return RESET_NAME.test(name);
}

export class Canvas2DRenderer implements Renderer {
  readonly kind = "canvas2d" as const;

  private readonly canvas: HTMLCanvasElement;
  private readonly metrics: CanvasMetrics;
  private readonly requestFrame: ((callback: FrameRequestCallback) => number) | null;
  private readonly cancelFrame: ((handle: number) => void) | null;
  private context: CanvasRenderingContext2D | null = null;
  private scene: RenderScene | null = null;
  private width = 0;
  private height = 0;
  private dpr = 1;
  private fullDirty = true;
  private dirtyRegion: Rect | null = null;
  private frame: number | null = null;
  private disposed = false;
  private orderCache: { doc: CanvasDoc; index: Map<string, number> } | null = null;
  private channelCache: { doc: CanvasDoc; style: SymbolStyle; map: Map<string, number> } | null = null;
  /** 当前 scope 里被连线占用的端口（`block:port`），用于画实心/空心引脚。 */
  private portCache: { doc: CanvasDoc; scope: string | null; connected: Set<string> } | null = null;
  /** 本帧已占用的标签矩形（世界坐标）：网名/位宽标签不互相覆盖。 */
  private labelBoxes: Rect[] = [];

  constructor(canvas: HTMLCanvasElement, options: Canvas2DOptions = {}) {
    this.canvas = canvas;
    this.metrics = options.metrics ?? CANVAS_METRICS;
    this.requestFrame = options.requestFrame ?? defaultRequestFrame();
    this.cancelFrame = options.cancelFrame ?? defaultCancelFrame();
    try {
      this.context = canvas.getContext("2d");
    } catch {
      this.context = null;
    }
  }

  setScene(scene: RenderScene): void {
    this.scene = scene;
    this.invalidate();
  }

  setSize(cssWidth: number, cssHeight: number, dpr: number): void {
    const width = Number.isFinite(cssWidth) ? Math.max(0, cssWidth) : 0;
    const height = Number.isFinite(cssHeight) ? Math.max(0, cssHeight) : 0;
    const ratio = Number.isFinite(dpr) && dpr > 0 ? dpr : 1;
    if (width === this.width && height === this.height && ratio === this.dpr) {
      return;
    }
    this.width = width;
    this.height = height;
    this.dpr = ratio;
    this.canvas.width = Math.max(1, Math.round(width * ratio));
    this.canvas.height = Math.max(1, Math.round(height * ratio));
    if (this.canvas.style !== undefined) {
      this.canvas.style.width = `${width}px`;
      this.canvas.style.height = `${height}px`;
    }
    this.invalidate();
  }

  invalidate(region?: Rect): void {
    if (region === undefined) {
      this.fullDirty = true;
      this.dirtyRegion = null;
    } else {
      this.dirtyRegion = unionRect(this.dirtyRegion, region);
    }
    this.schedule();
  }

  flush(): void {
    if (this.disposed) {
      return;
    }
    if (this.frame !== null) {
      this.cancelFrame?.(this.frame);
      this.frame = null;
    }
    const ctx = this.context;
    if (ctx === null) {
      return;
    }
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    const scene = this.scene;
    const full = this.fullDirty;
    const region = this.dirtyRegion;
    this.fullDirty = false;
    this.dirtyRegion = null;
    if (this.width <= 0 || this.height <= 0) {
      return;
    }
    if (scene === null) {
      ctx.clearRect(0, 0, this.width, this.height);
      return;
    }
    if (!full && region === null) {
      return;
    }
    let clipped = false;
    if (full) {
      ctx.clearRect(0, 0, this.width, this.height);
      ctx.fillStyle = scene.palette.background;
      ctx.fillRect(0, 0, this.width, this.height);
    } else if (region !== null) {
      const topLeft = worldToScreen(scene.viewport, region);
      const bottomRight = worldToScreen(scene.viewport, {
        x: region.x + region.width,
        y: region.y + region.height,
      });
      const screenRect = rectFromPoints(topLeft, bottomRight);
      ctx.save();
      ctx.beginPath();
      ctx.rect(screenRect.x, screenRect.y, screenRect.width, screenRect.height);
      ctx.clip();
      clipped = true;
      ctx.fillStyle = scene.palette.background;
      ctx.fillRect(screenRect.x, screenRect.y, screenRect.width, screenRect.height);
    }
    if (scene.viewport.k <= 0) {
      if (clipped) {
        ctx.restore();
      }
      return;
    }
    const world = visibleWorldRect(scene.viewport, { width: this.width, height: this.height });
    this.drawGrid(ctx, scene, world);
    this.labelBoxes = [];
    const busLabels = this.drawNets(ctx, scene, world);
    this.drawBlocks(ctx, scene, world);
    if (scene.style === "schematic" && scene.viewport.k >= LOD.ports) {
      this.drawJunctions(ctx, scene, world);
    }
    this.drawFocusedPins(ctx, scene);
    // 总线名/网名最后画：既不被打块盖住，也不抢在交点前面。
    this.drawBusLabels(ctx, scene, busLabels);
    if (clipped) {
      ctx.restore();
    }
  }

  hitTestBlock(screen: Point, slack = 0): string | null {
    const scene = this.scene;
    if (scene === null) {
      return null;
    }
    const world = screenToWorld(scene.viewport, screen);
    const radius = Math.max(0, slack) / scene.viewport.k;
    const entries = scene.index.blocks.queryPoint(world.x, world.y, radius);
    const order = this.orderIndex(scene);
    let best: string | null = null;
    let bestOrder = Number.NEGATIVE_INFINITY;
    for (const entry of entries) {
      const value = order.get(entry.id) ?? 0;
      if (value > bestOrder) {
        bestOrder = value;
        best = entry.id;
      }
    }
    return best;
  }

  hitTestNet(screen: Point, slack = 0): string | null {
    const scene = this.scene;
    if (scene === null) {
      return null;
    }
    const world = screenToWorld(scene.viewport, screen);
    const radius = Math.max(0, slack) / scene.viewport.k;
    const tolerance = radius + this.metrics.wireWidth / 2;
    const entries = scene.index.nets.queryPoint(world.x, world.y, radius + this.metrics.wireWidth);
    let best: string | null = null;
    let bestDistance = Number.POSITIVE_INFINITY;
    for (const entry of entries) {
      const net = scene.doc.nets[entry.id];
      if (net === undefined) {
        continue;
      }
      const shape = wireShape(scene.doc, net, scene.style, this.metrics, { offset: this.channelOffset(net.id, scene) });
      if (shape === null) {
        continue;
      }
      const distance = distanceToWire(shape, world);
      if (distance <= tolerance && distance < bestDistance) {
        bestDistance = distance;
        best = entry.id;
      }
    }
    return best;
  }

  hitTestPort(screen: Point, slack = 0): PortHit | null {
    const scene = this.scene;
    if (scene === null) {
      return null;
    }
    const radius = Math.max(this.metrics.portHitDiameter / 2, Math.max(0, slack));
    const world = screenToWorld(scene.viewport, screen);
    const worldSlack = radius / scene.viewport.k;
    const candidates = scene.index.blocks.queryPoint(world.x, world.y, worldSlack + this.metrics.blockWidth);
    let best: PortHit | null = null;
    let bestDistance = Number.POSITIVE_INFINITY;
    for (const entry of candidates) {
      const block = scene.doc.blocks[entry.id];
      if (block === undefined) {
        continue;
      }
      for (const port of block.ports) {
        const anchor = portAnchor(block, port.id, scene.style, { metrics: this.metrics });
        if (anchor === null) {
          continue;
        }
        const onScreen = worldToScreen(scene.viewport, anchor.pin);
        const distance = Math.hypot(onScreen.x - screen.x, onScreen.y - screen.y);
        if (distance <= radius && distance < bestDistance) {
          bestDistance = distance;
          best = { block: block.id, port: port.id, direction: port.direction, point: anchor.pin };
        }
      }
    }
    return best;
  }

  screenToWorld(screen: Point): Point {
    return this.scene === null ? { ...screen } : screenToWorld(this.scene.viewport, screen);
  }

  worldToScreen(world: Point): Point {
    return this.scene === null ? { ...world } : worldToScreen(this.scene.viewport, world);
  }

  dispose(): void {
    if (this.frame !== null) {
      this.cancelFrame?.(this.frame);
      this.frame = null;
    }
    this.disposed = true;
    this.scene = null;
    this.context = null;
  }

  private schedule(): void {
    if (this.disposed || this.frame !== null || this.requestFrame === null) {
      return;
    }
    this.frame = this.requestFrame(() => {
      this.frame = null;
      this.flush();
    });
  }

  private orderIndex(scene: RenderScene): Map<string, number> {
    if (this.orderCache !== null && this.orderCache.doc === scene.doc) {
      return this.orderCache.index;
    }
    const index = new Map<string, number>();
    scene.doc.block_order.forEach((id, position) => index.set(id, position));
    this.orderCache = { doc: scene.doc, index };
    return index;
  }

  // ---------------------------------------------------------------- 绘制

  private drawGrid(ctx: CanvasRenderingContext2D, scene: RenderScene, world: Rect): void {
    if (!scene.showGrid || scene.viewport.k < LOD.grid) {
      return;
    }
    const step = this.gridStep(scene.viewport.k);
    const major = step * this.metrics.gridMajorEvery;
    const toX = (x: number): number => x * scene.viewport.k + scene.viewport.x;
    const toY = (y: number): number => y * scene.viewport.k + scene.viewport.y;
    const startX = Math.floor(world.x / step) * step;
    const endX = world.x + world.width;
    const startY = Math.floor(world.y / step) * step;
    const endY = world.y + world.height;
    ctx.lineWidth = 1;
    ctx.setLineDash([]);
    ctx.strokeStyle = scene.palette.grid;
    ctx.beginPath();
    for (let x = startX; x <= endX; x += step) {
      if (Math.abs(x % major) < 1e-6) {
        continue;
      }
      const sx = Math.round(toX(x)) + 0.5;
      ctx.moveTo(sx, 0);
      ctx.lineTo(sx, this.height);
    }
    for (let y = startY; y <= endY; y += step) {
      if (Math.abs(y % major) < 1e-6) {
        continue;
      }
      const sy = Math.round(toY(y)) + 0.5;
      ctx.moveTo(0, sy);
      ctx.lineTo(this.width, sy);
    }
    ctx.stroke();
    ctx.strokeStyle = scene.palette.gridMajor;
    ctx.beginPath();
    for (let x = startX; x <= endX; x += step) {
      if (Math.abs(x % major) >= 1e-6) {
        continue;
      }
      const sx = Math.round(toX(x)) + 0.5;
      ctx.moveTo(sx, 0);
      ctx.lineTo(sx, this.height);
    }
    for (let y = startY; y <= endY; y += step) {
      if (Math.abs(y % major) >= 1e-6) {
        continue;
      }
      const sy = Math.round(toY(y)) + 0.5;
      ctx.moveTo(0, sy);
      ctx.lineTo(this.width, sy);
    }
    ctx.stroke();
  }

  private gridStep(k: number): number {
    let step = this.metrics.gridStep;
    while (step * k < this.metrics.gridMinScreenStep) {
      step *= this.metrics.gridMajorEvery;
    }
    return step;
  }

  private drawNets(ctx: CanvasRenderingContext2D, scene: RenderScene, world: Rect): WireLabel[] {
    const selectedBlocks = new Set(scene.selection.blocks);
    const entries = scene.index.nets.queryRect(world);
    const focused: CanvasNet[] = [];
    const rest: CanvasNet[] = [];
    for (const entry of entries) {
      const net = scene.doc.nets[entry.id];
      if (net === undefined) {
        continue;
      }
      if (net.id === scene.selection.net || net.id === scene.hover.net) {
        focused.push(net);
      } else {
        rest.push(net);
      }
    }
    const labels: WireLabel[] = [];
    if (scene.viewport.k < LOD.nets) {
      // 极小缩放：普通线批量成一条路径，只对选中/悬停/错误线单独上色。
      const all = [...rest, ...focused];
      const broken = new Set<string>();
      for (const issue of scene.issues) {
        if (issue.severity === "error" && issue.net_id !== undefined) {
          broken.add(issue.net_id);
        }
      }
      this.drawNetsBrief(ctx, scene, all);
      for (const net of all) {
        if (net.id === scene.selection.net || net.id === scene.hover.net || broken.has(net.id)) {
          this.drawNet(ctx, scene, net, selectedBlocks, labels);
        }
      }
      return labels;
    }
    for (const net of rest) {
      this.drawNet(ctx, scene, net, selectedBlocks, labels);
    }
    for (const net of focused) {
      this.drawNet(ctx, scene, net, selectedBlocks, labels);
    }
    return labels;
  }

  /** LOD.nets 以下：所有普通线合到一条路径上一次描边，避免两万次 stroke。 */
  private drawNetsBrief(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    nets: readonly CanvasNet[],
  ): void {
    ctx.save();
    ctx.strokeStyle = scene.palette.wire;
    ctx.lineWidth = this.metrics.wireWidth;
    ctx.lineCap = "butt";
    ctx.lineJoin = "miter";
    ctx.setLineDash([]);
    ctx.beginPath();
    let drawn = 0;
    for (const net of nets) {
      const ends = wireEnds(scene.doc, net, this.metrics);
      if (ends === null) {
        continue;
      }
      const from = worldToScreen(scene.viewport, ends.from);
      const to = worldToScreen(scene.viewport, ends.to);
      ctx.moveTo(from.x, from.y);
      ctx.lineTo(to.x, to.y);
      drawn += 1;
    }
    if (drawn > 0) {
      ctx.stroke();
    }
    ctx.restore();
  }

  private drawNet(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    net: CanvasNet,
    selectedBlocks: ReadonlySet<string>,
    labels: WireLabel[],
  ): void {
    const ends = wireEnds(scene.doc, net, this.metrics);
    if (ends === null) {
      return;
    }
    // 极小时连线退化为直线（LOD.nets）：不路由、不画总线标记，省下大头光栅开销。
    const simple = scene.viewport.k < LOD.nets;
    const shape = simple ? null : wireShape(scene.doc, net, scene.style, this.metrics, { offset: this.channelOffset(net.id, scene) });
    if (!simple && shape === null) {
      return;
    }
    const ports = netPorts(scene.doc, net);
    const bus = ports !== null && Math.max(ports.from.width, ports.to.width) > 1;
    const clock = ports !== null && (isClockName(ports.from.name) || isClockName(ports.to.name));
    const reset = ports !== null && (isResetName(ports.from.name) || isResetName(ports.to.name));
    const selected = net.id === scene.selection.net;
    const hovered = net.id === scene.hover.net;
    const broken = scene.issues.some((issue) => issue.net_id === net.id && issue.severity === "error");
    const related = selectedBlocks.size === 0
      || selectedBlocks.has(net.from.block)
      || selectedBlocks.has(net.to.block);
    // 选块时把相连的线提亮成悬停色并加粗；选中别的线时其余线淡出。
    const connectedToSelection = !selected && !hovered && selectedBlocks.size > 0 && related;
    const dimmedByFocus = scene.selection.net !== null && !selected && !hovered;
    let color: string;
    if (selected) {
      color = scene.palette.selection;
    } else if (hovered) {
      color = scene.palette.accent;
    } else if (broken) {
      color = scene.palette.error;
    } else if (connectedToSelection) {
      color = scene.palette.accent;
    } else if (clock) {
      color = scene.palette.wireClock;
    } else if (reset) {
      color = scene.palette.wireReset;
    } else if (bus) {
      color = scene.palette.bus;
    } else {
      color = scene.palette.wire;
    }
    let alpha = 1;
    if (dimmedByFocus) {
      alpha = 0.3;
    } else if (!related && !selected && !hovered) {
      alpha = 0.3;
    }
    let width = bus ? this.metrics.busWidth : this.metrics.wireWidth;
    if (selected) {
      width = this.metrics.selectedWidth;
    } else if (hovered || connectedToSelection) {
      width = Math.max(width, this.metrics.hoverWidth);
    }
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.setLineDash(clock && !simple && scene.style === "schematic" ? [4, 3] : []);
    ctx.beginPath();
    if (shape === null) {
      const from = worldToScreen(scene.viewport, ends.from);
      const to = worldToScreen(scene.viewport, ends.to);
      ctx.moveTo(from.x, from.y);
      ctx.lineTo(to.x, to.y);
    } else if (shape.kind === "bezier") {
      const from = worldToScreen(scene.viewport, shape.from);
      const c1 = worldToScreen(scene.viewport, shape.c1);
      const c2 = worldToScreen(scene.viewport, shape.c2);
      const to = worldToScreen(scene.viewport, shape.to);
      ctx.moveTo(from.x, from.y);
      ctx.bezierCurveTo(c1.x, c1.y, c2.x, c2.y, to.x, to.y);
    } else {
      shape.points.forEach((point, index) => {
        const onScreen = worldToScreen(scene.viewport, point);
        if (index === 0) {
          ctx.moveTo(onScreen.x, onScreen.y);
        } else {
          ctx.lineTo(onScreen.x, onScreen.y);
        }
      });
    }
    ctx.stroke();
    ctx.setLineDash([]);
    if (shape !== null && ports !== null && ports.from.width !== ports.to.width && scene.viewport.k >= LOD.labels) {
      this.drawWidthMismatch(ctx, scene, shape);
    }
    if (shape !== null && bus && scene.viewport.k >= LOD.labels && ports !== null) {
      const label = portLabel(ports.from);
      ctx.font = `${this.metrics.fontLabel}px ${scene.palette.fontMono}`;
      const textWidth = ctx.measureText(label).width;
      const at = this.busLabelAnchor(scene, shape, textWidth);
      if (at !== null) {
        labels.push({ shape, label, alpha, at, bus: true });
      }
    }
    // 单线网名（clock/reset/使能等）：只在高倍长线上写，总线已由位宽标签覆盖。
    if (
      shape !== null
      && !bus
      && ports !== null
      && scene.showNetNames
      && scene.viewport.k >= LOD.detail
      && wireLength(shape) >= this.metrics.netLabelMinLength
    ) {
      const text = ports.from.name;
      ctx.font = `${this.metrics.fontLabel}px ${scene.palette.fontMono}`;
      const textWidth = ctx.measureText(text).width;
      const at = this.busLabelAnchor(scene, shape, textWidth);
      if (at !== null) {
        labels.push({ shape, label: text, alpha, at, bus: false });
      }
    }
    ctx.restore();
  }

  /**
   * 弯折线可能穿过块体；沿弧长找一个斜杠与文字都不会压到块体、
   * 也不会压到本帧已画标签的位置，找不到就不写名字。
   */
  private busLabelAnchor(scene: RenderScene, shape: WireShape, textWidth: number): Point | null {
    const k = scene.viewport.k;
    const width = textWidth / k + 14 / k;
    const height = (this.metrics.fontLabel + 8) / k;
    const offsets = [0.5, 0.45, 0.55, 0.4, 0.6, 0.35, 0.65, 0.3, 0.7, 0.25, 0.75, 0.2, 0.8];
    for (const t of offsets) {
      const point = wirePointAt(shape, t);
      const box = { x: point.x + 4 / k, y: point.y - height, width, height };
      if (scene.index.blocks.queryRect(box).length > 0) {
        continue;
      }
      if (this.labelBoxes.some((taken) => rectsOverlap(taken, box))) {
        continue;
      }
      this.labelBoxes.push(box);
      return point;
    }
    return null;
  }

  private drawBusLabels(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    labels: readonly WireLabel[],
  ): void {
    for (const item of labels) {
      ctx.save();
      ctx.globalAlpha = item.alpha;
      if (item.bus) {
        this.drawBusMark(ctx, scene, item.shape, item.label, item.at);
      } else {
        this.drawNetName(ctx, scene, item.label, item.at);
      }
      ctx.restore();
    }
  }

  /**
   * 单线网名：与端口名同一字体，背景描边保证压线时仍可读。
   * 填充用正文色而不是弱化色——深色主题下弱化色压在网格上几乎看不清。
   */
  private drawNetName(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    label: string,
    at: Point,
  ): void {
    const anchor = worldToScreen(scene.viewport, at);
    ctx.font = `${this.metrics.fontLabel}px ${scene.palette.fontMono}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "bottom";
    const x = Math.min(this.width - 6, anchor.x + 5);
    const y = Math.max(12, anchor.y - 3);
    ctx.lineWidth = 3;
    ctx.strokeStyle = scene.palette.background;
    ctx.strokeText(label, x, y);
    ctx.fillStyle = scene.palette.text;
    ctx.fillText(label, x, y);
  }

  private drawBusMark(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    shape: WireShape,
    label: string,
    at: Point,
  ): void {
    const anchor = worldToScreen(scene.viewport, at);
    const direction = wireDirection(shape, at);
    const length = Math.hypot(direction.x, direction.y) || 1;
    const nx = -direction.y / length;
    const ny = direction.x / length;
    const tick = this.metrics.busTick;
    ctx.strokeStyle = scene.palette.bus;
    ctx.lineWidth = this.metrics.wireWidth;
    ctx.beginPath();
    ctx.moveTo(anchor.x - nx * tick, anchor.y - ny * tick);
    ctx.lineTo(anchor.x + nx * tick, anchor.y + ny * tick);
    ctx.stroke();
    ctx.font = `${this.metrics.fontLabel}px ${scene.palette.fontMono}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "bottom";
    const x = Math.min(this.width - 6, anchor.x + 6);
    const y = Math.max(12, anchor.y - 4);
    ctx.lineWidth = 3;
    ctx.strokeStyle = scene.palette.background;
    ctx.strokeText(label, x, y);
    ctx.fillStyle = scene.palette.text;
    ctx.fillText(label, x, y);
  }

  private drawBlocks(ctx: CanvasRenderingContext2D, scene: RenderScene, world: Rect): void {
    const entries = scene.index.blocks.queryRect(world);
    const order = this.orderIndex(scene);
    const blocks: CanvasBlock[] = [];
    for (const entry of entries) {
      const block = scene.doc.blocks[entry.id];
      if (block !== undefined) {
        blocks.push(block);
      }
    }
    blocks.sort((a, b) => (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0));
    const lod = lodFor(scene.viewport.k);
    const focus = this.focusedNetBlocks(scene);
    for (const block of blocks) {
      const endpoint = focus !== null && (block.id === focus.from || block.id === focus.to);
      if (focus !== null && !endpoint) {
        // 选中一条线：只留两端块与这条网，其余整块淡出。
        ctx.save();
        ctx.globalAlpha = 0.3;
        this.drawBlock(ctx, scene, block, lod);
        ctx.restore();
        continue;
      }
      this.drawBlock(ctx, scene, block, lod);
      if (endpoint) {
        this.drawFocusRing(ctx, scene, block, lod);
      }
    }
  }

  /** 选中线的两端块：在槽位外画一圈 accent 高亮，和选块时的高亮颜色区分开。 */
  private drawFocusRing(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    block: CanvasBlock,
    lod: "solid" | "block" | "full",
  ): void {
    if (lod === "solid") {
      return;
    }
    const viewport = scene.viewport;
    const def = symbolFor(block, scene.style, this.metrics);
    const x = block.x * viewport.k + viewport.x;
    const y = block.y * viewport.k + viewport.y;
    ctx.save();
    ctx.strokeStyle = scene.palette.accent;
    ctx.lineWidth = this.metrics.hoverWidth;
    ctx.setLineDash([]);
    this.roundRect(ctx, x - 2, y - 2, def.slot.width * viewport.k + 4, def.slot.height * viewport.k + 4, this.metrics.cornerRadius * viewport.k + 2);
    ctx.stroke();
    ctx.restore();
  }

  /** 选中线的两端引脚：画 accent 圆圈，避免只看块看不到具体是哪个端口。 */
  private drawFocusedPins(ctx: CanvasRenderingContext2D, scene: RenderScene): void {
    const netId = scene.selection.net;
    if (netId === null) {
      return;
    }
    const net = scene.doc.nets[netId];
    if (net === undefined) {
      return;
    }
    ctx.save();
    ctx.strokeStyle = scene.palette.accent;
    ctx.lineWidth = this.metrics.hoverWidth;
    ctx.setLineDash([]);
    for (const ref of [net.from, net.to]) {
      const block = scene.doc.blocks[ref.block];
      if (block === undefined) {
        continue;
      }
      const anchor = portAnchor(block, ref.port, scene.style, { metrics: this.metrics });
      if (anchor === null) {
        continue;
      }
      const point = worldToScreen(scene.viewport, anchor.pin);
      ctx.beginPath();
      ctx.arc(point.x, point.y, this.metrics.portDiameter / 2 + 3, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.restore();
  }

  private focusedNetBlocks(scene: RenderScene): { from: string; to: string } | null {
    const netId = scene.selection.net;
    if (netId === null) {
      return null;
    }
    const net = scene.doc.nets[netId];
    if (net === undefined) {
      return null;
    }
    return { from: net.from.block, to: net.to.block };
  }

  private drawBlock(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    block: CanvasBlock,
    lod: "solid" | "block" | "full",
  ): void {
    const viewport = scene.viewport;
    const def = symbolFor(block, scene.style, this.metrics);
    const x = block.x * viewport.k + viewport.x;
    const y = block.y * viewport.k + viewport.y;
    const w = def.slot.width * viewport.k;
    const h = def.slot.height * viewport.k;
    if (w < 0.5 || h < 0.5) {
      return;
    }
    const selected = scene.selection.blocks.includes(block.id);
    const hovered = scene.hover.block === block.id;
    const type = scene.palette.kind[block.kind];
    if (lod === "solid") {
      ctx.fillStyle = selected ? scene.palette.selection : type.fill;
      ctx.fillRect(x, y, w, h);
      return;
    }
    if (scene.style === "card") {
      this.drawCard(ctx, scene, block, def, x, y, w, h, lod);
    } else {
      this.drawSchematic(ctx, scene, block, def, x, y, w, h, lod);
    }
    if (selected || hovered) {
      ctx.strokeStyle = selected ? scene.palette.selection : scene.palette.accent;
      ctx.lineWidth = selected ? this.metrics.selectedWidth : this.metrics.hoverWidth;
      ctx.setLineDash([]);
      this.roundRect(ctx, x - 2, y - 2, w + 4, h + 4, this.metrics.cornerRadius * viewport.k + 2);
      ctx.stroke();
    } else if (this.touchesHoveredNet(scene, block.id)) {
      // 悬停连线时，把两端块一并圈出来：高亮基于真实连接关系，不看图形距离。
      ctx.strokeStyle = scene.palette.accent;
      ctx.lineWidth = this.metrics.wireWidth;
      ctx.setLineDash([4, 3]);
      this.roundRect(ctx, x - 3, y - 3, w + 6, h + 6, this.metrics.cornerRadius * viewport.k + 3);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    const issue = this.blockIssue(scene.issues, block.id);
    if (issue !== null) {
      const color = issue === "error" ? scene.palette.error : scene.palette.warning;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x + w - 6, y + 6, 4, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  private drawCard(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    block: CanvasBlock,
    def: SymbolDef,
    x: number,
    y: number,
    w: number,
    h: number,
    lod: "block" | "full",
  ): void {
    const palette = scene.palette;
    const k = scene.viewport.k;
    const type = palette.kind[block.kind];
    const radius = this.metrics.cornerRadius * k;
    this.roundRect(ctx, x, y, w, h, radius);
    ctx.fillStyle = type.fill;
    ctx.fill();
    ctx.strokeStyle = type.stroke;
    ctx.lineWidth = 1;
    ctx.stroke();
    const titleHeight = Math.min(h, this.metrics.titleHeight * k);
    ctx.save();
    ctx.beginPath();
    this.roundRect(ctx, x, y, w, h, radius);
    ctx.clip();
    ctx.fillStyle = palette.titleFill;
    ctx.fillRect(x, y, w, titleHeight);
    ctx.restore();
    ctx.strokeStyle = type.stroke;
    ctx.beginPath();
    ctx.moveTo(x, y + titleHeight + 0.5);
    ctx.lineTo(x + w, y + titleHeight + 0.5);
    ctx.stroke();
    const icon = Math.min(Math.max(titleHeight - 8, 0), 18);
    let textLeft = x + 8;
    if (icon >= 8) {
      ctx.fillStyle = palette.panel;
      ctx.strokeStyle = type.stroke;
      ctx.lineWidth = 1;
      this.roundRect(ctx, x + 6, y + (titleHeight - icon) / 2, icon, icon, 3);
      ctx.fill();
      ctx.stroke();
      if (icon >= 12) {
        this.drawKindGlyph(ctx, block, x + 6 + (icon - 11) / 2, y + (titleHeight - 11) / 2, 11, type.stroke);
      } else {
        ctx.fillStyle = palette.textMuted;
        ctx.font = `${Math.max(8, icon - 4)}px ${palette.fontMono}`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(kindBadge(block.kind), x + 6 + icon / 2, y + titleHeight / 2);
      }
      textLeft = x + 6 + icon + 6;
    }
    ctx.fillStyle = palette.text;
    ctx.font = `${this.metrics.fontTitle}px ${palette.fontUi}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(this.fit(ctx, block.name, x + w - textLeft - 8), textLeft, y + titleHeight / 2);
    if (k >= LOD.detail) {
      ctx.fillStyle = palette.textMuted;
      ctx.font = `${this.metrics.fontLabel}px ${palette.fontMono}`;
      ctx.fillText(
        this.fit(ctx, this.blockDetail(block), x + w - 16),
        x + 8,
        y + titleHeight + (this.metrics.portRowStart - this.metrics.titleHeight) / 2 * k,
      );
    }
    if (lod === "full") {
      this.drawPorts(ctx, scene, block, def, "card", k);
    }
  }

  private drawSchematic(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    block: CanvasBlock,
    def: SymbolDef,
    x: number,
    y: number,
    w: number,
    h: number,
    lod: "block" | "full",
  ): void {
    const palette = scene.palette;
    const k = scene.viewport.k;
    const bodyX = x + def.body.x * k;
    const bodyY = y + def.body.y * k;
    const bodyW = def.body.width * k;
    const bodyH = def.body.height * k;
    // 方框用 kind 令牌着色，门/Mux 保持单色标准轮廓：两类符号一眼可分。
    const box = def.shape === "box";
    const type = palette.kind[block.kind];
    if (lod === "block") {
      ctx.fillStyle = box ? type.fill : palette.blockFill;
      ctx.fillRect(x, y, w, h);
      ctx.strokeStyle = box ? type.stroke : palette.blockStroke;
      ctx.lineWidth = 1;
      ctx.strokeRect(bodyX, bodyY, bodyW, bodyH);
      ctx.fillStyle = palette.text;
      ctx.font = `${this.metrics.fontBody}px ${palette.fontUi}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(this.fit(ctx, block.name, bodyW - 8), bodyX + bodyW / 2, bodyY + 12);
      return;
    }
    if (def.outline.length > 0) {
      ctx.beginPath();
      this.trace(ctx, def.outline, x, y, k);
      ctx.fillStyle = box ? type.fill : palette.background;
      ctx.fill();
      ctx.strokeStyle = box ? type.stroke : palette.wire;
      ctx.lineWidth = this.metrics.wireWidth;
      ctx.stroke();
      if (def.outlineExtra.length > 0) {
        ctx.beginPath();
        this.trace(ctx, def.outlineExtra, x, y, k);
        ctx.stroke();
      }
      if (def.bubble !== null) {
        ctx.beginPath();
        ctx.arc(x + def.bubble.x * k, y + def.bubble.y * k, this.metrics.bubbleRadius * k, 0, Math.PI * 2);
        ctx.fillStyle = palette.background;
        ctx.fill();
        ctx.strokeStyle = palette.wire;
        ctx.stroke();
      }
    } else {
      ctx.fillStyle = box ? type.fill : palette.background;
      ctx.fillRect(bodyX, bodyY, bodyW, bodyH);
      ctx.strokeStyle = box ? type.stroke : palette.wire;
      ctx.lineWidth = this.metrics.wireWidth;
      ctx.strokeRect(bodyX, bodyY, bodyW, bodyH);
    }
    this.drawPins(ctx, scene, block, def);
    if (def.clockPort !== null) {
      const anchor = portAnchor(block, def.clockPort, "schematic", { metrics: this.metrics, symbol: def });
      if (anchor !== null) {
        const edge = worldToScreen(scene.viewport, anchor.edge);
        const size = this.metrics.clockTriangle;
        ctx.strokeStyle = palette.wire;
        ctx.lineWidth = this.metrics.wireWidth;
        ctx.beginPath();
        ctx.moveTo(edge.x, edge.y - size);
        ctx.lineTo(edge.x + size, edge.y);
        ctx.lineTo(edge.x, edge.y + size);
        ctx.stroke();
      }
    }
    ctx.fillStyle = palette.text;
    ctx.font = `${this.metrics.fontBody}px ${palette.fontUi}`;
    ctx.textBaseline = "middle";
    const nameY = def.shape === "gate" ? bodyY - 6 : bodyY + 12;
    // 方框左上角放类型图标（矢量绘制，与工具栏图标同一语义）；门/Mux 轮廓已自解释。
    const glyphSize = 14;
    const withGlyph = box && scene.viewport.k >= LOD.labels && bodyW > glyphSize * 2 + 40;
    if (withGlyph) {
      this.drawKindGlyph(ctx, block, bodyX + 6, bodyY + 5, glyphSize, type.stroke);
      ctx.textAlign = "left";
      ctx.fillText(
        this.fit(ctx, block.name, bodyW - glyphSize - 24),
        bodyX + 6 + glyphSize + 6,
        nameY,
      );
    } else {
      ctx.textAlign = "center";
      ctx.fillText(this.fit(ctx, block.name, bodyW - 8), bodyX + bodyW / 2, nameY);
    }
    if (box) {
      this.drawKindHeader(ctx, scene, block, type, bodyX, bodyY, bodyW, bodyH);
    }
    this.drawPortNames(ctx, scene, block, def);
  }

  /**
   * 原理图方框的“标题条 + 类型角标”：块名与端口区之间一条分隔线，右下角贴一个
   * kind 色小标签（REG/CNT/RAM/FIFO/IN/OUT），跨在底边上不压端口名。
   * 门与 Mux 用标准轮廓区分，不加标签。
   */
  private drawKindHeader(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    block: CanvasBlock,
    type: { fill: string; stroke: string },
    bodyX: number,
    bodyY: number,
    bodyW: number,
    bodyH: number,
  ): void {
    const palette = scene.palette;
    const k = scene.viewport.k;
    const headerY = bodyY + (this.metrics.portRowStart - 12) * k;
    ctx.save();
    ctx.globalAlpha = 0.55;
    ctx.strokeStyle = type.stroke;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(bodyX, headerY);
    ctx.lineTo(bodyX + bodyW, headerY);
    ctx.stroke();
    ctx.restore();
    const badge = block.kind === "io"
      ? (block.io_direction === "output" ? "OUT" : "IN")
      : kindBadge(block.kind);
    ctx.font = `${this.metrics.fontLabel}px ${palette.fontMono}`;
    const tabW = ctx.measureText(badge).width + 10;
    const tabH = this.metrics.fontLabel + 4;
    if (bodyW < tabW + 14 || bodyH < tabH + this.metrics.fontLabel) {
      return;
    }
    const tabX = bodyX + bodyW - tabW;
    const tabY = bodyY + bodyH - tabH / 2;
    ctx.fillStyle = type.stroke;
    this.roundRect(ctx, tabX, tabY, tabW, tabH, 3);
    ctx.fill();
    ctx.fillStyle = palette.background;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(badge, tabX + tabW / 2, tabY + tabH / 2);
  }

  /**
   * 端口名与位宽：方框写在体内、与引脚同一行；门/Mux 的轮廓里没有空白，
   * 名字落在主体外的引脚线上方，并用背景描边压住穿过的线。
   */
  private drawPortNames(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    block: CanvasBlock,
    def: SymbolDef,
  ): void {
    const palette = scene.palette;
    const k = scene.viewport.k;
    const bodyX = (block.x + def.body.x) * k + scene.viewport.x;
    const bodyW = def.body.width * k;
    ctx.font = `${this.metrics.fontLabel}px ${palette.fontMono}`;
    for (const port of block.ports) {
      const anchor = portAnchor(block, port.id, "schematic", { metrics: this.metrics, symbol: def });
      if (anchor === null) {
        continue;
      }
      const text = portLabel(port);
      if (block.kind === "io" && text === block.name) {
        // 顶层端口块的块名就是端口名，框内不重复写两遍。
        continue;
      }
      const output = port.direction === "output";
      const pin = worldToScreen(scene.viewport, anchor.pin);
      if (def.portInside) {
        ctx.textBaseline = "middle";
        ctx.textAlign = output ? "right" : "left";
        ctx.fillStyle = palette.textMuted;
        ctx.fillText(this.fit(ctx, text, bodyW - 20), output ? bodyX + bodyW - 10 : bodyX + 10, pin.y);
        continue;
      }
      const edge = worldToScreen(scene.viewport, anchor.edge);
      ctx.textBaseline = "bottom";
      ctx.textAlign = output ? "left" : "right";
      const x = output ? edge.x + 4 : edge.x - 4;
      const y = pin.y - 3;
      ctx.lineWidth = 3;
      ctx.strokeStyle = palette.background;
      ctx.strokeText(text, x, y);
      ctx.fillStyle = palette.text;
      ctx.fillText(text, x, y);
    }
  }

  private drawPins(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    block: CanvasBlock,
    def: SymbolDef,
  ): void {
    const connected = this.connectedPorts(scene);
    ctx.save();
    ctx.lineWidth = this.metrics.wireWidth;
    ctx.lineCap = "round";
    for (const port of block.ports) {
      const anchor = portAnchor(block, port.id, "schematic", { metrics: this.metrics, symbol: def });
      if (anchor === null) {
        continue;
      }
      const edge = worldToScreen(scene.viewport, anchor.edge);
      const pin = worldToScreen(scene.viewport, anchor.pin);
      // 已连接引脚与连线同色；悬空引脚弱化成短虚线，和真实连线区分开。
      const linked = connected.has(`${block.id}:${port.id}`);
      ctx.strokeStyle = linked ? scene.palette.wire : scene.palette.textMuted;
      ctx.globalAlpha = linked ? 1 : 0.7;
      ctx.setLineDash(linked ? [] : [3, 3]);
      ctx.beginPath();
      ctx.moveTo(edge.x, edge.y);
      ctx.lineTo(pin.x, pin.y);
      ctx.stroke();
    }
    ctx.restore();
  }

  private drawPorts(
    ctx: CanvasRenderingContext2D,
    scene: RenderScene,
    block: CanvasBlock,
    def: SymbolDef,
    style: SymbolStyle,
    k: number,
  ): void {
    const palette = scene.palette;
    const radius = this.metrics.portDiameter / 2;
    const connected = this.connectedPorts(scene);
    ctx.setLineDash([]);
    for (const port of block.ports) {
      const anchor = portAnchor(block, port.id, style, { metrics: this.metrics, symbol: def });
      if (anchor === null) {
        continue;
      }
      const point = worldToScreen(scene.viewport, anchor.pin);
      // 已连接端口画实心点，悬空端口保持空心，卡片风格下也能看出接线状态。
      const linked = connected.has(`${block.id}:${port.id}`);
      ctx.beginPath();
      ctx.arc(point.x, point.y, radius, 0, Math.PI * 2);
      ctx.fillStyle = linked ? palette.wire : palette.background;
      ctx.fill();
      ctx.strokeStyle = linked ? palette.wire : palette.textMuted;
      ctx.lineWidth = 1;
      ctx.stroke();
      if (k < LOD.labels) {
        continue;
      }
      ctx.font = `${this.metrics.fontLabel}px ${palette.fontMono}`;
      ctx.fillStyle = palette.text;
      ctx.textBaseline = "middle";
      if (port.direction === "output") {
        ctx.textAlign = "right";
        ctx.fillText(this.fit(ctx, portLabel(port), this.metrics.blockWidth * k * 0.45), point.x - 8, point.y);
      } else {
        ctx.textAlign = "left";
        ctx.fillText(this.fit(ctx, portLabel(port), this.metrics.blockWidth * k * 0.45), point.x + 8, point.y);
      }
    }
  }

  private drawJunctions(ctx: CanvasRenderingContext2D, scene: RenderScene, world: Rect): void {
    const paths: Point[][] = [];
    for (const entry of scene.index.nets.queryRect(world)) {
      const net = scene.doc.nets[entry.id];
      if (net === undefined) {
        continue;
      }
      const shape = wireShape(scene.doc, net, scene.style, this.metrics, { offset: this.channelOffset(net.id, scene) });
      if (shape === null) {
        continue;
      }
      paths.push(wirePoints(shape));
    }
    const points = junctionPoints(paths);
    if (points.length === 0) {
      return;
    }
    ctx.fillStyle = scene.palette.wire;
    for (const point of points) {
      const onScreen = worldToScreen(scene.viewport, point);
      ctx.beginPath();
      ctx.arc(onScreen.x, onScreen.y, this.metrics.junctionRadius, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  // ---------------------------------------------------------------- 工具

  /** 通道偏移按 doc + 风格缓存：doc 不可变，换局/换风格时才重算。 */
  private channelOffset(netId: string, scene: RenderScene): number {
    const cache = this.channelCache;
    if (cache === null || cache.doc !== scene.doc || cache.style !== scene.style) {
      this.channelCache = {
        doc: scene.doc,
        style: scene.style,
        map: channelOffsets(scene.doc, scene.style, this.metrics),
      };
    }
    return this.channelCache?.map.get(netId) ?? 0;
  }

  /** 当前 scope 里被连线占用的端口（`block:port`）；doc 不可变，按 doc + scope 缓存。 */
  private connectedPorts(scene: RenderScene): ReadonlySet<string> {
    const cache = this.portCache;
    if (cache !== null && cache.doc === scene.doc && cache.scope === scene.scopeId) {
      return cache.connected;
    }
    const connected = new Set<string>();
    for (const net of Object.values(scene.doc.nets)) {
      if (net.scope_id !== scene.scopeId) {
        continue;
      }
      connected.add(`${net.from.block}:${net.from.port}`);
      connected.add(`${net.to.block}:${net.to.port}`);
    }
    this.portCache = { doc: scene.doc, scope: scene.scopeId, connected };
    return connected;
  }

  /**
   * 两端位宽不同：在连线中点盖一个错误色圆点，避免仅靠线色区分
   * （总线本来就是另一种颜色，不补标记用户看不出是位宽冲突）。
   */
  private drawWidthMismatch(ctx: CanvasRenderingContext2D, scene: RenderScene, shape: WireShape): void {
    const at = worldToScreen(scene.viewport, wirePointAt(shape, 0.5));
    const radius = this.metrics.fontLabel * 0.6 + 1;
    ctx.save();
    ctx.beginPath();
    ctx.arc(at.x, at.y, radius, 0, Math.PI * 2);
    ctx.fillStyle = scene.palette.error;
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = scene.palette.background;
    ctx.stroke();
    ctx.fillStyle = scene.palette.background;
    ctx.font = `bold ${this.metrics.fontLabel}px ${scene.palette.fontMono}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("!", at.x, at.y + 0.5);
    ctx.restore();
  }

  /**
   * 块类型矢量图标：统一 16×16 网格、约 1.5px 描边，按 size 等比缩放。
   * 语义与工具栏 `icons.tsx` 一致（同一套图形语言），直接画在 canvas 上避免图片资源。
   */
  private drawKindGlyph(
    ctx: CanvasRenderingContext2D,
    block: CanvasBlock,
    x: number,
    y: number,
    size: number,
    color: string,
  ): void {
    if (size < 6) {
      return;
    }
    const k = size / 16;
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(k, k);
    ctx.strokeStyle = color;
    ctx.lineWidth = Math.max(1.1, 1.5 / k);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.beginPath();
    switch (block.kind) {
      case "io": {
        // 输入：箭头从左边进入竖线；输出：箭头从左向右穿出竖线。
        if (block.io_direction === "output") {
          ctx.moveTo(3, 8);
          ctx.lineTo(12, 8);
          ctx.moveTo(9, 5);
          ctx.lineTo(12, 8);
          ctx.lineTo(9, 11);
          ctx.moveTo(3, 4);
          ctx.lineTo(3, 12);
        } else {
          ctx.moveTo(2, 8);
          ctx.lineTo(10, 8);
          ctx.moveTo(7, 5);
          ctx.lineTo(10, 8);
          ctx.lineTo(7, 11);
          ctx.moveTo(13, 4);
          ctx.lineTo(13, 12);
        }
        break;
      }
      case "register": {
        // D 触发器：方框 + 时钟输入的三角。
        ctx.rect(4, 3, 9, 10);
        ctx.moveTo(4, 10);
        ctx.lineTo(6.5, 11.2);
        ctx.lineTo(4, 12.4);
        break;
      }
      case "memory": {
        // SRAM：外框 + 两行存储单元 + 左侧地址列。
        ctx.rect(2.5, 3.5, 11, 9);
        ctx.moveTo(2.5, 6.5);
        ctx.lineTo(13.5, 6.5);
        ctx.moveTo(2.5, 9.5);
        ctx.lineTo(13.5, 9.5);
        ctx.moveTo(6, 3.5);
        ctx.lineTo(6, 12.5);
        break;
      }
      case "fifo": {
        // FIFO：队列槽位 + 出口箭头。
        ctx.rect(2.5, 4, 11, 8);
        ctx.moveTo(6.5, 4);
        ctx.lineTo(6.5, 12);
        ctx.moveTo(9.5, 4);
        ctx.lineTo(9.5, 12);
        break;
      }
      case "counter": {
        // 计数器：阶梯上升。
        ctx.moveTo(3, 13);
        ctx.lineTo(3, 9.5);
        ctx.lineTo(6.5, 9.5);
        ctx.lineTo(6.5, 6.5);
        ctx.lineTo(10, 6.5);
        ctx.lineTo(10, 3.5);
        ctx.lineTo(13, 3.5);
        break;
      }
      case "logic": {
        // 与门轮廓。
        ctx.moveTo(3.5, 4);
        ctx.lineTo(8, 4);
        ctx.bezierCurveTo(13, 4, 13, 12, 8, 12);
        ctx.lineTo(3.5, 12);
        ctx.closePath();
        break;
      }
      case "mux": {
        // 多路选择器梯形。
        ctx.moveTo(3, 3.5);
        ctx.lineTo(11, 6);
        ctx.lineTo(11, 10);
        ctx.lineTo(3, 12.5);
        ctx.closePath();
        break;
      }
      case "alu": {
        // ALU 三角。
        ctx.moveTo(3.5, 3.5);
        ctx.lineTo(3.5, 12.5);
        ctx.lineTo(13, 8);
        ctx.closePath();
        break;
      }
    }
    ctx.stroke();
    ctx.restore();
  }

  /** 悬停的连线是否连着这个块（两端任一）。 */
  private touchesHoveredNet(scene: RenderScene, blockId: string): boolean {
    if (scene.hover.net === null) {
      return false;
    }
    const net = scene.doc.nets[scene.hover.net];
    if (net === undefined) {
      return false;
    }
    return net.from.block === blockId || net.to.block === blockId;
  }

  private blockIssue(issues: readonly CanvasIssue[], blockId: string): "error" | "warning" | null {
    let result: "error" | "warning" | null = null;
    for (const issue of issues) {
      if (issue.block_id !== blockId || issue.severity === "info") {
        continue;
      }
      if (issue.severity === "error") {
        return "error";
      }
      result = "warning";
    }
    return result;
  }

  private blockDetail(block: CanvasBlock): string {
    const parts = [kindBadge(block.kind), `w${block.width}`];
    if (block.depth !== undefined) {
      parts.push(`d${block.depth}`);
    }
    if (block.collapsed) {
      parts.push("collapsed");
    }
    return parts.join(" · ");
  }

  private roundRect(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    radius: number,
  ): void {
    const r = Math.max(0, Math.min(radius, Math.min(w, h) / 2));
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  private trace(
    ctx: CanvasRenderingContext2D,
    commands: readonly PathCommand[],
    originX: number,
    originY: number,
    k: number,
  ): void {
    for (const command of commands) {
      switch (command.kind) {
        case "move":
          ctx.moveTo(originX + command.x * k, originY + command.y * k);
          break;
        case "line":
          ctx.lineTo(originX + command.x * k, originY + command.y * k);
          break;
        case "quad":
          ctx.quadraticCurveTo(
            originX + command.cx * k,
            originY + command.cy * k,
            originX + command.x * k,
            originY + command.y * k,
          );
          break;
        case "arc":
          ctx.arc(
            originX + command.cx * k,
            originY + command.cy * k,
            command.r * k,
            command.start,
            command.end,
            command.ccw,
          );
          break;
        case "close":
          ctx.closePath();
          break;
      }
    }
  }

  private fit(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string {
    if (maxWidth <= 8) {
      return "";
    }
    if (ctx.measureText(text).width <= maxWidth) {
      return text;
    }
    let candidate = text;
    while (candidate.length > 1 && ctx.measureText(`${candidate}…`).width > maxWidth) {
      candidate = candidate.slice(0, -1);
    }
    return `${candidate}…`;
  }
}

export function createCanvas2DRenderer(
  canvas: HTMLCanvasElement | null,
  options: Canvas2DOptions = {},
): Canvas2DRenderer | null {
  return canvas === null ? null : new Canvas2DRenderer(canvas, options);
}

export function emptySceneHover(): HoverState {
  return emptyHover();
}

export type { Palette };
