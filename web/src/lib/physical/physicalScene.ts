/**
 * `PhysicalDesign` → 3D 场景：把版图层按真实堆叠挤成实体（DEF / GDS 共用一套）。
 *
 * 三个必须写清楚的事实：
 *
 * 1. **坐标方向**。DEF/GDS 的 y 轴朝上，而 `SceneBuilder` 约定录入的是 2D 文档坐标
 *    （y 朝下，`finish()` 再取负翻成世界 +Y 朝上）。所以这里喂进去前先 `physicalGroundY`
 *    取负，翻回来后才与真实版图同向；直接喂原始 y 会得到上下镜像的芯片。
 * 2. **z 只是示意，不是工艺数据**。层厚与层间距在 DEF/GDS 里没有（要 TCAD/技术文件），
 *    因此按 `LayerDefinition.level` 均匀抬高，并按图形尺寸自适应放大（`zScale`）。
 *    UI 必须说"堆叠按层序示意"，不能声称是真实膜厚。
 * 3. **不静默丢数据**。层不可见、形状超预算、无宽度折线、三角化退化各有一个计数，
 *    由查看器状态栏如实显示；退化多边形按包围盒挤出的比例来自 `addPolygonPrism` 的返回值。
 *
 * 拾取：每个实体带 `s:<shapeId>` 的 pickId 与一行 detail（层名 / 网络 / 实例 / 线宽来源），
 * 与几何同源，不会出现"点到的不是画的那个"。
 */
import { parseCssColor, type RgbaColor } from "../blockdiagram/render/color";
import { BoxInstances, rectangular } from "./boxInstances";
import { expandDetail, instanceCeiling, PHYSICAL_SHAPE_BUDGET, sampleDetail } from "./detailBudget";
import { expandBox, SceneBuilder, type Scene3D, type SolidRole } from "../gl/scene";
import { LayerRegistry, type PhysicalLayerDefinition } from "./layers";
import type { PhysicalBBox, PhysicalDesign, PhysicalShape, PhysicalShapeRole } from "./model";

/** 每个堆叠 level 之间的空气隙（世界单位，与 dbu 同量纲）。 */
export const LAYER_GAP = 900;

/** 单层实体的挤出厚度（再乘 `HEIGHT_BY_ROLE`）。 */
export const SHAPE_HEIGHT = 620;

export { PHYSICAL_SHAPE_BUDGET } from "./detailBudget";

/** 标注上限（与 `SceneBuilder.maxLabels` 同一口径，屏幕恒定字号）。 */
export const PHYSICAL_LABEL_BUDGET = 1_500;

/** 形状角色 → 实体批次角色。文本走标注，不进实体批。 */
const SOLID_ROLE_BY_ROLE: Readonly<Record<Exclude<PhysicalShapeRole, "text">, SolidRole>> = {
  "die-area": "layer",
  instance: "instance",
  device: "layer",
  wire: "wire",
  via: "via",
  pin: "pin",
  fill: "fill",
};

/** 半透明度：衬底/实例轮廓要能看穿，金属不透明。 */
const ALPHA_BY_ROLE: Readonly<Record<PhysicalShapeRole, number>> = {
  "die-area": 0.32,
  instance: 0.45,
  device: 0.7,
  wire: 1,
  via: 0.85,
  pin: 1,
  fill: 0.4,
  text: 1,
};

/** 相对层高（× `SHAPE_HEIGHT`）：die 边框压平，否则首屏被一块大板糊住。 */
const HEIGHT_BY_ROLE: Readonly<Record<PhysicalShapeRole, number>> = {
  "die-area": 0.18,
  instance: 0.55,
  device: 0.8,
  wire: 1,
  via: 1,
  pin: 1.12,
  fill: 0.6,
  text: 0,
};

const SHAPE_PICK_PREFIX = "s:";

export function physicalShapePickId(shapeId: string): string {
  return `${SHAPE_PICK_PREFIX}${shapeId}`;
}

