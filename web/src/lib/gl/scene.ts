/**
 * 3D 场景数据模型与构建器（纯数据，无 WebGL 依赖，便于单测）。
 *
 * 场景按 **role 分批**（一次 draw call 一批），拾取走 CPU 的 AABB 列表：
 * 两者共用同一份几何来源，避免出现"画出来的位置点不到"。
 * 块画布与物理版图查看器都往这里灌数据，绘制层不再区分业务。
 */
import type { RgbaColor } from "../blockdiagram/render/color";
import { polygonBounds, stripClosingPoint, triangulatePolygon } from "./triangulate";

export type SolidRole =
  | "block-body"
  | "block-title"
  | "block-edge"
  | "port"
  | "wire"
  | "via"
  | "layer"
  | "instance"
  | "pin"
  | "fill"
  | "grid"
  | "highlight";

export type LineRole = "grid" | "outline" | "net" | "selection" | "ruler";

export interface Box3 {
  minX: number;
  minY: number;
  minZ: number;
  maxX: number;
  maxY: number;
  maxZ: number;
}

export interface Pickable3D {
  id: string;
  role: SolidRole;
  bounds: Box3;
  /** 附加信息（层名、网络名、实例名…），拾取结果直接可展示。 */
  detail?: string;
}

export interface SolidBatch {
  /** Unit box mesh with world bounds (min.xyz, max.xyz, flipX | flipY<<1 | swapXY<<2). */
  boxes?: Float32Array;
  role: SolidRole;
  positions: Float32Array;
  normals: Float32Array;
  colors: Float32Array;
  indices: Uint16Array | Uint32Array;
  /** 该批顶点数，便于测试断言与显存估算。 */
  vertexCount: number;
}

export interface LineBatch {
  role: LineRole;
  positions: Float32Array;
  colors: Float32Array;
}

export type LabelAlign = "left" | "center" | "right";

export interface Label3D {
  /** 锚点：地面坐标（= 2D 文档世界坐标），z 为离地高度。 */
  x: number;
  y: number;
  z: number;
  text: string;
  /** 字号（CSS 像素，不随缩放变化——EDA 标注一直是屏幕恒定大小）。 */
  sizePx: number;
  color: RgbaColor;
  align: LabelAlign;
  /** 同优先级才做避让；数值小者优先显示。 */
  priority: number;
}

export interface Scene3D {
  solids: SolidBatch[];
  lines: LineBatch[];
  labels: Label3D[];
  pickables: Pickable3D[];
  bounds: Box3;
  /** 统计信息，用于状态栏与测试断言（不伪造：由构建器如实累计）。 */
  stats: {
    solids: number;
    pickables: number;
    labels: number;
    droppedLabels: number;
    triangles: number;
    segments: number;
  };
}

export function emptyBox3(): Box3 {
  return {
    minX: Number.POSITIVE_INFINITY,
    minY: Number.POSITIVE_INFINITY,
    minZ: Number.POSITIVE_INFINITY,
    maxX: Number.NEGATIVE_INFINITY,
    maxY: Number.NEGATIVE_INFINITY,
    maxZ: Number.NEGATIVE_INFINITY,
  };
}

export function isBoxEmpty(box: Box3): boolean {
  return !(box.minX <= box.maxX && box.minY <= box.maxY && box.minZ <= box.maxZ);
}

export function boxFromRect(
  x: number,
  y: number,
  width: number,
  height: number,
  minZ = 0,
  maxZ = 0,
): Box3 {
  return {
    minX: Math.min(x, x + width),
    maxX: Math.max(x, x + width),
    minY: Math.min(y, y + height),
    maxY: Math.max(y, y + height),
    minZ,
    maxZ,
  };
}

export function expandBox(target: Box3, source: Box3): void {
  target.minX = Math.min(target.minX, source.minX);
  target.minY = Math.min(target.minY, source.minY);
  target.minZ = Math.min(target.minZ, source.minZ);
  target.maxX = Math.max(target.maxX, source.maxX);
  target.maxY = Math.max(target.maxY, source.maxY);
  target.maxZ = Math.max(target.maxZ, source.maxZ);
}

