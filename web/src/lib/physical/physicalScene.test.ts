import { describe, expect, it } from "vitest";
import { parseCssColor, type RgbaColor } from "../blockdiagram/render/color";
import type { LineRole, Scene3D } from "../gl/scene";
import { LayerRegistry } from "./layers";
import { BoxInstances } from "./boxInstances";
import { expandDetail, instanceCeiling } from "./detailBudget";
import { bboxOfPoints, emptyDesign, summarizeLayers, type PhysicalDesign, type PhysicalShape } from "./model";
import {
  autoZScale,
  buildPhysicalScene,
  describePhysicalShape,
  designExtent,
  layerDefinitionFor,
  LAYER_GAP,
  physicalGroundY,
  physicalLayerEntries,
  physicalShapePickId,
  SHAPE_HEIGHT,
  shapeIdFromPickId,
} from "./physicalScene";

type ShapeInit = Omit<PhysicalShape, "id" | "bbox" | "width" | "widthSource"> &
  Partial<Pick<PhysicalShape, "width" | "widthSource">>;

function mk(id: string, init: ShapeInit): PhysicalShape {
  const bbox = bboxOfPoints(init.points) ?? { minX: 0, minY: 0, maxX: 0, maxY: 0 };
  return { width: 0, widthSource: "explicit", ...init, id, bbox };
}

it("全景聚合同层微小图元，放大恢复几何，性能模式沿用原筛选", () => {
  const design = emptyDesign("def", "dense");
  for (let i = 0; i < 100; i++) design.shapes.push(mk(String(i), {
    layer: "Metal1", role: "wire", kind: "polygon", points: rect(i*2, 0, i*2+1, 1),
  }));
  const view = (profile: "full" | "performance", pixelScale: number) =>
    buildPhysicalScene(design, { display: {profile}, pixelScale }).stats;
  expect(view("performance", 0.2).drawn).toBe(32);
  expect(view("full", 0.2).drawn).toBe(100);
  expect(view("full", 0.001)).toMatchObject({ drawn: 32, aggregated: 68, overviewSegments: 1 });
  expect(view("full", 2).skippedShapes).toBe(0);
});

it("走线模式隐藏普通单元但保留选中目标", () => {
  const design = emptyDesign("def", "routes");
  design.shapes.push(mk("cell", {layer: "Metal1", role: "instance", kind: "polygon", points: rect(0,0,5,5)}));
  const display = {profile: "routing" as const};
  expect(buildPhysicalScene(design, {display}).stats.drawn).toBe(0);
  expect(buildPhysicalScene(design, {display, selectedShapeIds: new Set(["cell"])}).stats.drawn).toBe(1);
});

const rect = (minX: number, minY: number, maxX: number, maxY: number) => [
  { x: minX, y: minY },
  { x: maxX, y: minY },
  { x: maxX, y: maxY },
  { x: minX, y: maxY },
];

/**
 * 一份与真实产物同构的最小设计：die + Metal1/Via1/Metal2 三层 + 引脚 + 文本标注。
 * 堆叠高度取内置表（DIEAREA 0、Metal1 3、Via1 4、Metal2 5、NAME 16），
 * 断言一律用 `zScale: 1`，好让 z 数值可以直接对表核算。
 */
