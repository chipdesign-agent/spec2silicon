import type { PhysicalBBox, PhysicalDesign, PhysicalShape } from "./model";

/** Coarse spatial buckets are only an index. Geometry remains in the verified DEF worker. */
export const DEF_TILE_GRID = 32;
const MAX_TILES_PER_SHAPE = 16;
const MAX_SHAPES_PER_RESPONSE = 350_000;

export type DefTileLod = "overview" | "regional" | "detail";

export interface DefTileQuery {
  region: PhysicalBBox;
  visibleLayers: readonly string[] | null;
}

export interface DefTileResult {
  shapes: PhysicalShape[];
  tiles: number;
  lod: DefTileLod;
  candidates: number;
  truncated: boolean;
}

interface TileSpan {
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

function intersect(a: PhysicalBBox, b: PhysicalBBox): boolean {
  return a.minX <= b.maxX && a.maxX >= b.minX && a.minY <= b.maxY && a.maxY >= b.minY;
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value));
}

function tileSpan(box: PhysicalBBox, extent: PhysicalBBox): TileSpan {
  const width = Math.max(1, extent.maxX - extent.minX);
  const height = Math.max(1, extent.maxY - extent.minY);
  const atX = (value: number): number => clamp(Math.floor((value - extent.minX) / width * DEF_TILE_GRID), 0, DEF_TILE_GRID - 1);
  const atY = (value: number): number => clamp(Math.floor((value - extent.minY) / height * DEF_TILE_GRID), 0, DEF_TILE_GRID - 1);
  return {
    minX: atX(box.minX), maxX: atX(box.maxX),
    minY: atY(box.minY), maxY: atY(box.maxY),
  };
}

function tileKey(x: number, y: number): string {
  return `${x}:${y}`;
}

function layerMap(index: Map<string, Map<string, number[]>>, tile: string): Map<string, number[]> {
  let layers = index.get(tile);
  if (!layers) {
    layers = new Map();
    index.set(tile, layers);
  }
  return layers;
}

function sampleEvenly(values: readonly number[], limit: number): number[] {
  if (values.length <= limit) return [...values];
  const result: number[] = [];
  for (let offset = 0; offset < limit; offset += 1) {
    result.push(values[Math.floor(offset * (values.length - 1) / Math.max(1, limit - 1))]!);
  }
  return result;
}

/**
 * One pass creates an in-worker spatial index. It holds numeric shape references per tile,
 * while only query results cross back to the UI/GPU. Long paths go into a small global list
 * instead of being copied into hundreds of buckets.
 */
export class DefSpatialTileIndex {
  private readonly byTile = new Map<string, Map<string, number[]>>();
  private readonly global: number[] = [];
  private readonly extent: PhysicalBBox;

  constructor(readonly design: PhysicalDesign) {
    this.extent = design.die ?? this.layerExtent(design);
    for (let index = 0; index < design.shapes.length; index += 1) {
      const shape = design.shapes[index]!;
      const span = tileSpan(shape.bbox, this.extent);
      const cells = (span.maxX - span.minX + 1) * (span.maxY - span.minY + 1);
      if (cells > MAX_TILES_PER_SHAPE) {
        this.global.push(index);
        continue;
      }
      for (let y = span.minY; y <= span.maxY; y += 1) {
        for (let x = span.minX; x <= span.maxX; x += 1) {
          const layer = layerMap(this.byTile, tileKey(x, y));
          const bucket = layer.get(shape.layer) ?? [];
          bucket.push(index);
          layer.set(shape.layer, bucket);
        }
      }
    }
  }

  query(query: DefTileQuery): DefTileResult {
    const region = {
      minX: Math.min(query.region.minX, query.region.maxX),
      maxX: Math.max(query.region.minX, query.region.maxX),
      minY: Math.min(query.region.minY, query.region.maxY),
      maxY: Math.max(query.region.minY, query.region.maxY),
    };
    const span = tileSpan(region, this.extent);
    const tileCount = (span.maxX - span.minX + 1) * (span.maxY - span.minY + 1);
    const lod: DefTileLod = tileCount > 64 ? "overview" : tileCount > 12 ? "regional" : "detail";
    const sampleSize = lod === "overview" ? 16 : lod === "regional" ? 96 : Number.POSITIVE_INFINITY;
    const selectedLayers = query.visibleLayers === null ? null : new Set(query.visibleLayers);
    const candidateIds = new Set<number>();

    const addTile = (tile: string): void => {
      const layers = this.byTile.get(tile);
      if (!layers) return;
      for (const [layer, indices] of layers) {
        if (selectedLayers !== null && !selectedLayers.has(layer)) continue;
        const chosen = Number.isFinite(sampleSize) ? sampleEvenly(indices, sampleSize) : indices;
        for (const index of chosen) candidateIds.add(index);
      }
    };

    for (let y = span.minY; y <= span.maxY; y += 1) {
      for (let x = span.minX; x <= span.maxX; x += 1) addTile(tileKey(x, y));
    }
    for (const index of this.global) candidateIds.add(index);

    const visible = [...candidateIds].filter((index) => {
      const shape = this.design.shapes[index]!;
      return (selectedLayers === null || selectedLayers.has(shape.layer)) && intersect(shape.bbox, region);
    });
    const truncated = lod !== "detail" || visible.length > MAX_SHAPES_PER_RESPONSE;
    const limited = visible.length > MAX_SHAPES_PER_RESPONSE ? sampleEvenly(visible, MAX_SHAPES_PER_RESPONSE) : visible;
    return {
      shapes: limited.map((index) => this.design.shapes[index]!),
      tiles: tileCount,
      lod,
      candidates: visible.length,
      truncated,
    };
  }

  private layerExtent(design: PhysicalDesign): PhysicalBBox {
    const boxes = design.layers.flatMap((layer) => layer.bbox ? [layer.bbox] : []);
    if (boxes.length === 0) return { minX: 0, minY: 0, maxX: 1, maxY: 1 };
    return boxes.reduce((total, box) => ({
      minX: Math.min(total.minX, box.minX), minY: Math.min(total.minY, box.minY),
      maxX: Math.max(total.maxX, box.maxX), maxY: Math.max(total.maxY, box.maxY),
    }));
  }
}
