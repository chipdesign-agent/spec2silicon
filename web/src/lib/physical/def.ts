/**
 * DEF 5.8 解析器（按本仓库真实产物的语法取证实现，不是规范全集）。
 *
 * 取证事实来源：`artifacts/run-20261213T131438Z-.../design_def/v0001/design.def`
 * （542,978 字节 / 11,019 行，OpenROAD 生成）。逐条实测：
 * - 语句以 `;` 收口且**跨行**：`+ ROUTED Metal2 ( … ) ( … )` 一行、`NEW Metal3 …` 另一行，
 *   所以必须按 token 流解析，按行 split 会得到半条路径。
 * - 顶层段：`VERSION / DIVIDERCHAR / BUSBITCHARS / DESIGN / UNITS / DIEAREA / ROW×52 /
 *   TRACKS×14 / GCELLGRID×2 / NONDEFAULTRULES / COMPONENTS / PINS / SPECIALNETS / NETS`；
 *   段以 `END <段名>` 收尾，且 **END 行不带 `;`**（实测 6 条 END 均如此）。
 * - **没有 LAYERS 段、没有 VIA 段**：层集合只能从 ROUTED/NEW/PORT/NONDEFAULTRULES 出现过的
 *   层名推导，不能指望文件自带层表。
 * - 坐标允许 `*`：`( * 142800 )` = 该轴沿用本条语句上一个点的值，跨 `NEW` 仍然有效。
 * - 路由语句**不带宽度**（正则 `(?:ROUTED|NEW)\s+\S+\s+\d+\s+\(` 命中 0 次）。宽度取自
 *   `NONDEFAULTRULES`：实测 `+ LAYER Metal1 WIDTH 160` / `Metal2 WIDTH 200` / `Metal3 200` /
 *   `Metal4 200` / `Metal5 200` / `TopMetal1 1640`；这些数与同批 GDS 实测矩形短边一致。
 * - 单点 + 过孔名（`NEW Metal1 ( 141600 141120 ) Via1_XY`）表示该点处的层间过孔；实测过孔名
 *   只四种：`Via2_YX` 2075 / `Via1_YY` 1174 / `Via1_XY` 960 / `Via3_XY` 107，合计 4316，
 *   与同批 GDS 的 4929 个 SREF 减去 613 个 DEF 组件正好相等。
 * - **`BUSBITCHARS "[]"`**：`din[0]`、`rd_ptr[3]` 是**单个标识符**，词法上不能把方括号当分隔符，
 *   否则端口名/网络名会被截成 `din`，22 个端口塌成 8 个。
 * - 路由段尾部可跟形状说明。实测只有 `RECT ( -100 -570 100 0 )`（1041 次，全部 4 元组，
 *   都在 NETS 段），且坐标**相对该段最后一个点**：同一条 `RECT ( -100 -570 100 0 )` 出现在几
 *   十个不同的点上，按绝对坐标读会落到 die 外。`SHAPE` / `STRIPE` / `RING` / `{ viaDef }` 在本
 *   产物里出现 **0 次**，因此只保留语法吞吃 + 告警，不凭空绘几何。
 * - `TRACKS X 480 DO 437 STEP 480 LAYER Metal1 ;` 与 `GCELLGRID …` 是**单行语句而不是段**
 *   （无 `END`），跳过时必须按 `;` 吞掉整条，否则其参数会被当成新的顶层关键字重复计数。
 * - `DIEAREA ( 0 0 ) ( 210200 210200 )` 只给**两个对角点**，而模型需要闭合环，得展开成四角。
 * - 时钟树上存在 `NEW Metal2 TAPER ( … )`（`TAPER` 共 73 次）：DEFAULTRULE 的锥形端头。本解析器
 *   按等宽画并告警一次，不假装还原了锥度。
 * - 存在 22 个**三个数字的括号组**（`NEW Metal2 ( 94560 420 0 ) ( * 840 )`）。DEF 的 point 只有
 *   两个值，第三值无规范依据也无可靠推断（420 与 4200 与周边路由自洽，无法定论），
 *   因此取前两个值为点、多余值丢弃并计数告警，绝不编语义。
 * - 朝向实测只有 `N`(316) 与 `FS`(319)；未知朝向保留原文并告警，不悄悄当成 N。
 * - `SPECIALNETS` 实测（791..933 行）只有端子与 `+ USE POWER/GROUND`，**没有一条 `+ SPECIAL`
 *   走线**，所以本产物没有可对照样本。`SPECIAL` 仍按 `ROUTED` 的同一语法吃进来：否则电源
 *   走线的坐标会被当成 `( inst pin )` 端子吞掉，等于静默丢几何（画不出但计数照记）。
 * - `( *` 共 2173 处，实测**全部**出现在同一语句的显式点之后，没有一例位于语句开头；
 *   规范允许跨 `NEW` 续写，因此把上一段的尾点带进下一段，开头就写 `*` 时也不丢点。
 */
