/**
 * 物理版图数据模型：DEF / GDS 解析结果统一收敛到这里，渲染与 UI 只认这一套结构。
 *
 * 坐标一律是 **数据库单位（dbu）**，不做任何隐式换算：`dbuInMicrons` 随解析结果一起
 * 带出来，显示层要 µm 就自己乘。这与专业工具（KLayout / OpenROAD）的行为一致，
 * 也避免 DEF 与 GDS 两处各自猜测尺度（两边都带单位声明，解析器只搬运不臆造）。
 *
 * 上限策略照搬 `lib/vcd.ts`：超限**截断并在结果里置标记**，由 UI 显式告知，
 * 绝不静默丢数据。
 */

/**
 * 形状总预算：真实产物 fifo 顶层 5135 个几何元素 + 4929 个实例轮廓 ≈ 1 万，
 * 而把每个实例都展开成标准单元的真实几何是 ≈ 35 万个，因此必须按“轮廓/展开”分档而不是堆预算。 */
export const MAX_PHYSICAL_SHAPES = 550_000;
/** 顶点总预算（多边形环 + 折线点），决定内存与显存上界。 */
export const MAX_PHYSICAL_VERTICES = 2_400_000;
/** 实例展开个数上限。真实产物顶层有 4929 个 SREF。 */
export const MAX_PHYSICAL_INSTANCES = 300_000;
/** 单层形状数上限：防止某一层吃掉整个预算导致其它层空表。 */
export const MAX_SHAPES_PER_LAYER = 300_000;

export interface PhysicalBBox {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
}

export interface PhysicalPoint {
  x: number;
  y: number;
}

/** 形状在渲染里的职责：决定 z 堆叠分组与拾取信息措辞。 */
export type PhysicalShapeRole =
  | "die-area"
  | "instance"
  | "device"
  | "wire"
  | "via"
  | "pin"
  | "fill"
  | "text";

/** 线宽来源：centerline-only 的产物必须能被区分出来，不能假装宽度是真实值。 */
export type PhysicalWidthSource =
  /** 文件里显式挂在该形状上（GDS `WIDTH` > 0，或 DEF `ROUTED layer width (...)`）。 */
  | "explicit"
  /** 同一文件的设计规则给的层线宽（DEF `NONDEFAULTRULES … + LAYER m WIDTH w`）。 */
  | "rule"
  /** 由同批实测矩形短边推得的层典型宽度（见 `estimateLayerWidths`）。 */
  | "measured"
  /** 什么都没有时的显示宽度，界面必须标注"宽度仅示意"。 */
  | "fallback";

export interface PhysicalShape {
  id: string;
  /** 归一化层名，如 `Metal2`；无法从层映射表命中时为 `GDS 6/0` 形式。 */
  layer: string;
  role: PhysicalShapeRole;
  kind: "polygon" | "path" | "text";
  /** polygon 为闭合环（**不重复首点**）；path 为折线；text 为空数组。 */
  points: PhysicalPoint[];
  /** dbu；polygon 为 0。 */
  width: number;
  widthSource: PhysicalWidthSource;
  bbox: PhysicalBBox;
  /** 关联网络名（DEF 路由/引脚）；GDS 里来自 PROPVALUE 属性，可能缺失。 */
  net?: string;
  /** 展开自哪个实例（顶层形状没有该字段）。 */
  instance?: string;
  /** 来源 cell 名（GDS structure）。 */
  cell?: string;
  /** `text` 形状的字符串内容。 */
  label?: string;
  /** 原始 GDS 层号/类型（DEF 来源的形状没有）。 */
  gdsLayer?: number;
  gdsDatatype?: number;
}

export interface PhysicalComponent {
  name: string;
  cell: string;
  /** 放置原点（dbu），DEF `PLACED/FIXED` 的坐标。 */
  x: number;
  y: number;
  /** DEF 朝向原文（N/FS/S/FN/W/FW/E/EN）；未知值原样保留。 */
  orientation: string;
  placed: boolean;
}

export interface PhysicalRow {
  name: string;
  site: string;
  x: number;
  y: number;
  orientation: string;
  countX: number;
  countY: number;
  stepX: number;
  stepY: number;
}

export interface PhysicalPort {
  name: string;
  net?: string;
  direction?: string;
  use?: string;
  layer: string;
  shapes: PhysicalShape[];
}

export interface PhysicalNet {

  name: string;
  /** 连接端子数（DEF `( inst pin )` 配对个数）。 */
  terms: number;
  /** 该网络的路径形状条数。 */
  routes: number;
}

export interface LayerSummary {
  name: string;
  /** 层的**规范**角色（由层名/层映射表定），决定颜色与堆叠层。 */
  role: PhysicalShapeRole;
  /**
   * 该层上各形状角色的计数。一个金属层可以同时承载走线与引脚（实测 DEF 的
   * Metal2：5618 走线 + 22 引脚），只记首个形状的 role 会把整层误标成 pin。
   */
  roles: Partial<Record<PhysicalShapeRole, number>>;
  gdsLayer: number | null;
  gdsDatatype: number | null;
  shapes: number;
  vertices: number;
  bbox: PhysicalBBox | null;
}

