/**
 * 2D 块图 → 3D 场景：把 `RenderScene` 挤成实体，不复制任何布局/校验语义。
 *
 * 分层（世界单位，z 越大越靠近观察者）：
 * - 网格在 `STACK.grid`（略低于地面，避免与块底面抢深度）；
 * - 块主体 0 → `STACK.body`，标题盖板再到 `STACK.cap`；
 * - 端口柱从地面贯通到走线层（像 3D IC 的 via），走线带压在端口柱顶；
 * - 选中/悬停用外扩的半透明壳（highlight 批），不改原色，避免"选中就换色"。
 *
 * LOD 与 Canvas 2D 共用 `viewport.LOD` 阈值：看不见端口就不允许点端口。
 * 颜色一律来自 Palette 令牌经 `parseCssColor` 转换，本文件没有色值字面量。
 */
import { blockHeight } from "../doc";
import { LOD, visibleWorldRect } from "../viewport";
import { netTitle, portAnchor, wirePoints, wireShape } from "./geometry";
import { kindBadge, portLabel, symbolFor } from "./symbols";
import { CANVAS_METRICS, type CanvasMetrics } from "./metrics";
import { SceneQueryCache } from "./hitTest";
import { SceneBuilder, type Scene3D } from "../../gl/scene";
import { parseCssColor } from "./color";
import type { RgbaColor } from "./color";
import type { Point, Rect } from "../types";
import type { Palette, PortHit, RenderScene } from "./types";

/** 3D 堆叠高度（世界单位）。块槽位宽 190、最小高 64，这些量级看起来是"薄板"。 */
export const STACK = {
  grid: -4,
  body: 26,
  cap: 34,
  /** 走线层底 = 端口柱顶。 */
  wire: 44,
  wireTop: 50,
  /** 问题标记柱顶。 */
  marker: 42,
} as const;

export interface BlockScene3DView {
  yawDeg: number;
  pitchDeg: number;
}

export interface BlockScene3DOptions {
  metrics?: CanvasMetrics;
  /** 视口像素尺寸，用于可见区裁剪与网格步长（与 Canvas 2D 同一套规则）。 */
  size: { width: number; height: number };
  view?: BlockScene3DView;
  uint32Indices?: boolean;
  maxLabels?: number;
  cache?: SceneQueryCache;
}

export interface BlockScene3DResult {
  scene: Scene3D;
  /** `p:<block>:<port>` → 2D 端口命中结果（3D 拾取也要能拿到 direction/锚点）。 */
  portHits: Map<string, PortHit>;
  stats: {
    blocks: number;
    nets: number;
    ports: number;
    markers: number;
    /** 超出顶点预算后被降级成扁平块的数目（如实上报，不假装全画了）。 */
    skippedBlocks: number;
  };
}

const BLOCK_PREFIX = "b:";
const NET_PREFIX = "n:";
const PORT_PREFIX = "p:";
/** 单次构建的实体块上限：超出的块只画一个扁平板，仍然可点可看名字。 */
export const BLOCK_BUDGET = 2600;
/** 时钟网名判定与 Canvas 2D 用同一条规则（见 canvas2d.CLOCK_NAME）。 */
const CLOCK_NAME = /^(clk|clock)$|(^|_)clk($|_)/i;

export function blockPickId(blockId: string): string {
  return `${BLOCK_PREFIX}${blockId}`;
}

export function netPickId(netId: string): string {
  return `${NET_PREFIX}${netId}`;
}

export function portPickId(blockId: string, portId: string): string {
  return `${PORT_PREFIX}${blockId}:${portId}`;
}

export function pickIdToBlock(pickId: string): string | null {
  return pickId.startsWith(BLOCK_PREFIX) ? pickId.slice(BLOCK_PREFIX.length) : null;
}

export function pickIdToNet(pickId: string): string | null {
  return pickId.startsWith(NET_PREFIX) ? pickId.slice(NET_PREFIX.length) : null;
}

