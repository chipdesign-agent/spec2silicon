import { describe, expect, it } from "vitest";
import {
  MAX_TRIANGULATE_VERTICES,
  polygonBounds,
  signedArea2,
  stripClosingPoint,
  triangulatePolygon,
} from "./triangulate";

/** 逆时针矩形（GDS BOUNDARY 去掉闭合尾点后的形状）。 */
const RECT: Array<[number, number]> = [
  [0, 0],
  [100, 0],
  [100, 60],
  [0, 60],
];

/** 凹形 L：6 顶点，扇形三角化必然自交，只有 ear clipping 能夹对。 */
const L_SHAPE: Array<[number, number]> = [
  [0, 0],
  [60, 0],
  [60, 30],
  [30, 30],
  [30, 60],
  [0, 60],
];

function circlePoints(count: number, radius = 1000): Array<[number, number]> {
  const out: Array<[number, number]> = [];
  for (let index = 0; index < count; index += 1) {
    const angle = (index / count) * Math.PI * 2;
    out.push([Math.round(Math.cos(angle) * radius), Math.round(Math.sin(angle) * radius)]);
  }
  return out;
}

/** 三角形有向面积（输入顺序已按逆时针归一，因此应全部为正）。 */
function triangleArea(points: ReadonlyArray<readonly [number, number]>, indices: readonly [number, number, number]): number {
  const a = points[indices[0]!]!;
  const b = points[indices[1]!]!;
  const c = points[indices[2]!]!;
  return ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2;
}

describe("triangulate 输入规范化", () => {
  it("剥掉 GDS 闭合环重复的尾点，且不改动其余坐标", () => {
    // 实测真实产物 2728 个 BOUNDARY 全部以首点收尾。
    expect(stripClosingPoint([[0, 0], [100, 0], [100, 60], [0, 0]])).toEqual([
      [0, 0],
      [100, 0],
      [100, 60],
    ]);
    expect(stripClosingPoint(RECT)).toEqual(RECT);
    expect(stripClosingPoint([])).toEqual([]);
    expect(stripClosingPoint([[3, 4], [3, 4]])).toEqual([[3, 4]]);
    // 返回的是副本，不能把调用方的数组改脏。
    const source: Array<[number, number]> = [
      [0, 0],
      [1, 0],
      [0, 0],
    ];
    stripClosingPoint(source);
    expect(source).toHaveLength(3);
  });

  it("signedArea2：逆时针为正，顺时针为负，共线为 0", () => {
    expect(signedArea2(RECT)).toBeGreaterThan(0);
    expect(signedArea2([...RECT].reverse())).toBeLessThan(0);
    expect(signedArea2([
      [0, 0],
      [1, 1],
      [2, 2],
    ])).toBeCloseTo(0);
  });
});

describe("triangulatePolygon", () => {
  it("矩形（闭合写法）得到 2 个三角形", () => {
    const result = triangulatePolygon([
      [0, 0],
      [100, 0],
      [100, 60],
      [0, 60],
      [0, 0],
    ]);
    expect(result.vertexCount).toBe(4);
    expect(result.complete).toBe(true);
    expect(result.indices).toHaveLength((4 - 2) * 3);
  });

  it("顺时针输入会被归一，三角形数与逆时针一致", () => {
    const ccw = triangulatePolygon(RECT);
    const cw = triangulatePolygon([...RECT].reverse());
    expect(ccw.complete).toBe(true);
    expect(cw.complete).toBe(true);
    expect(cw.indices).toHaveLength(ccw.indices.length);
  });

  it("凹形 L 夹满 n-2 个三角形，且每个三角形都是正面积", () => {
    const result = triangulatePolygon(L_SHAPE);
    expect(result.complete).toBe(true);
    expect(result.indices).toHaveLength((6 - 2) * 3);
    for (let index = 0; index < result.indices.length; index += 3) {
      const area = triangleArea(L_SHAPE, [result.indices[index]!, result.indices[index + 1]!, result.indices[index + 2]!]);
      expect(area).toBeGreaterThan(0);
    }
    // 面积守恒：三角形面积之和等于多边形面积（60*60 - 30*30）。
    let total = 0;
    for (let index = 0; index < result.indices.length; index += 3) {
      total += triangleArea(L_SHAPE, [result.indices[index]!, result.indices[index + 1]!, result.indices[index + 2]!]);
    }
    expect(total).toBeCloseTo(60 * 60 - 30 * 30);
  });

  it("顶点超预算时不静默截断，返回 complete=false 让调用方降级", () => {
    const ring = circlePoints(40);
    const result = triangulatePolygon(ring, { maxVertices: 16 });
    expect(result.indices).toEqual([]);
    expect(result.complete).toBe(false);
    expect(result.vertexCount).toBe(40);
    // 默认预算足够放宽到实测最大环（真实产物里最长 65 顶点）。
    expect(triangulatePolygon(circlePoints(65)).complete).toBe(true);
    expect(MAX_TRIANGULATE_VERTICES).toBeGreaterThanOrEqual(65);
  });

  it("退化输入一律判为不完整：少于 3 点、共线、零面积", () => {
    expect(triangulatePolygon([])).toEqual({ indices: [], complete: false, vertexCount: 0 });
    expect(triangulatePolygon([
      [0, 0],
      [1, 1],
    ]).complete).toBe(false);
    expect(triangulatePolygon([
      [0, 0],
      [10, 0],
      [20, 0],
    ]).complete).toBe(false);
  });

  it("自交四边形不挂死：要么夹满 n-2 个三角形，要么如实标为不完整", () => {
    // 两个“领结”：前者有向面积恰好为 0，后者边与边相交但面积非 0。
    const cases: Array<Array<[number, number]>> = [
      [
        [0, 0],
        [40, 40],
        [40, 0],
        [0, 40],
      ],
      [
        [0, 0],
        [60, 0],
        [10, 50],
        [60, 20],
      ],
    ];
    for (const ring of cases) {
      const result = triangulatePolygon(ring);
      expect(result.indices.length % 3).toBe(0);
      const expected = (result.vertexCount - 2) * 3;
      if (result.complete) {
        expect(result.indices.length).toBe(expected);
      } else {
        expect(result.indices.length).toBeLessThan(expected);
      }
    }
  });
});

describe("polygonBounds", () => {
  it("空输入返回 null，其余给出轴对外接盒", () => {
    expect(polygonBounds([])).toBeNull();
    expect(polygonBounds([
      [5, -3],
      [1, 4],
      [9, 0],
    ])).toEqual({ minX: 1, minY: -3, maxX: 9, maxY: 4 });
  });
});
