/**
 * 简单多边形三角化（ear clipping）。
 *
 * 为什么需要：GDS `BOUNDARY` 与 DEF 形状是任意简单多边形，实测真实产物里
 * 环顶点数从 5（矩形+闭合重复点）一直到 65，凹形普遍存在；`SceneBuilder.addQuadPrism`
 * 用的是扇形三角化，只对凸形正确，凹形会自交穿帮。
 *
 * 约束（与解析端一致）：
 * - 输入按 **闭合环** 处理；若首尾点重合会自动去掉重复的尾点（真实 GDS 就是闭合写法）。
 * - 不处理带孔多边形：GDS 一层里的孔由多个独立 BOUNDARY 表达，渲染时按各自实体叠加，
 *   观感与 KLayout 的 "fill 层叠" 一致，不做布尔运算。
 * - 自交/退化多边形可能夹不出完整耳，此时返回 `complete: false`，由调用方决定降级
 *   （本项目降级为轴对齐包围盒并在上层如实计数，不假装是精确形状）。
 */

export interface TriangulationResult {
  /** 平面索引（每三个一组），指向去掉闭合重复点后的输入顺序。 */
  indices: number[];
  /** 是否得到完整的 n-2 个三角形。false 表示输入退化/自交，调用方应降级。 */
  complete: boolean;
  /** 参与三角化的顶点数（已剔除闭合重复点）。 */
  vertexCount: number;
}

export const MAX_TRIANGULATE_VERTICES = 256;

function cross(ax: number, ay: number, bx: number, by: number): number {
  return ax * by - ay * bx;
}

/** 有向面积 ×2：正 = 逆时针（内部统一按逆时针处理）。 */
export function signedArea2(points: ReadonlyArray<readonly [number, number]>): number {
  let sum = 0;
  for (let index = 0; index < points.length; index += 1) {
    const a = points[index]!;
    const b = points[(index + 1) % points.length]!;
    sum += a[0] * b[1] - b[0] * a[1];
  }
  return sum;
}

/**
 * 去掉 GDS 闭合环尾部重复的首点。
 * 真实产物里 2728 个 BOUNDARY 全部以首点收尾，必须先去重，否则三角化会退化。
 */
export function stripClosingPoint(points: ReadonlyArray<readonly [number, number]>): Array<[number, number]> {
  const out = points.map(([x, y]) => [x, y] as [number, number]);
  while (out.length > 1) {
    const first = out[0]!;
    const last = out[out.length - 1]!;
    if (first[0] === last[0] && first[1] === last[1]) {
      out.pop();
      continue;
    }
    break;
  }
  return out;
}

function isEar(
  ring: ReadonlyArray<readonly [number, number]>,
  order: readonly number[],
  at: number,
): boolean {
  const prev = ring[order[(at - 1 + order.length) % order.length]!]!;
  const cur = ring[order[at]!]!;
  const next = ring[order[(at + 1) % order.length]!]!;
  // 逆时针环的凸顶点叉积为正；共线（=0）也可夹耳，但要避免重复退化。
  if (cross(cur[0] - prev[0], cur[1] - prev[1], next[0] - cur[0], next[1] - cur[1]) <= 0) {
    return false;
  }
  for (let index = 0; index < order.length; index += 1) {
    if (index === (at - 1 + order.length) % order.length || index === at || index === (at + 1) % order.length) {
      continue;
    }
    const candidate = ring[order[index]!]!;
    if (pointInTriangle(candidate[0], candidate[1], prev, cur, next)) {
      return false;
    }
  }
  return true;
}

function pointInTriangle(
  x: number,
  y: number,
  a: readonly [number, number],
  b: readonly [number, number],
  c: readonly [number, number],
): boolean {
  const d1 = cross(b[0] - a[0], b[1] - a[1], x - a[0], y - a[1]);
  const d2 = cross(c[0] - b[0], c[1] - b[1], x - b[0], y - b[1]);
  const d3 = cross(a[0] - c[0], a[1] - c[1], x - c[0], y - c[1]);
  const hasNegative = d1 < 0 || d2 < 0 || d3 < 0;
  const hasPositive = d1 > 0 || d2 > 0 || d3 > 0;
  return !(hasNegative && hasPositive);
}

/**
 * 把简单多边形切成三角形索引序列。
 *
 * @param points 闭合环（允许尾部重复首点）
 */
export function triangulatePolygon(
  points: ReadonlyArray<readonly [number, number]>,
  options: { maxVertices?: number } = {},
): TriangulationResult {
  const cap = Math.max(3, options.maxVertices ?? MAX_TRIANGULATE_VERTICES);
  const ring = stripClosingPoint(points);
  if (ring.length < 3) {
    return { indices: [], complete: false, vertexCount: ring.length };
  }
  if (ring.length > cap) {
    // 顶点数超预算：不做静默截断（会得到错误形状），交给调用方降级为包围盒。
    return { indices: [], complete: false, vertexCount: ring.length };
  }
  if (Math.abs(signedArea2(ring)) < 1e-9) {
    return { indices: [], complete: false, vertexCount: ring.length };
  }
  const order: number[] = ring.map((_, index) => index);
  if (signedArea2(ring) < 0) {
    order.reverse();
  }
  const indices: number[] = [];
  // 每轮至少削一个耳；上限给足余量，防止自交多边形把循环挂死。
  let guard = ring.length * ring.length + 8;
  while (order.length > 3 && guard > 0) {
    guard -= 1;
    let clipped = -1;
    for (let index = 0; index < order.length; index += 1) {
      if (isEar(ring, order, index)) {
        clipped = index;
        break;
      }
    }
    if (clipped < 0) {
      break;
    }
    const a = order[(clipped - 1 + order.length) % order.length]!;
    const b = order[clipped]!;
    const c = order[(clipped + 1) % order.length]!;
    indices.push(a, b, c);
    order.splice(clipped, 1);
  }
  if (order.length === 3) {
    indices.push(order[0]!, order[1]!, order[2]!);
  }
  const expected = (ring.length - 2) * 3;
  return { indices, complete: indices.length === expected, vertexCount: ring.length };
}

/** 轴对齐包围盒（降级用），输入为空时返回 null。 */
export function polygonBounds(
  points: ReadonlyArray<readonly [number, number]>,
): { minX: number; minY: number; maxX: number; maxY: number } | null {
  if (points.length === 0) {
    return null;
  }
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [x, y] of points) {
    minX = Math.min(minX, x);
    minY = Math.min(minY, y);
    maxX = Math.max(maxX, x);
    maxY = Math.max(maxY, y);
  }
  return { minX, minY, maxX, maxY };
}