export function pickIdToPort(pickId: string): { block: string; port: string } | null {
  if (!pickId.startsWith(PORT_PREFIX)) {
    return null;
  }
  const rest = pickId.slice(PORT_PREFIX.length);
  const separator = rest.indexOf(":");
  if (separator < 0) {
    return null;
  }
  return { block: rest.slice(0, separator), port: rest.slice(separator + 1) };
}

/** 倾斜视角下可见地面区要往外扩：高度 H 的实体在俯角 p 下会占掉 H / sin(p) 的地面纵深。 */
export function cullRectFor(
  scene: RenderScene,
  size: { width: number; height: number },
  view?: BlockScene3DView,
  metrics: CanvasMetrics = CANVAS_METRICS,
): Rect {
  const base = visibleWorldRect(scene.viewport, size);
  const pitch = view?.pitchDeg ?? 90;
  const clamped = Math.min(90, Math.max(0, Number.isFinite(pitch) ? pitch : 90));
  const tilt = Math.max(0.2, Math.sin((clamped * Math.PI) / 180));
  const pad = STACK.wireTop / tilt + base.height * 0.05 + metrics.gridStep;
  return {
    x: base.x - pad,
    y: base.y - pad,
    width: base.width + pad * 2,
    height: base.height + pad * 2,
  };
}

function gridStepFor(k: number, metrics: CanvasMetrics): number {
  let step = metrics.gridStep;
  let guard = 0;
  while (step * k < metrics.gridMinScreenStep && guard < 8) {
    step *= metrics.gridMajorEvery;
    guard += 1;
  }
  return step;
}

function alpha(color: RgbaColor, multiplier: number): RgbaColor {
  const a = color[3] ?? 1;
  return [color[0] ?? 0, color[1] ?? 0, color[2] ?? 0, Math.max(0, Math.min(1, a * multiplier))];
}

/** 折线点列 → [x, y] 对，并去掉会退化 ribbon 法线的重复点。 */
function groundPath(points: readonly Point[]): Array<[number, number]> {
  const out: Array<[number, number]> = [];
  for (const point of points) {
    const last = out[out.length - 1];
    if (last !== undefined && Math.abs(last[0] - point.x) < 1e-6 && Math.abs(last[1] - point.y) < 1e-6) {
      continue;
    }
    out.push([point.x, point.y]);
  }
  return out;
}

/** 折线中点（放网名标签用）。 */
function midOf(points: ReadonlyArray<readonly [number, number]>): Point {
  let total = 0;
  for (let index = 1; index < points.length; index += 1) {
    const a = points[index - 1]!;
    const b = points[index]!;
    total += Math.hypot(b[0] - a[0], b[1] - a[1]);
  }
  if (total === 0) {
    const first = points[0] ?? [0, 0];
    return { x: first[0], y: first[1] };
  }
  let travelled = 0;
  for (let index = 1; index < points.length; index += 1) {
    const a = points[index - 1]!;
    const b = points[index]!;
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (length > 0 && travelled + length >= total / 2) {
      const ratio = (total / 2 - travelled) / length;
      return { x: a[0] + (b[0] - a[0]) * ratio, y: a[1] + (b[1] - a[1]) * ratio };
    }
    travelled += length;
  }
  const last = points[points.length - 1] ?? [0, 0];
  return { x: last[0], y: last[1] };
}

