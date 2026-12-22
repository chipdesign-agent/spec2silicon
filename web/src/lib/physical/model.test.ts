import { describe, expect, it } from "vitest";
import {
  bboxArea,
  bboxOfPoints,
  DEFAULT_DBU_IN_MICRONS,
  designBounds,
  describeUnits,
  emptyDesign,
  MAX_PHYSICAL_SHAPES,
  MAX_PHYSICAL_VERTICES,
  MAX_PHYSICAL_WARNINGS,
  MAX_SHAPES_PER_LAYER,
  mergeBBox,
  pushShape,
  summarizeLayers,
  warn,
  type PhysicalDesign,
  type PhysicalShape,
} from "./model";

/** 造一个最小可用形状：几何无关，只测预算与归并逻辑。 */
function shape(layer: string, points: number = 4, role: PhysicalShape["role"] = "wire"): PhysicalShape {
  const ring = Array.from({ length: points }, (_, index) => ({ x: index, y: 0 }));
  return {
    id: `${layer}-${points}-${role}`,
    layer,
    role,
    kind: points === 1 ? "path" : "polygon",
    points: ring.length > 0 ? ring : [{ x: 0, y: 0 }],
    width: 0,
    widthSource: "explicit",
    bbox: { minX: 0, minY: 0, maxX: points, maxY: points },
  };
}

describe("包围盒工具", () => {
  it("bboxOfPoints 空数组返回 null，单点退化成长 0 的盒", () => {
    expect(bboxOfPoints([])).toBeNull();
    expect(bboxOfPoints([{ x: 5, y: -5 }])).toEqual({ minX: 5, minY: -5, maxX: 5, maxY: -5 });
    expect(bboxOfPoints([
      { x: -3, y: 1 },
      { x: 7, y: -9 },
    ])).toEqual({ minX: -3, minY: -9, maxX: 7, maxY: 1 });
  });

  it("mergeBBox 不改动入参，null 侧直接取另一侧", () => {
    const a = { minX: 0, minY: 0, maxX: 10, maxY: 10 };
    const b = { minX: -5, minY: 20, maxX: 3, maxY: 21 };
    expect(mergeBBox(a, b)).toEqual({ minX: -5, minY: 0, maxX: 10, maxY: 21 });
    expect(a).toEqual({ minX: 0, minY: 0, maxX: 10, maxY: 10 });
    expect(mergeBBox(null, b)).toEqual(b);
    expect(mergeBBox(a, null)).toEqual(a);
    expect(mergeBBox(null, null)).toBeNull();
  });

  it("bboxArea：反转盒按 0 计，null 也返回 0", () => {
    expect(bboxArea({ minX: 0, minY: 0, maxX: 200, maxY: 100 })).toBe(20_000);
    expect(bboxArea({ minX: 200, minY: 100, maxX: 0, maxY: 0 })).toBe(0);
    expect(bboxArea(null)).toBe(0);
  });

  it("designBounds 以 die 为起点再并上所有形状", () => {
    const design = emptyDesign("def", "fifo");
    expect(designBounds(design)).toBeNull();
    design.die = { minX: 100, minY: 100, maxX: 200, maxY: 200 };
    design.shapes.push({
      ...shape("Metal2"),
      bbox: { minX: 0, minY: 50, maxX: 300, maxY: 150 },
    });
    expect(designBounds(design)).toEqual({ minX: 0, minY: 50, maxX: 300, maxY: 200 });
  });
});

describe("单位声明", () => {
  it("落在合理区间时照用声明值，不给备注", () => {
    // 本仓库真实产物 design.gds 的 UNITS 与 DEF 的 MICRONS 1000 都是 1e-3。
    const units = describeUnits(DEFAULT_DBU_IN_MICRONS, 1, "GDS UNITS");
    expect(units).toEqual({
      dbuInMicrons: 0.001,
      declaredDbuInMicrons: 0.001,
      plausible: true,
      note: null,
    });
  });

  it("声明值离谱时回落到 fallback 并把问题写进 note", () => {
    const units = describeUnits(1e6, DEFAULT_DBU_IN_MICRONS, "GDS UNITS");
    expect(units.plausible).toBe(false);
    expect(units.dbuInMicrons).toBe(DEFAULT_DBU_IN_MICRONS);
    // 声明原值仍保留，界面要能说明文件本身写了什么。
    expect(units.declaredDbuInMicrons).toBe(1e6);
    expect(units.note).toContain("GDS UNITS");
  });

  it("0 / NaN / 负数一律按不可读处理，declared 归零", () => {
    for (const declared of [0, -1, Number.NaN]) {
      const units = describeUnits(declared, DEFAULT_DBU_IN_MICRONS, "DEF UNITS");
      expect(units.plausible).toBe(false);
      expect(units.declaredDbuInMicrons).toBe(0);
      expect(units.note).toContain("unreadable");
    }
  });
});

describe("告警上限", () => {
  it("超过上限后不再累加内容，一个坏文件刷不出长列表", () => {
    const design = emptyDesign("gds", "fifo");
    for (let index = 0; index < MAX_PHYSICAL_WARNINGS * 3; index += 1) {
      warn(design, `noise ${index}`);
    }
    expect(design.warnings).toHaveLength(MAX_PHYSICAL_WARNINGS);
    expect(design.warnings[0]).toBe("noise 0");
  });
});