/** 拾取结果 → 形状 id；不是形状批次的前缀一律返回 null（让调用方继续试别的语义）。 */
export function shapeIdFromPickId(pickId: string): string | null {
  return pickId.startsWith(SHAPE_PICK_PREFIX) ? pickId.slice(SHAPE_PICK_PREFIX.length) : null;
}

/** 见文件头第 1 条：物理坐标 y 朝上 → 构建器要求的文档坐标 y 朝下。 */
export function physicalGroundY(y: number): number {
  return -y;
}

/**
 * 形状 → 层定义。有原始 GDS 层号时按 `layer/datatype` 查表（同一个层名在不同 datatype
 * 下可能是 NET 也可能是 FILL），否则按 DEF 的层名直接取。
 */
export function layerDefinitionFor(registry: LayerRegistry, shape: PhysicalShape): PhysicalLayerDefinition {
  if (shape.gdsLayer !== undefined) {
    return registry.resolve(shape.gdsLayer, shape.gdsDatatype ?? 0);
  }
  return registry.fromName(shape.layer);
}

function groundRing(points: ReadonlyArray<{ x: number; y: number }>): Array<[number, number]> {
  return points.map((point) => [point.x, physicalGroundY(point.y)] as [number, number]);
}

/** 设计尺寸（dbu）：die 优先，没有 die 就用各层并集。 */
export function designExtent(design: PhysicalDesign): number {
  let extent = 0;
  if (design.die !== null) {
    extent = Math.max(design.die.maxX - design.die.minX, design.die.maxY - design.die.minY);
  }
  for (const layer of design.layers) {
    const box = layer.bbox;
    if (box !== null) {
      extent = Math.max(extent, box.maxX - box.minX, box.maxY - box.minY);
    }
  }
  return extent;
}

/**
 * z 自适应：以 200000 dbu（本仓库真实 die ≈ 210 µm）为基准 1.0，
 * 小版图不至于薄成一张纸，大版图不至于厚成方块。上下限是显示经验值，不是工艺量。
 */
export function autoZScale(extent: number): number {
  if (!Number.isFinite(extent) || extent <= 0) {
    return 1;
  }
  return Math.min(4, Math.max(0.25, extent / 200_000));
}

/** 拾取详情一行话：全英文（用户可见文案），并说明线宽是不是实测值。 */
export function describePhysicalShape(shape: PhysicalShape): string {
  const parts = [shape.layer];
  if (shape.net !== undefined && shape.net !== "") {
    parts.push(`net ${shape.net}`);
  }
  if (shape.instance !== undefined && shape.instance !== "") {
    parts.push(`instance ${shape.instance}`);
  }
  if (shape.cell !== undefined && shape.cell !== "") {
    parts.push(`cell ${shape.cell}`);
  }
  if (shape.kind === "path") {
    parts.push(`width ${Math.round(shape.width)} dbu (${shape.widthSource})`);
  } else if (shape.kind === "polygon" && shape.width > 0) {
    parts.push(`${Math.round(shape.width)} dbu across`);
  }
  return parts.join(" · ");
}

import { indexOfDesign, cellGroup, overlaps, type Display } from "./spatial";
export interface PhysicalSceneOptions {
  instanceBoxes?: boolean;
  /** CSS canvas area, excluding side panels. Explicit maxShapes disables expansion. */
  viewportPixels?: number;
  display?: Display;
  viewport?: Display["region"];
  pixelScale?: number;
  registry?: LayerRegistry;
  /** 只显示集合内的层名；省略时按各层的 `defaultVisible`。 */
  visibleLayers?: ReadonlySet<string> | null;
  /** 高亮某根网络：描边而不是换色，避免"选中就改数据色"的错觉。 */
  highlightNet?: string | null;
  /** 高亮网络专用色；省略时用中性白。 */
  highlightColor?: string;
  selectedShapeIds?: ReadonlySet<string> | null;
  /** z 放大倍数；省略时按 `autoZScale` 自适应。 */
  zScale?: number;
  /** 画 DEF 布局行基线（GDS 来源没有行信息，自动跳过）。 */
  showPlacementRows?: boolean;
  /** 画引脚名（DEF `PINS` 来的；GDS 靠 TEXT 元素自带标注）。 */
  showPortLabels?: boolean;
  maxShapes?: number;
  maxLabels?: number;
  /** 按网络着色（看单根网络在 3D 里的走向时用）。 */
  netColors?: ReadonlyMap<string, RgbaColor> | null;
  uint32Indices?: boolean;
}

