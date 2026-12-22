/**
 * 层模型：把 GDS 的 `layer/datatype` 数字对翻成有名字的层，并给出 z 堆叠与掩膜色。
 *
 * 层名不靠记忆编造：内置表逐条抄自本仓库真实产物 `layers_map` artifact
 * （`artifacts/run-20261213T131438Z-.../layers_map/v0001/layers.map`，
 * 文件头 `File: sg13g2.map`、`Copyright 2023 IHP PDK Authors`、Apache-2.0），
 * 列格式为 `<层名> <用途列表> <GDS层号> <GDS类型>`。运行时也可以把后端下发的
 * 同名 artifact 正文喂给 `parseLayerMap`，内置表只作为拿不到该产物时的默认值。
 *
 * 掩膜色属于**数据**（同一层在任何主题下都该是同一种颜色），因此写死在这里，
 * 不走 CSS 变量；这跟 KLayout/Ledger 的做法一致。
 */
import type { PhysicalShapeRole, PhysicalShape } from "./model";

/** 一条层映射（同一 GDS 层号可按 datatype 分成多条，如 189/0=COMP、189/4=DIEAREA）。 */
export interface LayerMapEntry {
  name: string;
  uses: string[];
  gdsLayer: number;
  gdsDatatype: number;
}

/** 一个可渲染层的完整定义：堆叠序号、掩膜色、职责。 */
export interface PhysicalLayerDefinition {
  name: string;
  role: PhysicalShapeRole;
  /** 挤出层序号，越大越靠上；同一序号的层共面。 */
  level: number;
  /** CSS 颜色（掩膜色）。 */
  color: string;
  gdsLayer: number | null;
  gdsDatatype: number | null;
  /** 该层默认是否显示。设备层/文本默认关掉，避免首屏糊成一团。 */
  defaultVisible: boolean;
}

/** 找不到宽度信息时的示意线宽（dbu）。真实产物 Metal2 实测为 200，这里取同量级。 */
export const FALLBACK_LAYER_WIDTH_DBU = 180;

/** 抄自真实 layers.map 的 SG13G2 后端层堆叠（IHP 130nm）。 */
export const SG13G2_LAYER_MAP: readonly LayerMapEntry[] = [
  { name: "Metal1", uses: ["NET", "SPNET", "PIN", "LEFPIN", "VIA"], gdsLayer: 8, gdsDatatype: 0 },
  { name: "Metal1", uses: ["PIN", "LEFPIN"], gdsLayer: 8, gdsDatatype: 2 },
  { name: "Metal1", uses: ["FILL"], gdsLayer: 8, gdsDatatype: 22 },
  { name: "Metal1", uses: ["LEFOBS"], gdsLayer: 8, gdsDatatype: 4 },
  { name: "Via1", uses: ["PIN", "LEFPIN", "VIA"], gdsLayer: 19, gdsDatatype: 0 },
  { name: "Metal2", uses: ["NET", "SPNET", "PIN", "LEFPIN", "VIA"], gdsLayer: 10, gdsDatatype: 0 },
  { name: "Metal2", uses: ["PIN", "LEFPIN"], gdsLayer: 10, gdsDatatype: 2 },
  { name: "Metal2", uses: ["FILL"], gdsLayer: 10, gdsDatatype: 22 },
  { name: "Metal2", uses: ["LEFOBS"], gdsLayer: 10, gdsDatatype: 4 },
  { name: "Via2", uses: ["PIN", "LEFPIN", "VIA"], gdsLayer: 29, gdsDatatype: 0 },
  { name: "Metal3", uses: ["NET", "SPNET", "PIN", "LEFPIN", "VIA"], gdsLayer: 30, gdsDatatype: 0 },
  { name: "Metal3", uses: ["PIN", "LEFPIN"], gdsLayer: 30, gdsDatatype: 2 },
  { name: "Metal3", uses: ["FILL"], gdsLayer: 30, gdsDatatype: 22 },
  { name: "Metal3", uses: ["LEFOBS"], gdsLayer: 30, gdsDatatype: 4 },
  { name: "Via3", uses: ["PIN", "LEFPIN", "VIA"], gdsLayer: 49, gdsDatatype: 0 },
  { name: "Metal4", uses: ["NET", "SPNET", "PIN", "LEFPIN", "VIA"], gdsLayer: 50, gdsDatatype: 0 },
  { name: "Metal4", uses: ["PIN", "LEFPIN"], gdsLayer: 50, gdsDatatype: 2 },
  { name: "Metal4", uses: ["FILL"], gdsLayer: 50, gdsDatatype: 22 },
  { name: "Metal4", uses: ["LEFOBS"], gdsLayer: 50, gdsDatatype: 4 },
  { name: "Via4", uses: ["PIN", "LEFPIN", "VIA"], gdsLayer: 66, gdsDatatype: 0 },
  { name: "Metal5", uses: ["NET", "SPNET", "PIN", "LEFPIN", "VIA"], gdsLayer: 67, gdsDatatype: 0 },
  { name: "Metal5", uses: ["PIN", "LEFPIN"], gdsLayer: 67, gdsDatatype: 2 },
  { name: "Metal5", uses: ["FILL"], gdsLayer: 67, gdsDatatype: 22 },
  { name: "Metal5", uses: ["LEFOBS"], gdsLayer: 67, gdsDatatype: 4 },
  { name: "TopVia1", uses: ["PIN", "LEFPIN", "VIA"], gdsLayer: 125, gdsDatatype: 0 },
  { name: "TopMetal1", uses: ["NET", "SPNET", "PIN", "LEFPIN", "VIA"], gdsLayer: 126, gdsDatatype: 0 },
  { name: "TopMetal1", uses: ["PIN", "LEFPIN"], gdsLayer: 126, gdsDatatype: 2 },
  { name: "TopMetal1", uses: ["FILL"], gdsLayer: 126, gdsDatatype: 22 },
  { name: "TopMetal1", uses: ["LEFOBS"], gdsLayer: 126, gdsDatatype: 4 },
  { name: "TopVia2", uses: ["PIN", "LEFPIN", "VIA"], gdsLayer: 133, gdsDatatype: 0 },
  { name: "TopMetal2", uses: ["NET", "SPNET", "PIN", "LEFPIN", "VIA"], gdsLayer: 134, gdsDatatype: 0 },
  { name: "TopMetal2", uses: ["PIN", "LEFPIN"], gdsLayer: 134, gdsDatatype: 2 },
  { name: "TopMetal2", uses: ["FILL"], gdsLayer: 134, gdsDatatype: 22 },
  { name: "TopMetal2", uses: ["LEFOBS"], gdsLayer: 134, gdsDatatype: 4 },
  { name: "COMP", uses: ["ALL"], gdsLayer: 189, gdsDatatype: 0 },
  { name: "NAME", uses: ["COMP"], gdsLayer: 63, gdsDatatype: 0 },
  { name: "DIEAREA", uses: ["ALL"], gdsLayer: 189, gdsDatatype: 4 },
];

