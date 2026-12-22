/**
 * 组件测试共用的版图样本。
 *
 * 刻意**不手写 `PhysicalDesign` 字面量**：视图/浏览器测的是「字节 → 解析器 → 界面」这条
 * 链路，直接造结构体会让解析器一改就全绿。这里放最小但合法的 DEF 正文与 GDS 字节，
 * 语法形状取自本仓库真实产物（OpenROAD 生成的 `design.def` / `design.gds`）的实测写法。
 */

export const SAMPLE_DEF_LINES: readonly string[] = [
  "DEF 5.8 ;",
  "VERSION 5.8 ;",
  "DIVIDERCHAR \"/\" ;",
  "BUSBITCHARS \"[]\" ;",
  "DESIGN sample ;",
  "UNITS DISTANCE MICRONS 1000 ;",
  "DIEAREA ( 0 0 ) ( 20000 20000 ) ;",
  "NONDEFAULTRULES 1 ;",
  "  + NDR_2W2S + LAYER Metal2 WIDTH 200 ;",
  "END NONDEFAULTRULES",
  "PINS 1 :",
  "  - clk + NET clk + DIRECTION INPUT + USE SIGNAL",
  "    + LAYER Metal2 ( -100 -100 ) ( 100 100 )",
  "    + PLACED ( 1000 10000 ) N ;",
  "END PINS",
  "NETS 1 :",
  "  - clk ( u0 A ) + ROUTED Metal2 ( 1000 1000 ) ( 6000 1000 ) ( * 4000 ) ;",
  "END NETS",
  "END DESIGN",
];

export const SAMPLE_DEF = SAMPLE_DEF_LINES.join("\n");

/** DEF 正文按 windows-1252 编码成字节（样本全 ASCII，逐字节即码点低 8 位）。 */
export function sampleDefBytes(): Uint8Array {
  return Uint8Array.from([...SAMPLE_DEF].map((char) => char.charCodeAt(0) & 0xff));
}

const be16 = (value: number): number[] => [(value >> 8) & 0xff, value & 0xff];
const i32 = (value: number): number[] => [
  (value >>> 24) & 0xff,
  (value >>> 16) & 0xff,
  (value >>> 8) & 0xff,
  value & 0xff,
];
const ascii = (text: string): number[] => [...text].map((char) => char.charCodeAt(0) & 0xff);

/** IBM 370 base-16 短浮点：GDS `UNITS` 用它，写错就解不出 1 dbu = 1 nm。 */
function real8(value: number): number[] {
  const sign = value < 0 ? 0x80 : 0x00;
  let mantissa = Math.abs(value);
  if (mantissa === 0) return new Array(8).fill(0);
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
  if (fraction >= 1n << 56n) fraction = (1n << 56n) - 1n;
  const out = [sign | characteristic];
  for (let index = 0; index < 7; index += 1) {
    out.push(Number((fraction >> BigInt(8 * (6 - index))) & 0xffn));
  }
  return out;
}

/** 记录头 = 长度(2) + 记录号(1) + 数据类型(1)；载荷补零到 4 字节边界。 */
function rec(type: number, dt: number, payload: number[] = []): number[] {
  const pad = (4 - (payload.length % 4)) % 4;
  return [...be16(4 + payload.length + pad), type, dt, ...payload, ...new Array(pad).fill(0)];
}

const xy = (points: Array<[number, number]>): number[][] =>
  points.map(([x, y]) => rec(16, 3, [...i32(x), ...i32(y)]));

const ring = (maxX: number, maxY: number): Array<[number, number]> => [
  [0, 0],
  [maxX, 0],
  [maxX, maxY],
  [0, maxY],
  [0, 0],
];

const boundary = (layer: number, datatype: number, points: Array<[number, number]>): number[][] => [
  rec(8, 0),
  rec(13, 2, be16(layer)),
  rec(14, 2, be16(datatype)),
  ...xy(points),
  rec(17, 0),
];

/**
 * 最小但合法的 GDS：库 `sample`，顶层 `TOP` 里一块 Metal2 矩形 + 一个 `inv` 实例，
 * `inv` 自身也有一段 Metal1 走线——足够区分「单元轮廓」与「展开几何」两种画法。
 * 层号/类型照真实 `layers.map`：Metal2=10/0、Metal1=8/0。
 */
export function sampleGdsBytes(): Uint8Array {
  // 有些行展开的是字节（rec 的返回），有些行展开的是「多条记录」（boundary/xy 的返回），
  // 因此这里混着 number 与 number[]，必须再压一层才是字节流。
  const parts: Array<number | number[]> = [
    ...rec(0, 2, be16(600)),
    ...rec(2, 6, ascii("sample")),
    ...rec(3, 5, [...real8(1e-3), ...real8(1e-9)]),
    ...rec(5, 2, new Array(4).fill(0)),
    ...rec(6, 6, ascii("inv")),
    ...boundary(8, 0, ring(480, 2000)),
    ...rec(7, 0),
    ...rec(5, 2, new Array(4).fill(0)),
    ...rec(6, 6, ascii("TOP")),
    ...rec(10, 0),
    ...rec(18, 6, ascii("inv")),
    ...xy([[1000, 1000]]),
    ...rec(17, 0),
    ...boundary(10, 0, ring(18000, 18000)),
    ...rec(7, 0),
    ...rec(4, 0),
  ];
  return Uint8Array.from(parts.flatMap((part) => (typeof part === "number" ? [part] : part)));
}
