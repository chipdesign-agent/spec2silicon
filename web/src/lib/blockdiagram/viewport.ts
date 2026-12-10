/**
 * 视口变换与几何工具（纯函数）。
 *
 * 约定：screen = world * k + (x, y)。缩放以屏幕上的锚点为中心，
 * 因此先求锚点对应的世界坐标，改 k 后再让该世界点回到同一屏幕位置。
 */
import {
  BLOCK_WIDTH,
  GRID_STEP,
  blockHeight,
  listBlocks,
} from "./doc";
import type { CanvasDoc, Point, Rect, Size, Viewport } from "./types";

export const MIN_ZOOM = 0.05;
export const MAX_ZOOM = 3;
export const ZOOM_STEP = 1.2;
/**
 * 适配时的最小比例：低于此值块名会被截成省略号，
 * 因此宁可放大到可读、让用户平移，也不给一张"看不清的整图"。
 */
export const FIT_MIN_ZOOM = 0.6;

export function clampZoom(k: number): number {
  if (!Number.isFinite(k)) {
    return 1;
  }
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, k));
}

export function worldToScreen(viewport: Viewport, point: Point): Point {
  return { x: point.x * viewport.k + viewport.x, y: point.y * viewport.k + viewport.y };
}

export function screenToWorld(viewport: Viewport, point: Point): Point {
  const k = viewport.k === 0 ? 1 : viewport.k;
  return { x: (point.x - viewport.x) / k, y: (point.y - viewport.y) / k };
}

export function panBy(viewport: Viewport, dx: number, dy: number): Viewport {
  return { ...viewport, x: viewport.x + dx, y: viewport.y + dy };
}

/** 以屏幕锚点为中心缩放；返回的视口保证锚点下的世界坐标不动。 */
export function zoomAt(viewport: Viewport, anchor: Point, factor: number): Viewport {
  const nextK = clampZoom(viewport.k * factor);
  if (nextK === viewport.k) {
    return viewport;
  }
  const world = screenToWorld(viewport, anchor);
  return {
    k: nextK,
    x: anchor.x - world.x * nextK,
    y: anchor.y - world.y * nextK,
  };
}

export function zoomTo(viewport: Viewport, anchor: Point, k: number): Viewport {
  const nextK = clampZoom(k);
  if (nextK === viewport.k) {
    return viewport;
  }
  const world = screenToWorld(viewport, anchor);
  return { k: nextK, x: anchor.x - world.x * nextK, y: anchor.y - world.y * nextK };
}

/**
 * 滚轮增量 → 连续缩放倍率。
 * deltaMode：0=像素、1=行、2=页（Firefox 与部分设备），先换算成像素再套指数曲线，
 * 保证触控板与滚轮手感一致，也不会退化成"每格固定比例跳档"。
 */
export function wheelZoomFactor(deltaY: number, deltaMode = 0, pageHeight = 800): number {
  const pixels =
    deltaMode === 1 ? deltaY * 16 : deltaMode === 2 ? deltaY * Math.max(1, pageHeight) : deltaY;
  return Math.exp(-pixels * 0.0015);
}

export function visibleWorldRect(viewport: Viewport, size: Size): Rect {
  const topLeft = screenToWorld(viewport, { x: 0, y: 0 });
  const bottomRight = screenToWorld(viewport, { x: size.width, y: size.height });
  return {
    x: topLeft.x,
    y: topLeft.y,
    width: Math.max(0, bottomRight.x - topLeft.x),
    height: Math.max(0, bottomRight.y - topLeft.y),
  };
}

export function viewportCenter(viewport: Viewport, size: Size): Point {
  return screenToWorld(viewport, { x: size.width / 2, y: size.height / 2 });
}

/**
 * 适应屏幕：内容包围盒居中，留 padding；空图时给一个可用的默认比例。
 * minZoom 用于兜底可读性：内容比视口大时不再继续缩小，改为居中后允许平移。
 */
export function fitTo(content: Rect, size: Size, padding = 48, minZoom = 0): Viewport {
  if (size.width <= 0 || size.height <= 0) {
    return { x: padding, y: padding, k: 1 };
  }
  const usableWidth = Math.max(1, size.width - padding * 2);
  const usableHeight = Math.max(1, size.height - padding * 2);
  const width = Math.max(1, content.width);
  const height = Math.max(1, content.height);
  const fitted = Math.min(usableWidth / width, usableHeight / height);
  const k = clampZoom(Math.max(fitted, minZoom > 0 ? minZoom : fitted));
  return {
    k,
    x: (size.width - width * k) / 2 - content.x * k,
    y: (size.height - height * k) / 2 - content.y * k,
  };
}

/** 编辑器使用的适配：保证比例不低于 FIT_MIN_ZOOM，块名始终可读。 */
export function fitToReadable(content: Rect, size: Size, padding = 48): Viewport {
  return fitTo(content, size, padding, FIT_MIN_ZOOM);
}

export function snapValue(value: number, step: number = GRID_STEP): number {
  if (step <= 1) {
    return Math.round(value);
  }
  return Math.round(value / step) * step;
}

export function snapPoint(point: Point, step: number = GRID_STEP): Point {
  return { x: snapValue(point.x, step), y: snapValue(point.y, step) };
}

export function zoomPercent(viewport: Viewport): number {
  return Math.round(viewport.k * 100);
}

/**
 * 细节分级（LOD）。阈值集中在这里，渲染器与命中逻辑共用同一套判断，
 * 避免"看不见端口却能点到端口"。
 */
export const LOD = {
  /** 低于此比例只画色块，不画标题文字。 */
  text: 0.32,
  /** 低于此比例不画端口圆点与端口名。 */
  ports: 0.24,
  /** 低于此比例连线退化为直线且不画箭头。 */
  nets: 0.16,
  /** 高于此比例才画端口名与位宽标签。 */
  labels: 0.55,
  /** 高于此比例才画块的类型副标题。 */
  detail: 0.7,
  /** 低于此比例网格淡出。 */
  grid: 0.18,
} as const;

export type LodLevel = "solid" | "block" | "full";

export function lodFor(k: number): LodLevel {
  if (k < LOD.text) {
    return "solid";
  }
  if (k < LOD.labels) {
    return "block";
  }
  return "full";
}

/** 可见块的最小包围盒（世界坐标），用于 minimap 与 fit 的快速路径。 */
export function blocksBounds(doc: CanvasDoc, scopeId: string | null): Rect {
  const blocks = listBlocks(doc, scopeId);
  if (blocks.length === 0) {
    return { x: 0, y: 0, width: 800, height: 600 };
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
