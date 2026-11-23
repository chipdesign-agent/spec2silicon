/**
 * 正交连线与连接点。
 *
 * 第一版是三段式路由（水平-垂直-水平），只保证水平/垂直段，不做避障；
 * 模块是纯函数，输入/输出都是可结构化克隆的纯数据，可以直接搬进 Worker。
 * 后续替换成 ELK 或避障算法时，只需要换掉 `orthogonalRoute` 的实现。
 */
import type { Point } from "../types";

export interface RouteOptions {
  /** 水平余量不够时的绕行距离。 */
  gap?: number;
  /** 竖直段的通道偏移（世界单位）：平行走线按通道错开，不做避障。 */
  offset?: number;
}

const EPS = 0.5;

function distinct(points: Point[]): Point[] {
  const result: Point[] = [];
  for (const point of points) {
    const last = result[result.length - 1];
    if (last !== undefined && Math.abs(last.x - point.x) < EPS && Math.abs(last.y - point.y) < EPS) {
      continue;
    }
    result.push(point);
  }
  return result;
}

/**
 * 三段式路由的竖直段 x。`orthogonalRoute` 与通道分配（`channelOffsets`）共用，
 * 避免“算通道用的 midX”和“画线用的 midX”两处规则漂移。
 */
export function routeMidX(from: Point, to: Point, gap = 24): number {
  return to.x - from.x < gap * 2 ? Math.max(from.x, to.x) + gap : (from.x + to.x) / 2;
}

/**
 * 三段式正交折线：起点 → (midX, fromY) → (midX, toY) → 终点。
 * - 同一水平线：单段；
 * - 反向（to 在 from 左边）或水平距离太近：midX 取右侧留出 gap，避免线穿过块；
 * - `offset` 只平移竖直段，用于把共享同一 midX 的平行线错到不同通道。
 */
export function orthogonalRoute(from: Point, to: Point, options: RouteOptions = {}): Point[] {
  const gap = options.gap ?? 24;
  if (Math.abs(from.y - to.y) < EPS || Math.abs(from.x - to.x) < EPS) {
    return distinct([from, to]);
  }
  const midX = routeMidX(from, to, gap) + (options.offset ?? 0);
  return distinct([
    from,
    { x: midX, y: from.y },
    { x: midX, y: to.y },
    to,
  ]);
}

export interface Segment {
  from: Point;
  to: Point;
  horizontal: boolean;
}

export function segmentsOf(points: readonly Point[]): Segment[] {
  const segments: Segment[] = [];
  for (let index = 1; index < points.length; index += 1) {
    const from = points[index - 1];
    const to = points[index];
    if (from === undefined || to === undefined) {
      continue;
    }
    if (Math.abs(from.x - to.x) < EPS && Math.abs(from.y - to.y) < EPS) {
      continue;
    }
    segments.push({ from, to, horizontal: Math.abs(from.y - to.y) < EPS });
  }
  return segments;
}

/**
 * 连接点规则：只有三条及以上线在同一个端点（端口/分支点）汇合时才画实心节点。
 *
 * - 两条线只是交叉（都从中间穿过）：本模型里不构成连接 → 不画点；
 * - 一条线结束在另一条线中间（没有共享端口）：同样不构成连接 → 不画点；
 * - 同一条线自己的拐角不是端点，天然不参与。
 *
 * 数据模型的连接只存在于端口之间，所以“共享端点”是唯一的电气连接证据；
 * 不做避障时误重叠的线不应该被画成连接。
 */
export function junctionPoints(paths: ReadonlyArray<readonly Point[]>, tolerance = 0.5): Point[] {
  if (paths.length < 3) {
    return [];
  }
  const endpoints = new Map<string, { point: Point; paths: number }>();
  const keyOf = (point: Point): string =>
    `${Math.round(point.x / tolerance)}|${Math.round(point.y / tolerance)}`;

  for (const points of paths) {
    if (points.length === 0) {
      continue;
    }
    const seen = new Set<string>();
    for (const point of [points[0], points[points.length - 1]]) {
      if (point === undefined) {
        continue;
      }
      const key = keyOf(point);
      if (seen.has(key)) {
        continue;
      }
      seen.add(key);
      const entry = endpoints.get(key);
      if (entry === undefined) {
        endpoints.set(key, { point, paths: 1 });
      } else {
        endpoints.set(key, { point: entry.point, paths: entry.paths + 1 });
      }
    }
  }

  const junctions: Point[] = [];
  for (const entry of endpoints.values()) {
    if (entry.paths >= 3) {
      junctions.push(entry.point);
    }
  }
  return junctions.sort((a, b) => (a.y === b.y ? a.x - b.x : a.y - b.y));
}

export interface RouteEndpoint {
  from: Point;
  to: Point;
}

export interface RouteTask {
  endpoints: Record<string, RouteEndpoint>;
  gap?: number;
}

/** Worker 友好入口：一次算完所有线，返回 id → 折线点。 */
export function routeAll(task: RouteTask): Record<string, Point[]> {
  const result: Record<string, Point[]> = {};
  for (const [id, endpoint] of Object.entries(task.endpoints)) {
    result[id] = orthogonalRoute(endpoint.from, endpoint.to, { gap: task.gap });
  }
  return result;
}

/** 点到折线的最近距离（世界单位），命中测试用。 */
export function distanceToPolyline(point: Point, points: readonly Point[]): number {
  let best = Number.POSITIVE_INFINITY;
  for (const segment of segmentsOf(points)) {
    best = Math.min(best, distanceToSegment(point, segment.from, segment.to));
  }
  return best;
}

export function distanceToSegment(point: Point, from: Point, to: Point): number {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const lengthSq = dx * dx + dy * dy;
  if (lengthSq === 0) {
    return Math.hypot(point.x - from.x, point.y - from.y);
  }
  let t = ((point.x - from.x) * dx + (point.y - from.y) * dy) / lengthSq;
  t = Math.min(1, Math.max(0, t));
  return Math.hypot(point.x - (from.x + t * dx), point.y - (from.y + t * dy));
}
