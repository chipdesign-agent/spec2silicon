/**
 * CPU 拾取（射线/图元）。
 *
 * 3D 下不用 GPU 颜色拾取：块与层矩形的数量级在千级，射线-AABB 遍历一次
 * 远快于回读帧缓冲，而且结果可单测、不受抗锯齿影响。
 * 命中返回最近（沿射线 t 最小）的一个，并附带屏幕位置便于直接画标注。
 */
import type { Ray } from "./camera";
import { isBoxEmpty, type Box3, type Pickable3D } from "./scene";
import type { Vec3 } from "./mat4";

export interface PickHit<T = unknown> {
  entry: T;
  /** 射线参数（沿 ray.direction 的距离）。 */
  t: number;
  point: Vec3;
}

/** 射线与 AABB 的 slab 测试；返回入射距离，未命中返回 null。 */
export function rayBoxEntry(ray: Ray, box: Box3): number | null {
  if (isBoxEmpty(box)) {
    return null;
  }
  let tMin = Number.NEGATIVE_INFINITY;
  let tMax = Number.POSITIVE_INFINITY;
  const origins = [ray.origin[0], ray.origin[1], ray.origin[2]];
  const directions = [ray.direction[0], ray.direction[1], ray.direction[2]];
  const mins = [box.minX, box.minY, box.minZ];
  const maxs = [box.maxX, box.maxY, box.maxZ];
  for (let axis = 0; axis < 3; axis += 1) {
    const origin = origins[axis] ?? 0;
    const direction = directions[axis] ?? 0;
    const min = mins[axis] ?? 0;
    const max = maxs[axis] ?? 0;
    if (Math.abs(direction) < 1e-9) {
      if (origin < min || origin > max) {
        return null;
      }
      continue;
    }
    const inverse = 1 / direction;
    let t0 = (min - origin) * inverse;
    let t1 = (max - origin) * inverse;
    if (t0 > t1) {
      const swap = t0;
      t0 = t1;
      t1 = swap;
    }
    tMin = Math.max(tMin, t0);
    tMax = Math.min(tMax, t1);
    if (tMin > tMax) {
      return null;
    }
  }
  if (tMax < 0) {
    return null;
  }
  return tMin >= 0 ? tMin : 0;
}

export function pointOnRay(ray: Ray, t: number): Vec3 {
  return [
    ray.origin[0] + ray.direction[0] * t,
    ray.origin[1] + ray.direction[1] * t,
    ray.origin[2] + ray.direction[2] * t,
  ];
}

/**
 * 在候选集合里挑最近命中。
 *
 * `slack` 是世界单位容差：把包围盒按 slack 外扩，避免细长的层条带点不中。
 */
export function pickNearest<T extends { bounds: Box3 }>(
  ray: Ray,
  entries: readonly T[],
  options: { slack?: number; stopAt?: number; filter?: (entry: T) => boolean } = {},
): PickHit<T> | null {
  const slack = Math.max(0, options.slack ?? 0);
  let best: PickHit<T> | null = null;
  for (const entry of entries) {
    if (options.filter !== undefined && !options.filter(entry)) {
      continue;
    }
    const box = slack > 0 ? inflateBox(entry.bounds, slack) : entry.bounds;
    const t = rayBoxEntry(ray, box);
    if (t === null) {
      continue;
    }
    if (options.stopAt !== undefined && t > options.stopAt) {
      continue;
    }
    if (best === null || t < best.t) {
      best = { entry, t, point: pointOnRay(ray, t) };
    }
  }
  return best;
}

/** 射线与有限线段的最近命中（用于连线/via 柱拾取）。 */
export function raySegmentHit(
  ray: Ray,
  from: Vec3,
  to: Vec3,
  radius: number,
): { t: number; point: Vec3 } | null {
  // 把线段看作胶囊的轴：求射线到线段轴的最短距离。
  const seg: Vec3 = [to[0] - from[0], to[1] - from[1], to[2] - from[2]];
  const segLengthSq = seg[0] * seg[0] + seg[1] * seg[1] + seg[2] * seg[2];
  if (segLengthSq < 1e-12) {
    return null;
  }
  const w: Vec3 = [ray.origin[0] - from[0], ray.origin[1] - from[1], ray.origin[2] - from[2]];
  const raySegDot = ray.direction[0] * seg[0] + ray.direction[1] * seg[1] + ray.direction[2] * seg[2];
  const rayRayDot = 1;
  const segSegDot = segLengthSq;
  const wSegDot = w[0] * seg[0] + w[1] * seg[1] + w[2] * seg[2];
  const wRayDot = w[0] * ray.direction[0] + w[1] * ray.direction[1] + w[2] * ray.direction[2];
  const denominator = rayRayDot * segSegDot - raySegDot * raySegDot;
  if (Math.abs(denominator) < 1e-12) {
    return null;
  }
  let t = (raySegDot * wSegDot - segSegDot * wRayDot) / denominator;
  let s = (rayRayDot * wSegDot - raySegDot * wRayDot) / denominator;
  if (t < 0) {
    return null;
  }
  s = Math.min(1, Math.max(0, s));
  const closest: Vec3 = [
    ray.origin[0] + ray.direction[0] * t,
    ray.origin[1] + ray.direction[1] * t,
    ray.origin[2] + ray.direction[2] * t,
  ];
  const onSegment: Vec3 = [
    from[0] + seg[0] * s,
    from[1] + seg[1] * s,
    from[2] + seg[2] * s,
  ];
  const distance = Math.hypot(
    closest[0] - onSegment[0],
    closest[1] - onSegment[1],
    closest[2] - onSegment[2],
  );
  if (distance > radius) {
    return null;
  }
  return { t, point: onSegment };
}

export function inflateBox(box: Box3, slack: number): Box3 {
  return {
    minX: box.minX - slack,
    maxX: box.maxX + slack,
    minY: box.minY - slack,
    maxY: box.maxY + slack,
    minZ: box.minZ - slack,
    maxZ: box.maxZ + slack,
  };
}

/** 拾取结果排序：先按射线距离，再按角色优先级（前景元素优先）。 */
export function sortPickHits<T extends { t: number }>(hits: T[]): T[] {
  return [...hits].sort((a, b) => a.t - b.t);
}

export type Pickable = Pickable3D;
