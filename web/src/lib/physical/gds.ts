/**
 * GDSII stream 解析器（按本仓库真实产物的字节取证实现，不是规范全集）。
 *
 * 取证样本：`artifacts/run-20261213T131438Z-.../design_gds/v0001/design.gds`
 * （703,320 字节 / 74,786 条记录 / 28 个 structure / 顶层 cell `fifo`）。逐条实测：
 *
 * | rec | 名称 | dt | 实测载荷 | 结论 |
 * |---|---|---|---|---|
 * | 0 | HEADER | 2 | 2B = 600 | 版本 600 |
 * | 2 | LIBNAME | 6 | `"LIB"` | 库名 |
 * | 3 | UNITS | 5 | 2×real8 = 1.0e-3 / 1.0e-9 | 1 dbu = 1nm，与同批 DEF `MICRONS 1000` 一致 |
 * | 5/6/7 | BGNSTR/STRNAME/ENDSTR | 2/6/0 | 28 组 | cell 边界 |
 * | 8 | BOUNDARY | 0 | 2728 条 | **环全部以首点收尾**（闭合率 2728/2728） |
 * | 9 | PATH | 0 | 4027 条 | **WIDTH 全部 = 200 dbu**，层 10/30/50 |
 * | 10 | SREF | 0 | 4929 条 | 其中 **319 条带 STRANS=0x8000**（绕 X 镜像），无 MAG |
 * | 11 | AREF | 0 | **0 条** | 本产物不存在，见下方 `skippedArrays` |
 * | 12 | TEXT | 0 | 151 条 | 标签文本 `"X"`/`"VDD"`/… |
 * | 13/14 | LAYER/DATATYPE | **2** | 各 2 字节 | dt2 但按 int16 读才对（`00 1e` = 30 = Metal3 已验证） |
 * | 15 | WIDTH | 3 | 4 字节 | int32，不是官方的 int16 |
 * | 16 | XY | 3 | 8..520 字节 | int32 对；一个元素的点可跨多条 XY 记录续写 |
 * | 18 | SNAME | 6 | 4929 条 | SREF 无 LAYER 记录，只有 SNAME + 单个 XY |
 * | 22/23 | TEXTTYPE/PRESENTATION | 2/1 | 2 字节 | 不参与几何，跳过 |
 * | 25 | STRING | 6 | 151 条 | ⚠ 官方表 STRING=24，本写出端用 25 |
 * | 26 | STRANS | 1 | 448 条 | ⚠ 官方表 STRANS=25；位值只出现 0x0000 与 0x8000 |
 * | 27 | MAG | 5 | 129 条 | ⚠ 官方表 MAG=26；只出现在 TEXT |
 * | 33 | (未知) | 2 | 4027 条，值 2/4 | 仅出现在 PATH，语义未知 → 跳过并计数 |
 * | 43/44 | PROPATTR/PROPVALUE | 2/6 | 各 5748 条 | attr=**1** 存 net 名（`_405_`、`rd_ptr[0]`），attr=126 存 `oaBoundary:pr` |
 * | 48/49 | (未知) | 3 | 各 22 条 | 与 33=4 的 22 条 PATH 同时出现，语义未知 → 跳过并计数 |
 *
 * 因此解析器遵守三条硬规则：
 * 1. **整数按载荷长度判定位宽**，不信 dtype 承诺的宽度（实测同一 dtype 2 既用于 2 字节的
 *    LAYER 也用于 24 字节的日期）。
 * 2. **文本/变换记录按 dtype 而不是记录号识别**（写出端的 24/25/26/27 整体偏移了一位，
 *    猜号码就会把 STRING 当 STRANS 读）。
 * 3. **未知记录跳过但如实计数**（`limits.unknownRecords`），不假装认识它。
 *
 * 层次展开策略：GDS 是层次化的，`fifo` 有 4929 个 SREF，把标准单元几何全展开是 ≈ 35 万个
 * 形状，平坦顶点缓冲的渲染器扛不住，静默截断又等于丢数据。因此默认 **实例只画 cell 轮廓**
 * （`instances: "outlines"`），需要看单元内部时用 `flattenGds` 传 `"shapes"` 重新展平；
 * 两种模式的差别通过 `PhysicalShape.role`（`instance` vs 真实层）在 UI 里明说。
 */
import {
  bboxOfPoints,
  DEFAULT_DBU_IN_MICRONS,
  describeUnits,
  emptyDesign,
  MAX_PHYSICAL_INSTANCES,
  mergeBBox,
  pushShape,
  summarizeLayers,
  warn,
  type PhysicalBBox,
  type PhysicalDesign,
  type PhysicalPoint,
  type PhysicalShape,
  type PhysicalShapeRole,
  type PhysicalWidthSource,
} from "./model";
import { FALLBACK_LAYER_WIDTH_DBU, LayerRegistry } from "./layers";