import {
  bboxOfPoints,
  describeUnits,
  emptyDesign,
  MAX_PHYSICAL_INSTANCES,
  MAX_PHYSICAL_SHAPES,
  MAX_PHYSICAL_VERTICES,
  MAX_SHAPES_PER_LAYER,
  pushShape,
  summarizeLayers,
  warn,
  type PhysicalDesign,
  type PhysicalPoint,
  type PhysicalShape,
  type PhysicalWidthSource,
} from "./model";
import { LayerRegistry, type PhysicalLayerDefinition } from "./layers";

/** DEF token：word=标识符/数字（含 bus 位方括号），string=双引号内容，punct=`( ) ; { }`。 */
interface DefToken {
  text: string;
  upper: string;
  kind: "word" | "string" | "punct";
}

/** PIN 里 `+ LAYER … (dx dy)(dx dy)` 的暂存矩形（相对放置点）。 */
interface PinRect {
  layer: PhysicalLayerDefinition;
  a: PhysicalPoint;
  b: PhysicalPoint;
}

/**
 * 真正的分隔符。方括号/尖括号**故意不在这里**：`BUSBITCHARS "[]"` 使 `din[0]` 是一个完整
 * 标识符，把它们当标点会截断端口名与网络名（本产物 22 个端口、615 个网络全带 bus 位）。
 */
const PUNCT = new Set(["(", ")", ";", "{", "}"]);

/** 路由语句里遇到这些关键字说明本段结束（交给外层循环处理）。 */
const ROUTING_STOP_WORDS = new Set(["NEW", "ROUTED", "FIXED", "SPECIAL", "USE", "WEIGHT", "VIADEF", "SHAPE", "WIDTH"]);

/** DEF 的 8 个标准朝向；表外值按恒等处理并告警。 */
const ORIENTATIONS: Readonly<Record<string, { rotation: number; mirror: boolean }>> = {
  N: { rotation: 0, mirror: false },
  S: { rotation: 180, mirror: false },
  E: { rotation: 90, mirror: false },
  W: { rotation: 270, mirror: false },
  FN: { rotation: 0, mirror: true },
  FS: { rotation: 180, mirror: true },
  FE: { rotation: 90, mirror: true },
  FW: { rotation: 270, mirror: true },
};

export function isKnownOrientation(value: string): boolean {
  return Object.prototype.hasOwnProperty.call(ORIENTATIONS, value.toUpperCase());
}

export function orientationTransform(value: string): { rotation: number; mirror: boolean } {
  return ORIENTATIONS[value.toUpperCase()] ?? { rotation: 0, mirror: false };
}

/**
 * 词法分析。`#` 起注释到行尾（本产物没有注释，规范允许，必须支持）；
 * 双引号串保留原文（BUSBITCHARS `"[]"` 里的方括号不能当分隔符）。
 */
export function tokenizeDef(text: string): DefToken[] {
  return Array.from(scanDef(text));
}

// The parser only needs one token of lookahead, even for multi-million-token layouts.
function* scanDef(text: string): Generator<DefToken, void> {
  let index = 0;
  while (index < text.length) {
    const char = text[index]!;
    if (char === "#") {
      while (index < text.length && text[index] !== "\n") {
        index += 1;
      }
      continue;
    }
    if (char === " " || char === "\t" || char === "\r" || char === "\n" || char === "\f" || char === "\v") {
      index += 1;
      continue;
    }
    if (PUNCT.has(char)) {
      yield { text: char, upper: char, kind: "punct" };
      index += 1;
      continue;
    }
    if (char === '"') {
      const end = text.indexOf('"', index + 1);
      if (end < 0) {
        // 引号没闭合：把剩余内容当一个串收掉，不再往后扫（否则尾部整段丢词）。
        const value = text.slice(index + 1);
        yield { text: value, upper: value.toUpperCase(), kind: "string" };
        return;
      }
      const value = text.slice(index + 1, end);
      yield { text: value, upper: value.toUpperCase(), kind: "string" };
      index = end + 1;
      continue;
    }
    const start = index;
    while (index < text.length) {
      const current = text[index]!;
      if (current === " " || current === "\t" || current === "\r" || current === "\n" || current === "#" || PUNCT.has(current)) {
        break;
      }
      index += 1;
    }
    const word = text.slice(start, index);
    yield { text: word, upper: word.toUpperCase(), kind: "word" };
  }
  return;
}

class DefReader {
  private current: DefToken | undefined;

  constructor(private readonly tokens: Generator<DefToken, void>) {
    this.next();
  }

  get exhausted(): boolean {
    return this.current === undefined;
  }

  peek(): DefToken | null {
    return this.current ?? null;
  }

  next(): DefToken | null {
    const token = this.current;
    this.current = this.tokens.next().value || undefined;
    return token ?? null;
  }

  /** 命中关键字则消费掉（关键字大小写不敏感；引号串永远不当关键字）。 */
  accept(word: string): boolean {
    const token = this.current;
    if (token !== undefined && token.kind !== "string" && token.upper === word.toUpperCase()) {
      this.next();
      return true;
    }
    return false;
  }

  acceptPunct(symbol: string): boolean {
    const token = this.current;
    if (token !== undefined && token.kind === "punct" && token.text === symbol) {
      this.next();
      return true;
    }
    return false;
  }

  isAt(word: string): boolean {
    const token = this.current;
    return token !== undefined && token.kind !== "string" && token.upper === word.toUpperCase();
  }