export function buildBlockScene3D(
  scene: RenderScene,
  options: BlockScene3DOptions,
): BlockScene3DResult {
  const metrics = options.metrics ?? CANVAS_METRICS;
  const cache = options.cache ?? new SceneQueryCache();
  const stats = { blocks: 0, nets: 0, ports: 0, markers: 0, skippedBlocks: 0 };
  const portHits = new Map<string, PortHit>();
  const builder = new SceneBuilder({
    uint32Indices: options.uint32Indices ?? true,
    maxLabels: options.maxLabels ?? 1200,
  });
  if (scene.viewport.k <= 0) {
    return { scene: builder.finish(), portHits, stats };
  }
  const k = scene.viewport.k;
  const world = cullRectFor(scene, options.size, options.view, metrics);
  const palette = scene.palette;
  const colors = paletteColors(palette);
  const selected = new Set(scene.selection.blocks);
  const focusedNet = scene.selection.net === null ? null : scene.doc.nets[scene.selection.net] ?? null;
  const focusEndpoints =
    scene.signalTrace?.blocks ?? (focusedNet === null ? null : new Set([focusedNet.from.block, focusedNet.to.block]));
  const connected = cache.connectedPorts(scene);

  addGroundGrid(builder, scene, world, metrics, colors);

  // 走线层：先铺线，块在其下，斜看时端口柱自然穿过走线层。
  for (const entry of scene.index.nets.queryRect(world)) {
    const net = scene.doc.nets[entry.id];
    if (net === undefined) {
      continue;
    }
    const shape = wireShape(scene.doc, net, scene.style, metrics, {
      offset: cache.channelOffset(net.id, scene, metrics),
    });
    if (shape === null) {
      continue;
    }
    const points = groundPath(wirePoints(shape));
    if (points.length < 2) {
      continue;
    }
    const ports = netPortsFor(scene, net);
    const bits = net.rtl?.width ?? (ports === null ? 1 : Math.max(ports.from.width, ports.to.width));
    const isSelected = scene.signalTrace?.nets.has(net.id) ?? (focusedNet?.id === net.id);
    const isHovered = scene.hover.net === net.id;
    const clock = ports !== null && CLOCK_NAME.test(ports.from.name);
    const color = isSelected ? colors.selection : isHovered ? colors.accent : clock ? colors.wireClock : colors.wire;
    const dim = focusEndpoints !== null && !isSelected && !isHovered ? 0.5 : 1;
    if (k >= LOD.nets) {
      builder.addRibbon(points, Math.max(1.2, (bits > 1 ? metrics.busWidth : metrics.wireWidth) * 1.6), STACK.wire, STACK.wireTop, alpha(color, dim), "wire", {
        pickId: netPickId(net.id),
        detail: net.id,
      });
    } else {
      // 极小比例：与 2D 一样退化成线，不再铺带，省下顶点。
      for (let index = 1; index < points.length; index += 1) {
        const a = points[index - 1]!;
        const b = points[index]!;
        builder.addSegment([a[0], a[1], STACK.wire], [b[0], b[1], STACK.wire], alpha(color, dim), "net");
      }
    }
    stats.nets += 1;
    if (scene.showNetNames && k >= LOD.text) {
      const title = netTitle(scene.doc, net);
      const mid = midOf(points);
      if (title !== null) {
        builder.addLabel({
          x: mid.x,
          y: mid.y,
          z: STACK.wireTop + 4,
          text: bits > 1 ? `${title} · bus` : title,
          sizePx: Math.round(metrics.fontLabel),
          color: colors.textMuted,
          align: "center",
          priority: isSelected ? 1 : 6,
        });
      }
    }
  }

  // 块。
  const blocks = visibleBlocks(scene, world, cache);
  for (const block of blocks) {
    const def = symbolFor(block, scene.style, metrics);
    const body =
      scene.style === "schematic"
        ? { x: block.x + def.body.x, y: block.y + def.body.y, width: def.body.width, height: def.body.height }
        : { x: block.x, y: block.y, width: def.slot.width, height: def.slot.height };
    const type = kindColors(palette, block.kind);
    const isSelected = selected.has(block.id);
    const isHovered = scene.hover.block === block.id;
    const dimmed = focusEndpoints !== null && !focusEndpoints.has(block.id);
    const fill = alpha(type.fill, dimmed ? 0.35 : 1);
    const overBudget = stats.blocks >= BLOCK_BUDGET;
    if (overBudget) {
      stats.skippedBlocks += 1;
      builder.addBox(block.x, block.y, metrics.blockWidth, blockHeight(block), 0, STACK.body, fill, "block-body", {
        pickId: blockPickId(block.id),
        detail: block.name,
      });
      stats.blocks += 1;
      continue;
    }
    builder.addBox(block.x, block.y, body.width, body.height, 0, STACK.body, fill, "block-body", {
      pickId: blockPickId(block.id),
      detail: block.name,
      topColor: alpha(type.stroke, dimmed ? 0.4 : 1),
    });
    if (k >= LOD.text) {
      builder.addBox(block.x, block.y, metrics.blockWidth, metrics.titleHeight, STACK.body, STACK.cap, alpha(isSelected || isHovered ? colors.titleActive : colors.title, dimmed ? 0.35 : 1), "block-title");
    }
    if (isSelected) {
      builder.addBox(block.x - 2, block.y - 2, metrics.blockWidth + 4, blockHeight(block) + 4, -1, STACK.cap + 2, alpha(colors.selection, 0.3), "highlight");
    } else if (isHovered) {
      builder.addBox(block.x - 1.5, block.y - 1.5, metrics.blockWidth + 3, blockHeight(block) + 3, -1, STACK.cap + 1.5, alpha(colors.accent, 0.24), "highlight");
    }
    stats.blocks += 1;

    if (k >= LOD.ports) {
      for (const port of block.ports) {
        const anchor = portAnchor(block, port.id, scene.style, { metrics, symbol: def });
        if (anchor === null) {
          continue;
        }
        const linked = connected.has(`${block.id}:${port.id}`);
        const color = port.direction === "output" ? colors.portOut : colors.portIn;
        builder.addBox(
          anchor.pin.x - 2.5,
          anchor.pin.y - 2.5,
          5,
          5,
          0,
          STACK.wire,
          alpha(color, dimmed ? 0.3 : linked ? 1 : 0.55),
          "port",
          { pickId: portPickId(block.id, port.id), detail: portLabel(port) },
        );
        portHits.set(portPickId(block.id, port.id), {
          block: block.id,
          port: port.id,
          direction: port.direction,
          point: anchor.pin,
        });
        stats.ports += 1;
        if (k >= LOD.labels) {
          const output = port.direction === "output";
          builder.addLabel({
            x: anchor.pin.x + (output ? 5 : -5),
            y: anchor.pin.y,
            z: STACK.wire + 3,
            text: portLabel(port),
            sizePx: Math.round(metrics.fontLabel),
            color: colors.textMuted,
            align: output ? "left" : "right",
            priority: 4,
          });
        }
      }
    }

    if (k >= LOD.text) {
      builder.addLabel({
        x: block.x + 4,
        y: block.y + metrics.titleHeight / 2,
        z: STACK.cap,
        text: block.name,
        sizePx: Math.round(metrics.fontTitle),
        color: colors.text,
        align: "left",
        priority: isSelected ? 0 : 2,
      });
    }
    if (k >= LOD.detail) {
      builder.addLabel({
        x: block.x + metrics.blockWidth - 4,
        y: block.y + metrics.titleHeight / 2,
        z: STACK.cap,
        text: kindBadge(block.kind),
        sizePx: Math.round(metrics.fontLabel),
        color: colors.textMuted,
        align: "right",
        priority: 3,
      });
    }
  }

  // 问题标记柱：与 2D 角标同一语义，落在块顶。
  for (const issue of scene.issues) {
    if (issue.block_id === null || (issue.severity !== "error" && issue.severity !== "warning")) {
      continue;
    }
    const block = scene.doc.blocks[issue.block_id];
    if (block === undefined || block.x + metrics.blockWidth < world.x || block.x > world.x + world.width) {
      continue;
    }
    const color = issue.severity === "error" ? colors.error : colors.warning;
    const right = block.ports.some((port) => port.direction === "output");
    const cx = block.x + (right ? metrics.blockWidth - 8 : 8);
    builder.addCylinder(cx, block.y + 8, 4, STACK.cap, STACK.marker, alpha(color, dimmed(focusEndpoints, block.id) ? 0.4 : 1), "pin");
    builder.addPickable({
      id: blockPickId(block.id),
      role: "pin",
      bounds: {
        minX: cx - 5,
        maxX: cx + 5,
        minY: block.y + 3,
        maxY: block.y + 13,
        minZ: STACK.cap,
        maxZ: STACK.marker,
      },
      detail: issue.message,
    });
    stats.markers += 1;
  }

  return { scene: builder.finish(), portHits, stats };
}