export interface PhysicalUnits {
  /** 1 dbu 合多少 µm（解析器最终采用的值）。 */
  dbuInMicrons: number;
  /** 文件里字面声明的值（未做合理性修正前）。 */
  declaredDbuInMicrons: number;
  /** 声明值是否落在物理上说得通的区间内。 */
  plausible: boolean;
  /** 不合理时给 UI 的一句话说明；英文，属用户可见文案。 */
  note: string | null;
}

export interface PhysicalDesign {
  source: "def" | "gds" | "merged";
  designName: string;
  units: PhysicalUnits;
  die: PhysicalBBox | null;
  rows: PhysicalRow[];
  components: PhysicalComponent[];
  ports: PhysicalPort[];
  nets: PhysicalNet[];
  connectivity?: Map<string,{endpoints:string[];use?:string}>;
  shapes: PhysicalShape[];
  /** cell 名 → 该 cell 的几何包围盒（GDS 解析产出，DEF 侧用于画实例轮廓）。 */
  cellOutlines: Map<string, PhysicalBBox>;
  layers: LayerSummary[];
  stats: {
    components: number;
    ports: number;
    nets: number;
    shapes: number;
    vertices: number;
    /** 未能精确三角化、按包围盒画的形状数。 */
    simplified: number;
    /** DEF 里由过孔名推导出的焊盘个数（尺寸是示意值，单独计数便于 UI 说明）。 */
    vias: number;
  };
  limits: {
    shapesTruncated: boolean;
    verticesTruncated: boolean;
    instancesTruncated: boolean;
    /** 无法识别的 GDS 记录条数（解析器跳过但如实上报）。 */
    unknownRecords: number;
    /** 识别到但按结构跳过的 DEF 顶层语句/段数（实测 TRACKS×14 + GCELLGRID×2）。 */
    skippedSections: number;
    /** GDS 里没展开的 AREF 个数（本仓库真实产物为 0，展开语义无可验证样本，不猜）。 */
    skippedArrays: number;
  };
  /** 面向用户的英文说明（单位不可信、朝向未知等），有上限，不静默累加成长列表。 */
  warnings: string[];
}

export function bboxOfPoints(points: ReadonlyArray<PhysicalPoint>): PhysicalBBox | null {
  if (points.length === 0) {
    return null;
  }
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const point of points) {
    minX = Math.min(minX, point.x);
    minY = Math.min(minY, point.y);
    maxX = Math.max(maxX, point.x);
    maxY = Math.max(maxY, point.y);
  }
  return { minX, minY, maxX, maxY };
}

export function mergeBBox(a: PhysicalBBox | null, b: PhysicalBBox | null): PhysicalBBox | null {
  if (a === null) {
    return b === null ? null : { ...b };
  }
  if (b === null) {
    return { ...a };
  }
  return {
    minX: Math.min(a.minX, b.minX),
    minY: Math.min(a.minY, b.minY),
    maxX: Math.max(a.maxX, b.maxX),
    maxY: Math.max(a.maxY, b.maxY),
  };
}

export function bboxArea(box: PhysicalBBox | null): number {
  if (box === null) {
    return 0;
  }
  return Math.max(0, box.maxX - box.minX) * Math.max(0, box.maxY - box.minY);
}

/** 设计整体的包围盒（die 优先，其次所有形状）。 */
export function designBounds(design: PhysicalDesign): PhysicalBBox | null {
  let box = design.die ? { ...design.die } : null;
  for (const shape of design.shapes) {
    box = mergeBBox(box, shape.bbox);
  }
  return box;
}

/**
 * dbu 合理区间：0.1pm..1µm。超出即认为文件单位字段不可信。
 * （本仓库真实产物 `design.gds` 的 UNITS 按 IBM 370 base-16 短浮点解出
 * 1.0e-3 µm/dbu 与 1.0e-9 m/dbu，与同批 DEF `UNITS DISTANCE MICRONS 1000` 一致；
 * 保留区间校验是为了对其它写出端的异常值仍能显式报警而不是静默错 scale。）
 */
const PLAUSIBLE_DBU_IN_MICRONS: readonly [number, number] = [1e-4, 1];

export function describeUnits(
  declaredDbuInMicrons: number,
  fallbackDbuInMicrons: number,
  context: string,
): PhysicalUnits {
  const finite = Number.isFinite(declaredDbuInMicrons) && declaredDbuInMicrons > 0;
  const plausible = finite && declaredDbuInMicrons >= PLAUSIBLE_DBU_IN_MICRONS[0] && declaredDbuInMicrons <= PLAUSIBLE_DBU_IN_MICRONS[1];
  if (plausible) {
    return {
      dbuInMicrons: declaredDbuInMicrons,
      declaredDbuInMicrons,
      plausible: true,
      note: null,
    };
  }
  return {
    dbuInMicrons: fallbackDbuInMicrons,
    declaredDbuInMicrons: finite ? declaredDbuInMicrons : 0,
    plausible: false,
    note:
      `${context} declares ${finite ? declaredDbuInMicrons.toExponential(3) : "an unreadable"} µm per dbu, ` +
      `which is not physically plausible for this flow; scaled as ${fallbackDbuInMicrons} µm per dbu instead.`,
  };
}