export interface PhysicalSceneStats {
  /** 设计里的形状总数。 */
  shapes: number;
  drawn: number;
  /** 细节分级与绘制预算合计省略的可见形状。 */
  skippedShapes: number;
  belowResolution: number;
  instanced: number;
  /** 没能精确三角化、按包围盒挤出的形状数。 */
  simplified: number;
  /** 未生成实体、改用同层像素格代表线段的图元数（属于 skippedShapes）。 */
  aggregated?: number;
  overviewSegments?: number;
  /** 顶点不足 3 个、一个实体都挤不出来的形状数（画不出，也不能算成画了）。 */
  degenerate: number;
  /** 宽度为 0、只能按中心线画的折线数。 */
  centerLines: number;
  /** 尝试添加的标注数（被 `maxLabels` 拦掉多少看 `scene.stats.droppedLabels`）。 */
  labels: number;
  /** 参与本次构建的层数（不等于 `design.layers.length`，不可见层不计）。 */
  layers: number;
  /** 本设计尺寸下实际采用的 z 放大倍数。 */
  zScale: number;
}

export interface PhysicalSceneResult {
  scene: Scene3D;
  stats: PhysicalSceneStats;
}

/** 把已解析的版图挤成 3D 场景。纯函数：同样的 design + options 得到同样的顶点。 */
export function buildPhysicalScene(
  design: PhysicalDesign,
  options: PhysicalSceneOptions = {},
): PhysicalSceneResult {
  const registry = options.registry ?? new LayerRegistry();
  const maxShapes = Math.max(0, Math.floor(options.maxShapes ?? PHYSICAL_SHAPE_BUDGET));
  const maxLabels = options.maxLabels ?? PHYSICAL_LABEL_BUDGET;
  const visibleLayers = options.visibleLayers ?? null;
  const zScale = options.zScale ?? autoZScale(designExtent(design));
  const highlightNet = options.highlightNet ?? null;
  const selected = options.selectedShapeIds ?? null;
  const netColors = options.netColors ?? null;
  const builder = new SceneBuilder({ uint32Indices: options.uint32Indices ?? true, maxLabels });
  const stats: PhysicalSceneStats = {
    shapes: design.shapes.length,
    drawn: 0,
    skippedShapes: 0,
    belowResolution: 0,
    instanced: 0,
    simplified: 0,
    degenerate: 0,
    centerLines: 0,
    labels: 0,
    layers: 0,
    zScale,
  };
  const countedLayers = new Set<string>();
  const outlineColor = parseCssColor(options.highlightColor ?? "#e6e8ee", 0.95);

  const ui=options.display??{};
  const idx=indexOfDesign(design);
  const hidden=new Set(ui.hidden);
  const active=(s:PhysicalShape)=>!!selected?.has(s.id)||!!(highlightNet && s.net===highlightNet);
  const mode=highlightNet||selected?.size?ui.mode:"normal";
  const candidates=options.viewport?idx.query(options.viewport):design.shapes;
  // An isolated layer is an explicit inspection request. Keep even subpixel
  // vias eligible and let the spatial budget bound the number of solids.
  const dense = !!ui.profile && ui.profile !== "performance" && options.maxShapes === undefined;
  const pixels = options.viewportPixels ?? 0;
  const minSpan = options.pixelScale && visibleLayers?.size !== 1 ? (dense ? 0.1 : 0.65) / options.pixelScale : 0;
  const ceiling = options.instanceBoxes && options.maxShapes === undefined
    ? dense ? Math.min(360_000, Math.max(160_000, Math.floor(pixels / 3))) : instanceCeiling(pixels)
    : maxShapes;
  const fine: PhysicalShape[] = [];
  const smallByLayer = new Map<string, PhysicalShape[]>();
  const represented = new Set<string>();
  const picked: PhysicalShape[] = [], traced: PhysicalShape[] = [], pins: PhysicalShape[] = [];
  const powerGrid: PhysicalShape[] = [], ordinary: PhysicalShape[] = [], labels: PhysicalShape[] = [];
  for (const s of candidates) {
    if (ui.region && !overlaps(s.bbox, ui.region)) continue;
    const power = !!s.net && (idx.pdn.has(s.net) || /^(vdd|vss|gnd|vccd1|vssd1)$/i.test(s.net));
    if (hidden.has(s.role) || (power && hidden.has("PDN")) || (s.instance && hidden.has(cellGroup(s.cell)))) continue;
    if (mode === "only" && !active(s)) continue;
    if (ui.profile === "routing" && !active(s) && !["wire", "via", "pin"].includes(s.role)) continue;
    const def = layerDefinitionFor(registry, s);
    if (!(visibleLayers === null ? def.defaultVisible : visibleLayers.has(def.name))) continue;
    if (s.kind !== "text") {
      const span = Math.max(s.bbox.maxX - s.bbox.minX, s.bbox.maxY - s.bbox.minY);
      if (span < minSpan && s.role !== "pin" && !active(s)) {
        const small = smallByLayer.get(def.name);
        if (small) small.push(s);
        else smallByLayer.set(def.name, [s]);
        continue;
      }
      represented.add(def.name);
    }
    if (s.kind === "text") labels.push(s);
    else if (selected?.has(s.id)) picked.push(s);
    else if (highlightNet && s.net === highlightNet) traced.push(s);
    else if (candidates.length > maxShapes && s.role === "pin") pins.push(s);
    else {
      if (power && candidates.length > maxShapes) powerGrid.push(s);
      else ordinary.push(s);
    }
  }
  const layerSamples: PhysicalShape[] = [];
  for (const [layer, small] of smallByLayer) {
    const retained = represented.has(layer) ? [] : sampleDetail(small, 32);
    layerSamples.push(...retained);
    stats.belowResolution += small.length - retained.length;
    if (ceiling <= maxShapes) continue;
    const retainedSet = new Set(retained);
    for (const s of small) {
      const span = Math.max(s.bbox.maxX - s.bbox.minX, s.bbox.maxY - s.bbox.minY);
      if (!retainedSet.has(s) && span >= minSpan * (0.15 / 0.65) && rectangular(s)) fine.push(s);
    }
  }
  let available = maxShapes;
  const pools = [picked, traced, pins, layerSamples, powerGrid, ordinary];
  const retained: PhysicalShape[][] = [];
  for (const pool of pools) {
    // Reserve at least 80% of the remaining slots for signal geometry when
    // a dense power grid would otherwise consume the whole view.
    const limit = pool === powerGrid
      ? Math.max(available - ordinary.length, Math.ceil(available / 5))
      : available;
    const kept = sampleDetail(pool, limit);
    available -= kept.length;
    retained.push(kept);
  }
  const expand = ceiling > maxShapes && (available === 0 || fine.length > 0);
  const boxes = options.instanceBoxes && maxShapes - available + fine.length >= 128
    ? new BoxInstances(expand ? pools : retained) : null;
  if (expand && boxes) {
    stats.belowResolution -= expandDetail(pools, retained, fine, boxes, ceiling,
      s => !!ui.outline?.includes(layerDefinitionFor(registry, s).name) && !active(s));
  }
  stats.skippedShapes = stats.belowResolution;
  for (let i = 0; i < pools.length; i++) stats.skippedShapes += pools[i]!.length - retained[i]!.length;
  // 全景补绘：按层和屏幕像素格聚合未入选的真实边或中心线，不创建可拾取对象。
  if (dense && stats.skippedShapes && options.pixelScale && options.pixelScale > 0) {
    const scale = options.pixelScale;
    const limit = Math.min(160_000, Math.max(24_000, Math.floor(pixels / 4)));
    const drawn = new Set<PhysicalShape>();
    for (const group of retained) for (const shape of group) drawn.add(shape);
    const bins = new Map<string, { shape: PhysicalShape; edge: number; length: number; count: number }>();
    // 小图元从原分组读取，避免重复计入保层样本。
    for (const pool of [ordinary, powerGrid, pins, ...smallByLayer.values()]) for (const shape of pool) {
      if (drawn.has(shape) || shape.points.length < (shape.kind === "path" ? 2 : 3)) continue;
      const b = shape.bbox;
      const key = `${shape.layer}:${Math.floor((b.minX+b.maxX)*scale/2)}:${Math.floor((b.minY+b.maxY)*scale/2)}`;
      const bin = bins.get(key);
      if (!bin && bins.size >= limit) continue;
      let edge = 0, length = 0;
      for (let i = 1; i < shape.points.length; i++) {
        const a = shape.points[i-1]!, p = shape.points[i]!;
        const d = (a.x-p.x)**2 + (a.y-p.y)**2;
        if (d > length) { length = d; edge = i; }
      }
      if (!length) continue;
      if (bin && bin.length >= length) bin.count++;
      else bins.set(key, { shape, edge, length, count: (bin?.count ?? 0)+1 });
    }
    stats.aggregated = 0;
    stats.overviewSegments = bins.size;
    for (const {shape, edge, count} of bins.values()) {
      const def = layerDefinitionFor(registry, shape);
      countedLayers.add(def.name);
      const a = shape.points[edge-1]!, b = shape.points[edge]!;
      const z = (def.level * LAYER_GAP + SHAPE_HEIGHT * HEIGHT_BY_ROLE[shape.role]) * zScale;
      const alpha = (mode === "dim" ? 0.12 : ui.opacity ?? 1) * Math.min(0.9, 0.5 + count * 0.08);
      const color = (shape.net && netColors?.get(shape.net)) || parseCssColor(ui.colors?.[def.name] ?? def.color, alpha);
      builder.addSegment([a.x,-a.y,z], [b.x,-b.y,z], color, "net");
      stats.aggregated += count;
    }
  }
  const groups = [labels, ...retained];
  for (const group of groups) for (const shape of group) {
    const definition = layerDefinitionFor(registry, shape);
    if (shape.kind === "text") {
      stats.labels += 1;
      builder.addLabel({
        x: shape.points[0]?.x ?? 0,
        y: physicalGroundY(shape.points[0]?.y ?? 0),
        z: (definition.level + 1) * LAYER_GAP * zScale,
        text: shape.label ?? shape.net ?? shape.layer,
        sizePx: 12,
        color: parseCssColor("#e6e8ee", 0.9),
        align: "center",
        // 引脚/网络标注优先于层名，避免首屏只剩一堆层标签。
        priority: shape.net !== undefined ? 1 : 3,
      });
      continue;
    }
    countedLayers.add(definition.name);
    const zMin = definition.level * LAYER_GAP * zScale;
    const zMax = zMin + SHAPE_HEIGHT * HEIGHT_BY_ROLE[shape.role] * zScale;
    const override = shape.net !== undefined ? netColors?.get(shape.net) : undefined;
    const custom=ui.colors?.[definition.name];
    const color = override ?? parseCssColor(typeof custom==="string"?custom:definition.color, ALPHA_BY_ROLE[shape.role]*(mode==="dim"&&!active(shape)?0.12:ui.opacity??1));
    if(ui.outline?.includes(definition.name)&&!active(shape)){
      addOutline(builder,shape,zMax,color);stats.drawn++;continue;
    }
    const solidRole = SOLID_ROLE_BY_ROLE[shape.role === "text" ? "instance" : shape.role];
    const pick = { pickId: physicalShapePickId(shape.id), detail: describePhysicalShape(shape) };
    if (boxes?.add(builder, shape, solidRole, zMin, zMax, color, pick.pickId, pick.detail)) {
      stats.instanced++;
      stats.drawn++;
      if (active(shape)) addOutline(builder, shape, zMax + 30 * zScale, outlineColor);
      continue;
    }
    if (shape.kind === "path") {
      if (shape.width > 0) {
        builder.addRibbon(groundRing(shape.points), shape.width, zMin, zMax, color, solidRole, pick);
      } else {
        // 零宽度折线只能按中心线画：真实产物里 GDS PATH 全带 WIDTH、DEF 走线有规则宽度，
        // 走到这里说明来了别的数据源，宁可画线也不猜一个宽度值。
        stats.centerLines += 1;
        addPolyline(builder, shape.points, zMax, color, "net");
      }
    } else if (shape.points.length < 3) {
      // 少于 3 个顶点的 polygon 挤不出任何实体（`addPolygonPrism` 直接返回 false）：
      // 单独计一笔，不能混进 `simplified`，更不能算成已绘制。
      stats.degenerate += 1;
      continue;
    } else if (!builder.addPolygonPrism(groundRing(shape.points), zMin, zMax, color, solidRole, pick)) {
      stats.simplified += 1;
    }
    stats.drawn += 1;
    const highlighted =
      (highlightNet !== null && shape.net === highlightNet) || selected?.has(shape.id) === true;
    if (highlighted) {
      addOutline(builder, shape, zMax + 30 * zScale, outlineColor);
    }
  }

  if(design.components.length && !hidden.has("instance") && ui.profile !== "routing"){
    const anchors=new Set<string>();
    const net=design.connectivity?.get(highlightNet??"");
    for(const term of net?.endpoints??[])anchors.add(term.split(" ")[0]!);
    const r=designExtent(design)/600;
    let last: [number,number,number]|undefined;
    let count=0;
    for(const c of design.components){
      if(!c.placed||hidden.has(cellGroup(c.cell)))continue;
      const point={minX:c.x,maxX:c.x,minY:c.y,maxY:c.y};
      const hot=anchors.has(c.name)||selected?.has("@"+c.name);
      if(ui.region&&!overlaps(point,ui.region)||options.viewport&&!overlaps(point,options.viewport))continue;
      if(!hot&&(mode==="only"||!ui.origins||count++>=12000))continue;
      const p:[number,number,number]=[c.x,-c.y,0];
      const ink=parseCssColor(hot?"#ffbc55":"#8597ac",hot?1:0.45);
      builder.addSegment([c.x-r,-c.y,0],[c.x+r,-c.y,0],ink,"net");
      builder.addSegment([c.x,-c.y-r,0],[c.x,-c.y+r,0],ink,"net");
      if(hot&&ui.trace&&last)builder.addSegment(last,p,ink,"net");
      if(hot)last=p;
    }
  }
  // die 边界始终按线画：专业查看器里芯片轮廓不是一层可选材料，它得一直在。
  addDieBoundary(builder, design, zScale);

  if(ui.marks?.length||ui.lines?.length){
    const z=(Math.max(0,...design.layers.map(l=>registry.fromName(l.name).level))+2)*LAYER_GAP*zScale;
    for(const mark of ui.marks??[]){
      const {minX:x,minY:y,maxX:u,maxY:v}=mark.box;
      const ring:[number,number][]=[[x,-y],[u,-y],[u,-v],[x,-v]];
      if(mark.fill)builder.addPolygonPrism(ring,z,z+1,parseCssColor(mark.color,0.55),"layer");
      else for(let i=0;i<4;i++)builder.addSegment([...ring[i]!,z],[...ring[(i+1)%4]!,z],parseCssColor(mark.color,1),"net");
    }
    for(const line of ui.lines??[])addPolyline(builder,line,z,parseCssColor("#ffbb54",1),"net");
  }
  stats.layers = countedLayers.size;
  const base = { scene: builder.finish(), stats };
  boxes?.finish(base.scene);
  return withPhysicalOverlays(base, design, { ...options, registry });
}