const REC_HEADER = 0;
const REC_BGNLIB = 1;
const REC_LIBNAME = 2;
const REC_UNITS = 3;
const REC_ENDLIB = 4;
const REC_BGNSTR = 5;
const REC_STRNAME = 6;
const REC_ENDSTR = 7;
const REC_BOUNDARY = 8;
const REC_PATH = 9;
const REC_SREF = 10;
const REC_AREF = 11;
const REC_TEXT = 12;
const REC_LAYER = 13;
const REC_DATATYPE = 14;
const REC_WIDTH = 15;
const REC_XY = 16;
const REC_ENDEL = 17;
const REC_SNAME = 18;
const REC_COLROW = 19;
const REC_TEXTTYPE = 22;
const REC_PRESENTATION = 23;
const REC_PROPATTR = 43;
const REC_PROPVALUE = 44;

/** 元素记录 → 内部类型名。 */
const ELEMENT_RECORDS: ReadonlyMap<number, GdsElementType> = new Map([
  [REC_BOUNDARY, "boundary"],
  [REC_PATH, "path"],
  [REC_SREF, "sref"],
  [REC_AREF, "aref"],
  [REC_TEXT, "text"],
]);

/** 实测本产物 attr 1 存的是网络名。可通过选项换号。 */
export const GDS_NET_ATTRIBUTE = 1;

/** 结构体内元素条数上限：超过就停止收集并置 `truncated`，由 UI 显式说明。 */
export const MAX_GDS_ELEMENTS = 500_000;
const MAX_LIBRARY_ELEMENTS = 750_000;

export type GdsElementType = "boundary" | "path" | "sref" | "aref" | "text";

/** 多边形/中心线元素；坐标是**该 structure 的局部坐标**。 */
export interface GdsGeometryElement {
  type: "boundary" | "path";
  layer: number;
  datatype: number;
  points: PhysicalPoint[];
  /** dbu；BOUNDARY 与 WIDTH 缺失时为 0。 */
  width: number;
  net?: string;
}

/** TEXT 元素：只有一个锚点 + 字符串。 */
export interface GdsTextElement {
  type: "text";
  layer: number;
  datatype: number;
  points: PhysicalPoint[];
  width: 0;
  label: string;
  net?: string;
}

/** SREF/AREF 引用；变换在展开时合成。 */
export interface GdsReferenceElement {
  type: "sref" | "aref";
  layer: -1;
  datatype: 0;
  points: PhysicalPoint[];
  width: 0;
  /** 被引用的 structure 名（SNAME）。 */
  cell: string;
  /** STRANS bit0（0x8000）：绕 X 轴镜像。 */
  mirror: boolean;
  /** STRANS bit1（0x4000）：置起时 `rotation` 是顺时针角度。 */
  clockwise: boolean;
  /** STRANS 角度码（每档 90°）或 ANGLE 值（度）。 */
  rotation: number;
  /** MAG 记录；实测本产物的引用元素都不带，恒为 1。 */
  magnification: number;
  /** COLROW：AREF 的列/行数，SREF 为 0。 */
  columns: number;
  rows: number;
  net?: string;
}

export type GdsElement = GdsGeometryElement | GdsTextElement | GdsReferenceElement;

export interface GdsCell {
  name: string;
  elements: GdsElement[];
  /** 自身 + 后代元素的包围盒（解析完所有 structure 后回填）。 */
  bbox: PhysicalBBox | null;
}

export interface GdsLibrary {
  libname: string;
  headerVersion: number;
  /** UNITS 第一个数：1 dbu 合多少 µm。 */
  dbuInMicrons: number;
  /** UNITS 第二个数：1 dbu 合多少 m（用来交叉校验第一个数）。 */
  dbuPerMeter: number;
  cells: Map<string, GdsCell>;
  /** 没有被任何 SREF/AREF 引用的 cell；正常设计恰好一个。 */
  topCells: string[];
  /** 记录号 → 出现次数（解析器不认识的那些）。 */
  unknownRecords: Map<number, number>;
  elements: number;
  /** 元素条数撞上 `MAX_GDS_ELEMENTS`。 */
  truncated: boolean;
  /** 解析期发现的事实性问题（英文，UI 直接显示）。 */
  notes: string[];
}

function note(library: GdsLibrary, message: string): void {
  if (library.notes.length < 24) {
    library.notes.push(message);
  }
}

/** 大端字节游标。 */
class GdsCursor {
  private readonly view: DataView;

  constructor(bytes: Uint8Array) {
    // GDS 是多字节大端格式；用 DataView 而不是直接索引，避免手写移位出错。
    this.view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  }

  get length(): number {
    return this.view.byteLength;
  }

  u8(offset: number): number {
    return this.view.getUint8(offset);
  }

  u16(offset: number): number {
    return this.view.getUint16(offset, false);
  }

  i16(offset: number): number {
    return this.view.getInt16(offset, false);
  }

  i32(offset: number): number {
    return this.view.getInt32(offset, false);
  }

  i64(offset: number): number {
    return Number(this.view.getBigInt64(offset, false));
  }

