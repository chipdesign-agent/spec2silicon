import { describe, expect, it } from "vitest";
import {
  SceneBuilder,
  boxFromRect,
  boxSize,
  expandBox,
  flipBoxY,
  isBoxEmpty,
  unionBox,
  emptyBox3,
} from "./scene";

const RED = [1, 0, 0, 1] as const;
const BLUE = [0, 0, 1, 1] as const;

/** 取某个世界轴上的全部顶点分量，便于断言挤出/翻转后的跨度。 */
function channel(
  batch: { positions: Float32Array } | undefined,
  axis: 0 | 1 | 2,
): number[] {
  if (batch === undefined) {
    return [];
  }
  const out: number[] = [];
  for (let index = axis; index < batch.positions.length; index += 3) {
    out.push(batch.positions[index] ?? Number.NaN);
  }
  return out;
}

describe("Box3 工具", () => {
  it("空盒判定与负宽高矩形", () => {
    expect(isBoxEmpty(emptyBox3())).toBe(true);
    const box = boxFromRect(10, 10, -20, -30);
    expect(box).toMatchObject({ minX: -10, maxX: 10, minY: -20, maxY: 10 });
    expect(boxSize(box)).toEqual({ width: 20, height: 30, depth: 0 });
  });

  it("expandBox / unionBox 只扩大不缩小", () => {
    const target = boxFromRect(0, 0, 10, 10);
    expandBox(target, boxFromRect(5, -5, 4, 4));
    expect(target.minY).toBe(-5);
    const union = unionBox(boxFromRect(0, 0, 1, 1), boxFromRect(9, 9, 1, 1));
    expect(union).toMatchObject({ minX: 0, maxX: 10, minY: 0, maxY: 10 });
  });

  it("flipBoxY 交换 min/max 并取负，空盒仍然为空", () => {
    const flipped = flipBoxY(boxFromRect(0, 2, 4, 6));
    expect(flipped.minY).toBe(-8);
    expect(flipped.maxY).toBe(-2);
    expect(isBoxEmpty(flipBoxY(emptyBox3()))).toBe(true);
  });
});