function fixture(): PhysicalDesign {
  const design = emptyDesign("def", "fifo");
  design.die = { minX: 0, minY: 0, maxX: 20000, maxY: 20000 };
  design.shapes.push(
    mk("die", { layer: "DIEAREA", role: "die-area", kind: "polygon", points: rect(0, 0, 20000, 20000) }),
    mk("m1", {
      layer: "Metal1",
      role: "wire",
      kind: "path",
      width: 180,
      widthSource: "rule",
      net: "clk",
      points: [
        { x: 1000, y: 1000 },
        { x: 5000, y: 1000 },
      ],
    }),
    mk("v1", { layer: "Via1", role: "via", kind: "polygon", net: "clk", points: rect(2900, 900, 3100, 1100) }),
    mk("m2", {
      layer: "Metal2",
      role: "wire",
      kind: "path",
      width: 200,
      widthSource: "explicit",
      net: "clk",
      points: [
        { x: 1000, y: 1000 },
        { x: 3000, y: 1000 },
        { x: 3000, y: 9000 },
      ],
    }),
    mk("pin", { layer: "Metal2", role: "pin", kind: "polygon", net: "clk", points: rect(900, 9900, 1100, 10100) }),
    mk("lbl", { layer: "NAME", role: "text", kind: "text", points: [{ x: 400, y: 400 }], label: "u0" }),
  );
  design.rows = [
    { name: "ROW_0", site: "CoreSite", x: 0, y: 7560, orientation: "N", countX: 3, countY: 1, stepX: 480, stepY: 0 },
    { name: "ROW_1", site: "CoreSite", x: 0, y: 100, orientation: "N", countX: 2, countY: 3, stepX: 100, stepY: 100 },
    // 真实 DEF 的 GCELLGRID 之外还有 stepX=0 的写法：没有横向跨度就没有基线。
    { name: "ROW_2", site: "CoreSite", x: 0, y: 200, orientation: "N", countX: 4, countY: 1, stepX: 0, stepY: 0 },
  ];
  design.ports = [
    { name: "clk", net: "clk", direction: "INPUT", use: "SIGNAL", layer: "Metal2", shapes: [design.shapes[4]!] },
    // 没有形状可锚的端口不硬标位置。
    { name: "rst", net: "rst", direction: "INPUT", layer: "Metal1", shapes: [] },
  ];
  design.layers = summarizeLayers(design);
  return design;
}

const pickOf = (scene: Scene3D, shapeId: string) =>
  scene.pickables.find((entry) => entry.id === physicalShapePickId(shapeId));

const segmentsOf = (scene: Scene3D, role: LineRole): number => {
  const batch = scene.lines.find((entry) => entry.role === role);
  return batch === undefined ? 0 : batch.positions.length / 6;
};

/** 颜色存的是 Float32Array，比较只能按接近而不是全等。 */
const expectColor = (values: Float32Array, offset: number, expected: RgbaColor): void => {
  for (let index = 0; index < 4; index += 1) {
    expect(values[offset + index]).toBeCloseTo(expected[index]!, 6);
  }
};

describe("拾取 id 与坐标约定", () => {
  it("pickId 带形状前缀，非该前缀返回 null 让调用方继续试", () => {
    expect(physicalShapePickId("polygon-7")).toBe("s:polygon-7");
    expect(shapeIdFromPickId("s:polygon-7")).toBe("polygon-7");
    expect(shapeIdFromPickId("net:clk")).toBeNull();
    expect(shapeIdFromPickId("")).toBeNull();
  });

  it("physicalGroundY 取负：物理 y 朝上换算成构建器要的文档 y 朝下", () => {
    expect(physicalGroundY(1234)).toBe(-1234);
    expect(physicalGroundY(-1)).toBe(1);
    // 取负得 -0：参与坐标/变换运算与 0 等价，不值得为它多一个分支。
    expect(physicalGroundY(0)).toBeCloseTo(0);
  });

  it("有原始层号时按 layer/datatype 查表，datatype 缺省按 0", () => {
    const registry = new LayerRegistry();
    // 同为 Metal1，8/0 是信号层、8/22 是填充层：只看层名会把填充当走线画。
    expect(layerDefinitionFor(registry, mk("a", { layer: "Metal1", role: "fill", kind: "polygon", points: rect(0, 0, 1, 1), gdsLayer: 8, gdsDatatype: 22 })).role).toBe("fill");
    expect(layerDefinitionFor(registry, mk("b", { layer: "Metal1", role: "wire", kind: "polygon", points: rect(0, 0, 1, 1), gdsLayer: 8 })).gdsDatatype).toBe(0);
    expect(layerDefinitionFor(registry, mk("c", { layer: "Metal2", role: "wire", kind: "polygon", points: rect(0, 0, 1, 1) })).level).toBe(5);
  });
});