  ascii(offset: number, end: number): string {
    let text = "";
    for (let index = offset; index < end; index += 1) {
      const code = this.view.getUint8(index);
      if (code === 0) {
        break; // 字符串按 4 字节补齐，尾部 NUL 不属于内容。
      }
      text += String.fromCharCode(code);
    }
    return text;
  }

  /**
   * GDSII 的 8 字节实数是 **IBM 370 短浮点**：1 位符号 + 7 位模 64 指数（base **16**）
   * + 56 位小数尾数，即 `sign × (frac / 2^56) × 16^(char-64)`。
   * 实测本产物 UNITS 用此式解得 1.0e-3 / 1.0e-9，与同批 DEF 完全吻合；
   * 把它当 IEEE754 double 读会得到 5.4e-310 一类的垃圾值。
   */
  real8(offset: number): number {
    const first = this.view.getUint8(offset);
    const sign = first & 0x80 ? -1 : 1;
    const characteristic = (first & 0x7f) - 64;
    let fraction = 0;
    for (let index = 1; index < 8; index += 1) {
      fraction = fraction * 256 + this.view.getUint8(offset + index);
    }
    // 用 16 的幂而不是 Math.pow(2, 4*char)，避免大指数时先溢出成 Infinity。
    return sign * (fraction / 2 ** 56) * 16 ** characteristic;
  }

  /** dt7：同种格式但尾数只有 24 位。 */
  real4(offset: number): number {
    const first = this.view.getUint8(offset);
    const sign = first & 0x80 ? -1 : 1;
    const characteristic = (first & 0x7f) - 64;
    const fraction = this.view.getUint32(offset, false) & 0x00ff_ffff;
    return sign * (fraction / 2 ** 24) * 16 ** characteristic;
  }
}

/**
 * 整数序列解码。dt1/dt2 用 2 字节；dt3 优先按 4 字节，但**载荷不是 4 的整数倍时退回 2 字节**
 * （实测 LAYER 写成 dt2 + 2 字节、WIDTH 写成 dt3 + 4 字节，同一 dtype 在不同写出端宽度不同）。
 */
function readIntegers(cursor: GdsCursor, start: number, end: number, dt: number): number[] {
  const out: number[] = [];
  const span = end - start;
  if (span <= 0) {
    return out;
  }
  if (dt === 4) {
    for (let index = start; index + 8 <= end; index += 8) {
      out.push(cursor.i64(index));
    }
    return out;
  }
  const width = dt === 1 || dt === 2 || span % 4 !== 0 ? 2 : 4;
  for (let index = start; index + width <= end; index += width) {
    out.push(width === 4 ? cursor.i32(index) : cursor.i16(index));
  }
  return out;
}

/** 实数序列解码（dt5 八个字节、dt7 四个字节）。 */
function readReals(cursor: GdsCursor, start: number, end: number, dt: number): number[] {
  const out: number[] = [];
  const width = dt === 7 ? 4 : 8;
  for (let index = start; index + width <= end; index += width) {
    out.push(width === 4 ? cursor.real4(index) : cursor.real8(index));
  }
  return out;
}

/** GDS 的多边形环以重复首点收尾；模型里约定**不重复**，这里统一剥掉。 */
function stripClosingPoint(points: PhysicalPoint[]): PhysicalPoint[] {
  if (points.length < 4) {
    return points;
  }
  const first = points[0]!;
  const last = points[points.length - 1]!;
  return first.x === last.x && first.y === last.y ? points.slice(0, -1) : points;
}

interface PendingElement {
  type: GdsElementType;
  layer: number;
  datatype: number;
  width: number;
  points: PhysicalPoint[];
  strings: string[];
  cell: string;
  mirror: boolean;
  clockwise: boolean;
  rotation: number;
  magnification: number;
  columns: number;
  rows: number;
  /** 元素内出现的实数记录，按顺序：本产物 SREF 无、TEXT 为 [MAG]；第二条是 ANGLE。 */
  reals: number[];
  pendingAttr: number | null;
  net: string | null;
}

function newPending(type: GdsElementType): PendingElement {
  return {
    type,
    layer: 0,
    datatype: 0,
    width: 0,
    points: [],
    strings: [],
    cell: "",
    mirror: false,
    clockwise: false,
    rotation: 0,
    magnification: 1,
    columns: 0,
    rows: 0,
    reals: [],
    pendingAttr: null,
    net: null,
  };
}

/**
 * 解析 GDSII 字节流成 structure 库。**不做任何坐标变换**，层次原样保留，
 * 由 `flattenGds` 负责展平，这样 UI 切换"轮廓/展开"时无需重新读文件。
 */