describe("SceneBuilder", () => {
  it("长方体产生 24 顶点 / 12 三角，并按地面坐标录入", () => {
    const builder = new SceneBuilder();
    builder.addBox(0, 0, 10, 20, 0, 5, RED, "block-body", { pickId: "b:1", detail: "u1" });
    const scene = builder.finish();
    const batch = scene.solids.find((entry) => entry.role === "block-body");
    expect(batch?.vertexCount).toBe(24);
    expect(batch?.indices.length).toBe(36);
    expect(batch?.normals.length).toBe(batch?.positions.length);
    // 颜色按 RGBA 逐顶点展开：24 顶点 = 96 个分量。
    expect(batch?.colors.length).toBe(96);
    // finish 统一把地面 Y 翻成世界 Y：盒体从 y∈[0,20] 变成 y∈[-20,0]。
    const ys = channel(batch, 1);
    expect(ys).toHaveLength(24);
    expect(Math.min(...ys)).toBeCloseTo(-20);
    expect(Math.max(...ys)).toBeCloseTo(0);
    // 翻转只作用在 Y 轴：X（宽 10）与 Z（高 5）的跨度保持不变。
    expect(Math.max(...channel(batch, 0)) - Math.min(...channel(batch, 0))).toBeCloseTo(10);
    expect(Math.max(...channel(batch, 2)) - Math.min(...channel(batch, 2))).toBeCloseTo(5);
    expect(scene.pickables[0]).toMatchObject({ id: "b:1", role: "block-body", detail: "u1" });
    const pick = scene.pickables[0]?.bounds;
    expect(pick?.minX).toBeCloseTo(0);
    expect(pick?.maxX).toBeCloseTo(10);
    expect(pick?.minY).toBeCloseTo(-20);
    expect(pick?.maxY).toBeCloseTo(0);
    expect(pick?.minZ).toBe(0);
    expect(pick?.maxZ).toBe(5);
  });

  it("顶面用 topColor，其余面用主体色", () => {
    const builder = new SceneBuilder();
    builder.addBox(0, 0, 10, 10, 0, 4, RED, "block-body", { topColor: BLUE });
    const batch = builder.finish().solids[0];
    const colors = batch?.colors;
    expect(colors).toBeDefined();
    const hasBlue = [0, 4, 8].some((offset) => (colors?.[offset + 2] ?? 0) === 1);
    const hasRed = [0, 4, 8].some((offset) => (colors?.[offset] ?? 0) === 1);
    // 24 个顶点分 6 面，顶面是前 4 个；这里只断言两种颜色都出现了。
    const seen = new Set<string>();
    for (let index = 0; index < 24; index += 1) {
      seen.add(`${colors?.[index * 4]},${colors?.[index * 4 + 2]}`);
    }
    expect(hasBlue || seen.has("0,1")).toBe(true);
    expect(hasRed || seen.has("1,0")).toBe(true);
  });

  it("ribbon 沿折线铺带并登记拾取盒", () => {
    const builder = new SceneBuilder();
    builder.addRibbon([[0, 0], [100, 0], [100, 50]], 6, 40, 44, BLUE, "wire", { pickId: "n:9" });
    const scene = builder.finish();
    const batch = scene.solids.find((entry) => entry.role === "wire");
    // 两段 → 两个四棱柱，每段 4 顶面 + 4 底面 + 4*4 侧面 = 24 顶点。
    expect(batch?.vertexCount).toBe(48);
    expect(Math.min(...channel(batch, 2))).toBeCloseTo(40);
    expect(Math.max(...channel(batch, 2))).toBeCloseTo(44);
    const pick = scene.pickables.find((entry) => entry.id === "n:9");
    // 拾取盒是两段矩形盒的并集：横向段在 y 方向外扩 ±3，纵向段在 x 方向外扩到 103。
    expect(pick?.bounds.minX).toBe(0);
    expect(pick?.bounds.maxX).toBeCloseTo(103);
    expect(pick?.bounds.minY).toBeCloseTo(-50);
    expect(pick?.bounds.maxY).toBeCloseTo(3);
  });

  it("退化输入被忽略：少于两点、零宽度、零半径", () => {
    const builder = new SceneBuilder();
    builder.addRibbon([[0, 0]], 6, 0, 1, RED, "wire");
    builder.addRibbon([[0, 0], [10, 0]], 0, 0, 1, RED, "wire");
    builder.addCylinder(0, 0, 0, 0, 1, RED, "via");
    builder.addQuadPrism([[0, 0], [1, 1]], 0, 1, RED, "layer");
    const scene = builder.finish();
    expect(scene.solids).toEqual([]);
    expect(isBoxEmpty(scene.bounds) || scene.bounds.maxX === 0).toBe(true);
  });

  it("圆柱至少 6 段，顶盖是扇形", () => {
    const builder = new SceneBuilder();
    builder.addCylinder(10, 10, 4, 0, 6, RED, "via", 3);
    const batch = builder.finish().solids.find((entry) => entry.role === "via");
    // count 被夹到 6：1 中心 + 6 环 + 6*4 侧 = 31 顶点。
    expect(batch?.vertexCount).toBe(31);
    expect(batch?.indices.length).toBe(6 * 3 + 6 * 6);
  });

  it("线段进 line 批并累计 segment 数", () => {
    const builder = new SceneBuilder();
    builder.addSegment([0, 0, -4], [100, 0, -4], RED, "grid");
    builder.addSegment([0, 0, -4], [0, 100, -4], RED, "grid");
    const scene = builder.finish();
    expect(scene.lines).toHaveLength(1);
    expect(scene.lines[0]?.role).toBe("grid");
    expect(scene.stats.segments).toBe(2);
    // 第一段在 y=0 地面，翻转后仍是 0；第二段终点地面 y=100 → 世界 y=-100。
    expect(scene.lines[0]?.positions[1]).toBeCloseTo(0);
    expect(scene.lines[0]?.positions[4]).toBeCloseTo(0);
    expect(scene.lines[0]?.positions[7]).toBeCloseTo(0);
    expect(scene.lines[0]?.positions[10]).toBeCloseTo(-100);
    expect(scene.lines[0]?.positions[2]).toBe(-4);
  });

  it("标签超出上限时如实计入 droppedLabels", () => {
    const builder = new SceneBuilder({ maxLabels: 3 });
    for (let index = 0; index < 5; index += 1) {
      builder.addLabel({
        x: index,
        y: index,
        z: 0,
        text: `t${index}`,
        sizePx: 12,
        color: RED,
        align: "left",
        priority: index,
      });
    }
    const scene = builder.finish();
    expect(scene.labels).toHaveLength(3);
    expect(scene.stats.droppedLabels).toBe(2);
    expect(scene.stats.labels).toBe(3);
  });

  it("批按 role 顺序排列，highlight 最后画", () => {
    const builder = new SceneBuilder();
    builder.addBox(0, 0, 10, 10, 0, 1, RED, "highlight");
    builder.addBox(0, 0, 10, 10, 0, 1, RED, "block-body");
    builder.addBox(0, 0, 10, 10, 0, 1, RED, "grid");
    const roles = builder.finish().solids.map((entry) => entry.role);
    expect(roles).toEqual(["grid", "block-body", "highlight"]);
  });

  it("关闭 32 位索引时批仍可用（切块或 16 位索引）", () => {
    const builder = new SceneBuilder({ uint32Indices: false });
    for (let index = 0; index < 300; index += 1) {
      builder.addBox(index * 12, 0, 10, 10, 0, 4, RED, "block-body");
    }
    const scene = builder.finish();
    let batches = 0;
    for (const batch of scene.solids) {
      batches += 1;
      expect(batch.indices).toBeInstanceOf(Uint16Array);
      expect(batch.vertexCount).toBeLessThanOrEqual(65536);
    }
    // 300 块 * 24 顶点 = 7200 顶点，单批即可装下。
    expect(batches).toBe(1);
    expect(scene.stats.triangles).toBe(300 * 12);
  });

  it("场景包围盒覆盖所有几何与拾取盒", () => {
    const builder = new SceneBuilder();
    builder.addBox(0, 0, 10, 10, 0, 5, RED, "block-body");
    builder.addPickable({ id: "x", role: "layer", bounds: boxFromRect(200, 200, 10, 10, 1, 2) });
    const bounds = builder.finish().bounds;
    expect(bounds.minX).toBe(0);
    expect(bounds.maxX).toBe(210);
    expect(bounds.minZ).toBe(0);
    expect(bounds.maxZ).toBe(5);
  });
});