/** Rows and pin labels share the immutable mesh, pick list and native TEXT labels. */
export function withPhysicalOverlays(
  base: PhysicalSceneResult,
  design: PhysicalDesign,
  options: PhysicalSceneOptions,
): PhysicalSceneResult {
  const ui = options.display;
  if (ui?.region || (ui?.mode === "only" && (options.highlightNet || options.selectedShapeIds?.size))) return base;
  const rows = options.showPlacementRows !== false && design.rows.length > 0;
  const ports = options.showPortLabels !== false && !ui?.hidden?.includes("pin") && design.ports.length > 0;
  if (!rows && !ports) return base;

  const { scene } = base;
  const stats = { ...base.stats };
  const builder = new SceneBuilder({
    maxLabels: Math.max(0, (options.maxLabels ?? PHYSICAL_LABEL_BUDGET) - scene.labels.length),
  });
  if (rows) addPlacementRows(builder, design, stats.zScale);
  if (ports) addPortLabels(builder, design, options.registry ?? new LayerRegistry(), stats.zScale, stats, options.visibleLayers ?? null);
  const extra = builder.finish();
  const bounds = { ...scene.bounds };
  if (extra.stats.segments) expandBox(bounds, extra.bounds);
  const lines = scene.lines.slice();
  const outline = lines.findIndex(line => line.role === "outline");
  lines.splice(outline < 0 ? lines.length : outline, 0, ...extra.lines);
  return {
    stats,
    scene: {
      ...scene, bounds, lines, labels: scene.labels.concat(extra.labels),
      stats: {
        ...scene.stats,
        segments: scene.stats.segments + extra.stats.segments,
        labels: scene.stats.labels + extra.stats.labels,
        droppedLabels: scene.stats.droppedLabels + extra.stats.droppedLabels,
      },
    },
  };
}