export function boxSize(box: Box3): { width: number; height: number; depth: number } {
  if (isBoxEmpty(box)) {
    return { width: 0, height: 0, depth: 0 };
  }
  return {
    width: box.maxX - box.minX,
    height: box.maxY - box.minY,
    depth: box.maxZ - box.minZ,
  };
}

export function boxCenter(box: Box3): [number, number, number] {
  if (isBoxEmpty(box)) {
    return [0, 0, 0];
  }
  return [(box.minX + box.maxX) / 2, (box.minY + box.maxY) / 2, (box.minZ + box.maxZ) / 2];
}

/** 世界坐标矩形（含高度区间）绕 Z 旋转后的 AABB 扩张量，用于 fit。 */
export function unionBox(a: Box3, b: Box3): Box3 {
  const out = emptyBox3();
  expandBox(out, a);
  expandBox(out, b);
  return out;
}

interface Accumulator {
  positions: number[];
  normals: number[];
  colors: number[];
  indices: number[];
}

export interface SceneBuilderOptions {
  /** WebGL1 无 OES_element_index_uint 时必须退回 16 位索引并按块切分。 */
  uint32Indices?: boolean;
  maxLabels?: number;
}

const MAX_INDEX = 65535;

/**
 * 场景构建器：把业务几何挤进按 role 分组累加器。
 *
 * 约定：**录入一律用 2D 地面坐标**（x 右、y 下、z = 挤出高度），`finish()` 统一
 * 翻转成 3D 世界坐标（world = [gx, -gy, h]），调用方不需要到处手写取负，
 * 也不会出现"几何翻了、拾取盒没翻"的错位。颜色只存 Palette 原色，
 * 明暗由绘制端的光照决定（见 viewer.ts 的 solid 通道）。
 */
export class SceneBuilder {
  private readonly solids = new Map<SolidRole, Accumulator>();
  private readonly lines = new Map<LineRole, Accumulator>();
  private readonly labelList: Label3D[] = [];
  private readonly pickList: Pickable3D[] = [];
  private readonly bounds = emptyBox3();
  private droppedLabels = 0;
  private readonly maxLabels: number;
  private readonly uint32: boolean;

  constructor(options: SceneBuilderOptions = {}) {
    this.uint32 = options.uint32Indices ?? true;
    this.maxLabels = options.maxLabels ?? 4000;
  }

