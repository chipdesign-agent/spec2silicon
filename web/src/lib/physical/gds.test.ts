import { describe, expect, it } from "vitest";
import { MAX_GDS_ELEMENTS, flattenGds, GDS_NET_ATTRIBUTE, orientationName, parseGds, parseGdsLibrary } from "./gds";
import { FALLBACK_LAYER_WIDTH_DBU } from "./layers";
import { DEFAULT_DBU_IN_MICRONS } from "./model";

/**
 * 测试内自带一个最小 GDSII 写出器，用来构造取证样本里出现过的字节形状。
 * 记录号/数据类型全部取自本仓库真实产物 `design.gds` 的实测：
 * LAYER/DATATYPE 是 dt2 + 2 字节、WIDTH 是 dt3 + 4 字节、STRING/STRANS/MAG
 * 被写出端整体后移一位（25/26/27）、UNITS 是 2×real8 的 IBM 370 base-16 短浮点。
 */
type Point = [number, number];

const be16 = (value: number): number[] => [(value >> 8) & 0xff, value & 0xff];

const i32 = (value: number): number[] => [
  (value >>> 24) & 0xff,
  (value >>> 16) & 0xff,
  (value >>> 8) & 0xff,
  value & 0xff,
];

const ascii = (text: string): number[] => [...text].map((char) => char.charCodeAt(0) & 0xff);

/**
 * IBM 370 base-16 8 字节实数：`sign × (frac / 2^56) × 16^(char-64)`。
 * 归一化到 frac ∈ [1/16, 1)，尾数用 2^52 精度（JS number 能给的全部有效位）。
 */
function real8(value: number): number[] {
  const sign = value < 0 ? 0x80 : 0x00;
  let mantissa = Math.abs(value);
  if (mantissa === 0) {
    return new Array(8).fill(0);
  }
  let characteristic = 64;
  while (mantissa >= 1) {
    mantissa /= 16;
    characteristic += 1;
  }
  while (mantissa > 0 && mantissa < 1 / 16) {
    mantissa *= 16;
    characteristic -= 1;
  }
  let fraction = BigInt(Math.round(mantissa * 2 ** 52)) << 4n;
  if (fraction >= 1n << 56n) {
    fraction = (1n << 56n) - 1n;
  }
  const out = [sign | characteristic];
  for (let index = 0; index < 7; index += 1) {
    out.push(Number((fraction >> BigInt(8 * (6 - index))) & 0xffn));
  }
  return out;
}

/** 记录头 = 长度(2) + 记录号(1) + 数据类型(1)；载荷按 4 字节补齐。 */
function rec(type: number, dt: number, payload: number[] = []): number[] {
  const pad = (4 - (payload.length % 4)) % 4;
  return [...be16(4 + payload.length + pad), type, dt, ...payload, ...new Array(pad).fill(0)];
}

const HEADER = (): number[] => rec(0, 2, be16(600));
const LIBNAME = (name: string): number[] => rec(2, 6, ascii(name));
const UNITS = (perMicron: number, perMeter: number): number[] => rec(3, 5, [...real8(perMicron), ...real8(perMeter)]);
const BGNSTR = (): number[] => rec(5, 2, new Array(4).fill(0));
const STRNAME = (name: string): number[] => rec(6, 6, ascii(name));
const ENDSTR = (): number[] => rec(7, 0);
const ENDLIB = (): number[] => rec(4, 0);
const ENDEL = (): number[] => rec(17, 0);
const LAYER = (value: number): number[] => rec(13, 2, be16(value));
const DATATYPE = (value: number): number[] => rec(14, 2, be16(value));
const WIDTH = (value: number): number[] => rec(15, 3, i32(value));
const SNAME = (name: string): number[] => rec(18, 6, ascii(name));
const COLROW = (columns: number, rows: number): number[] => rec(19, 3, [...i32(columns), ...i32(rows)]);
const TEXTTYPE = (value: number): number[] => rec(22, 2, be16(value));
const STRING = (text: string): number[] => rec(25, 6, ascii(text));
const STRANS = (bits: number): number[] => rec(26, 1, be16(bits));
const MAG = (value: number): number[] => rec(27, 5, real8(value));