describe("尺寸与 z 缩放", () => {
  it("designExtent 取 die 与各层包围盒的最大边长", () => {
    const design = fixture();
    expect(designExtent(design)).toBe(20000);
    design.shapes.push(mk("far", { layer: "Metal3", role: "wire", kind: "polygon", points: rect(0, 0, 90000, 1000) }));
    design.layers = summarizeLayers(design);
    expect(designExtent(design)).toBe(90000);
  });

  it("没有 die 也没有层时尺寸为 0，z 缩放退回 1 而不是 NaN", () => {
    const empty = emptyDesign("def", "fifo");
    expect(designExtent(empty)).toBe(0);
    expect(autoZScale(designExtent(empty))).toBe(1);
  });

  it("autoZScale 以 200000 dbu 为 1.0，并在 0.25/4 处夹紧", () => {
    expect(autoZScale(200_000)).toBe(1);
    expect(autoZScale(1_000_000)).toBe(4);
    expect(autoZScale(10_000)).toBe(0.25);
    for (const bad of [0, -5, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(autoZScale(bad)).toBe(1);
    }
  });
});

describe("describePhysicalShape 拾取详情", () => {
  it("只拼真实存在的字段，线宽带上来源", () => {
    expect(describePhysicalShape(mk("a", { layer: "Metal1", role: "wire", kind: "polygon", points: rect(0, 0, 10, 10) }))).toBe("Metal1");
    expect(
      describePhysicalShape(mk("b", { layer: "Metal2", role: "wire", kind: "path", width: 200, widthSource: "rule", net: "clk", points: [{ x: 0, y: 0 }, { x: 1, y: 0 }] })),
    ).toBe("Metal2 · net clk · width 200 dbu (rule)");
    expect(
      describePhysicalShape(
        mk("c", { layer: "Metal1", role: "wire", kind: "polygon", width: 180, points: rect(0, 0, 10, 10), instance: "INV#3", cell: "INV" }),
      ),
    ).toBe("Metal1 · instance INV#3 · cell INV · 180 dbu across");
    // 空串字段等于没有，不能留下 "· ·" 这种断档。
    expect(describePhysicalShape(mk("d", { layer: "Via1", role: "via", kind: "polygon", net: "", points: rect(0, 0, 1, 1) }))).toBe("Via1");
  });
});

describe("buildPhysicalScene 堆叠", () => {
  const design = fixture();
  const { scene, stats } = buildPhysicalScene(design, { zScale: 1 });

  it("默认隐藏 die 与文本层，只把信号层挤成实体", () => {
    expect(stats.shapes).toBe(design.shapes.length);
    expect(stats.drawn).toBe(4);
    expect(stats.layers).toBe(3);
    // NAME 层默认不可见 → 它自带的 TEXT 标注也不出，只剩端口名。
    expect(stats.labels).toBe(1);
    expect(pickOf(scene, "die")).toBeUndefined();
    expect(scene.pickables.map((entry) => entry.id)).toEqual(["s:m1", "s:v1", "s:m2", "s:pin"]);
  });

  it("z 按层序单调抬升，层间留空气隙", () => {
    const m1 = pickOf(scene, "m1")!;
    const v1 = pickOf(scene, "v1")!;
    const m2 = pickOf(scene, "m2")!;
    expect([m1.bounds.minZ, m1.bounds.maxZ]).toEqual([3 * LAYER_GAP, 3 * LAYER_GAP + SHAPE_HEIGHT]);
    expect(v1.bounds.minZ).toBe(4 * LAYER_GAP);
    expect(m2.bounds.minZ).toBe(5 * LAYER_GAP);
    expect(m2.bounds.minZ).toBeGreaterThan(m1.bounds.maxZ);
    // pin 比走线高一档，首屏才看得见管脚金属。
    expect(pickOf(scene, "pin")!.bounds.maxZ).toBeGreaterThan(m2.bounds.maxZ);
  });

  it("世界 y 与物理 y 同号：版图不会上下镜像", () => {
    const m1 = pickOf(scene, "m1")!;
    // 中心线在 y=1000、宽 180 → 实体覆盖 910..1090。
    expect([m1.bounds.minY, m1.bounds.maxY]).toEqual([910, 1090]);
    const v1 = pickOf(scene, "v1")!;
    expect([v1.bounds.minY, v1.bounds.maxY]).toEqual([900, 1100]);
  });

  it("实体批次按角色分开，拾取盒与几何同源", () => {
    expect([...new Set(scene.solids.map((batch) => batch.role))].sort()).toEqual(["pin", "via", "wire"]);
    expect(scene.stats.pickables).toBe(4);
    const v1 = pickOf(scene, "v1")!;
    expect(v1.role).toBe("via");
    expect(v1.detail).toBe("Via1 · net clk");
  });

  it("文本形状只出标注不出实体，标注用文档坐标", () => {
    const { scene, stats } = buildPhysicalScene(design, { zScale: 1, visibleLayers: new Set(["NAME"]) });
    const label = scene.labels.find((entry) => entry.text === "u0")!;
    expect(label).toMatchObject({ x: 400, y: -400, priority: 3, sizePx: 12 });
    expect(label.z).toBe(17 * LAYER_GAP);
    expect(stats.labels).toBe(1);
    // NAME 层默认隐藏，这里显式开它才拿得到文本标注；文本形状本身永不出实体。
    expect(pickOf(scene, "lbl")).toBeUndefined();
    expect(scene.labels.some((entry) => entry.text === "clk")).toBe(false);
  });

  it("端口名标注优先级最高，锚在引脚矩形中心", () => {
    const port = scene.labels.find((entry) => entry.text === "clk")!;
    expect(port).toMatchObject({ x: 1000, y: -10000, priority: 0 });
    expect(port.z).toBeCloseTo(6.4 * LAYER_GAP, 6);
    expect(scene.labels.some((entry) => entry.text === "rst")).toBe(false);
  });

  it("die 边界始终画线，即使 DIEAREA 层实体不可见", () => {
    expect(segmentsOf(scene, "outline")).toBe(4);
    const batch = scene.lines.find((entry) => entry.role === "outline")!;
    // 贴地：略低于 0，避免与 die 层实体 z-fighting。
    expect(batch.positions[2]).toBeCloseTo(-LAYER_GAP * 0.15, 6);
  });

  it("行基线只画线不编行高，stepX=0 的行没有基线", () => {
    expect(segmentsOf(scene, "grid")).toBe(4); // ROW_0 一条 + ROW_1 三条 + ROW_2 零条
    const grid = scene.lines.find((entry) => entry.role === "grid")!;
    expect(grid.positions[2]).toBeCloseTo(-LAYER_GAP * 0.4, 6);
  });

  it("showPlacementRows/showPortLabels 关掉后对应批次消失", () => {
    const quiet = buildPhysicalScene(design, {
      zScale: 1,
      visibleLayers: new Set(["NAME"]),
      showPlacementRows: false,
      showPortLabels: false,
    });
    expect(segmentsOf(quiet.scene, "grid")).toBe(0);
    expect(quiet.stats.labels).toBe(1);
    expect(quiet.scene.labels.map((entry) => entry.text)).toEqual(["u0"]);
  });
});

describe("buildPhysicalScene 可见性与预算", () => {
  const design = fixture();

  it("visibleLayers 只画集合内的层，计数跟着变", () => {
    const { scene, stats } = buildPhysicalScene(design, { zScale: 1, visibleLayers: new Set(["DIEAREA", "Metal2"]) });
    expect(stats.drawn).toBe(3); // die + Metal2 走线 + Metal2 引脚
    expect(stats.layers).toBe(2);
    expect(scene.pickables.map((entry) => entry.id)).toEqual(["s:die", "s:m2", "s:pin"]);
  });

  it("空集合等于什么都不画，但仍保留 die 轮廓", () => {
    const { scene, stats } = buildPhysicalScene(design, { zScale: 1, visibleLayers: new Set<string>() });
    expect(stats.drawn).toBe(0);
    expect(stats.layers).toBe(0);
    expect(scene.solids).toEqual([]);
    expect(segmentsOf(scene, "outline")).toBe(4);
  });

  it("超出 maxShapes 的形状计入 skippedShapes，不静默丢", () => {
    const { stats } = buildPhysicalScene(design, { zScale: 1, maxShapes: 2 });
    expect(stats.drawn).toBe(2);
    expect(stats.skippedShapes).toBe(2);
    expect(stats.shapes).toBe(6);
  });

  it("maxLabels 截断标注时如实报被丢的数量", () => {
    const { scene, stats } = buildPhysicalScene(design, {
      zScale: 1,
      visibleLayers: new Set(["NAME", "Metal2"]),
      maxLabels: 1,
    });
    expect(stats.labels).toBe(2);
    expect(scene.labels).toHaveLength(1);
    expect(scene.stats.droppedLabels).toBe(1);
  });
});

describe("buildPhysicalScene 降级与高亮", () => {
  it("宽度为 0 的折线退回中心线并计数", () => {
    const design = emptyDesign("def", "fifo");
    design.shapes.push(mk("thin", { layer: "Metal2", role: "wire", kind: "path", width: 0, points: [{ x: 0, y: 0 }, { x: 500, y: 0 }, { x: 500, y: 500 }] }));
    const { scene, stats } = buildPhysicalScene(design, { zScale: 1 });
    expect(stats.centerLines).toBe(1);
    expect(stats.drawn).toBe(1);
    expect(scene.solids).toEqual([]);
    expect(segmentsOf(scene, "net")).toBe(2);
    // 中心线没有实体拾取盒：不能虚报一个可点中的对象。
    expect(scene.pickables).toEqual([]);
  });

  it("顶点超预算的多边形按包围盒挤出并计入 simplified", () => {
    const ring = Array.from({ length: 300 }, (_, index) => {
      const angle = (index / 300) * Math.PI * 2;
      return { x: Math.round(Math.cos(angle) * 1000), y: Math.round(Math.sin(angle) * 1000) };
    });
    const design = emptyDesign("gds", "fifo");
    design.shapes.push(mk("many", { layer: "Metal2", role: "wire", kind: "polygon", points: ring }));
    const { stats, scene } = buildPhysicalScene(design, { zScale: 1 });
    expect(stats.simplified).toBe(1);
    expect(stats.drawn).toBe(1);
    expect(pickOf(scene, "many")!.bounds.minX).toBe(-1000);
  });

  it("三点共线退化成正方形都挤不出来时计入 degenerate 而不是 drawn", () => {
    const design = emptyDesign("gds", "fifo");
    design.shapes.push(
      mk("line", { layer: "Metal1", role: "wire", kind: "polygon", points: [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 200, y: 0 }] }),
      mk("stub", { layer: "Metal1", role: "wire", kind: "polygon", points: [{ x: 0, y: 0 }, { x: 100, y: 0 }] }),
    );
    const { stats, scene } = buildPhysicalScene(design, { zScale: 1 });
    // 共线三点仍能按外接盒挤出一片，两点则什么都画不出。
    expect(stats.simplified).toBe(1);
    expect(stats.degenerate).toBe(1);
    expect(stats.drawn).toBe(1);
    expect(scene.pickables.map((entry) => entry.id)).toEqual(["s:line"]);
  });

  it("高亮整根网络时沿形状描边，不改实体颜色", () => {
    const design = fixture();
    const { scene, stats } = buildPhysicalScene(design, { zScale: 1, highlightNet: "clk", highlightColor: "#ff0000" });
    // 开口折线 n-1 段、闭合多边形 n 段：m1(1) + v1(4) + m2(2) + pin(4)。
    expect(segmentsOf(scene, "selection")).toBe(11);
    const selection = scene.lines.find((entry) => entry.role === "selection")!;
    expectColor(selection.colors, 0, [1, 0, 0, 0.95]);
    expect(stats.drawn).toBe(4);
  });

  it("samples sparse layers and remote tiles even when dense geometry comes first", () => {
    const design = emptyDesign("def", "spread");
    const box = (id: string, layer: string, x: number) => mk(id, {
      kind: "polygon", role: "wire", layer, points: rect(x, 0, x + 8, 8),
    });
    for (let i = 0; i < 100; i++) design.shapes.push(box(String(i), "Metal1", i));
    design.shapes.push(box("far", "Metal1", 9900), box("rare", "Metal2", 10000));
    const render = () => buildPhysicalScene(design, { maxShapes: 5 });
    const { scene, stats } = render();
    const ids = scene.pickables.map(p => p.id);
    expect(stats.drawn).toBe(5);
    expect(stats.skippedShapes).toBe(97);
    expect(stats.belowResolution).toBe(0);
    expect(new Set(ids).size).toBe(5);
    expect(ids).toContain("s:far");
    expect(ids).toContain("s:rare");
    expect(render().scene.pickables.map(p => p.id)).toEqual(ids);
    const focused = buildPhysicalScene(design, {
      maxShapes: 1, selectedShapeIds: new Set(["99"]), pixelScale: 0.001,
    });
    expect(focused.scene.pickables.map(p => p.id)).toEqual(["s:99"]);
    expect(focused.stats.skippedShapes).toBe(101);
    expect(focused.stats.skippedShapes - focused.stats.belowResolution).toBe(1);
    const hidden = buildPhysicalScene(design, { visibleLayers: new Set(["Metal2"]), maxShapes: 1 });
    expect(hidden.stats.skippedShapes).toBe(0);
    expect(hidden.scene.pickables.map(p => p.id)).toEqual(["s:rare"]);
  });

  it("reserves signal detail beside a dense power grid and prioritizes an explicit trace", () => {
    const design = emptyDesign("def", "power");
    for (let i = 0; i < 40; i++) {
      design.shapes.push(mk(String(i), {
        layer: "Metal1", net: i < 30 ? "VDD" : "clk", kind: "polygon",
        role: "wire", points: rect(i * 10, 0, i * 10 + 5, 5),
      }));
    }
    const view = buildPhysicalScene(design, { maxShapes: 10 });
    expect(view.stats.drawn).toBe(10);
    expect(view.scene.pickables.filter(p => Number(p.id.slice(2)) < 30)).toHaveLength(2);
    const trace = buildPhysicalScene(design, { maxShapes: 10, highlightNet: "clk" });
    expect(trace.scene.pickables).toHaveLength(10);
    expect(trace.scene.pickables.every(p => Number(p.id.slice(2)) >= 30)).toBe(true);
  });

  it("preserves mixed polygon roles, cell bounds and highlighted outlines during instancing", () => {
    const design = emptyDesign("gds", "cells");
    for (let i = 0; i < 140; i++) {
      const points = rect(i * 30, 10, i * 30 + 18, 40);
      if (i === 0) points[1]!.y += 7;
      design.shapes.push(mk(String(i), {
        layer: i < 3 ? "Metal1" : "Metal2", role: i < 3 ? "wire" : "instance",
        kind: "polygon", points,
      }));
    }
    const options = { selectedShapeIds: new Set(["100"]) };
    const base = buildPhysicalScene(design, options);
    const fast = buildPhysicalScene(design, { ...options, instanceBoxes: true });
    expect(base.stats.instanced).toBe(0);
    expect(fast.stats).toEqual({ ...base.stats, instanced: 137 });
    expect(fast.scene.stats).toEqual(base.scene.stats);
    expect(fast.scene.lines).toEqual(base.scene.lines);
    expect(fast.scene.pickables).toEqual(base.scene.pickables);
    expect(fast.scene.solids.find(b => b.role === "wire")?.boxes).toBeUndefined();
    expect(fast.scene.solids.find(b => b.role === "instance")?.boxes?.length).toBe(137 * 7);
  });

  it("charges non-instanced geometry before spending surplus on small vias", () => {
    expect(instanceCeiling(1440 * 900)).toBe(162000);
    expect(instanceCeiling(3840 * 2160)).toBe(240000);
    const via = mk("v", { layer: "Via1", role: "via", kind: "polygon", points: rect(0, 0, 2, 2) });
    const wire = mk("w", { layer: "Metal1", role: "wire", kind: "path", width: 4,
      points: [{ x: 0, y: 0 }, { x: 20, y: 20 }] });
    const kept: PhysicalShape[][] = [[], [], [], [], Array(59994).fill(wire)];
    const boxes = new BoxInstances(kept);
    const fine = Array.from({ length: 50 }, (_, i) => ({ ...via, id: String(i) }));
    // 59994 regular prisms and five reserved templates leave 1104 bytes.
    const added = expandDetail(kept.slice(), kept, fine, boxes, 240000, () => false);
    expect(added).toBe(25);
    expect(kept[5]).toHaveLength(25);
  });

  it("expands past 60k only with viewport headroom, retaining unique pick IDs", () => {
    const design = emptyDesign("def", "large");
    const shape = mk("0", { layer: "Via1", role: "via", kind: "polygon", points: rect(0, 0, 8, 8) });
    for (let i = 0; i < 60100; i++) design.shapes.push({ ...shape, id: String(i) });
    const options = { instanceBoxes: true, viewportPixels: 1440 * 900 };
    const view = buildPhysicalScene(design, options);
    expect(view.stats.drawn).toBe(60100);
    expect(view.stats.instanced).toBe(60100);
    expect(view.stats.skippedShapes).toBe(0);
    expect(new Set(view.scene.pickables.map(p => p.id)).size).toBe(60100);
    expect(buildPhysicalScene(design, { ...options, viewportPixels: 800 * 600 }).stats.drawn).toBe(60000);
    expect(buildPhysicalScene(design, { ...options, maxShapes: 10 }).stats.drawn).toBe(10);
  });

  it("retains a bounded sample from a fully subpixel layer without reviving hidden layers", () => {
    const design = emptyDesign("def", "layers");
    for (let i = 0; i < 100; i++) design.shapes.push(mk(String(i), {
      layer: "Via1", role: "via", kind: "polygon", points: rect(i * 10, 0, i * 10 + 2, 2),
    }));
    design.shapes.push(mk("wire", { layer: "Metal1", role: "wire", kind: "polygon", points: rect(0, 0, 900, 10) }));
    const zoomedOut = buildPhysicalScene(design, { pixelScale: 0.1 });
    expect(zoomedOut.stats.layers).toBe(2);
    expect(zoomedOut.stats.drawn).toBe(33);
    expect(buildPhysicalScene(design, { pixelScale: 1 }).stats.drawn).toBe(101);
    expect(buildPhysicalScene(design, { pixelScale: 0.1, display: { hidden: ["via"] } }).stats.drawn).toBe(1);
  });

  it("only restores subpixel boxes when eligible and keeps traced detail visible", () => {
    const design = emptyDesign("def", "small");
    for (let i = 0; i < 200; i++) design.shapes.push(mk(String(i), {
      layer: "Via1", role: "via", kind: "polygon", points: rect(i * 10, 0, i * 10 + 2, 2),
    }));
    const options = { viewportPixels: 1440 * 900, pixelScale: 0.1, selectedShapeIds: new Set(["1"]) };
    const fallback = buildPhysicalScene(design, options);
    expect(fallback.stats.belowResolution).toBe(199);
    expect(fallback.scene.pickables.map(p => p.id)).toEqual(["s:1"]);
    const box = { ...options, instanceBoxes: true };
    const expanded = buildPhysicalScene(design, box);
    expect(expanded.stats.belowResolution).toBe(0);
    expect(expanded.stats.drawn).toBe(200);
    expect(expanded.scene.pickables[0]?.id).toBe("s:1");
    expect(buildPhysicalScene(design, { ...box, pixelScale: 0.01 }).stats.drawn).toBe(1);
    expect(buildPhysicalScene(design, { ...box, display: { outline: ["Via1"] } }).stats.drawn).toBe(1);
  });

  it("只选中单个形状时也描边", () => {
    const design = fixture();
    const { scene } = buildPhysicalScene(design, { zScale: 1, selectedShapeIds: new Set(["v1"]) });
    expect(segmentsOf(scene, "selection")).toBe(4);
  });

  it("keeps selected vias and highlighted nets below the detail threshold", () => {
    const design = fixture();
    const pixelScale = 0.00001;
    const base = buildPhysicalScene(design, { pixelScale });
    const isolated = buildPhysicalScene(design, { pixelScale, visibleLayers: new Set(["Via1"]) });
    expect(isolated.scene.pickables.map(p => p.id)).toEqual(["s:v1"]);
    expect(isolated.stats.skippedShapes).toBe(0);
    const selected = buildPhysicalScene(design, { pixelScale, selectedShapeIds: new Set(["v1"]) });
    const highlighted = buildPhysicalScene(design, { pixelScale, highlightNet: "clk" });
    expect(base.scene.pickables.some(pick => pick.id === "s:v1")).toBe(true);
    expect(selected.scene.pickables[0]?.id).toBe("s:v1");
    expect(segmentsOf(selected.scene, "selection")).toBe(4);
    expect(highlighted.stats.drawn).toBeGreaterThan(selected.stats.drawn);
    expect(segmentsOf(highlighted.scene, "selection")).toBeGreaterThan(4);
  });

  it("netColors 覆盖层色，按网络看走向时颜色是单一来源", () => {
    const design = emptyDesign("def", "fifo");
    design.shapes.push(mk("m2", { layer: "Metal2", role: "wire", kind: "polygon", net: "clk", points: rect(0, 0, 100, 100) }));
    const override = parseCssColor("#22cc55", 1);
    const { scene } = buildPhysicalScene(design, { zScale: 1, netColors: new Map([["clk", override]]) });
    const batch = scene.solids.find((entry) => entry.role === "wire")!;
    expectColor(batch.colors, 0, override);
    expectColor(batch.colors, batch.colors.length - 4, override);
  });

  it("按网络着色只影响该网络，别的形状仍是层本色", () => {
    const design = fixture();
    const override = parseCssColor("#22cc55", 1);
    const { scene } = buildPhysicalScene(design, { zScale: 1, visibleLayers: new Set(["Metal1"]), netColors: new Map([["other", override]]) });
    const batch = scene.solids.find((entry) => entry.role === "wire")!;
    expect(batch.colors[0]).not.toBeCloseTo(override[0], 6);
    // Metal1 规则宽度 180 → alpha 取 wire 的不透明。
    expect(batch.colors[3]).toBe(1);
  });
});