export function parseGdsLibrary(bytes: Uint8Array, options: GdsReadOptions = {}): GdsLibrary {
  const cursor = new GdsCursor(bytes);
  const library: GdsLibrary = {
    libname: "",
    headerVersion: 0,
    dbuInMicrons: 0,
    dbuPerMeter: 0,
    cells: new Map(),
    topCells: [],
    unknownRecords: new Map(),
    elements: 0,
    truncated: false,
    notes: [],
  };
  const order: string[] = [];
  const referenced = new Set<string>();
  let cell: GdsCell | null = null;
  let pending: PendingElement | null = null;
  const netAttribute = options.netAttribute ?? GDS_NET_ATTRIBUTE;

  const commit = (): void => {
    if (pending === null) {
      return;
    }
    const element = finishElement(pending);
    pending = null;
    if (element === null || cell === null) {
      return;
    }
    if (element.type === "sref" || element.type === "aref") {
      referenced.add(element.cell);
    }
    if (cell.elements.length >= MAX_GDS_ELEMENTS || library.elements >= MAX_LIBRARY_ELEMENTS) {
      library.truncated = true;
      return;
    }
    cell.elements.push(element);
    library.elements += 1;
  };

  let offset = 0;
  while (offset + 4 <= cursor.length) {
    const recordLength = cursor.u16(offset);
    const record = cursor.u8(offset + 2);
    const dt = cursor.u8(offset + 3);
    if (recordLength < 4 || offset + recordLength > cursor.length) {
      note(library, `Record at byte ${offset} claims length ${recordLength}; stream stopped there.`);
      break;
    }
    const start = offset + 4;
    const end = offset + recordLength;
    offset += recordLength;

    const elementStart = ELEMENT_RECORDS.get(record);
    if (elementStart !== undefined) {
      commit(); // 上一个元素没收到 ENDEL 就被新元素打断：先落地，不丢几何。
      pending = newPending(elementStart);
      continue;
    }
    if (record === REC_ENDEL) {
      commit();
      continue;
    }
    switch (record) {
      case REC_BGNLIB:
      case REC_ENDLIB: {
        // 库级日期/结束标记：已知且无需保留，不计入未知记录。
        break;
      }
      case REC_HEADER: {
        library.headerVersion = readIntegers(cursor, start, end, dt)[0] ?? 0;
        if (library.headerVersion !== 600) {
          note(library, `HEADER version is ${library.headerVersion}; expecting 600.`);
        }
        break;
      }
      case REC_LIBNAME: {
        library.libname = cursor.ascii(start, end);
        break;
      }
      case REC_UNITS: {
        const values = readReals(cursor, start, end, dt);
        library.dbuInMicrons = values[0] ?? 0;
        library.dbuPerMeter = values[1] ?? 0;
        break;
      }
      case REC_BGNSTR: {
        commit();
        cell = { name: "", elements: [], bbox: null };
        break;
      }
      case REC_STRNAME: {
        const name = cursor.ascii(start, end);
        if (cell === null) {
          cell = { name, elements: [], bbox: null };
        } else {
          cell.name = name;
        }
        if (name !== "" && !library.cells.has(name)) {
          library.cells.set(name, cell);
          order.push(name);
        }
        break;
      }
      case REC_ENDSTR: {
        commit();
        cell = null;
        break;
      }
      case REC_TEXTTYPE:
      case REC_PRESENTATION: {
        // 已知但与几何无关（实测 TEXTTYPE=25、PRESENTATION=5）；不当成未知记录。
        break;
      }
      case REC_LAYER: {
        if (pending !== null) {
          pending.layer = readIntegers(cursor, start, end, dt)[0] ?? 0;
        }
        break;
      }
      case REC_DATATYPE: {
        if (pending !== null) {
          pending.datatype = readIntegers(cursor, start, end, dt)[0] ?? 0;
        }
        break;
      }
      case REC_WIDTH: {
        if (pending !== null) {
          pending.width = readIntegers(cursor, start, end, dt)[0] ?? 0;
        }
        break;
      }
      case REC_XY: {
        if (pending !== null) {
          appendPoints(pending, readIntegers(cursor, start, end, dt));
        }
        break;
      }
      case REC_SNAME: {
        if (pending !== null) {
          pending.cell = cursor.ascii(start, end);
        }
        break;
      }
      case REC_COLROW: {
        if (pending !== null) {
          const values = readIntegers(cursor, start, end, dt);
          pending.columns = values[0] ?? 0;
          pending.rows = values[1] ?? 0;
        }
        break;
      }
      case REC_PROPATTR: {
        if (pending !== null) {
          pending.pendingAttr = readIntegers(cursor, start, end, dt)[0] ?? null;
        }
        break;
      }
      case REC_PROPVALUE: {
        if (pending !== null) {
          const value = cursor.ascii(start, end);
          if (pending.pendingAttr === netAttribute) {
            pending.net = value;
          } else if (pending.type === "text" && value !== "") {
            // 非网络属性里的文本不猜语义，只在没有 STRING 时兜底当标签。
            pending.strings.push(value);
          }
        }
        break;
      }
      default: {
        // 剩下的记录按 **dtype** 而不是记录号分类：实测本写出端把 STRING/STRANS/MAG
        // 整体往后移了一位（25/26/27），只按官方号判会把 STRANS 读成 STRING。
        if (pending !== null && dt === 6) {
          pending.strings.push(cursor.ascii(start, end));
          break;
        }
        if (pending !== null && dt === 1) {
          // STRANS 位数组：本产物只出现 0x0000 与 0x8000（实测 319 次镜像）。
          const bits = (readIntegers(cursor, start, end, 1)[0] ?? 0) & 0xff_ff;
          pending.mirror = (bits & 0x8000) !== 0;
          pending.clockwise = (bits & 0x4000) !== 0;
          pending.rotation = ((bits >>> 11) & 0x07) * 90; // 角度码占 bit2..bit4，每档 90°
          if ((bits & 0x07ff) !== 0) {
            note(library, `STRANS uses reserved bits 0x${(bits & 0x07ff).toString(16)}; treated as mirror/rotate only.`);
          }
          break;
        }
        if (pending !== null && (dt === 5 || dt === 7)) {
          // 元素内第一条实数是 MAG，第二条是 ANGLE（实测 TEXT 只带一条 0.2）。
          pending.reals.push(...readReals(cursor, start, end, dt));
          break;
        }
        library.unknownRecords.set(record, (library.unknownRecords.get(record) ?? 0) + 1);
      }
    }
  }
  commit();

  if (library.dbuInMicrons > 0 && library.dbuPerMeter > 0) {
    // 两个 UNITS 数必须是同一尺度的两种单位写法：`dbuPerMeter` 应等于
    // `dbuInMicrons × 1e-6`（实测本产物 0.001 µm 与 1e-9 m ✓）。
    const expected = library.dbuInMicrons * 1e-6;
    const drift = Math.abs(library.dbuPerMeter - expected) / expected;
    if (drift > 1e-3) {
      note(
        library,
        `UNITS disagree: ${library.dbuInMicrons} µm/dbu implies ${expected} m/dbu but the file says ${library.dbuPerMeter}.`,
      );
    }
  }
  for (const name of order) {
    const found = library.cells.get(name);
    if (found !== undefined) {
      found.bbox = computeCellBBox(library, found, new Set());
    }
  }
  library.topCells = order.filter((name) => !referenced.has(name));
  if (library.topCells.length === 0 && order.length > 0) {
    note(library, "No unreferenced structure found; every cell is instantiated somewhere.");
  }
  if (library.dbuInMicrons <= 0) {
    note(library, "UNITS record missing or unreadable; assuming 1 dbu = 1 nm.");
  }
  return library;
}