  /** 追加一个轴对齐长方体（顶/底/四侧共 12 个三角）。 */
  addBox(
    x: number,
    y: number,
    width: number,
    height: number,
    zMin: number,
    zMax: number,
    color: RgbaColor,
    role: SolidRole,
    options: { topColor?: RgbaColor; pickId?: string; detail?: string } = {},
  ): void {
    const x0 = Math.min(x, x + width);
    const x1 = Math.max(x, x + width);
    const y0 = Math.min(y, y + height);
    const y1 = Math.max(y, y + height);
    const z0 = Math.min(zMin, zMax);
    const z1 = Math.max(zMin, zMax);
    const acc = this.solid(role);
    // 8 角点：顺序固定，索引表可直接复用。
    const corners: number[] = [
      x0, y0, z0, x1, y0, z0, x1, y1, z0, x0, y1, z0,
      x0, y0, z1, x1, y0, z1, x1, y1, z1, x0, y1, z1,
    ];
    // 6 面 * 2 三角；每面独立法线，避免共享顶点导致法线错乱。
    const faces: Array<{ verts: number[]; normal: [number, number, number] }> = [
      { verts: [4, 5, 6, 7], normal: [0, 0, 1] }, // 顶面（z = zMax，离观察者近）
      { verts: [0, 3, 2, 1], normal: [0, 0, -1] }, // 底面
      { verts: [0, 1, 5, 4], normal: [0, -1, 0] }, // 地面 y0 一侧
      { verts: [2, 3, 7, 6], normal: [0, 1, 0] }, // 地面 y1 一侧
      { verts: [1, 2, 6, 5], normal: [1, 0, 0] }, // x1 一侧
      { verts: [3, 0, 4, 7], normal: [-1, 0, 0] }, // x0 一侧
    ];
    for (const face of faces) {
      const top = face.normal[2] === 1;
      const rgb = top && options.topColor ? options.topColor : color;
      const start = acc.positions.length / 3;
      for (const corner of face.verts) {
        acc.positions.push(corners[corner * 3] ?? 0, corners[corner * 3 + 1] ?? 0, corners[corner * 3 + 2] ?? 0);
        acc.normals.push(face.normal[0], face.normal[1], face.normal[2]);
        acc.colors.push(rgb[0] ?? 0, rgb[1] ?? 0, rgb[2] ?? 0, rgb[3] ?? 1);
      }
      acc.indices.push(start, start + 1, start + 2, start, start + 2, start + 3);
    }
    const box: Box3 = { minX: x0, maxX: x1, minY: y0, maxY: y1, minZ: z0, maxZ: z1 };
    expandBox(this.bounds, box);
    if (options.pickId !== undefined) {
      this.pickList.push({ id: options.pickId, role, bounds: box, detail: options.detail });
    }
  }

  /**
   * 沿折线挤出等宽带（正交走线/层条带）：每段一个薄盒，接头处重叠补齐。
   *
   * 不用 gl.LINES 是因为 WebGL 的 lineWidth 普遍被钉在 1px，线宽会失去意义；
   * 实体带还能参与深度遮挡，符合专业版图的层叠观感。
   */
  addRibbon(
    points: ReadonlyArray<readonly [number, number]>,
    width: number,
    zMin: number,
    zMax: number,
    color: RgbaColor,
    role: SolidRole,
    options: { pickId?: string; detail?: string } = {},
  ): void {
    if (points.length < 2 || width <= 0) {
      return;
    }
    const half = width / 2;
    let box = emptyBox3();
    for (let index = 1; index < points.length; index += 1) {
      const a = points[index - 1];
      const b = points[index];
      if (a === undefined || b === undefined) {
        continue;
      }
      const dx = b[0] - a[0];
      const dy = b[1] - a[1];
      const length = Math.hypot(dx, dy);
      if (length < 1e-9) {
        continue;
      }
      // 段起点画盒（含端点补偿），避免接头裂缝。
      const ux = dx / length;
      const uy = dy / length;
      const quad: Array<[number, number]> = [
        [a[0] - uy * half, a[1] + ux * half],
        [a[0] + uy * half, a[1] - ux * half],
        [b[0] + uy * half, b[1] - ux * half],
        [b[0] - uy * half, b[1] + ux * half],
      ];
      this.addQuadPrism(quad, zMin, zMax, color, role);
      box = unionBox(box, boxOfPoints(quad, zMin, zMax));
    }
    if (!isBoxEmpty(box)) {
      if (options.pickId !== undefined) {
        this.pickList.push({ id: options.pickId, role, bounds: box, detail: options.detail });
      }
      expandBox(this.bounds, box);
    }
  }

