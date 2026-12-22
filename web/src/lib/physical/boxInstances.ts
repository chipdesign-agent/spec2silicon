import { roleOrder, SceneBuilder, type Scene3D, type SolidBatch, type SolidRole } from "../gl/scene";
import type { PhysicalShape } from "./model";
import type { RgbaColor } from "../blockdiagram/render/color";

// Keep the original order within each translucent role. A mixed role stays
// entirely on the mesh path instead of moving rectangles past other solids.
export function rectangular(s: PhysicalShape): boolean {
  const [a, b, c, d] = s.points;
  if (!a || !b || (a.x === b.x && a.y === b.y)) return false;
  if (s.kind === "path") return !c && s.width > 0 && (a.x === b.x || a.y === b.y);
  if (s.kind !== "polygon" || !c || !d || s.points.length !== 4 || a.x === c.x || a.y === c.y) return false;
  return (a.x === b.x && b.y === c.y && c.x === d.x && d.y === a.y) ||
    (a.y === b.y && b.x === c.x && c.y === d.y && d.x === a.x);
}

let cube: SolidBatch | undefined;
function unitCube(): SolidBatch {
  if (!cube) {
    const builder = new SceneBuilder();
    builder.addQuadPrism([[0, 0], [1, 0], [1, -1], [0, -1]], 0, 1, [1, 1, 1, 1], "wire");
    cube = builder.finish().solids[0]!;
  }
  return cube;
}

export class BoxInstances {
  private readonly pools = new Map<SolidRole, { boxes: number[]; colors: number[] }>();

  constructor(groups: PhysicalShape[][]) {
    const roles = new Set<SolidRole>(["via", "instance", "wire", "pin", "fill"]);
    for (const group of groups) for (const s of group) {
      if (roles.has(s.role as SolidRole) && !rectangular(s)) roles.delete(s.role as SolidRole);
    }
    for (const role of roles) this.pools.set(role, { boxes: [], colors: [] });
  }

  supports(shape: PhysicalShape): boolean {
    return this.pools.has(shape.role as SolidRole);
  }

  add(builder: SceneBuilder, s: PhysicalShape, role: SolidRole, minZ: number, maxZ: number,
      color: RgbaColor, id: string, detail: string): boolean {
    const pool = this.pools.get(role);
    if (!pool) return false;
    const a = s.points[0]!, b = s.points[1]!;
    const path = s.kind === "path";
    const end = path ? b : s.points[2]!;
    const dx = path && a.x === b.x ? s.width / 2 : 0;
    const dy = path && a.y === b.y ? s.width / 2 : 0;
    const minX = Math.min(a.x, end.x) - dx, maxX = Math.max(a.x, end.x) + dx;
    const minY = Math.min(a.y, end.y) - dy, maxY = Math.max(a.y, end.y) + dy;
    // Keep the first corner and edge of the original ring (including addRibbon's
    // perpendicular first edge). Side order affects alpha blending in oblique views.
    const flipX = path ? (a.x === b.x ? b.y > a.y : a.x > b.x) : a.x > end.x;
    const flipY = path ? (a.y === b.y ? a.x > b.x : a.y > b.y) : a.y > end.y;
    const swap = path ? a.y === b.y : a.x === b.x;
    const orientation = (flipX ? 1 : 0) + (flipY ? 2 : 0) + (swap ? 4 : 0);
    pool.boxes.push(minX, minY, minZ, maxX, maxY, maxZ, orientation);
    pool.colors.push(color[0], color[1], color[2], color[3]);
    builder.addPickable({ id, detail, role, bounds: { minX, maxX, minY: -maxY, maxY: -minY, minZ, maxZ } });
    return true;
  }

  finish(scene: Scene3D): void {
    for (const [role, pool] of this.pools) {
      if (!pool.boxes.length) continue;
      const mesh = unitCube();
      scene.solids.push({ ...mesh, role, boxes: new Float32Array(pool.boxes), colors: new Float32Array(pool.colors) });
      const triangles = mesh.indices.length / 3 * (pool.boxes.length / 7);
      scene.stats.triangles += triangles;
      scene.stats.solids += triangles;
    }
    scene.solids.sort((a, b) => roleOrder(a.role) - roleOrder(b.role));
  }
}