function addPolyline(
  builder: SceneBuilder,
  points: ReadonlyArray<{ x: number; y: number }>,
  z: number,
  color: RgbaColor,
  role: "net" | "grid",
): void {
  for (let index = 0; index + 1 < points.length; index += 1) {
    const a = points[index]!;
    const b = points[index + 1]!;
    builder.addSegment([a.x, physicalGroundY(a.y), z], [b.x, physicalGroundY(b.y), z], color, role);
  }
}

/** 选中/高亮：沿点序描一圈轮廓线，悬在实体上沿，不改实体颜色。 */
function addOutline(
  builder: SceneBuilder,
  shape: PhysicalShape,
  z: number,
  color: RgbaColor,
): void {
  const points = shape.points;
  if (points.length < 2) {
    return;
  }
  const closed = shape.kind === "polygon";
  const segments = closed ? points.length : points.length - 1;
  for (let index = 0; index < segments; index += 1) {
    const a = points[index]!;
    const b = points[(index + 1) % points.length]!;
    builder.addSegment(
      [a.x, physicalGroundY(a.y), z],
      [b.x, physicalGroundY(b.y), z],
      color,
      "selection",
    );
  }
}

/**
 * die 轮廓：贴地走一圈矩形。与 DIEAREA 层实体是两件事——层实体默认不可见（会把整版糊住），
 * 边界线则永远可见；两者共用 `design.die` 同一数据源，不会对不上。
 */