  isAtPunct(symbol: string): boolean {
    const token = this.current;
    return token !== undefined && token.kind === "punct" && token.text === symbol;
  }

  /** 丢弃到本条语句结束（`;`），含 property set `{ … }`。 */
  skipStatement(): void {
    while (!this.exhausted) {
      const token = this.next();
      if (token !== null && token.kind === "punct" && token.text === ";") {
        return;
      }
    }
  }

  /** 吞掉一个 `(` 开头的括号内容（用于端子配对 `( inst pin )`）。 */
  skipParenGroup(): void {
    if (!this.acceptPunct("(")) {
      return;
    }
    let depth = 1;
    while (!this.exhausted && depth > 0) {
      const token = this.next();
      if (token?.kind === "punct" && token.text === "(") {
        depth += 1;
      } else if (token?.kind === "punct" && token.text === ")") {
        depth -= 1;
      }
    }
  }
}

function toNumber(token: DefToken | null | undefined): number | null {
  if (token === null || token === undefined || token.kind === "punct") {
    return null;
  }
  const value = Number(token.text);
  return Number.isFinite(value) ? value : null;
}

export interface DefParseOptions {
  registry?: LayerRegistry;
  /** 同批 GDS 实测出的层线宽提示（dbu），在 DEF 既无宽度又无 NDR 时使用。 */
  widthHints?: ReadonlyMap<string, number>;
  /** Worker 的空间索引可以用更高、仍有界的预算；默认沿用普通视图预算。 */
  maxShapes?: number;
  maxVertices?: number;
  maxShapesPerLayer?: number;
}

interface RouteSegment {
  layer: PhysicalLayerDefinition;
  points: PhysicalPoint[];
  width: number;
  source: PhysicalWidthSource;
  /** 本段带 `RECT` 精确几何时置起：宽度推定的单点焊盘存根不再重复画。 */
  explicitShape: boolean;
}

interface ViaAnchor {
  net: string;
  name: string;
  x: number;
  y: number;
}

/**
 * 解析 DEF 正文，产出与 GDS 同一套 `PhysicalDesign` 结构。
 * 识别不了顶层关键字时按“整句/整段跳过”计数上报（`limits.skippedSections`），不当成空文件。
 */