/** XY 载荷是 x,y 交替的一维串，续写时接在已有点之后。 */
function appendPoints(pending: PendingElement, values: number[]): void {
  for (let index = 0; index + 1 < values.length; index += 2) {
    pending.points.push({ x: values[index]!, y: values[index + 1]! });
  }
}

function finishElement(pending: PendingElement): GdsElement | null {
  const points = stripClosingPoint(pending.points);
  switch (pending.type) {
    case "boundary":
    case "path": {
      if (points.length < 2) {
        return null;
      }
      const element: GdsGeometryElement = {
        type: pending.type,
        layer: pending.layer,
        datatype: pending.datatype,
        points,
        width: pending.width,
      };
      if (pending.net !== null) {
        element.net = pending.net;
      }
      return element;
    }
    case "text": {
      if (points.length === 0) {
        return null;
      }
      const element: GdsTextElement = {
        type: "text",
        layer: pending.layer,
        datatype: pending.datatype,
        points,
        width: 0,
        label: pending.strings.join(" "),
      };
      if (pending.net !== null) {
        element.net = pending.net;
      }
      return element;
    }
    case "sref":
    case "aref": {
      const origin = points[0];
      if (origin === undefined || pending.cell === "") {
        return null;
      }
      const element: GdsReferenceElement = {
        type: pending.type,
        layer: -1,
        datatype: 0,
        points,
        width: 0,
        cell: pending.cell,
        mirror: pending.mirror,
        clockwise: pending.clockwise,
        // STRANS 没给角度码时，退回 ANGLE 记录的度数（实测本产物无 ANGLE）。
        rotation: pending.rotation || (pending.reals[1] ?? 0),
        magnification: pending.reals[0] ?? 1,
        columns: pending.columns,
        rows: pending.rows,
      };
      if (pending.net !== null) {
        element.net = pending.net;
      }
      return element;
    }
    default: {
      return null;
    }
  }
}