function addDieBoundary(builder: SceneBuilder, design: PhysicalDesign, zScale: number): void {
  const die = design.die;
  if (die === null) {
    return;
  }
  const color = parseCssColor("#aab3c2", 0.8);
  const z = -LAYER_GAP * 0.15 * zScale;
  const corners: Array<[number, number]> = [
    [die.minX, die.minY],
    [die.maxX, die.minY],
    [die.maxX, die.maxY],
    [die.minX, die.maxY],
  ];
  for (let index = 0; index < corners.length; index += 1) {
    const a = corners[index]!;
    const b = corners[(index + 1) % corners.length]!;
    builder.addSegment(
      [a[0], physicalGroundY(a[1]), z],
      [b[0], physicalGroundY(b[1]), z],
      color,
      "outline",
    );
  }
}

/**
 * 引脚名标注。DEF 来源没有 TEXT 元素（标注在 GDS 里），但 `PINS` 段给了 22 个端口名与
 * 它们的金属矩形，因此从这里标；优先级高于形状自带的文本标注，首屏一定能看到管脚名。
 * 引脚金属被隐藏时它的名字也得跟着隐藏，否则层关了还剩个标签飘在半空。
 */
function addPortLabels(
  builder: SceneBuilder,
  design: PhysicalDesign,
  registry: LayerRegistry,
  zScale: number,
  stats: PhysicalSceneStats,
  visibleLayers: ReadonlySet<string> | null,
): void {
  for (const port of design.ports) {
    const anchor = port.shapes[0];
    if (anchor === undefined) {
      continue;
    }
    const definition = layerDefinitionFor(registry, anchor);
    if (!(visibleLayers === null ? definition.defaultVisible : visibleLayers.has(definition.name))) {
      continue;
    }
    builder.addLabel({
      x: (anchor.bbox.minX + anchor.bbox.maxX) / 2,
      y: physicalGroundY((anchor.bbox.minY + anchor.bbox.maxY) / 2),
      z: (definition.level + 1.4) * LAYER_GAP * zScale,
      text: port.name,
      sizePx: 12,
      color: parseCssColor("#ffb547", 0.95),
      align: "center",
      priority: 0,
    });
    stats.labels += 1;
  }
}