describe("physicalLayerEntries", () => {
  const design = fixture();

  it("按堆叠 level 排序并给出该层的底/顶高度", () => {
    const entries = physicalLayerEntries(design, new LayerRegistry(), null, 1);
    expect(entries.map((entry) => entry.name)).toEqual(["DIEAREA", "Metal1", "Via1", "Metal2", "NAME"]);
    const metal1 = entries.find((entry) => entry.name === "Metal1")!;
    expect(metal1).toMatchObject({ role: "wire", level: 3, shapes: 1, vertices: 2, color: "#c9455f", unmapped: false });
    expect(metal1.zMin).toBe(3 * LAYER_GAP);
    expect(metal1.zMax).toBe(3 * LAYER_GAP + SHAPE_HEIGHT);
  });

  it("不可见状态沿用层定义的默认值，传集合则完全按集合", () => {
    const entries = physicalLayerEntries(design, new LayerRegistry(), null, 1);
    expect(entries.filter((entry) => !entry.visible).map((entry) => entry.name)).toEqual(["DIEAREA", "NAME"]);
    const forced = physicalLayerEntries(design, new LayerRegistry(), new Set(["DIEAREA"]), 1);
    expect(forced.filter((entry) => entry.visible).map((entry) => entry.name)).toEqual(["DIEAREA"]);
  });

  it("层映射表里没有的层标 unmapped，面板才能提示补映射", () => {
    const designWithUnknown = fixture();
    designWithUnknown.shapes.push(
      mk("odd", { layer: "GDS 7/3", role: "device", kind: "polygon", points: rect(0, 0, 50, 50), gdsLayer: 7, gdsDatatype: 3 }),
    );
    designWithUnknown.layers = summarizeLayers(designWithUnknown);
    const entry = physicalLayerEntries(designWithUnknown).find((item) => item.name === "GDS 7/3")!;
    expect(entry.unmapped).toBe(true);
    expect(entry.gdsLayer).toBe(7);
    expect(entry.gdsDatatype).toBe(3);
  });

  it("一层的规范角色与逐形状角色计数并存，Metal2 不会只因引脚被标成 pin", () => {
    const entry = physicalLayerEntries(design, new LayerRegistry(), null, 1).find((item) => item.name === "Metal2")!;
    expect(entry.role).toBe("wire");
    expect(entry.roles).toEqual({ wire: 1, pin: 1 });
    expect(entry.shapes).toBe(2);
    expect(entry.bbox).toEqual({ minX: 900, minY: 1000, maxX: 3000, maxY: 10100 });
  });

  it("zScale 省略时按设计尺寸自适应，与场景构建同一口径", () => {
    const entries = physicalLayerEntries(design);
    const scale = autoZScale(designExtent(design));
    const metal1 = entries.find((entry) => entry.name === "Metal1")!;
    expect(metal1.zMin).toBeCloseTo(3 * LAYER_GAP * scale, 6);
  });
});