describe("pushShape 预算闸门", () => {
  it("正常录入时同步 stats 与顶点计数", () => {
    const design = emptyDesign("def", "fifo");
    expect(pushShape(design, shape("Metal2", 4))).toBe(true);
    expect(pushShape(design, shape("Metal2", 5))).toBe(true);
    expect(design.shapes).toHaveLength(2);
    expect(design.stats.shapes).toBe(2);
    expect(design.stats.vertices).toBe(9);
    expect(design.limits.shapesTruncated).toBe(false);
  });

  it("单层吃满预算后只拦这一层，并置截断标记", () => {
    const design = emptyDesign("def", "fifo");
    const fill = shape("Metal1", 1);
    let accepted = 0;
    for (let index = 0; index < MAX_SHAPES_PER_LAYER; index += 1) {
      if (pushShape(design, fill)) {
        accepted += 1;
      }
    }
    expect(accepted).toBe(MAX_SHAPES_PER_LAYER);
    expect(design.limits.shapesTruncated).toBe(false);
    expect(pushShape(design, fill)).toBe(false);
    expect(design.limits.shapesTruncated).toBe(true);
    // 换一层仍可继续录入：单层失控不该把整个设计封死。
    expect(pushShape(design, shape("Metal2", 1))).toBe(true);
    expect(design.shapes).toHaveLength(MAX_SHAPES_PER_LAYER + 1);
  });

  it("顶点预算耗尽时置 verticesTruncated，而不是 shapesTruncated", () => {
    const design = emptyDesign("def", "fifo");
    // 直接把已用顶点推到临界值，避免为了造边界生成几十万个点。
    design.stats.vertices = MAX_PHYSICAL_VERTICES - 1;
    expect(pushShape(design, shape("Metal2", 4))).toBe(false);
    expect(design.limits.verticesTruncated).toBe(true);
    expect(design.limits.shapesTruncated).toBe(false);
    expect(design.shapes).toHaveLength(0);
  });

  it("总量预算耗尽后置 shapesTruncated", () => {
    const design = emptyDesign("def", "fifo");
    // 三层轮转，先撞总量上限而不是单层上限。
    const pool = [shape("Metal1", 1), shape("Metal2", 1), shape("Metal3", 1)];
    let accepted = 0;
    for (let index = 0; index < MAX_PHYSICAL_SHAPES; index += 1) {
      if (pushShape(design, pool[index % 3]!)) {
        accepted += 1;
      }
    }
    expect(accepted).toBe(MAX_PHYSICAL_SHAPES);
    expect(design.shapes).toHaveLength(MAX_PHYSICAL_SHAPES);
    expect(pushShape(design, pool[0]!)).toBe(false);
    expect(design.limits.shapesTruncated).toBe(true);
  });
});

describe("summarizeLayers", () => {
  const design = (): PhysicalDesign => {
    const target = emptyDesign("def", "fifo");
    const pin: PhysicalShape = { ...shape("Metal2", 4, "pin"), gdsLayer: 10, gdsDatatype: 2, bbox: { minX: 0, minY: 0, maxX: 200, maxY: 200 } };
    const wire: PhysicalShape = { ...shape("Metal2", 3, "wire"), gdsLayer: 10, gdsDatatype: 0, bbox: { minX: 100, minY: 100, maxX: 400, maxY: 300 } };
    const via: PhysicalShape = { ...shape("Via1", 4, "via"), bbox: { minX: 50, minY: 50, maxX: 60, maxY: 60 } };
    target.shapes.push(pin, wire, via);
    return target;
  };

  it("按层归并形状数、顶点数与并集包围盒", () => {
    const layers = summarizeLayers(design());
    expect(layers).toHaveLength(2);
    const metal2 = layers.find((entry) => entry.name === "Metal2");
    expect(metal2?.shapes).toBe(2);
    expect(metal2?.vertices).toBe(7);
    expect(metal2?.bbox).toEqual({ minX: 0, minY: 0, maxX: 400, maxY: 300 });
    expect(metal2?.roles).toEqual({ pin: 1, wire: 1 });
  });

  it("层角色取注册表的规范值，而不是首个形状的角色", () => {
    // 实测 DEF 的 Metal2 = 5618 走线 + 22 引脚：只看首个形状会把整层标成 pin。
    const layers = summarizeLayers(design(), (name) => (name === "Metal2" ? "wire" : "via"));
    expect(layers.find((entry) => entry.name === "Metal2")?.role).toBe("wire");
    expect(layers.find((entry) => entry.name === "Via1")?.role).toBe("via");
  });

  it("不传 roleFor 时退回首个形状的角色", () => {
    expect(summarizeLayers(design()).find((entry) => entry.name === "Metal2")?.role).toBe("pin");
  });

  it("gdsLayer 取第一个带原始层号的形状", () => {
    const via = summarizeLayers(design()).find((entry) => entry.name === "Via1");
    expect(via?.gdsLayer).toBeNull();
    expect(via?.gdsDatatype).toBeNull();
    expect(summarizeLayers(design()).find((entry) => entry.name === "Metal2")?.gdsLayer).toBe(10);
  });
});

describe("emptyDesign", () => {
  it("初始计数全为 0、上限标记全未触发", () => {
    const design = emptyDesign("merged", "fifo");
    expect(design.source).toBe("merged");
    expect(design.designName).toBe("fifo");
    expect(design.units.dbuInMicrons).toBe(DEFAULT_DBU_IN_MICRONS);
    expect(design.die).toBeNull();
    expect(design.layers).toEqual([]);
    expect(Object.values(design.stats).every((value) => value === 0)).toBe(true);
    expect(design.limits).toEqual({
      shapesTruncated: false,
      verticesTruncated: false,
      instancesTruncated: false,
      unknownRecords: 0,
      skippedSections: 0,
      skippedArrays: 0,
    });
    expect(design.warnings).toEqual([]);
  });
});