export function parseDef(text: string, options: DefParseOptions = {}): PhysicalDesign {
  const registry = options.registry ?? new LayerRegistry();
  const widthHints = options.widthHints ?? new Map<string, number>();

  /**
   * 正文里出现过 `END <段名>` 的名字。用来区分“未知单行语句”（实测 TRACKS/GCELLGRID）
   * 与“未知整段”（如 BLOCKAGES/FILLS）：后者的段体若只按 `;` 吞一句，会被逐条重复计数。
   */
  const sectionNames = new Set<string>();
  // Skip quoted strings and comments while collecting section terminators.
  // Avoid materialising every numeric token twice on large routed designs.
  const endings = /#[^\n]*|"[^"]*(?:"|$)|(?:^|[\s();{}])END(?:\s|#[^\n]*\n)+([^\s();{}#"]+)/gi;
  for (const match of text.matchAll(endings)) {
    if (match[1]) sectionNames.add(match[1].toUpperCase());
  }
  const reader = new DefReader(scanDef(text));
  const design = emptyDesign("def", "design");
  /** NONDEFAULTRULES 给的规则线宽（dbu）：DEF 路由不自带宽度时的第一优先来源。 */
  const ruleWidths = new Map<string, number>();
  const vias: ViaAnchor[] = [];
  let shapeSequence = 0;
  let warnedOrientation = false;
  let warnedShapes = false;
  let warnedNumeric = false;
  let warnedTaper = false;
  /** 括号组里多出第三个数字的点数（实测 22）；统一汇总成一条告警，不逐条刷屏。 */
  let strayCoordinateGroups = 0;
  /** 是否读到过 UNITS 语句：缺席时坐标的单位无从判定，必须说明兜底值而不是默认对方知道。 */
  let sawUnits = false;

  const addShape = (shape: Omit<PhysicalShape, "id" | "bbox">): PhysicalShape | null => {
    const bbox = bboxOfPoints(shape.points);
    if (bbox === null) {
      return null;
    }
    shapeSequence += 1;
    const created: PhysicalShape = Object.assign(shape, { id: `${shape.kind}-${shapeSequence}`, bbox });
    return pushShape(design, created, {
      maxShapes: options.maxShapes ?? MAX_PHYSICAL_SHAPES,
      maxVertices: options.maxVertices ?? MAX_PHYSICAL_VERTICES,
      maxShapesPerLayer: options.maxShapesPerLayer ?? MAX_SHAPES_PER_LAYER,
    }) ? created : null;
  };

  /** 该层显示线宽：NDR 规则 > 同批 GDS 实测 > 示意值，来源一并带出。 */
  const widthFor = (layerName: string): { width: number; source: PhysicalWidthSource } => {
    const rule = ruleWidths.get(layerName);
    if (rule !== undefined && rule > 0) {
      return { width: rule, source: "rule" };
    }
    const hint = widthHints.get(layerName);
    if (hint !== undefined && hint > 0) {
      return { width: hint, source: "measured" };
    }
    return { width: registry.widthHint(layerName, widthHints), source: "fallback" };
  };

  /** 读一个坐标数字，`*` 回退到上一个点同一轴的值。 */
  const readAxis = (previous: PhysicalPoint | null, axis: "x" | "y"): number | null => {
    const token = reader.next();
    if (token === null) {
      return null;
    }
    if (token.kind === "word" && token.text === "*") {
      // 没有上一个点时 `*` 无从推断：返回 null 让调用方丢掉这个点，而不是编一个 0。
      if (previous === null) {
        return null;
      }
      return axis === "x" ? previous.x : previous.y;
    }
    return toNumber(token);
  };

  const readPoint = (previous: PhysicalPoint | null): PhysicalPoint | null => {
    if (!reader.acceptPunct("(")) {
      return null;
    }
    const x = readAxis(previous, "x");
    const y = readAxis(x === null ? null : { x, y: previous?.y ?? 0 }, "y");
    // 收尾前把同组里多余的 token 吞掉：实测有 `( 94560 420 0 )` 这样的三点组，
    // 留下不吞会被上游当成过孔名，凭空多出一个叫 `0` 的“层”。
    let stray = 0;
    while (!reader.exhausted && !reader.isAtPunct(")") && !reader.isAtPunct(";")) {
      reader.next();
      stray += 1;
    }
    if (stray > 0) {
      strayCoordinateGroups += 1;
    }
    reader.acceptPunct(")");
    if (x === null || y === null) {
      return null;
    }
    return { x, y };
  };

  const flushRoute = (segment: RouteSegment | null, net: string, tally?: { routes: number }): void => {
    if (segment === null || segment.points.length === 0) {
      return;
    }
    if (segment.points.length === 1) {
      if (segment.explicitShape) {
        // 该点已经由 `RECT` 给出精确几何，不再叠一个宽度推定的方形存根。
        return;
      }
      // 单点没有走向：按线宽画方形焊盘，观感与工具里的短线头一致。
      const half = Math.max(1, segment.width) / 2;
      const point = segment.points[0]!;
      const emitted = addShape({
        layer: segment.layer.name,
        role: segment.layer.role,
        kind: "polygon",
        points: [
          { x: point.x - half, y: point.y - half },
          { x: point.x + half, y: point.y - half },
          { x: point.x + half, y: point.y + half },
          { x: point.x - half, y: point.y + half },
        ],
        width: segment.width,
        widthSource: segment.source,
        net,
      });
      if (emitted !== null && tally !== undefined) {
        tally.routes += 1;
      }
      return;
    }
    const emitted = addShape({
      layer: segment.layer.name,
      role: segment.layer.role,
      kind: "path",
      points: [...segment.points],
      width: segment.width,
      widthSource: segment.source,
      net,
    });
    if (emitted !== null && tally !== undefined) {
      tally.routes += 1;
    }
  };

  /**
   * 一个网络内的路由段状态：段与段之间要接得上，`*` 才能跨 `NEW` 续写。
   */
  interface NetRouteState {
    segment: RouteSegment | null;
    net: string;
    tally: { routes: number };
    /**
     * 本网络最后一个已读到的点。实测本产物的 `*` 都在同一条语句里，取值路径不变；
     * 带上它是为了让 `NEW Metal2 ( * 840 )` 这种合法写法不至于整点丢失。
     */
    lastPoint: PhysicalPoint | null;
  }

  /**
   * 一条路由段：`ROUTED|NEW|SPECIAL <layer> [WIDTH w] ( x y ) ( x y ) … [viaName]`。
   * 段与段之间共享 `lastPoint`，因为 `*` 跨 `NEW` 仍然指向上一个实际点。
   */
  const readRouting = (state: NetRouteState): void => {
    const layerToken = reader.next();
    if (layerToken === null) {
      return;
    }
    flushRoute(state.segment, state.net, state.tally);
    const layer = registry.fromName(layerToken.text);
    const segment: RouteSegment = { layer, points: [], width: 0, source: "fallback", explicitShape: false };

    /**
     * 段尾形状说明。实测本产物只出现 `RECT ( dx1 dy1 dx2 dy2 )`，坐标**相对段内最后一个点**；
     * `STRIPE` / `RING` 零样本，只吞语法并告警一次，不编造尺寸。
     */
    const readShapeSuffix = (): boolean => {
      const token = reader.peek();
      if (token === null || token.kind !== "word") {
        return false;
      }
      const upper = token.upper;
      if (upper !== "RECT" && upper !== "STRIPE" && upper !== "RING") {
        return false;
      }
      reader.next();
      if (upper !== "RECT") {
        // `STRIPE` / `RING` 在本产物里零样本，尺寸语义无从验证：整段吞到本路由段结束
        // （`;` 或下一条 `+`），既不编几何，也不把它们的参数误读成过孔名/走线点。
        while (!reader.exhausted) {
          const ahead = reader.peek();
          if (ahead === null || (ahead.kind === "punct" && ahead.text === ";")) {
            break;
          }
          if (ahead.kind === "word" && ahead.upper === "+") {
            break;
          }
          reader.next();
        }
        if (!warnedShapes) {
          warnedShapes = true;
          warn(
            design,
            `Route shape "${upper}" is not present in the sampled artifact, so its extent is unknown and it is not drawn.`,
          );
        }
        return true;
      }
      const anchor = segment.points[segment.points.length - 1] ?? null;
      const values: number[] = [];
      if (reader.acceptPunct("(")) {
        while (!reader.exhausted && !reader.isAtPunct(")") && !reader.isAtPunct(";")) {
          const value = readAxis(anchor, values.length % 2 === 0 ? "x" : "y");
          if (value === null) {
            break;
          }
          values.push(value);
        }
        reader.acceptPunct(")");
      }
      if (values.length < 4 || anchor === null) {
        if (!warnedShapes) {
          warnedShapes = true;
          warn(design, "RECT route shape has no anchor point or fewer than four corner offsets; not drawn.");
        }
        return true;
      }
      const left = anchor.x + Math.min(values[0]!, values[2]!);
      const right = anchor.x + Math.max(values[0]!, values[2]!);
      const bottom = anchor.y + Math.min(values[1]!, values[3]!);
      const top = anchor.y + Math.max(values[1]!, values[3]!);
      const emitted = addShape({
        layer: segment.layer.name,
        role: segment.layer.role,
        kind: "polygon",
        points: [
          { x: left, y: bottom },
          { x: right, y: bottom },
          { x: right, y: top },
          { x: left, y: top },
        ],
        width: Math.min(right - left, top - bottom),
        widthSource: "explicit",
        net: state.net,
      });
      if (emitted !== null) {
        segment.explicitShape = true;
        state.tally.routes += 1;
      }
      return true;
    };

    let explicitWidth: number | null = null;
    if (reader.accept("WIDTH")) {
      explicitWidth = toNumber(reader.next());
    } else {
      // 少数写出端把宽度写成层名后的裸数字：`ROUTED Metal1 500 ( … )`。
      const candidate = toNumber(reader.peek());
      if (candidate !== null) {
        reader.next();
        explicitWidth = candidate;
      }
    }
    const hinted = widthFor(layer.name);
    if (reader.accept("TAPER") || reader.accept("TAPERONLY")) {
      // 锥形端头需要 LEF 的 SHAPE 才能还原，本产物没给；按等宽画并说明，不假装画对了。
      if (!warnedTaper) {
        warnedTaper = true;
        warn(design, "Tapered route segments are drawn at constant width; the taper shape is not available.");
      }
    }
    if (explicitWidth !== null && Number.isFinite(explicitWidth) && explicitWidth > 0) {
      segment.width = explicitWidth;
      segment.source = "explicit";
    } else {
      segment.width = hinted.width;
      segment.source = hinted.source;
    }

    for (;;) {
      if (reader.isAtPunct("(")) {
        const last = segment.points[segment.points.length - 1] ?? null;
        // `*` 的参照点：本段尾点优先，本段还没点时才退到上段尾点。
        // 去重仍只比 `last`：上一段的尾点在本段里是要重画的新起点，不能当成重复点吞掉。
        const first = readPoint(last ?? state.lastPoint);
        if (first !== null && (last === null || last.x !== first.x || last.y !== first.y)) {
          segment.points.push(first);
        }
        if (reader.isAtPunct("(")) {
          const second = readPoint(first ?? last ?? state.lastPoint);
          if (second !== null) {
            segment.points.push(second);
          }
        }
        continue;
      }
      if (reader.accept("DO") || reader.accept("BY") || reader.accept("STEP")) {
        reader.next();
        continue;
      }
      // 规范允许 `+ SHAPE RECT ( … )`；本产物直接写 `RECT ( … )`，两种都要能吃。
      reader.accept("SHAPE");
      if (readShapeSuffix()) {
        continue;
      }
      const token = reader.peek();
      if (token === null || token.kind === "punct" || token.upper === "+" || ROUTING_STOP_WORDS.has(token.upper)) {
        break;
      }
      // 能读成数字的 token 一定不是过孔名：把它当过孔名会凭空造出 `100`/`570` 这样的“层”。
      if (toNumber(token) !== null) {
        reader.next();
        if (!warnedNumeric) {
          warnedNumeric = true;
          warn(
            design,
            `Unexpected numeric token "${token.text}" in net "${state.net}" on layer ${segment.layer.name}; ignored instead of read as a via name.`,
          );
        }
        continue;
      }
      // 剩下的裸标识符就是过孔名（实测 Via1_XY / Via1_YY / Via2_YX / Via3_XY）。
      reader.next();
      const anchor = segment.points[segment.points.length - 1];
      if (anchor !== undefined) {
        vias.push({ net: state.net, name: token.text, x: anchor.x, y: anchor.y });
      }
    }
    state.segment = segment;
    const tail = segment.points[segment.points.length - 1];
    if (tail !== undefined) {
      state.lastPoint = tail;
    }
  };

  const readNetStatement = (): void => {
    const nameToken = reader.next();
    const netName = nameToken?.text ?? "";
    let terms = 0; const endpoints: string[] = []; let use: string | undefined;
    // 路由段属于当前网络，flush 时需要网络名与已发条数，因此一并放进 state。
    const tally = { routes: 0 };
    const state: NetRouteState = {
      segment: null,
      net: netName,
      tally,
      lastPoint: null,
    };
    while (!reader.exhausted && !reader.isAtPunct(";")) {
      if (reader.isAtPunct("(")) {
        // 端子配对 `( inst pin )`：内容不是坐标，整括号吞掉。
        reader.next();
        const inst = reader.peek()?.text;
        if (inst && !reader.isAtPunct(")")) {
          reader.next();
          if (!reader.isAtPunct(")") && reader.peek()) endpoints.push(inst + " " + reader.next()!.text);
        }
        while (!reader.exhausted && !reader.acceptPunct(")")) reader.next();
        terms += 1;
        continue;
      }
      if (reader.accept("+")) {
        continue;
      }
      if (reader.accept("ROUTED") || reader.accept("NEW") || reader.accept("SPECIAL")) {
        readRouting(state);
        continue;
      }
      if (reader.acceptPunct("{")) {
        while (!reader.exhausted && !reader.acceptPunct("}")) {
          reader.next();
        }
        continue;
      }
      // USE/WEIGHT/SOURCE 等属性：关键字 + 一个值，跳过。
      const token = reader.next();
      if (token !== null && (token.upper === "USE" || token.upper === "WEIGHT" || token.upper === "VIADEF")) {
        if (token.upper === "USE") use = reader.peek()?.upper;
        reader.next();
      }
    }
    reader.acceptPunct(";");
    flushRoute(state.segment, netName, tally);
    design.nets.push({ name: netName, terms, routes: tally.routes });
    (design.connectivity??=new Map()).set(netName,{endpoints,use});
    design.stats.nets = design.nets.length;
  };

  const emitPinRects = (
    rects: ReadonlyArray<PinRect>,
    origin: PhysicalPoint,
    pinName: string,
    net: string | undefined,
    collector: PhysicalShape[],
  ): void => {
    for (const rect of rects) {
      const x0 = Math.min(origin.x + rect.a.x, origin.x + rect.b.x);
      const x1 = Math.max(origin.x + rect.a.x, origin.x + rect.b.x);
      const y0 = Math.min(origin.y + rect.a.y, origin.y + rect.b.y);
      const y1 = Math.max(origin.y + rect.a.y, origin.y + rect.b.y);
      const emitted = addShape({
        layer: rect.layer.name,
        role: "pin",
        kind: "polygon",
        points: [
          { x: x0, y: y0 },
          { x: x1, y: y0 },
          { x: x1, y: y1 },
          { x: x0, y: y1 },
        ],
        width: Math.min(x1 - x0, y1 - y0),
        widthSource: "explicit",
        net,
        label: pinName,
      });
      if (emitted !== null) {
        collector.push(emitted);
      }
    }
  };

  const readPinStatement = (): void => {
    const nameToken = reader.next();
    const pinName = nameToken?.text ?? "";
    let net: string | undefined;
    let direction: string | undefined;
    let use: string | undefined;
    let pendingLayer: PhysicalLayerDefinition | null = null;
    let rects: PinRect[] = [];
    let emitted = 0;
    const portShapes: PhysicalShape[] = [];
    while (!reader.exhausted && !reader.isAtPunct(";")) {
      if (reader.accept("+")) {
        continue;
      }
      if (reader.accept("NET")) {
        net = reader.next()?.text;
        continue;
      }
      if (reader.accept("DIRECTION")) {
        direction = reader.next()?.text;
        continue;
      }
      if (reader.accept("USE")) {
        use = reader.next()?.text;
        continue;
      }
      if (reader.accept("LAYER")) {
        const layerToken = reader.next();
        pendingLayer = layerToken === null ? null : registry.fromName(layerToken.text);
        continue;
      }
      if (reader.isAtPunct("(") && pendingLayer !== null) {
        const a = readPoint(null);
        const b = readPoint(a);
        if (a !== null && b !== null) {
          rects.push({ layer: pendingLayer, a, b });
        }
        continue;
      }
      if (reader.accept("PLACED") || reader.accept("FIXED") || reader.accept("COVERED")) {
        const origin = readPoint(null);
        const orientationToken = reader.peek();
        const orientation = orientationToken?.kind === "word" ? (reader.next()?.text ?? "N") : "N";
        if (origin !== null) {
          emitPinRects(rects, origin, pinName, net, portShapes);
          emitted += rects.length;
        }
        rects = [];
        if (!isKnownOrientation(orientation)) {
          warn(design, `Pin "${pinName}" uses unknown orientation "${orientation}"; drawn unrotated.`);
        }
        continue;
      }
      reader.next();
    }
    reader.acceptPunct(";");
    if (rects.length > 0 && emitted === 0) {
      warn(design, `Pin "${pinName}" has ${rects.length} shape(s) without PLACED/FIXED; skipped.`);
    }
    design.ports.push({
      name: pinName,
      net,
      direction,
      use,
      layer: pendingLayer?.name ?? "",
      shapes: portShapes,
    });
    design.stats.ports = design.ports.length;
  };

  const readComponentStatement = (): void => {
    const name = reader.next()?.text ?? "";
    const cell = reader.next()?.text ?? "";
    let orientation = "N";
    let placed = false;
    /** 必须用 null 哨兵：真实产物里存在 `( 0 y )` 的原点，拿 0/0 当"未设置"会漏录。 */
    let placedPoint: PhysicalPoint | null = null;
    while (!reader.exhausted && !reader.isAtPunct(";")) {
      if (reader.accept("PLACED") || reader.accept("FIXED")) {
        placed = true;
        continue;
      }
      if (reader.accept("UNPLACED")) {
        placed = false;
        continue;
      }
      if (reader.isAtPunct("(")) {
        const point = readPoint(null);
        if (placed && point !== null && placedPoint === null) {
          placedPoint = point;
          const next = reader.peek();
          if (next !== null && next.kind === "word") {
            orientation = reader.next()?.text ?? "N";
          }
        }
        continue;
      }
      if (reader.accept("SOURCE") || reader.accept("FROM") || reader.accept("WEIGHT") || reader.accept("ROTATE")) {
        reader.next();
        continue;
      }
      reader.next();
    }
    reader.acceptPunct(";");
    if (!isKnownOrientation(orientation) && !warnedOrientation) {
      warnedOrientation = true;
      warn(design, `Components use unknown orientation "${orientation}"; drawn unrotated.`);
    }
    if (design.components.length >= MAX_PHYSICAL_INSTANCES) {
      design.limits.instancesTruncated = true;
      return;
    }
    design.components.push({
      name,
      cell,
      x: placedPoint?.x ?? 0,
      y: placedPoint?.y ?? 0,
      orientation,
      placed,
    });
    design.stats.components = design.components.length;
  };

  for (;;) {
    const token = reader.next();
    if (token === null) {
      break;
    }
    if (token.kind === "punct") {
      continue;
    }
    switch (token.upper) {
      case "VERSION": {
        if (toNumber(reader.next()) === null) {
          warn(design, "VERSION statement has no number.");
        }
        break;
      }
      case "DIVIDERCHAR":
      case "BUSBITCHARS": {
        reader.next();
        break;
      }
      case "DESIGN": {
        const name = reader.next();
        if (name !== null) {
          design.designName = name.text;
        }
        break;
      }
      case "UNITS": {
        // UNITS DISTANCE MICRONS 1000 ;  → 1 dbu = 1/1000 µm
        let perMicron: number | null = null;
        while (!reader.exhausted && !reader.isAtPunct(";")) {
          const value = toNumber(reader.next());
          if (value !== null && value > 0) {
            perMicron = value;
          }
        }
        reader.acceptPunct(";");
        sawUnits = true;
        if (perMicron !== null) {
          design.units = describeUnits(1 / perMicron, 1 / perMicron, `DEF UNITS DISTANCE MICRONS ${perMicron}`);
        } else {
          warn(design, "UNITS statement has no DISTANCE MICRONS value; assuming 1 dbu = 1 nm.");
        }
        break;
      }
      case "DIEAREA": {
        let ring: PhysicalPoint[] = [];
        while (!reader.exhausted && !reader.isAtPunct(";")) {
          const point = readPoint(ring[ring.length - 1] ?? null);
          if (point !== null) {
            ring.push(point);
          } else {
            reader.next();
          }
        }
        reader.acceptPunct(";");
        if (ring.length === 2) {
          // 实测本产物写的是对角两点 `( 0 0 ) ( 210200 210200 )`；模型要的是闭合环，展开成四角。
          const a = ring[0]!;
          const b = ring[1]!;
          ring = [
            { x: a.x, y: a.y },
            { x: b.x, y: a.y },
            { x: b.x, y: b.y },
            { x: a.x, y: b.y },
          ];
        }
        if (ring.length >= 2) {
          design.die = bboxOfPoints(ring);
          addShape({
            layer: "DIEAREA",
            role: "die-area",
            kind: "polygon",
            points: ring,
            width: 0,
            widthSource: "explicit",
          });
        } else {
          warn(design, "DIEAREA has fewer than 2 readable points; die outline omitted.");
        }
        break;
      }
      case "ROW": {
        // ROW name site x y orient [DO n BY m STEP dx dy] ;
        const name = reader.next()?.text ?? "";
        const site = reader.next()?.text ?? "";
        const x = toNumber(reader.next()) ?? 0;
        const y = toNumber(reader.next()) ?? 0;
        const orientation = reader.next()?.text ?? "N";
        let countX = 1;
        let countY = 1;
        let stepX = 0;
        let stepY = 0;
        if (reader.accept("DO")) {
          countX = toNumber(reader.next()) ?? 1;
          if (reader.accept("BY")) {
            countY = toNumber(reader.next()) ?? 1;
          }
          if (reader.accept("STEP")) {
            stepX = toNumber(reader.next()) ?? 0;
            stepY = toNumber(reader.next()) ?? 0;
          }
        }
        while (!reader.exhausted && !reader.isAtPunct(";")) {
          reader.next();
        }
        reader.acceptPunct(";");
        if (!isKnownOrientation(orientation)) {
          warn(design, `Row "${name}" uses unknown orientation "${orientation}"; drawn unrotated.`);
        }
        design.rows.push({ name, site, x, y, orientation, countX, countY, stepX, stepY });
        break;
      }
      case "NONDEFAULTRULES": {
        // 只捞 `+ LAYER <name> WIDTH <w>`；其余按结构跳过。
        while (!reader.exhausted && !reader.isAt("END")) {
          if (reader.accept("+") && reader.accept("LAYER")) {
            const layer = reader.next()?.text;
            if (layer !== undefined && reader.accept("WIDTH")) {
              const width = toNumber(reader.next());
              if (width !== null && width > 0) {
                ruleWidths.set(layer, width);
              }
            }
          }
          reader.next();
        }
        break;
      }
      case "COMPONENTS": {
        while (!reader.exhausted && !reader.isAt("END")) {
          if (reader.accept("-")) {
            readComponentStatement();
          } else {
            reader.next();
          }
        }
        break;
      }
      case "PINS": {
        while (!reader.exhausted && !reader.isAt("END")) {
          if (reader.accept("-")) {
            readPinStatement();
          } else {
            reader.next();
          }
        }
        break;
      }
      case "NETS":
      case "SPECIALNETS": {
        while (!reader.exhausted && !reader.isAt("END")) {
          if (!reader.accept("-")) {
            reader.next();
            continue;
          }
          if (design.stats.shapes >= (options.maxShapes ?? MAX_PHYSICAL_SHAPES)) {
            design.limits.shapesTruncated = true;
            reader.skipStatement();
            continue;
          }
          readNetStatement();
        }
        break;
      }
      case "END": {
        // END <段名>（实测不带分号）。段名**无条件吞掉**：留着 `END DESIGN` 的 DESIGN
        // 会被主循环再当成一次 DESIGN 段，把设计名改写成字面量 "DESIGN"。
        if (!reader.isAtPunct(";")) {
          reader.next();
        }
        reader.acceptPunct(";");
        break;
      }
      case "NAMESCASESENSITIVE": {
        while (!reader.exhausted && !reader.isAtPunct(";")) {
          reader.next();
        }
        reader.acceptPunct(";");
        break;
      }
      default: {
        // 未识别的顶层构造：必须吞完，否则其参数会被当成新关键字逐词重复计入。
        design.limits.skippedSections += 1;
        if (sectionNames.has(token.upper)) {
          // 带 `END` 的未知段：整段跳到 `END <同名>`。
          while (!reader.exhausted) {
            if (reader.accept("END")) {
              const name = reader.peek();
              if (name !== null && name.upper === token.upper) {
                reader.next();
              }
              reader.acceptPunct(";");
              break;
            }
            reader.next();
          }
        } else {
          reader.skipStatement();
        }
        break;
      }
    }
    if (reader.exhausted) {
      break;
    }
  }

  if (!sawUnits) {
    // 没有 UNITS 时 1 dbu 到底是 1nm 还是 1µm 无从判定，尺度会整体差三个数量级：
    // 按本仓库产物的实际口径（1000 dbu/µm）兜底，并把假设讲在明面上。
    warn(design, "DEF has no UNITS DISTANCE MICRONS statement; assuming 1 dbu = 1 nm.");
  }
  if (strayCoordinateGroups > 0) {
    warn(
      design,
      `${strayCoordinateGroups} coordinate group(s) carry more than two values, which DEF does not define; the first two are used and the extras dropped.`,
    );
  }
  emitVias(design, vias, registry, widthFor, addShape);
  design.layers = summarizeLayers(design, (name) => registry.fromName(name).role);
  return design;
}