/** cell 包围盒：自身几何 ∪ 子引用几何（递归，环路用 visiting 集合切断）。 */
function computeCellBBox(library: GdsLibrary, cell: GdsCell, visiting: Set<string>): PhysicalBBox | null {
  if (visiting.has(cell.name)) {
    return null; // 层次成环（非法 GDS）：不再往下走，避免无限递归。
  }
  visiting.add(cell.name);
  let box: PhysicalBBox | null = null;
  for (const element of cell.elements) {
    if (element.type === "sref" || element.type === "aref") {
      const child = library.cells.get(element.cell);
      if (child === undefined) {
        continue;
      }
      const childBox = child.bbox ?? computeCellBBox(library, child, new Set(visiting));
      const transformed = childBox === null ? null : transformBBox(childBox, element);
      box = mergeBBox(box, transformed);
      continue;
    }
    box = mergeBBox(box, bboxOfPoints(element.points));
  }
  visiting.delete(cell.name);
  return box;
}

/** 仿射：`x' = a·x + c·y + tx`，`y' = b·x + d·y + ty`。 */
interface Affine {
  a: number;
  b: number;
  c: number;
  d: number;
  tx: number;
  ty: number;
}

const IDENTITY: Affine = { a: 1, b: 0, c: 0, d: 1, tx: 0, ty: 0 };

/** 90° 整数倍时用精确整数，避免浮点误差把 dbu 变成 199.99999。 */
function rotationMatrix(degrees: number): { a: number; b: number; c: number; d: number } {
  const quarter = Math.round(degrees / 90);
  if (quarter * 90 === degrees) {
    const cos = [1, 0, -1, 0][((quarter % 4) + 4) % 4]!;
    const sin = [0, 1, 0, -1][((quarter % 4) + 4) % 4]!;
    return { a: cos, b: sin, c: -sin, d: cos };
  }
  const rad = (degrees * Math.PI) / 180;
  return { a: Math.cos(rad), b: Math.sin(rad), c: -Math.sin(rad), d: Math.cos(rad) };
}

/**
 * GDSII 引用变换：先绕 X 轴镜像，再旋转（STRANS bit1 置起时为顺时针），再乘 MAG，
 * 最后平移到 XY。推导：镜像后点是 `(x, σy)`，旋转后
 * `x' = c·x − σ·s·y`、`y' = s·x + σ·c·y`（σ = ±1）。
 * 本产物 319 个镜像 SREF 均为纯 0x8000，即 σ=−1、θ=0 → `y' = −y`。
 */
function referenceMatrix(ref: GdsReferenceElement): Affine {
  const matrix = rotationMatrix(ref.clockwise ? -ref.rotation : ref.rotation);
  const mirrorSign = ref.mirror ? -1 : 1;
  const mag = ref.magnification > 0 ? ref.magnification : 1;
  const origin = ref.points[0] ?? { x: 0, y: 0 };
  return {
    a: matrix.a * mag,
    b: matrix.b * mag,
    c: matrix.c * mirrorSign * mag,
    d: matrix.d * mirrorSign * mag,
    tx: origin.x,
    ty: origin.y,
  };
}

function applyAffine(matrix: Affine, point: PhysicalPoint): PhysicalPoint {
  return {
    x: matrix.a * point.x + matrix.c * point.y + matrix.tx,
    y: matrix.b * point.x + matrix.d * point.y + matrix.ty,
  };
}

function composeAffine(outer: Affine, inner: Affine): Affine {
  return {
    a: outer.a * inner.a + outer.c * inner.b,
    b: outer.b * inner.a + outer.d * inner.b,
    c: outer.a * inner.c + outer.c * inner.d,
    d: outer.b * inner.c + outer.d * inner.d,
    tx: outer.a * inner.tx + outer.c * inner.ty + outer.tx,
    ty: outer.b * inner.tx + outer.d * inner.ty + outer.ty,
  };
}

/** 轴对齐盒经过带镜像/旋转的仿射后取外接盒。 */
function transformBBox(box: PhysicalBBox, ref: GdsReferenceElement): PhysicalBBox | null {
  const corners = [
    { x: box.minX, y: box.minY },
    { x: box.maxX, y: box.minY },
    { x: box.maxX, y: box.maxY },
    { x: box.minX, y: box.maxY },
  ].map((point) => applyAffine(referenceMatrix(ref), point));
  return bboxOfPoints(corners);
}

export type GdsInstanceMode = "skip" | "outlines" | "shapes";

/**
 * 读字节阶段的选项。**网络属性号只能在解析时用**：属性值是在逐条记录里读到的，
 * 一旦进完库就只剩 `element.net`，展平阶段无法回溯重选，所以不放进 `GdsFlattenOptions`。
 */
export interface GdsReadOptions {
  /** 存网络名的属性号，默认 1（本产物实测）。 */
  netAttribute?: number;
}

/** 展平阶段的选项（可反复换着调，不需要重读文件）。 */
export interface GdsFlattenOptions {
  /** DEF 联合视图已有顶层布线，只取单元内部几何。 */
  interiorsOnly?: boolean;
  registry?: LayerRegistry;
  /** 顶层 cell；省略时取唯一未被引用的 structure。 */
  topCell?: string;
  /** 实例画法，默认 `outlines`（见文件头说明）。 */
  instances?: GdsInstanceMode;
  /** `instances: "shapes"` 时的递归深度上限，默认 1（即展开一层标准单元）。 */
  maxDepth?: number;
}