  /** 任意凸四边形底面挤出的棱柱（层矩形旋转后仍走这里）。 */
  addQuadPrism(
    quad: ReadonlyArray<readonly [number, number]>,
    zMin: number,
    zMax: number,
    color: RgbaColor,
    role: SolidRole,
    options: { pickId?: string; detail?: string } = {},
  ): void {
    if (quad.length < 3) {
      return;
    }
    const z0 = Math.min(zMin, zMax);
    const z1 = Math.max(zMin, zMax);
    const acc = this.solid(role);
    const n = quad.length;
    const topStart = acc.positions.length / 3;
    for (const [px, py] of quad) {
      acc.positions.push(px, py, z1);
      normalsOf(acc, [0, 0, 1]);
      colorsOf(acc, color);
    }
    for (let index = 1; index < n - 1; index += 1) {
      acc.indices.push(topStart, topStart + index, topStart + index + 1);
    }
    const bottomStart = acc.positions.length / 3;
    for (const [px, py] of quad) {
      acc.positions.push(px, py, z0);
      normalsOf(acc, [0, 0, -1]);
      colorsOf(acc, color);
    }
    for (let index = 1; index < n - 1; index += 1) {
      acc.indices.push(bottomStart, bottomStart + index + 1, bottomStart + index);
    }
    for (let index = 0; index < n; index += 1) {
      const a = quad[index];
      const b = quad[(index + 1) % n];
      if (a === undefined || b === undefined) {
        continue;
      }
      const dx = b[0] - a[0];
      const dy = b[1] - a[1];
      const length = Math.hypot(dx, dy);
      if (length < 1e-9) {
        continue;
      }
      const normal: [number, number, number] = [dy / length, -dx / length, 0];
      const sideStart = acc.positions.length / 3;
      acc.positions.push(a[0], a[1], z1, b[0], b[1], z1, b[0], b[1], z0, a[0], a[1], z0);
      for (let k = 0; k < 4; k += 1) {
        acc.normals.push(normal[0], normal[1], normal[2]);
        colorsOf(acc, color);
      }
      acc.indices.push(sideStart, sideStart + 1, sideStart + 2, sideStart, sideStart + 2, sideStart + 3);
    }
    const box = boxOfPoints(quad, z0, z1);
    expandBox(this.bounds, box);
    if (options.pickId !== undefined) {
      this.pickList.push({ id: options.pickId, role, bounds: box, detail: options.detail });
    }
  }

  /**
   * 任意简单多边形（**含凹形**）挤出的棱柱：GDS `BOUNDARY`、DEF 形状走这里。
   *
   * 返回 `false` 表示没能精确三角化（退化/自交/顶点超预算），此时按轴对齐包围盒
   * 挤出——形状是近似的，调用方据此如实统计"已简化形状"，不把它当精确几何。
   */
  addPolygonPrism(
    points: ReadonlyArray<readonly [number, number]>,
    zMin: number,
    zMax: number,
    color: RgbaColor,
    role: SolidRole,
    options: { pickId?: string; detail?: string } = {},
  ): boolean {
    const ring = stripClosingPoint(points);
    if (ring.length < 3) {
      return false;
    }
    const caps = triangulatePolygon(ring);
    if (!caps.complete) {
      const bounds = polygonBounds(ring);
      if (bounds === null) {
        return false;
      }
      this.addBox(
        bounds.minX,
        bounds.minY,
        bounds.maxX - bounds.minX,
        bounds.maxY - bounds.minY,
        zMin,
        zMax,
        color,
        role,
        options,
      );
      return false;
    }
    const z0 = Math.min(zMin, zMax);
    const z1 = Math.max(zMin, zMax);
    const acc = this.solid(role);
    const n = ring.length;
    const topStart = acc.positions.length / 3;
    for (const [px, py] of ring) {
      acc.positions.push(px, py, z1);
      normalsOf(acc, [0, 0, 1]);
      colorsOf(acc, color);
    }
    for (let index = 0; index + 2 < caps.indices.length; index += 3) {
      acc.indices.push(
        topStart + caps.indices[index]!,
        topStart + caps.indices[index + 1]!,
        topStart + caps.indices[index + 2]!,
      );
    }
    const bottomStart = acc.positions.length / 3;
    for (const [px, py] of ring) {
      acc.positions.push(px, py, z0);
      normalsOf(acc, [0, 0, -1]);
      colorsOf(acc, color);
    }
    for (let index = 0; index + 2 < caps.indices.length; index += 3) {
      // 底面法线朝下，三角形绕序必须翻过来，否则背面剔除会把底面剔掉。
      acc.indices.push(
        bottomStart + caps.indices[index]!,
        bottomStart + caps.indices[index + 2]!,
        bottomStart + caps.indices[index + 1]!,
      );
    }
    for (let index = 0; index < n; index += 1) {
      const a = ring[index];
      const b = ring[(index + 1) % n];
      if (a === undefined || b === undefined) {
        continue;
      }
      const dx = b[0] - a[0];
      const dy = b[1] - a[1];
      const length = Math.hypot(dx, dy);
      if (length < 1e-9) {
        continue;
      }
      const normal: [number, number, number] = [dy / length, -dx / length, 0];
      const sideStart = acc.positions.length / 3;
      acc.positions.push(a[0], a[1], z1, b[0], b[1], z1, b[0], b[1], z0, a[0], a[1], z0);
      for (let k = 0; k < 4; k += 1) {
        acc.normals.push(normal[0], normal[1], normal[2]);
        colorsOf(acc, color);
      }
      acc.indices.push(sideStart, sideStart + 1, sideStart + 2, sideStart, sideStart + 2, sideStart + 3);
    }
    const box = boxOfPoints(ring, z0, z1);
    expandBox(this.bounds, box);
    if (options.pickId !== undefined) {
      this.pickList.push({ id: options.pickId, role, bounds: box, detail: options.detail });
    }
    return true;
  }