/**
 * DEF 布局行。真实产物里 `ROW_0 … ROW_51` 只给 `x/y/DO n STEP dx`，
 * **行高需要 LEF 的 SITE 定义**（本产物没有），所以按基线画，不编一个行高出来。
 */
function addPlacementRows(builder: SceneBuilder, design: PhysicalDesign, zScale: number): void {
  if (design.rows.length === 0) {
    return;
  }
  const color = parseCssColor("#8d97a8", 0.5);
  const z = -LAYER_GAP * 0.4 * zScale;
  for (const row of design.rows) {
    const spanX = row.stepX * Math.max(1, row.countX);
    if (spanX <= 0) {
      continue;
    }
    const lines = row.stepY > 0 && row.countY > 1 ? row.countY : 1;
    for (let index = 0; index < lines; index += 1) {
      const y = row.y + index * row.stepY;
      builder.addSegment([row.x, physicalGroundY(y), z], [row.x + spanX, physicalGroundY(y), z], color, "grid");
    }
  }
}

/** 层面板的一行（面板的单一数据源：颜色、堆叠、可见性、真实计数都从这里来）。 */
export interface PhysicalLayerEntry {
  name: string;
  role: PhysicalShapeRole;
  color: string;
  level: number;
  gdsLayer: number | null;
  gdsDatatype: number | null;
  shapes: number;
  vertices: number;
  /** 该层上各形状角色的计数（Metal2 同时有走线与引脚）。 */
  roles: Partial<Record<PhysicalShapeRole, number>>;
  bbox: PhysicalBBox | null;
  visible: boolean;
  /** 该层在 3D 里的底/顶高度，面板画堆叠示意条用。 */
  zMin: number;
  zMax: number;
  /** 层名是 `GDS l/d` 形式 = 层映射表里没有这一项。 */
  unmapped: boolean;
}