const KEY_SEPARATOR = "/";

export function layerKey(gdsLayer: number, gdsDatatype: number): string {
  return `${gdsLayer}${KEY_SEPARATOR}${gdsDatatype}`;
}

/**
 * 解析 `layers.map` 正文。列以空白分隔，`#` 起注释；无法读成数字的行跳过。
 * 与真实文件一致：`Metal1  NET,SPNET,PIN,LEFPIN,VIA  8  0`。
 */
export function parseLayerMap(text: string): LayerMapEntry[] {
  const entries: LayerMapEntry[] = [];
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (line === "" || line.startsWith("#")) {
      continue;
    }
    const columns = line.split(/\s+/);
    if (columns.length < 4) {
      continue;
    }
    const gdsLayer = Number(columns[columns.length - 2]);
    const gdsDatatype = Number(columns[columns.length - 1]);
    if (!Number.isInteger(gdsLayer) || !Number.isInteger(gdsDatatype)) {
      continue;
    }
    entries.push({
      name: columns[0]!,
      uses: columns[1]!.split(",").filter(Boolean),
      gdsLayer,
      gdsDatatype,
    });
  }
  return entries;
}

/** 层名 → 职责。顺序敏感：先判 die/fill/pin，再判 metal/via。 */
export function classifyLayerName(name: string): PhysicalShapeRole {
  const lower = name.toLowerCase();
  if (lower === "diearea" || lower === "die_area") {
    return "die-area";
  }
  if (lower === "instance" || lower === "cell" || lower === "cellboundary") {
    return "instance";
  }
  if (lower === "name" || lower === "label" || lower === "text") {
    return "text";
  }
  if (lower.startsWith("via") || lower.startsWith("topvia") || lower === "contact" || lower === "lithium") {
    return "via";
  }
  if (/^(?:met|li)\d+$/.test(lower) || lower.startsWith("metal") || lower.startsWith("topmetal") || lower.startsWith("mim") || lower === "poly") {
    return "wire";
  }
  if (lower.includes("fill")) {
    return "fill";
  }
  if (lower.startsWith("pin") || lower === "lefpin") {
    return "pin";
  }
  if (lower === "comp" || lower.startsWith("nwell") || lower.startsWith("pwell") || lower === "active" || lower === "contact") {
    return "device";
  }
  return "device";
}