  /** 圆柱（端口标记、via 桩）：专业版图里 via/contact 本来就是柱状。 */
  addCylinder(
    cx: number,
    cy: number,
    radius: number,
    zMin: number,
    zMax: number,
    color: RgbaColor,
    role: SolidRole,
    segments = 12,
  ): void {
    if (radius <= 0) {
      return;
    }
    const acc = this.solid(role);
    const z0 = Math.min(zMin, zMax);
    const z1 = Math.max(zMin, zMax);
    const count = Math.max(6, Math.min(48, segments));
    const ring: Array<[number, number]> = [];
    for (let index = 0; index < count; index += 1) {
      const angle = (index / count) * Math.PI * 2;
      ring.push([cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius]);
    }
    const topStart = acc.positions.length / 3;
    acc.positions.push(cx, cy, z1);
    normalsOf(acc, [0, 0, 1]);
    colorsOf(acc, color);
    for (const [px, py] of ring) {
      acc.positions.push(px, py, z1);
      normalsOf(acc, [0, 0, 1]);
      colorsOf(acc, color);
    }
    for (let index = 0; index < count; index += 1) {
      acc.indices.push(topStart, topStart + 1 + index, topStart + 1 + ((index + 1) % count));
    }
    for (let index = 0; index < count; index += 1) {
      const a = ring[index]!;
      const b = ring[(index + 1) % count]!;
      const dx = b[0] - a[0];
      const dy = b[1] - a[1];
      const length = Math.hypot(dx, dy) || 1;
      const normal: [number, number, number] = [dy / length, -dx / length, 0];
      const start = acc.positions.length / 3;
      acc.positions.push(a[0], a[1], z1, b[0], b[1], z1, b[0], b[1], z0, a[0], a[1], z0);
      for (let k = 0; k < 4; k += 1) {
        acc.normals.push(normal[0], normal[1], normal[2]);
        colorsOf(acc, color);
      }
      acc.indices.push(start, start + 1, start + 2, start, start + 2, start + 3);
    }
    const box: Box3 = {
      minX: cx - radius,
      maxX: cx + radius,
      minY: cy - radius,
      maxY: cy + radius,
      minZ: z0,
      maxZ: z1,
    };
    expandBox(this.bounds, box);
  }

