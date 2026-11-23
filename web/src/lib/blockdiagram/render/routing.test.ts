import { describe, expect, it } from "vitest";
import {
  distanceToPolyline,
  distanceToSegment,
  junctionPoints,
  orthogonalRoute,
  routeAll,
  routeMidX,
  segmentsOf,
} from "./routing";

function expectOrthogonal(points: Array<{ x: number; y: number }>): void {
  for (const segment of segmentsOf(points)) {
    const horizontal = Math.abs(segment.from.y - segment.to.y) < 0.5;
    const vertical = Math.abs(segment.from.x - segment.to.x) < 0.5;
    expect(horizontal || vertical).toBe(true);
  }
}

describe("orthogonalRoute", () => {
  it("同一水平线只有一段", () => {
    const points = orthogonalRoute({ x: 0, y: 10 }, { x: 80, y: 10 });
    expect(points).toHaveLength(2);
  });

  it("普通情形是三段式 H-V-H", () => {
    const points = orthogonalRoute({ x: 0, y: 0 }, { x: 100, y: 50 }, { gap: 24 });
    expect(points).toHaveLength(4);
    expect(points[1]).toEqual({ x: 50, y: 0 });
    expect(points[2]).toEqual({ x: 50, y: 50 });
    expectOrthogonal(points);
  });

  it("反向或水平距离太近时向右绕行 gap", () => {
    const backward = orthogonalRoute({ x: 200, y: 0 }, { x: 50, y: 50 }, { gap: 24 });
    expect(backward[1]?.x).toBe(224);
    expectOrthogonal(backward);
    const close = orthogonalRoute({ x: 0, y: 0 }, { x: 10, y: 50 }, { gap: 24 });
    expect(close[1]?.x).toBe(34);
  });

  it("offset 只平移竖直段，端点与正交性不变", () => {
    const from = { x: 0, y: 0 };
    const to = { x: 100, y: 50 };
    const points = orthogonalRoute(from, to, { gap: 24, offset: 14 });
    expect(points[0]).toEqual(from);
    expect(points[points.length - 1]).toEqual(to);
    expect(points[1]).toEqual({ x: 64, y: 0 });
    expect(points[2]).toEqual({ x: 64, y: 50 });
    expectOrthogonal(points);
  });

  it("routeMidX 与 orthogonalRoute 使用同一套竖直段规则", () => {
    expect(routeMidX({ x: 0, y: 0 }, { x: 100, y: 50 }, 24)).toBe(50);
    expect(routeMidX({ x: 0, y: 0 }, { x: 10, y: 50 }, 24)).toBe(34);
    expect(routeMidX({ x: 200, y: 0 }, { x: 50, y: 50 }, 24)).toBe(224);
  });
});

describe("segmentsOf", () => {
  it("跳过零长度段并标注方向", () => {
    const segments = segmentsOf([
      { x: 0, y: 0 },
      { x: 0, y: 0 },
      { x: 40, y: 0 },
      { x: 40, y: 30 },
    ]);
    expect(segments).toHaveLength(2);
    expect(segments[0]?.horizontal).toBe(true);
    expect(segments[1]?.horizontal).toBe(false);
  });
});

describe("junctionPoints", () => {
  it("三条及以上线在同一端点汇合时画实心节点", () => {
    const junctions = junctionPoints([
      [{ x: 0, y: 50 }, { x: 50, y: 50 }],
      [{ x: 50, y: 50 }, { x: 100, y: 50 }],
      [{ x: 50, y: 50 }, { x: 50, y: 100 }],
    ]);
    expect(junctions).toEqual([{ x: 50, y: 50 }]);
  });

  it("两条线在同一端点汇合（一根引脚）不画点", () => {
    const junctions = junctionPoints([
      [{ x: 0, y: 0 }, { x: 50, y: 50 }],
      [{ x: 50, y: 50 }, { x: 100, y: 0 }],
    ]);
    expect(junctions).toEqual([]);
  });

  it("两条线只交叉不连接时不画节点", () => {
    const junctions = junctionPoints([
      [{ x: 0, y: 50 }, { x: 100, y: 50 }],
      [{ x: 50, y: 0 }, { x: 50, y: 100 }],
    ]);
    expect(junctions).toEqual([]);
  });

  it("一条线结束在另一条线中间但没有共享端口，不画点", () => {
    const junctions = junctionPoints([
      [{ x: 0, y: 50 }, { x: 50, y: 50 }, { x: 80, y: 50 }],
      [{ x: 50, y: 0 }, { x: 50, y: 100 }],
      [{ x: 80, y: 50 }, { x: 120, y: 90 }],
    ]);
    expect(junctions).toEqual([]);
  });

  it("同一坐标只画一次，并按 y 再按 x 排序", () => {
    const junctions = junctionPoints([
      [{ x: 0, y: 100 }, { x: 50, y: 100 }],
      [{ x: 50, y: 100 }, { x: 90, y: 100 }],
      [{ x: 50, y: 100 }, { x: 50, y: 150 }],
      [{ x: 100, y: 100 }, { x: 150, y: 100 }],
      [{ x: 150, y: 100 }, { x: 180, y: 100 }],
      [{ x: 150, y: 100 }, { x: 150, y: 160 }],
    ]);
    expect(junctions).toEqual([{ x: 50, y: 100 }, { x: 150, y: 100 }]);
  });

  it("单条线自己的拐角不算交汇", () => {
    const junctions = junctionPoints([
      [{ x: 0, y: 0 }, { x: 50, y: 0 }, { x: 50, y: 50 }, { x: 100, y: 50 }],
    ]);
    expect(junctions).toEqual([]);
  });
});

describe("routeAll", () => {
  it("一次算完所有线，结果只含正交折线", () => {
    const routes = routeAll({
      endpoints: {
        n1: { from: { x: 0, y: 0 }, to: { x: 100, y: 40 } },
        n2: { from: { x: 0, y: 100 }, to: { x: 0, y: 200 } },
      },
      gap: 20,
    });
    expect(Object.keys(routes)).toEqual(["n1", "n2"]);
    expect(routes["n1"]).toHaveLength(4);
    expect(routes["n2"]).toHaveLength(2);
    expectOrthogonal(routes["n1"] ?? []);
  });
});

describe("距离函数", () => {
  it("点在线段上距离为 0，在线外按垂距计算", () => {
    expect(distanceToSegment({ x: 5, y: 0 }, { x: 0, y: 0 }, { x: 10, y: 0 })).toBeCloseTo(0, 5);
    expect(distanceToSegment({ x: 5, y: 3 }, { x: 0, y: 0 }, { x: 10, y: 0 })).toBeCloseTo(3, 5);
    expect(distanceToSegment({ x: -4, y: 3 }, { x: 0, y: 0 }, { x: 10, y: 0 })).toBeCloseTo(5, 5);
  });

  it("折线取所有段的最小距离", () => {
    const points = [
      { x: 0, y: 0 },
      { x: 50, y: 0 },
      { x: 50, y: 50 },
    ];
    expect(distanceToPolyline({ x: 50, y: 25 }, points)).toBeCloseTo(0, 5);
    expect(distanceToPolyline({ x: 40, y: 40 }, points)).toBeCloseTo(10, 5);
  });
});