/** DEF/GDS 都缺信息时的通用兜底：1 dbu = 1nm（与本仓库真实产物一致）。 */
export const DEFAULT_DBU_IN_MICRONS = 0.001;

/** 告警上限：再多就只记数不记内容，避免一个坏文件刷出冗长列表。 */
export const MAX_PHYSICAL_WARNINGS = 24;

export function warn(design: PhysicalDesign, message: string): void {
  if (design.warnings.length < MAX_PHYSICAL_WARNINGS) {
    design.warnings.push(message);
  }
}

export function emptyDesign(source: PhysicalDesign["source"], designName: string): PhysicalDesign {
  return {
    source,
    designName,
    units: {
      dbuInMicrons: DEFAULT_DBU_IN_MICRONS,
      declaredDbuInMicrons: DEFAULT_DBU_IN_MICRONS,
      plausible: true,
      note: null,
    },
    die: null,
    rows: [],
    components: [],
    ports: [],
    nets: [],
    shapes: [],
    cellOutlines: new Map(),
    layers: [],
    stats: { components: 0, ports: 0, nets: 0, shapes: 0, vertices: 0, simplified: 0, vias: 0 },
    limits: {
      shapesTruncated: false,
      verticesTruncated: false,
      instancesTruncated: false,
      unknownRecords: 0,
      skippedSections: 0,
      skippedArrays: 0,
    },
    warnings: [],
  };
}

/** 单层形状计数（预算用）：放在 WeakMap 里，不混进可序列化的设计结构。 */
const layerCounts = new WeakMap<PhysicalDesign, Map<string, number>>();

export interface ShapeBudget {
  maxShapes?: number;
  maxVertices?: number;
  maxShapesPerLayer?: number;
  /** Worker 建索引时只累计统计，不把全部形状复制到设计对象。 */
  retainShapes?: boolean;
}

/** 溢出一个形状并累计统计；超预算时只置截断标记，返回 false 让调用方停止录入。 */
export function pushShape(design: PhysicalDesign, shape: PhysicalShape, budget: ShapeBudget = {}): boolean {
  const maxShapes = budget.maxShapes ?? MAX_PHYSICAL_SHAPES;
  const maxVertices = budget.maxVertices ?? MAX_PHYSICAL_VERTICES;
  const maxShapesPerLayer = budget.maxShapesPerLayer ?? MAX_SHAPES_PER_LAYER;
  if (design.stats.shapes >= maxShapes) {
    design.limits.shapesTruncated = true;
    return false;
  }
  let counts = layerCounts.get(design);
  if (counts === undefined) {
    counts = new Map<string, number>();
    layerCounts.set(design, counts);
  }
  const seen = counts.get(shape.layer) ?? 0;
  if (seen >= maxShapesPerLayer) {
    design.limits.shapesTruncated = true;
    return false;
  }
  if (design.stats.vertices + shape.points.length > maxVertices) {
    design.limits.verticesTruncated = true;
    return false;
  }
  if (budget.retainShapes !== false) design.shapes.push(shape);
  design.stats.shapes += 1;
  design.stats.vertices += shape.points.length;
  counts.set(shape.layer, seen + 1);
  return true;
}

/**
 * 把已录入形状归并成层清单（UI 层面板的单一数据源）。
 * `roleFor` 传入层名→规范角色的解析（一般是 `LayerRegistry.fromName`）；
 * 不传时退化为“首个形状的 role”，仅用于没有注册表的场景。
 */
export function summarizeLayers(
  design: PhysicalDesign,
  roleFor?: (layerName: string) => PhysicalShapeRole,
): LayerSummary[] {
  const byLayer = new Map<string, LayerSummary>();
  for (const shape of design.shapes) {
    let entry = byLayer.get(shape.layer);
    if (entry === undefined) {
      entry = {
        name: shape.layer,
        role: roleFor?.(shape.layer) ?? shape.role,
        roles: {},
        gdsLayer: null,
        gdsDatatype: null,
        shapes: 0,
        vertices: 0,
        bbox: null,
      };
      byLayer.set(shape.layer, entry);
    }
    entry.shapes += 1;
    entry.vertices += shape.points.length;
    entry.roles[shape.role] = (entry.roles[shape.role] ?? 0) + 1;
    entry.bbox = mergeBBox(entry.bbox, shape.bbox);
    if (entry.gdsLayer === null && shape.gdsLayer !== undefined) {
      entry.gdsLayer = shape.gdsLayer;
      entry.gdsDatatype = shape.gdsDatatype ?? null;
    }
  }
  return [...byLayer.values()];
}