  /** 线段批（GL_LINES）：只用于 1px 轮廓/网格，不承担"线宽"表达。 */
  addSegment(
    from: readonly [number, number, number],
    to: readonly [number, number, number],
    color: RgbaColor,
    role: LineRole,
  ): void {
    const acc = this.line(role);
    acc.positions.push(from[0], from[1], from[2], to[0], to[1], to[2]);
    acc.colors.push(color[0] ?? 0, color[1] ?? 0, color[2] ?? 0, color[3] ?? 1);
    acc.colors.push(color[0] ?? 0, color[1] ?? 0, color[2] ?? 0, color[3] ?? 1);
    const box: Box3 = {
      minX: Math.min(from[0], to[0]),
      maxX: Math.max(from[0], to[0]),
      minY: Math.min(from[1], to[1]),
      maxY: Math.max(from[1], to[1]),
      minZ: Math.min(from[2], to[2]),
      maxZ: Math.max(from[2], to[2]),
    };
    expandBox(this.bounds, box);
  }

  addLabel(label: Label3D): void {
    if (this.labelList.length >= this.maxLabels) {
      this.droppedLabels += 1;
      return;
    }
    this.labelList.push(label);
  }

  addPickable(pickable: Pickable3D): void {
    this.pickList.push(pickable);
    expandBox(this.bounds, pickable.bounds);
  }

  get sceneBounds(): Box3 {
    return { ...this.bounds };
  }

  finish(): Scene3D {
    const solids: SolidBatch[] = [];
    for (const [role, acc] of this.solids) {
      if (acc.indices.length === 0) {
        continue;
      }
      for (const batch of sliceBatch(role, acc, this.uint32)) {
        solids.push({ ...batch, positions: flipY(batch.positions), normals: flipY(batch.normals) });
      }
    }
    const lines: LineBatch[] = [];
    for (const [role, acc] of this.lines) {
      if (acc.positions.length === 0) {
        continue;
      }
      lines.push({
        role,
        positions: flipY(Float32Array.from(acc.positions)),
        colors: Float32Array.from(acc.colors),
      });
    }
    solids.sort((a, b) => roleOrder(a.role) - roleOrder(b.role));
    const triangles = solids.reduce((sum, batch) => sum + batch.indices.length / 3, 0);
    const segments = lines.reduce((sum, batch) => sum + batch.positions.length / 6, 0);
    return {
      solids,
      lines,
      labels: this.labelList,
      pickables: this.pickList.map((entry) => ({ ...entry, bounds: flipBoxY(entry.bounds) })),
      bounds: isBoxEmpty(this.bounds)
        ? { minX: 0, minY: 0, minZ: 0, maxX: 0, maxY: 0, maxZ: 0 }
        : flipBoxY(this.bounds),
      stats: {
        solids: triangles,
        pickables: this.pickList.length,
        labels: this.labelList.length,
        droppedLabels: this.droppedLabels,
        triangles,
        segments,
      },
    };
  }

  private solid(role: SolidRole): Accumulator {
    return getAcc(this.solids, role);
  }

  private line(role: LineRole): Accumulator {
    return getAcc(this.lines, role);
  }
}

function getAcc<K extends string>(map: Map<K, Accumulator>, key: K): Accumulator {
  const existing = map.get(key);
  if (existing !== undefined) {
    return existing;
  }
  const created: Accumulator = { positions: [], normals: [], colors: [], indices: [] };
  map.set(key, created);
  return created;
}

function normalsOf(acc: Accumulator, normal: readonly [number, number, number]): void {
  acc.normals.push(normal[0], normal[1], normal[2]);
}

function colorsOf(acc: Accumulator, color: RgbaColor): void {
  acc.colors.push(color[0] ?? 0, color[1] ?? 0, color[2] ?? 0, color[3] ?? 1);
}

/**
 * 地面坐标 → 3D 世界坐标：Y 取负（世界 +Y = 图纸上方），Z 即挤出高度。
 * 顶点按 (x, y, z) 三元组排布；法线同样取负，反射后仍朝外。
 */
