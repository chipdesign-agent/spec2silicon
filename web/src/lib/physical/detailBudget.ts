import type { PhysicalShape } from "./model";
import { bounds } from "./spatial";
import type { BoxInstances } from "./boxInstances";

export const PHYSICAL_SHAPE_BUDGET = 60_000;
// A prism uses 24 vertices (xyz, normal, RGBA) and 36 uint32 indices.
// An instance adds only world bounds, orientation and RGBA.
const PRISM_BYTES = (24 * 10 + 36) * 4;
const INSTANCE_BYTES = (7 + 4) * 4;
const SOLID_BYTES = PHYSICAL_SHAPE_BUDGET * PRISM_BYTES;

/** Limit triangle and CPU picking work independently of buffer capacity. */
export function instanceCeiling(cssPixels: number): number {
  if (!Number.isFinite(cssPixels)) return PHYSICAL_SHAPE_BUDGET;
  return Math.max(PHYSICAL_SHAPE_BUDGET, Math.min(240_000, Math.floor(cssPixels / 8)));
}

function meshBytes(s: PhysicalShape): number {
  if (s.kind === "path") return Math.max(1, s.points.length - 1) * PRISM_BYTES;
  // 6 vertices per corner, two triangulated caps and two triangles per side.
  return Math.max(PRISM_BYTES, s.points.length * 6 * 40 + (4 * s.points.length - 4) * 12);
}

/** Extend the existing priority sample only with affordable instances. The
 * original mesh selection is preserved even for unusually complex polygons. */
export function expandDetail(
  pools: PhysicalShape[][], kept: PhysicalShape[][], fine: PhysicalShape[],
  boxes: BoxInstances, ceiling: number, outlined: (s: PhysicalShape) => boolean,
): number {
  let slots = ceiling;
  // Allow for separate unit meshes when non-instanced roles interrupt a batch.
  let bytes = SOLID_BYTES - 5 * PRISM_BYTES;
  for (let i = 0; i < kept.length; i++) {
    for (const s of kept[i]!) {
      slots--;
      bytes -= boxes.supports(s) && !outlined(s) ? INSTANCE_BYTES : meshBytes(s);
      // Selected shapes and traced nets also generate outline segments.
      if (i < 2) bytes -= s.points.length * 2 * 7 * 4;
    }
  }
  if (slots <= 0 || bytes < INSTANCE_BYTES) return 0;
  const eligible = (s: PhysicalShape) => boxes.supports(s) && !outlined(s);
  for (let i = 0; i < pools.length; i++) {
    const pool = pools[i]!, retained = kept[i]!;
    if (retained.length === pool.length) continue;
    // Eligible shapes have at most four outline segments.
    const cost = INSTANCE_BYTES + (i < 2 ? 4 * 2 * 7 * 4 : 0);
    const limit = Math.min(slots, Math.floor(bytes / cost));
    if (pool.length - retained.length <= limit && pool.every(eligible)) {
      // A fully restored group can keep its original order without a second sample.
      kept[i] = pool;
    } else {
      const used = new Set(retained);
      const candidates = pool.filter(s => !used.has(s) && eligible(s));
      kept[i] = retained.concat(sampleDetail(candidates, limit));
    }
    const added = kept[i]!.length - retained.length;
    slots -= added;
    bytes -= added * cost;
    if (slots <= 0 || bytes < INSTANCE_BYTES) return 0;
  }
  const small = sampleDetail(fine.filter(eligible), Math.min(slots, Math.floor(bytes / INSTANCE_BYTES)));
  kept.push(small);
  return small.length;
}

// Reserve one slot per nonempty group when possible, then apportion the
// remainder by population. Cumulative rounding keeps the total exact.
function allocate<T>(groups: Iterable<T[]>, count: number, limit: number, emit: (items: T[], n: number) => void) {
  const buckets = Array.from(groups);
  const minimum = limit >= buckets.length ? 1 : 0;
  const remaining = limit - minimum * buckets.length;
  const population = count - minimum * buckets.length;
  let seen = 0, assigned = 0;
  for (const items of buckets) {
    seen += items.length - minimum;
    const target = population ? Math.round(remaining * seen / population) : 0;
    const n = minimum + target - assigned;
    if (n) emit(items, n);
    assigned = target;
  }
}

/** Sample actual objects, preserving their pick IDs and geometry at every scale. */
export function sampleDetail(shapes: PhysicalShape[], limit: number): PhysicalShape[] {
  if (limit <= 0) return [];
  if (shapes.length <= limit) return shapes;
  const area = bounds(shapes)!;
  const sx = 8 / Math.max(1, area.maxX - area.minX);
  const sy = 8 / Math.max(1, area.maxY - area.minY);
  const layers = new Map<string, PhysicalShape[]>();
  for (const s of shapes) {
    const layer = layers.get(s.layer);
    if (layer) layer.push(s);
    else layers.set(s.layer, [s]);
  }
  const result: PhysicalShape[] = [];
  allocate(layers.values(), shapes.length, limit, (layer, quota) => {
    const tiles = new Map<number, PhysicalShape[]>();
    for (const s of layer) {
      const b = s.bbox;
      const x = Math.min(15, Math.floor((b.minX + b.maxX - 2 * area.minX) * sx));
      const y = Math.min(15, Math.floor((b.minY + b.maxY - 2 * area.minY) * sy));
      const key = y * 16 + x;
      const tile = tiles.get(key);
      if (tile) tile.push(s);
      else tiles.set(key, [s]);
    }
    allocate(tiles.values(), layer.length, quota, (tile, n) => {
      for (let i = 0; i < n; i++) result.push(tile[Math.floor((i + 0.5) * tile.length / n)]!);
    });
  });
  return result;
}