/** 把 structure 库展平成渲染用的 `PhysicalDesign`。 */
export function flattenGds(library: GdsLibrary, options: GdsFlattenOptions = {}): PhysicalDesign {
  const registry = options.registry ?? new LayerRegistry();
  const mode = options.instances ?? "outlines";
  const maxDepth = options.maxDepth ?? 1;
  const topName = options.topCell ?? library.topCells[0] ?? [...library.cells.keys()][0] ?? "";
  const design = emptyDesign("gds", topName || library.libname || "design");
  design.units = describeUnits(library.dbuInMicrons, DEFAULT_DBU_IN_MICRONS, "GDS UNITS");
  const top = library.cells.get(topName) ?? null;
  if (top === null) {
    warn(design, `Structure "${topName}" is not present in the GDS library; nothing to draw.`);
    design.layers = summarizeLayers(design, (name) => registry.fromName(name).role);
    return design;
  }

  let instanceSequence = 0;
  let warnedArrays = false;

  const emitShape = (
    layer: string,
    role: PhysicalShapeRole,
    kind: PhysicalShape["kind"],
    points: PhysicalPoint[],
    width: number,
    widthSource: PhysicalWidthSource,
    extra: Partial<Pick<PhysicalShape, "net" | "instance" | "cell" | "label" | "gdsLayer" | "gdsDatatype">>,
  ): PhysicalShape | null => {
    const bbox = bboxOfPoints(points);
    if (bbox === null) {
      return null;
    }
    const shape: PhysicalShape = {
      id: `${kind}-${design.shapes.length}`,
      layer,
      role,
      kind,
      points,
      width,
      widthSource,
      bbox,
      ...extra,
    };
    return pushShape(design, shape) ? shape : null;
  };

  const walk = (cell: GdsCell, matrix: Affine, depth: number, ownerInstance: string | undefined): void => {
    for (const element of cell.elements) {
      if (element.type === "sref" || element.type === "aref") {
        if (element.type === "aref") {
          design.limits.skippedArrays += 1;
          if (!warnedArrays) {
            warnedArrays = true;
            warn(design, "AREF array references are counted but not expanded; no array sample exists in this flow to validate the semantics against.");
          }
        }
        const child = library.cells.get(element.cell) ?? null;
        instanceSequence += 1;
        const instanceName = `${element.cell}#${instanceSequence}`;
        if (design.components.length < MAX_PHYSICAL_INSTANCES) {
          const origin = element.points[0] ?? { x: 0, y: 0 };
          const placed = applyAffine(matrix, origin);
          design.components.push({
            name: instanceName,
            cell: element.cell,
            x: Math.round(placed.x),
            y: Math.round(placed.y),
            orientation: orientationName(element.mirror, element.rotation),
            placed: true,
          });
        } else {
          design.limits.instancesTruncated = true;
        }
        const local = referenceMatrix(element);
        const composed = composeAffine(matrix, local);
        if (element.type === "aref") {
          continue;
        }
        if (mode === "outlines") {
          if (child === null) {
            warn(design, `Reference to missing structure "${element.cell}" (instance ${instanceName}).`);
            continue;
          }
          const box = child.bbox;
          if (box === null) {
            continue; // 空 cell（无几何）：没有轮廓可画，也不虚报一个点。
          }
          const corners = [
            { x: box.minX, y: box.minY },
            { x: box.maxX, y: box.minY },
            { x: box.maxX, y: box.maxY },
            { x: box.minX, y: box.maxY },
          ].map((point) => applyAffine(composed, point));
          emitShape("INSTANCE", "instance", "polygon", corners, 0, "explicit", {
            instance: instanceName,
            cell: element.cell,
          });
          continue;
        }
        if (mode === "shapes" && child !== null && depth < maxDepth) {
          walk(child, composed, depth + 1, instanceName);
        }
        continue;
      }

      if (options.interiorsOnly && depth === 0) continue;
      const definition = registry.resolve(element.layer, element.datatype);
      const points = element.points.map((point) => applyAffine(matrix, point));
      // 只有顶层的 die-area 形状才是芯片边界：单元内部的 189/4 是单元外接矩形（LEFOBS），
      // 而实测 fifo 里 4929 个 SREF 排在 DIEAREA 之前，不看深度就会取错 die。
      if (depth === 0 && definition.role === "die-area" && design.die === null) {
        design.die = bboxOfPoints(points);
      }
      const extra = {
        ...(element.net !== undefined ? { net: element.net } : {}),
        ...(ownerInstance !== undefined ? { instance: ownerInstance, cell: cell.name } : {}),
        gdsLayer: element.layer,
        gdsDatatype: element.datatype,
      };
      // 单元内部的 189/4 在 PDK 层表里就叫 DIEAREA，但它的职责是单元外接框：
      // 层名照映射表保留（不编名字），职责改判成 instance，否则会沉到 die 那一层被遮住。
      const role = depth > 0 && definition.role === "die-area" ? "instance" : definition.role;
      if (element.type === "text") {
        emitShape(definition.name, "text", "text", points.slice(0, 1), 0, "explicit", {
          ...extra,
          label: element.label,
        });
        continue;
      }
      if (element.type === "path") {
        // 实测本产物 4027 条 PATH 均带 WIDTH=200；宽度缺失时只能用示意值并标 fallback。
        const hasWidth = element.width > 0;
        emitShape(
          definition.name,
          role,
          "path",
          points,
          hasWidth ? element.width : FALLBACK_LAYER_WIDTH_DBU,
          hasWidth ? "explicit" : "fallback",
          extra,
        );
        continue;
      }
      // BOUNDARY 环自带完整形状，不存在"线宽"概念，width 固定 0。
      emitShape(definition.name, role, "polygon", points, 0, "explicit", extra);
    }
  };

  walk(top, IDENTITY, 0, undefined);

  // 网络清单：GDS 的 net 来自 PROPATTR/PROPVALUE，terms 未知记 0，routes 记形状条数。
  const nets = new Map<string, number>();
  for (const shape of design.shapes) {
    if (shape.net !== undefined) {
      nets.set(shape.net, (nets.get(shape.net) ?? 0) + 1);
    }
  }
  design.nets = [...nets.entries()].map(([name, routes]) => ({ name, terms: 0, routes }));
  design.stats.nets = design.nets.length;
  design.stats.components = design.components.length;
  design.cellOutlines = new Map([...library.cells].map(([name, cell]) => [name, cell.bbox]).filter((entry): entry is [string, PhysicalBBox] => entry[1] !== null));
  design.layers = summarizeLayers(design, (name) => registry.fromName(name).role);
  for (const message of library.notes) {
    warn(design, message);
  }
  if (library.truncated) {
    design.limits.shapesTruncated = true;
    warn(design, `GDS structure collection stopped at ${library.elements >= MAX_LIBRARY_ELEMENTS ? MAX_LIBRARY_ELEMENTS : MAX_GDS_ELEMENTS} elements.`);
  }
  const unknown = [...library.unknownRecords.entries()].sort((a, b) => b[1] - a[1]);
  design.limits.unknownRecords = unknown.reduce((total, [, count]) => total + count, 0);
  if (unknown.length > 0) {
    const list = unknown.map(([record, count]) => `${record}×${count}`).join(", ");
    warn(design, `Skipped ${design.limits.unknownRecords} unrecognized GDS record(s): ${list}.`);
  }
  return design;
}