/** 后端层堆叠的显示顺序：越靠后的金属越高。 */
const LEVEL_BY_NAME: Readonly<Record<string, number>> = {
  DIEAREA: 0,
  COMP: 1,
  INSTANCE: 2,
  Metal1: 3,
  Via1: 4,
  Metal2: 5,
  Via2: 6,
  Metal3: 7,
  Via3: 8,
  Metal4: 9,
  Via4: 10,
  Metal5: 11,
  TopVia1: 12,
  TopMetal1: 13,
  TopVia2: 14,
  TopMetal2: 15,
  NAME: 16,
};

/** 掩膜色：照工业惯例给每层一个稳定色相，未列出的层走 ROLE_COLOR。 */
const COLOR_BY_NAME: Readonly<Record<string, string>> = {
  DIEAREA: "#39414f",
  COMP: "#6f57b8",
  INSTANCE: "#5b6472",
  Metal1: "#c9455f",
  Via1: "#7ec8c0",
  Metal2: "#4f7fc9",
  Via2: "#c9a14f",
  Metal3: "#4fc98a",
  Via3: "#9a5fc9",
  Metal4: "#c9c04f",
  Via4: "#5fc9c0",
  Metal5: "#5f8fc9",
  TopVia1: "#b0b6c0",
  TopMetal1: "#d0873f",
  TopVia2: "#b0b6c0",
  TopMetal2: "#d8dde6",
  NAME: "#e6e8ee",
};

const ROLE_COLOR: Readonly<Record<PhysicalShapeRole, string>> = {
  "die-area": "#39414f",
  instance: "#5b6472",
  device: "#6f57b8",
  wire: "#4f7fc9",
  via: "#7ec8c0",
  pin: "#ffb547",
  fill: "#4a5566",
  text: "#e6e8ee",
};

/** 未命名层的兜底：按 role 取色，堆叠放在设备层之上、金属之下。 */
const LEVEL_BY_ROLE: Readonly<Record<PhysicalShapeRole, number>> = {
  "die-area": 0,
  instance: 1,
  device: 2,
  fill: 2,
  wire: 5,
  via: 4,
  pin: 16,
  text: 17,
};

export interface LayerDefinitionOptions {
  /** 命中层映射表时的 GDS 层号/类型，未命中时用于生成 `GDS l/d` 名称。 */
  gdsLayer?: number | null;
  gdsDatatype?: number | null;
  /** 用途（`uses`）里含 FILL 时改判为 fill 层。 */
  uses?: readonly string[];
}

/**
 * 取层定义。`name` 可以是层映射里的层名，也可以是 DEF 里直接出现的层名
 * （DEF 的 `ROUTED Metal2` 就是名字，无需查表）。
 */
export function layerDefinition(name: string, options: LayerDefinitionOptions = {}): PhysicalLayerDefinition {
  const uses = options.uses ?? [];
  const isFill = uses.some((use) => use.toUpperCase() === "FILL");
  const role = isFill ? "fill" : classifyLayerName(name);
  const knownLevel = LEVEL_BY_NAME[name];
  const level = knownLevel ?? LEVEL_BY_ROLE[role] ?? 2;
  const color = COLOR_BY_NAME[name] ?? ROLE_COLOR[role];
  return {
    name,
    role: isFill ? "fill" : role,
    level,
    color,
    gdsLayer: options.gdsLayer ?? null,
    gdsDatatype: options.gdsDatatype ?? null,
    defaultVisible: role !== "text" && role !== "die-area" && !isFill,
  };
}

export class LayerRegistry {
  private readonly byKey = new Map<string, LayerMapEntry>();
  private readonly definitions = new Map<string, PhysicalLayerDefinition>();
  private unknownLayerBumps = 0;

  constructor(entries: readonly LayerMapEntry[] = SG13G2_LAYER_MAP) {
    this.replace(entries);
  }

  /** 载入后端下发的层映射表；同名键后写覆盖先写（与 tools 的 last-wins 行为一致）。 */
  replace(entries: readonly LayerMapEntry[]): void {
    this.byKey.clear();
    for (const entry of entries) {
      this.byKey.set(layerKey(entry.gdsLayer, entry.gdsDatatype), entry);
    }
  }

  get size(): number {
    return this.byKey.size;
  }