function dimmed(endpoints: ReadonlySet<string> | null, blockId: string): boolean {
  return endpoints !== null && !endpoints.has(blockId);
}

function visibleBlocks(scene: RenderScene, world: Rect, cache: SceneQueryCache) {
  const order = cache.orderIndex(scene);
  const blocks: Array<(typeof scene.doc.blocks)[string]> = [];
  for (const entry of scene.index.blocks.queryRect(world)) {
    const block = scene.doc.blocks[entry.id];
    if (block !== undefined) {
      blocks.push(block);
    }
  }
  return blocks.sort((a, b) => (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0));
}

interface PaletteColors {
  grid: RgbaColor;
  gridMajor: RgbaColor;
  text: RgbaColor;
  textMuted: RgbaColor;
  title: RgbaColor;
  titleActive: RgbaColor;
  wire: RgbaColor;
  wireClock: RgbaColor;
  accent: RgbaColor;
  selection: RgbaColor;
  error: RgbaColor;
  warning: RgbaColor;
  portIn: RgbaColor;
  portOut: RgbaColor;
}

function paletteColors(palette: Palette): PaletteColors {
  return {
    grid: parseCssColor(palette.grid, 0.7),
    gridMajor: parseCssColor(palette.gridMajor, 0.9),
    text: parseCssColor(palette.text),
    textMuted: parseCssColor(palette.textMuted),
    title: parseCssColor(palette.titleFill),
    titleActive: parseCssColor(palette.accent),
    wire: parseCssColor(palette.wire),
    wireClock: parseCssColor(palette.wireClock),
    accent: parseCssColor(palette.accent),
    selection: parseCssColor(palette.selection),
    error: parseCssColor(palette.error),
    warning: parseCssColor(palette.warning),
    portIn: parseCssColor(palette.bus),
    portOut: parseCssColor(palette.accent),
  };
}