/**
 * 过孔名 → 方形焊盘。过孔真实尺寸在 LEF 的 VIA 定义里，而本产物 DEF **没有 VIA 段**，
 * 因此尺寸只能取层名（`Via1_XY` → `Via1`）对应的规则/实测宽度，并如实带上来源，
 * 界面据此说明过孔尺寸是规则值还是示意值。
 */
function emitVias(
  design: PhysicalDesign,
  anchors: ReadonlyArray<ViaAnchor>,
  registry: LayerRegistry,
  sizeFor: (layerName: string) => { width: number; source: PhysicalWidthSource },
  addShape: (shape: Omit<PhysicalShape, "id" | "bbox">) => PhysicalShape | null,
): void {
  const seen = new Set<string>();
  for (const anchor of anchors) {
    const key = `${anchor.name}@${anchor.x},${anchor.y}`;
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    const definition = registry.fromName(anchor.name.replace(/_[A-Z]{2}$/, ""));
    const size = sizeFor(definition.name);
    const half = Math.max(1, size.width) / 2;
    const emitted = addShape({
      layer: definition.name,
      role: "via",
      kind: "polygon",
      points: [
        { x: anchor.x - half, y: anchor.y - half },
        { x: anchor.x + half, y: anchor.y - half },
        { x: anchor.x + half, y: anchor.y + half },
        { x: anchor.x - half, y: anchor.y + half },
      ],
      width: half * 2,
      widthSource: size.source,
      label: anchor.name, net: anchor.net,
    });
    if (emitted !== null) {
      design.stats.vias += 1;
    }
  }
}