/** 实测本产物 XY 是 int32 对，且一个元素的点可以跨多条记录续写，这里刻意每条只放两个点。 */
const xy = (points: Point[]): number[][] => {
  const out: number[][] = [];
  for (let index = 0; index < points.length; index += 2) {
    out.push(rec(16, 3, points.slice(index, index + 2).flatMap(([x, y]) => [...i32(x), ...i32(y)])));
  }
  return out;
};

/** 矩形环：GDS 约定首点在尾部重复一次。 */
const ring = (maxX: number, maxY: number): Point[] => [
  [0, 0],
  [maxX, 0],
  [maxX, maxY],
  [0, maxY],
  [0, 0],
];

const PROP = (attr: number, value: string): number[][] => [rec(43, 2, be16(attr)), rec(44, 6, ascii(value))];

const BOUNDARY = (layer: number, datatype: number, points: Point[], extra: number[][] = []): number[][] => [
  rec(8, 0),
  LAYER(layer),
  DATATYPE(datatype),
  ...xy(points),
  ...extra,
  ENDEL(),
];

const PATH = (layer: number, points: Point[], width: number | null, extra: number[][] = []): number[][] => [
  rec(9, 0),
  LAYER(layer),
  DATATYPE(0),
  ...(width === null ? [] : [WIDTH(width)]),
  ...xy(points),
  ...extra,
  ENDEL(),
];

const SREF = (cell: string, x: number, y: number, extra: number[][] = []): number[][] => [
  rec(10, 0),
  SNAME(cell),
  ...xy([[x, y]]),
  ...extra,
  ENDEL(),
];

const TEXT = (layer: number, x: number, y: number, label: string): number[][] => [
  rec(12, 0),
  LAYER(layer),
  TEXTTYPE(0),
  ...xy([[x, y]]),
  STRING(label),
  ENDEL(),
];

function structure(name: string, elements: number[][]): number[][] {
  return [BGNSTR(), STRNAME(name), ...elements, ENDSTR()];
}

function toBytes(...records: number[][]): Uint8Array {
  const flat = records.flat();
  return Uint8Array.from(flat);
}

/**
 * 取证用的两层库：`fifo` 通过两个 SREF 引用 `INV`，并带 DIEAREA、TEXT、一条带网络名的 PATH。
 * SREF 刻意排在 DIEAREA 之前——真实产物里 4929 个 SREF 就是这样压在 die 前面的。
 */
function sampleLibrary(): Uint8Array {
  return toBytes(
    HEADER(),
    LIBNAME("CDA"),
    UNITS(1e-3, 1e-9),
    ...structure("INV", [
      ...BOUNDARY(8, 0, ring(200, 600)),
      ...PATH(10, [[100, 100], [100, 500]], 200),
    ]),
    ...structure("fifo", [
      ...SREF("INV", 1000, 2000),
      ...SREF("INV", 3000, 2000, [STRANS(0x8000)]),
      ...BOUNDARY(189, 4, ring(20000, 20000)),
      ...TEXT(63, 500, 500, "X"),
      ...PATH(10, [[400, 400], [1200, 400]], 200, PROP(GDS_NET_ATTRIBUTE, "clk")),
    ]),
    ENDLIB(),
  );
}