/** GDS 的镜像/旋转 → DEF 风格朝向名（仅用于展示列统一，几何另走仿射矩阵）。 */
export function orientationName(mirror: boolean, degrees: number): string {
  const quarter = (((Math.round(degrees / 90) % 4) + 4) % 4) as 0 | 1 | 2 | 3;
  const base = (["N", "E", "S", "W"] as const)[quarter]!;
  return mirror ? `F${base}` : base;
}

/** 只构造显示副本，不能用联合视图做 DEF 选区统计或提交。 */
export function siliconView(base: PhysicalDesign, library: GdsLibrary, registry: LayerRegistry): PhysicalDesign {
  if (base.source !== "def" || !library.topCells.includes(base.designName)) throw new Error("GDS top mismatch");
  const cells = flattenGds(library, { registry, topCell: base.designName, instances: "shapes", interiorsOnly: true });
  const unit = base.units.dbuInMicrons;
  if (!base.units.plausible || !cells.units.plausible || Math.abs(cells.units.dbuInMicrons / unit - 1) > 1e-8)
    throw new Error("DEF/GDS unit mismatch");
  if (!cells.shapes.length) throw new Error("No GDS cell geometry");
  for (const shape of cells.shapes) {
    shape.id = `gds:${shape.id}`;
    delete shape.net;
  }
  const view: PhysicalDesign = {
    ...base, source: "merged", shapes: base.shapes.concat(cells.shapes),
    stats: { ...base.stats, shapes: base.shapes.length + cells.shapes.length, vertices: base.stats.vertices + cells.stats.vertices },
    limits: { ...base.limits, shapesTruncated: base.limits.shapesTruncated || cells.limits.shapesTruncated,
      verticesTruncated: base.limits.verticesTruncated || cells.limits.verticesTruncated,
      skippedArrays: cells.limits.skippedArrays, unknownRecords: cells.limits.unknownRecords },
  };
  view.layers = summarizeLayers(view, name => registry.fromName(name).role);
  return view;
}

/** 一步到位：读字节 → 展平后的设计。需要复用层次库时改用 `parseGdsLibrary` + `flattenGds`。 */
export type GdsParseOptions = GdsReadOptions & GdsFlattenOptions;

export function parseGds(bytes: Uint8Array, options: GdsParseOptions = {}): PhysicalDesign {
  return flattenGds(parseGdsLibrary(bytes, options), options);
}