function flipY(values: Float32Array): Float32Array {
  // All callers pass newly allocated typed arrays, never the builder's accumulators.
  for (let i = 1; i < values.length; i += 3) values[i] = -values[i]!;
  return values;
}

/** 拾取盒/场景盒跟随几何一起翻转（min/max 互换，否则盒体上下颠倒）。 */
export function flipBoxY(box: Box3): Box3 {
  return {
    minX: box.minX,
    maxX: box.maxX,
    minY: -box.maxY,
    maxY: -box.minY,
    minZ: box.minZ,
    maxZ: box.maxZ,
  };
}

function boxOfPoints(points: ReadonlyArray<readonly [number, number]>, z0: number, z1: number): Box3 {
  const box = emptyBox3();
  for (const [x, y] of points) {
    box.minX = Math.min(box.minX, x);
    box.maxX = Math.max(box.maxX, x);
    box.minY = Math.min(box.minY, y);
    box.maxY = Math.max(box.maxY, y);
  }
  box.minZ = z0;
  box.maxZ = z1;
  return box;
}

/** 16 位索引时按顶点上限切批，保证在 WebGL1 无扩展的环境下也能画。 */
function sliceBatch(role: SolidRole, acc: Accumulator, uint32: boolean): SolidBatch[] {
  const limit = uint32 ? Number.POSITIVE_INFINITY : MAX_INDEX;
  if (acc.positions.length / 3 <= limit) {
    return [
      {
        role,
        positions: Float32Array.from(acc.positions),
        normals: Float32Array.from(acc.normals),
        colors: Float32Array.from(acc.colors),
        indices: uint32
          ? Uint32Array.from(acc.indices)
          : Uint16Array.from(acc.indices),
        vertexCount: acc.positions.length / 3,
      },
    ];
  }
  const batches: SolidBatch[] = [];
  let chunk = { positions: [] as number[], normals: [] as number[], colors: [] as number[], indices: [] as number[] };
  let vertexBase = 0;
  const flush = () => {
    if (chunk.indices.length === 0) {
      return;
    }
    batches.push({
      role,
      positions: Float32Array.from(chunk.positions),
      normals: Float32Array.from(chunk.normals),
      colors: Float32Array.from(chunk.colors),
      indices: Uint16Array.from(chunk.indices),
      vertexCount: chunk.positions.length / 3,
    });
    chunk = { positions: [], normals: [], colors: [], indices: [] };
  };
  const triangles = acc.indices.length / 3;
  for (let tri = 0; tri < triangles; tri += 1) {
    const i0 = acc.indices[tri * 3] ?? 0;
    const i1 = acc.indices[tri * 3 + 1] ?? 0;
    const i2 = acc.indices[tri * 3 + 2] ?? 0;
    const usedMax = Math.max(i0, i1, i2) + 1;
    if (usedMax - vertexBase > limit) {
      flush();
      vertexBase = i0;
    }
    const map = new Map<number, number>();
    for (const source of [i0, i1, i2]) {
      if (!map.has(source)) {
        const positions = acc.positions.slice(source * 3, source * 3 + 3);
        const normals = acc.normals.slice(source * 3, source * 3 + 3);
        const colors = acc.colors.slice(source * 4, source * 4 + 4);
        chunk.positions.push(...positions);
        chunk.normals.push(...normals);
        chunk.colors.push(...colors);
        map.set(source, chunk.positions.length / 3 - 1);
      }
    }
    chunk.indices.push(map.get(i0) ?? 0, map.get(i1) ?? 0, map.get(i2) ?? 0);
  }
  flush();
  return batches;
}

const ROLE_ORDER: Record<SolidRole, number> = {
  grid: 0,
  fill: 1,
  layer: 2,
  "block-body": 3,
  instance: 4,
  "block-title": 5,
  "block-edge": 6,
  wire: 7,
  pin: 8,
  via: 9,
  port: 10,
  highlight: 11,
};

export function roleOrder(role: SolidRole): number {
  return ROLE_ORDER[role] ?? 5;
}