export function physicalLayerEntries(
  design: PhysicalDesign,
  registry: LayerRegistry = new LayerRegistry(),
  visibleLayers: ReadonlySet<string> | null = null,
  zScale: number = autoZScale(designExtent(design)),
): PhysicalLayerEntry[] {
  return design.layers
    .map((layer) => {
      const definition =
        layer.gdsLayer !== null && layer.gdsLayer !== undefined
          ? registry.resolve(layer.gdsLayer, layer.gdsDatatype ?? 0)
          : registry.fromName(layer.name);
      return {
        name: layer.name,
        role: layer.role,
        color: definition.color,
        level: definition.level,
        gdsLayer: definition.gdsLayer ?? layer.gdsLayer,
        gdsDatatype: definition.gdsDatatype ?? layer.gdsDatatype,
        shapes: layer.shapes,
        vertices: layer.vertices,
        roles: layer.roles,
        bbox: layer.bbox,
        visible: visibleLayers === null ? definition.defaultVisible : visibleLayers.has(layer.name),
        zMin: definition.level * LAYER_GAP * zScale,
        zMax: definition.level * LAYER_GAP * zScale + SHAPE_HEIGHT * HEIGHT_BY_ROLE[layer.role] * zScale,
        unmapped: definition.gdsLayer !== null && /^GDS \d+\/\d+$/.test(layer.name),
      };
    })
    .sort((a, b) => a.level - b.level || a.name.localeCompare(b.name));
}