function kindColors(palette: Palette, kind: keyof Palette["kind"]): { fill: RgbaColor; stroke: RgbaColor } {
  const entry = palette.kind[kind] ?? { fill: palette.blockFill, stroke: palette.blockStroke };
  return { fill: parseCssColor(entry.fill), stroke: parseCssColor(entry.stroke) };
}

function netPortsFor(
  scene: RenderScene,
  net: { from: { block: string; port: string }; to: { block: string; port: string } },
) {
  const from = scene.doc.blocks[net.from.block]?.ports.find((port) => port.id === net.from.port);
  const to = scene.doc.blocks[net.to.block]?.ports.find((port) => port.id === net.to.port);
  return from === undefined || to === undefined ? null : { from, to };
}

/** 地面网格：与 2D 同一套步长合并规则（细网格在屏幕上太密时按 gridMajorEvery 合并）。 */
function addGroundGrid(
  builder: SceneBuilder,
  scene: RenderScene,
  world: Rect,
  metrics: CanvasMetrics,
  colors: PaletteColors,
): void {
  if (!scene.showGrid || scene.viewport.k < LOD.grid) {
    return;
  }
  const step = gridStepFor(scene.viewport.k, metrics);
  const major = step * metrics.gridMajorEvery;
  const startX = Math.floor(world.x / step) * step;
  const startY = Math.floor(world.y / step) * step;
  const endX = world.x + world.width;
  const endY = world.y + world.height;
  const at = (value: number, modulus: number): boolean => Math.abs(value % modulus) < 1e-6;
  for (let x = startX; x <= endX; x += step) {
    const majorLine = at(x, major);
    builder.addSegment(
      [x, world.y, STACK.grid],
      [x, endY, STACK.grid],
      majorLine ? colors.gridMajor : colors.grid,
      majorLine ? "ruler" : "grid",
    );
  }
  for (let y = startY; y <= endY; y += step) {
    const majorLine = at(y, major);
    builder.addSegment(
      [world.x, y, STACK.grid],
      [endX, y, STACK.grid],
      majorLine ? colors.gridMajor : colors.grid,
      majorLine ? "ruler" : "grid",
    );
  }
}