describe("GDS 字节流解析", () => {
  it("HEADER/LIBNAME/UNITS 按大端解码，real8 用 IBM 370 base-16 而非 IEEE754", () => {
    const library = parseGdsLibrary(sampleLibrary());
    expect(library.headerVersion).toBe(600);
    expect(library.libname).toBe("CDA");
    expect(library.dbuInMicrons).toBeCloseTo(1e-3, 15);
    // 第二个数是米制刻度，用来交叉校验第一个数：1e-3 µm/dbu ⇔ 1e-9 m/dbu。
    expect(library.dbuPerMeter / 1e-9).toBeCloseTo(1, 9);
    expect(library.notes).toEqual([]);
    expect(library.elements).toBe(7);
  });

  it("两个 UNITS 数互相矛盾时记录分歧而不是静默挑一个", () => {
    const library = parseGdsLibrary(
      toBytes(HEADER(), LIBNAME("L"), UNITS(1e-3, 1e-8), ...structure("t", []), ENDLIB()),
    );
    expect(library.notes.some((text) => text.includes("UNITS disagree"))).toBe(true);
  });

  it("没有 UNITS 时明说读不出，留给 flatten 去兜底", () => {
    const library = parseGdsLibrary(toBytes(HEADER(), LIBNAME("L"), ...structure("t", []), ENDLIB()));
    expect(library.dbuInMicrons).toBe(0);
    expect(library.notes.some((text) => text.includes("UNITS record missing or unreadable"))).toBe(true);

    const design = flattenGds(library);
    expect(design.units.dbuInMicrons).toBe(DEFAULT_DBU_IN_MICRONS);
    expect(design.units.plausible).toBe(false);
    expect(design.units.note).toContain("GDS UNITS");
    expect(design.warnings.some((text) => text.includes("UNITS record missing"))).toBe(true);
  });

  it("版本不是 600 也要说明，不装作无所谓", () => {
    const library = parseGdsLibrary(toBytes(rec(0, 2, be16(599)), LIBNAME("L"), UNITS(1e-3, 1e-9), ENDLIB()));
    expect(library.notes).toContain("HEADER version is 599; expecting 600.");
  });

  it("记录长度越界时就地停住并写明停在哪个字节", () => {
    const good = toBytes(HEADER(), LIBNAME("L"), UNITS(1e-3, 1e-9));
    const broken = Uint8Array.from([...good, ...toBytes(rec(5, 2, new Array(4).fill(0)), rec(6, 6, ascii("late"))), 0xff, 0xff, 16, 0]);
    const library = parseGdsLibrary(broken);
    expect(library.cells.has("late")).toBe(true);
    expect(library.notes.some((text) => text.includes("claims length 65535; stream stopped there"))).toBe(true);
  });

  it("闭合环重复的首点被剥掉，跨多条 XY 记录的点拼成同一个环", () => {
    const library = parseGdsLibrary(
      toBytes(HEADER(), UNITS(1e-3, 1e-9), ...structure("c", [...BOUNDARY(8, 0, ring(200, 600))]), ENDLIB()),
    );
    const element = library.cells.get("c")!.elements[0]!;
    expect(element.type).toBe("boundary");
    if (element.type !== "boundary") {
      return;
    }
    expect(element.points).toEqual([
      { x: 0, y: 0 },
      { x: 200, y: 0 },
      { x: 200, y: 600 },
      { x: 0, y: 600 },
    ]);
  });

  it("只有 1 个点的 BOUNDARY 不入库，避免画出一个不存在的多边形", () => {
    const library = parseGdsLibrary(
      toBytes(HEADER(), UNITS(1e-3, 1e-9), ...structure("c", [...BOUNDARY(8, 0, [[10, 20]])]), ENDLIB()),
    );
    expect(library.elements).toBe(0);
    expect(library.cells.get("c")!.elements).toEqual([]);
  });

  it("缺少 ENDEL 时下一个元素记录会先把上一条落地，几何不丢", () => {
    const library = parseGdsLibrary(
      toBytes(
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("c", [rec(8, 0), LAYER(8), DATATYPE(0), ...xy([[0, 0], [10, 0], [10, 10]]), rec(8, 0), LAYER(10), DATATYPE(0), ...xy([[0, 0], [20, 0], [20, 20]])]),
        ENDLIB(),
      ),
    );
    expect(library.elements).toBe(2);
    expect(library.cells.get("c")!.elements.map((element) => element.layer)).toEqual([8, 10]);
  });

  it("LAYER 按 dt2 的 2 字节 int16 读，DATATYPE 单独记录", () => {
    const library = parseGdsLibrary(
      toBytes(HEADER(), UNITS(1e-3, 1e-9), ...structure("c", [...BOUNDARY(30, 2, ring(10, 10))]), ENDLIB()),
    );
    const element = library.cells.get("c")!.elements[0]!;
    expect(element.layer).toBe(30);
    expect(element.datatype).toBe(2);
  });

  it("WIDTH 是 dt3 + 4 字节 int32，按 int16 读会砍成垃圾值", () => {
    const library = parseGdsLibrary(
      toBytes(HEADER(), UNITS(1e-3, 1e-9), ...structure("c", [...PATH(10, [[0, 0], [100, 0]], 70000)]), ENDLIB()),
    );
    const element = library.cells.get("c")!.elements[0]!;
    // 70000 = 0x00011170：高位那半个字是 1，读错就会得到 1 dbu 的线宽。
    expect(element.type === "path" ? element.width : -1).toBe(70000);
  });

  it("STRING/STRANS/MAG 按 dtype 识别，记录号偏移一位也不会读错", () => {
    const library = parseGdsLibrary(
      toBytes(
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("child", [...BOUNDARY(8, 0, ring(200, 600))]),
        ...structure("top", [...SREF("child", 0, 0, [STRANS(0x8000)])]),
        ...structure("note", [...TEXT(63, 10, 20, "VDD")]),
        ENDLIB(),
      ),
    );
    const ref = library.cells.get("top")!.elements[0]!;
    expect(ref.type === "sref" ? { mirror: ref.mirror, rotation: ref.rotation } : null).toEqual({
      mirror: true,
      rotation: 0,
    });
    const text = library.cells.get("note")!.elements[0]!;
    expect(text.type === "text" ? text.label : "").toBe("VDD");
  });

  it("STRANS 的角度码占 bit2..bit4，每档 90°；保留位另记一条说明", () => {
    const library = parseGdsLibrary(
      toBytes(
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("child", [...BOUNDARY(8, 0, ring(100, 100))]),
        ...structure("rot", [...SREF("child", 0, 0, [STRANS(0x4000 | 0x0800)])]),
        ...structure("odd", [...SREF("child", 0, 0, [STRANS(0x0001)])]),
        ENDLIB(),
      ),
    );
    const rotated = library.cells.get("rot")!.elements[0]!;
    expect(rotated.type === "sref" ? { clockwise: rotated.clockwise, rotation: rotated.rotation } : null).toEqual({
      clockwise: true,
      rotation: 90,
    });
    const odd = library.cells.get("odd")!.elements[0]!;
    expect(odd.type === "sref" ? odd.rotation : -1).toBe(0);
    expect(library.notes.some((text) => text.includes("STRANS uses reserved bits 0x1"))).toBe(true);
  });

  it("MAG 用 real8 解码并只作用于被引用的单元几何", () => {
    const library = parseGdsLibrary(
      toBytes(
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("child", [...BOUNDARY(8, 0, ring(200, 600))]),
        ...structure("top", [...SREF("child", 500, 500, [MAG(2)])]),
        ENDLIB(),
      ),
    );
    const design = flattenGds(library);
    const outline = design.shapes.find((shape) => shape.layer === "INSTANCE");
    expect(outline?.bbox).toEqual({ minX: 500, minY: 500, maxX: 900, maxY: 1700 });
  });

  it("未识别记录按记录号计数并在设计里说明，不假装全部认识", () => {
    const library = parseGdsLibrary(
      toBytes(
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("c", [
          rec(9, 0),
          LAYER(10),
          DATATYPE(0),
          WIDTH(200),
          ...xy([[0, 0], [100, 0]]),
          rec(33, 2, be16(4)),
          rec(48, 3, i32(7)),
          ENDEL(),
        ]),
        ENDLIB(),
      ),
    );
    expect([...library.unknownRecords.entries()].sort((a, b) => a[0] - b[0])).toEqual([
      [33, 1],
      [48, 1],
    ]);
    const design = flattenGds(library);
    expect(design.limits.unknownRecords).toBe(2);
    expect(design.warnings.some((text) => text.includes("Skipped 2 unrecognized GDS record(s): 33×1, 48×1"))).toBe(true);
    // 怪记录不该影响几何：PATH 仍然完整入库。
    expect(design.shapes).toHaveLength(1);
  });

  it("BGNLIB/ENDLIB/TEXTTYPE/PRESENTATION 是已知记录，不计入未知", () => {
    const library = parseGdsLibrary(
      toBytes(
        rec(1, 2, new Array(8).fill(0)),
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("c", [...TEXT(63, 0, 0, "T")]),
        rec(23, 1, be16(5)),
        ENDLIB(),
      ),
    );
    expect(library.unknownRecords.size).toBe(0);
  });
});