  lookup(gdsLayer: number, gdsDatatype: number): LayerMapEntry | null {
    return this.byKey.get(layerKey(gdsLayer, gdsDatatype)) ?? null;
  }

  /**
   * GDS 层号/类型 → 层定义。未命中映射表时不猜名字，产出 `GDS 6/0` 形式的稳定标签，
   * 并把 datatype 记进定义，UI 可以如实显示"未映射层"。
   */
  resolve(gdsLayer: number, gdsDatatype: number): PhysicalLayerDefinition {
    const key = layerKey(gdsLayer, gdsDatatype);
    const cached = this.definitions.get(key);
    if (cached !== undefined) {
      return cached;
    }
    const entry = this.byKey.get(key) ?? null;
    const definition = layerDefinition(entry?.name ?? `GDS ${gdsLayer}/${gdsDatatype}`, {
      gdsLayer,
      gdsDatatype,
      uses: entry?.uses,
    });
    // 未映射层彼此错开一点，避免全部共面互相遮挡，看不出是两层。
    if (entry === null) {
      this.unknownLayerBumps += 1;
      definition.level = definition.level + (this.unknownLayerBumps % 8) * 0.01;
    }
    this.definitions.set(key, definition);
    return definition;
  }

  /** DEF 层名（已经是名字）→ 层定义。 */
  fromName(name: string): PhysicalLayerDefinition {
    const cached = this.definitions.get(`name:${name}`);
    if (cached !== undefined) {
      return cached;
    }
    const entry = [...this.byKey.values()].find((candidate) => candidate.name === name);
    const definition = layerDefinition(name, {
      gdsLayer: entry?.gdsLayer ?? null,
      gdsDatatype: entry?.gdsDatatype ?? null,
      uses: entry?.uses,
    });
    this.definitions.set(`name:${name}`, definition);
    return definition;
  }

  /** 某层在真实产物里的典型线宽（dbu）；没有实测值时回落到示意宽度。 */
  widthHint(name: string, hints: ReadonlyMap<string, number>): number {
    const hint = hints.get(name);
    if (hint !== undefined && hint > 0) {
      return hint;
    }
    return FALLBACK_LAYER_WIDTH_DBU;
  }
}

/**
 * 从已解析形状里估每层典型线宽：把轴对齐矩形（走线实形）的短边取中位数。
 *
 * 为什么需要：本仓库真实产物的 DEF `ROUTED/NEW` 语句**不带宽度**（实测
 * `(?:ROUTED|NEW)\s+\S+\s+\d+\s+\(` 命中 0 次），线宽只在 `NONDEFAULTRULES` 里给；
 * 当 DEF 缺该段、或 GDS 单独打开且 PATH 宽度为 0 时，用**同一份数据实测出的**
 * 矩形短边中位数补显示宽度，比硬编码一个数更诚实。
 * （注：`design.gds` 的 4027 条 PATH 实测 WIDTH 均为 200 dbu，走这条路径的是
 * 只有 BOUNDARY 矩形、没有 PATH 宽度的层。）
 */
export function estimateLayerWidths(shapes: ReadonlyArray<PhysicalShape>): Map<string, number> {
  const samples = new Map<string, number[]>();
  for (const shape of shapes) {
    if (shape.kind !== "polygon" || shape.points.length !== 4) {
      continue;
    }
    const xs = shape.points.map((point) => point.x);
    const ys = shape.points.map((point) => point.y);
    const width = Math.max(...xs) - Math.min(...xs);
    const height = Math.max(...ys) - Math.min(...ys);
    const shortSide = Math.min(width, height);
    // 只要细长条：矩形接近正方形的多为 via 焊盘或器件块，不是线宽样本。
    if (shortSide <= 0 || Math.max(width, height) < shortSide * 3) {
      continue;
    }
    const list = samples.get(shape.layer) ?? [];
    list.push(shortSide);
    samples.set(shape.layer, list);
  }
  const out = new Map<string, number>();
  for (const [layer, list] of samples) {
    if (list.length < 3) {
      continue;
    }
    const sorted = [...list].sort((a, b) => a - b);
    out.set(layer, sorted[Math.floor(sorted.length / 2)] ?? FALLBACK_LAYER_WIDTH_DBU);
  }
  return out;
}

/** 层按堆叠顺序排序（同层名字稳定排序，便于 UI 列表不跳动）。 */
export function sortLayers(layers: ReadonlyArray<PhysicalLayerDefinition>): PhysicalLayerDefinition[] {
  return [...layers].sort((a, b) => (a.level - b.level) || a.name.localeCompare(b.name));
}