describe("flattenGds 层次展开", () => {
  const library = parseGdsLibrary(sampleLibrary());

  it("顶层是唯一未被引用的 cell，实例默认只画轮廓", () => {
    expect(library.topCells).toEqual(["fifo"]);
    const design = flattenGds(library);
    expect(design.source).toBe("gds");
    expect(design.designName).toBe("fifo");
    expect(design.components.map((entry) => [entry.name, entry.orientation])).toEqual([
      ["INV#1", "N"],
      ["INV#2", "FN"],
    ]);
    expect(design.stats.components).toBe(2);
    expect(design.shapes.map((shape) => shape.layer)).toEqual(["INSTANCE", "INSTANCE", "DIEAREA", "NAME", "Metal2"]);
    // 层清单按形状首次出现顺序，不按堆叠高度排：进面板前的排序另有 `physicalLayerEntries` 负责。
    expect(design.layers.map((entry) => entry.name)).toEqual(["INSTANCE", "DIEAREA", "NAME", "Metal2"]);
  });

  it("轮廓用子 cell 的包围盒并按引用变换落位，镜像沿 X 轴翻 y", () => {
    const design = flattenGds(library);
    const [first, second] = design.shapes.filter((shape) => shape.layer === "INSTANCE");
    expect(first?.bbox).toEqual({ minX: 1000, minY: 2000, maxX: 1200, maxY: 2600 });
    expect(second?.bbox).toEqual({ minX: 3000, minY: 1400, maxX: 3200, maxY: 2000 });
    expect(first).toMatchObject({ role: "instance", kind: "polygon", cell: "INV", instance: "INV#1" });
    // cell 轮廓表供 DEF 侧复用：子 cell 的局部盒，不含落位。
    expect(design.cellOutlines.get("INV")).toEqual({ minX: 0, minY: 0, maxX: 200, maxY: 600 });
  });

  it("层号经映射表换成层名，宽度来源如实标注", () => {
    const design = flattenGds(library);
    const path = design.shapes.find((shape) => shape.net === "clk");
    expect(path).toMatchObject({ layer: "Metal2", role: "wire", kind: "path", width: 200, widthSource: "explicit", gdsLayer: 10, gdsDatatype: 0 });
    expect(design.nets).toEqual([{ name: "clk", terms: 0, routes: 1 }]);
    expect(design.stats.nets).toBe(1);
  });

  it("TEXT 变成单点 text 形状并带上标签", () => {
    const text = flattenGds(library).shapes.find((shape) => shape.kind === "text");
    expect(text).toMatchObject({ layer: "NAME", role: "text", label: "X" });
    expect(text?.points).toEqual([{ x: 500, y: 500 }]);
  });

  it("顶层 189/4 定 die 边界，即使它排在 SREF 之后", () => {
    const design = flattenGds(library);
    expect(design.die).toEqual({ minX: 0, minY: 0, maxX: 20000, maxY: 20000 });
    expect(design.shapes.find((shape) => shape.layer === "DIEAREA")?.role).toBe("die-area");
  });

  it("单元内部的 189/4 保留层名但改判 instance，且不覆盖顶层 die", () => {
    const nested = parseGdsLibrary(
      toBytes(
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("INV", [...BOUNDARY(189, 4, ring(480, 7560)), ...BOUNDARY(8, 0, ring(200, 600))]),
        ...structure("fifo", [...BOUNDARY(189, 4, ring(20000, 20000)), ...SREF("INV", 0, 0)]),
        ENDLIB(),
      ),
    );
    const design = flattenGds(nested, { instances: "shapes" });
    expect(design.die).toEqual({ minX: 0, minY: 0, maxX: 20000, maxY: 20000 });
    const inner = design.shapes.find((shape) => shape.instance === "INV#1" && shape.gdsLayer === 189);
    expect(inner).toMatchObject({ layer: "DIEAREA", role: "instance" });
  });

  it("instances: shapes 展平子 cell 几何并标注归属实例", () => {
    const design = flattenGds(library, { instances: "shapes" });
    expect(design.shapes.some((shape) => shape.layer === "INSTANCE")).toBe(false);
    const expanded = design.shapes.filter((shape) => shape.instance === "INV#2");
    expect(expanded.map((shape) => shape.layer)).toEqual(["Metal1", "Metal2"]);
    // 镜像引用下的子几何要真的翻过去：原始 y∈[0,600] → 相对落位点 y∈[-600,0]。
    expect(expanded[0]?.bbox).toEqual({ minX: 3000, minY: 1400, maxX: 3200, maxY: 2000 });
  });

  it("maxDepth 0 时只留顶层自己的几何", () => {
    const design = flattenGds(library, { instances: "shapes", maxDepth: 0 });
    expect(design.shapes.map((shape) => shape.layer)).toEqual(["DIEAREA", "NAME", "Metal2"]);
    expect(design.components).toHaveLength(2);
  });

  it("引用缺失的 cell 时点名实例，不悄悄少画", () => {
    const broken = parseGdsLibrary(
      toBytes(HEADER(), UNITS(1e-3, 1e-9), ...structure("top", [...SREF("GONE", 0, 0)]), ENDLIB()),
    );
    const design = flattenGds(broken);
    expect(design.warnings.some((text) => text.includes('Reference to missing structure "GONE" (instance GONE#1)'))).toBe(true);
    expect(design.components).toHaveLength(1);
    expect(design.shapes).toHaveLength(0);
  });

  it("空子 cell 不画轮廓，也不虚报一个点", () => {
    const empty = parseGdsLibrary(
      toBytes(HEADER(), UNITS(1e-3, 1e-9), ...structure("leaf", []), ...structure("top", [...SREF("leaf", 10, 10)]), ENDLIB()),
    );
    const design = flattenGds(empty);
    expect(design.shapes).toHaveLength(0);
    expect(design.warnings.filter((text) => text.includes("missing structure"))).toHaveLength(0);
  });

  it("AREF 只计数并说明未展开，绝不按 SREF 猜阵列语义", () => {
    const withArray = parseGdsLibrary(
      toBytes(
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("leaf", [...BOUNDARY(8, 0, ring(100, 100))]),
        ...structure("top", [rec(11, 0), SNAME("leaf"), ...xy([[0, 0], [400, 0]]), COLROW(4, 2), ENDEL()]),
        ENDLIB(),
      ),
    );
    const array = withArray.cells.get("top")!.elements[0]!;
    expect(array.type === "aref" ? { columns: array.columns, rows: array.rows } : null).toEqual({ columns: 4, rows: 2 });

    const design = flattenGds(withArray, { instances: "shapes" });
    expect(design.limits.skippedArrays).toBe(1);
    expect(design.shapes).toHaveLength(0);
    expect(design.components).toHaveLength(1);
    expect(design.warnings.some((text) => text.includes("AREF array references are counted but not expanded"))).toBe(true);
  });

  it("层次成环时靠访问集合切断，且没有顶层可报", () => {
    const cyclic = parseGdsLibrary(
      toBytes(
        HEADER(),
        UNITS(1e-3, 1e-9),
        ...structure("A", [...SREF("B", 0, 0)]),
        ...structure("B", [...SREF("A", 0, 0)]),
        ENDLIB(),
      ),
    );
    expect(cyclic.topCells).toEqual([]);
    expect(cyclic.notes.some((text) => text.includes("No unreferenced structure found"))).toBe(true);
    expect(flattenGds(cyclic).shapes).toEqual([]);
  });

  it("可指定 cell 名与属性号：attr 1 存网络名，attr 126 是 OA 元数据", () => {
    const bytes = toBytes(
      HEADER(),
      UNITS(1e-3, 1e-9),
      ...structure("c", [
        ...BOUNDARY(8, 0, ring(100, 100), [
          ...PROP(GDS_NET_ATTRIBUTE, "_405_"),
          ...PROP(126, "oaBoundary:pr"),
        ]),
      ]),
      ENDLIB(),
    );
    // 属性号属于读字节阶段：展平后属性已被丢弃，没法回头重选。
    expect(parseGds(bytes).shapes[0]?.net).toBe("_405_");
    expect(parseGds(bytes, { netAttribute: 126 }).shapes[0]?.net).toBe("oaBoundary:pr");
    expect(parseGds(bytes, { topCell: "c" }).designName).toBe("c");
  });

  it("topCell 写错时直接说没这个 structure，而不是画空图当成功", () => {
    const design = flattenGds(library, { topCell: "NOPE" });
    expect(design.shapes).toEqual([]);
    expect(design.warnings.some((text) => text.includes('Structure "NOPE" is not present in the GDS library'))).toBe(true);
  });

  it("元素收集被上限截断时置 shapesTruncated 并说明阈值", () => {
    const cut = parseGdsLibrary(sampleLibrary());
    cut.truncated = true;
    const design = flattenGds(cut);
    expect(design.limits.shapesTruncated).toBe(true);
    expect(design.warnings.some((text) => text.includes(`structure collection stopped at ${MAX_GDS_ELEMENTS} elements`))).toBe(true);
  });

  it("没有 WIDTH 的 PATH 退回示意线宽并标 fallback", () => {
    const noWidth = parseGdsLibrary(
      toBytes(HEADER(), UNITS(1e-3, 1e-9), ...structure("c", [...PATH(10, [[0, 0], [500, 0]], null)]), ENDLIB()),
    );
    const shape = flattenGds(noWidth).shapes[0];
    expect(shape).toMatchObject({ width: FALLBACK_LAYER_WIDTH_DBU, widthSource: "fallback" });
  });
});

describe("parseGds", () => {
  it("一步到位等价于 parseGdsLibrary + flattenGds", () => {
    const bytes = sampleLibrary();
    expect(parseGds(bytes)).toEqual(flattenGds(parseGdsLibrary(bytes)));
  });
});

describe("orientationName", () => {
  it("90° 整数倍映射到 N/E/S/W，镜像加 F 前缀", () => {
    expect(orientationName(false, 0)).toBe("N");
    expect(orientationName(false, 90)).toBe("E");
    expect(orientationName(false, 180)).toBe("S");
    expect(orientationName(false, 270)).toBe("W");
    expect(orientationName(true, 0)).toBe("FN");
    expect(orientationName(true, 270)).toBe("FW");
    // 非 90° 倍角就近取一档，只影响展示列，几何另走仿射矩阵。
    expect(orientationName(false, 450)).toBe("E");
    expect(orientationName(false, -90)).toBe("W");
  });
});
