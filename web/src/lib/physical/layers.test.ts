import { describe, expect, it } from "vitest";
import {
  classifyLayerName,
  estimateLayerWidths,
  FALLBACK_LAYER_WIDTH_DBU,
  layerDefinition,
  layerKey,
  LayerRegistry,
  parseLayerMap,
  SG13G2_LAYER_MAP,
  sortLayers,
} from "./layers";
import type { PhysicalShape } from "./model";

/** 造轴对齐矩形：`estimateLayerWidths` 只认 4 顶点的 polygon。 */
function rect(layer: string, width: number, height: number): PhysicalShape {
  return {
    id: `${layer}-${width}x${height}-${Math.random()}`,
    layer,
    role: "wire",
    kind: "polygon",
    points: [
      { x: 0, y: 0 },
      { x: width, y: 0 },
      { x: width, y: height },
      { x: 0, y: height },
    ],
    width: 0,
    widthSource: "explicit",
    bbox: { minX: 0, minY: 0, maxX: width, maxY: height },
  };
}

describe("层映射表解析", () => {
  it("按列取层名/用途/GDS 层号/类型，跳过注释与读不出数字的行", () => {
    const entries = parseLayerMap(`
# File: sg13g2.map
Metal1  NET,SPNET,PIN,LEFPIN,VIA  8  0
Metal1  FILL  8  22

BAD LINE
Bar  PIN  x  3
DIEAREA  ALL  189 4
`);
    expect(entries).toEqual([
      { name: "Metal1", uses: ["NET", "SPNET", "PIN", "LEFPIN", "VIA"], gdsLayer: 8, gdsDatatype: 0 },
      { name: "Metal1", uses: ["FILL"], gdsLayer: 8, gdsDatatype: 22 },
      { name: "DIEAREA", uses: ["ALL"], gdsLayer: 189, gdsDatatype: 4 },
    ]);
  });

  it("内置表键唯一（同一 layer/datatype 不得出现两条）", () => {
    const keys = SG13G2_LAYER_MAP.map((entry) => layerKey(entry.gdsLayer, entry.gdsDatatype));
    expect(new Set(keys).size).toBe(SG13G2_LAYER_MAP.length);
    expect(layerKey(189, 4)).toBe("189/4");
  });
});

describe("classifyLayerName", () => {
  it("先判 die/实例/文本，再判 via/metal，最后才是器件兜底", () => {
    expect(classifyLayerName("DIEAREA")).toBe("die-area");
    expect(classifyLayerName("die_area")).toBe("die-area");
    expect(classifyLayerName("INSTANCE")).toBe("instance");
    expect(classifyLayerName("NAME")).toBe("text");
    expect(classifyLayerName("Via2_YX")).toBe("via");
    expect(classifyLayerName("TopVia1")).toBe("via");
    // Contact 在本 PDK 的堆叠里充当金属 1 与扩散之间的过孔，归 via 而不是 device。
    expect(classifyLayerName("Contact")).toBe("via");
    expect(classifyLayerName("Metal2")).toBe("wire");
    expect(classifyLayerName("TopMetal1")).toBe("wire");
    expect(classifyLayerName("POLY")).toBe("wire");
    // 名字里带 FILL 的独立填充层走 fill；而 `Metal3_FILL` 这种先被金属前缀判为 wire，
    // 真正的 PDK 填充靠层映射表的 uses=FILL 识别（见下面 layerDefinition 用例）。
    expect(classifyLayerName("FILLMETAL1")).toBe("fill");
    expect(classifyLayerName("Metal3_FILL")).toBe("wire");
    expect(classifyLayerName("PIN")).toBe("pin");
    expect(classifyLayerName("COMP")).toBe("device");
    expect(classifyLayerName("Nwell")).toBe("device");
    // 认不出来的层名不猜成金属：沉到 device 层，UI 可标注未映射。
    expect(classifyLayerName("MYSTERY")).toBe("device");
  });
});

describe("layerDefinition", () => {
  it("已知层用堆叠表定 level/color，未知层退回 role 默认值", () => {
    const metal2 = layerDefinition("Metal2", { gdsLayer: 10, gdsDatatype: 0 });
    expect(metal2).toEqual({
      name: "Metal2",
      role: "wire",
      level: 5,
      color: "#4f7fc9",
      gdsLayer: 10,
      gdsDatatype: 0,
      defaultVisible: true,
    });
    const mystery = layerDefinition("MYSTERY");
    expect(mystery.role).toBe("device");
    expect(mystery.level).toBe(2);
    expect(mystery.gdsLayer).toBeNull();
  });

  it("uses 含 FILL 时整层改判 fill 并默认隐藏", () => {
    const fill = layerDefinition("Metal1", { uses: ["FILL"], gdsLayer: 8, gdsDatatype: 22 });
    expect(fill.role).toBe("fill");
    expect(fill.defaultVisible).toBe(false);
  });

  it("文本层与 die 层默认不可见，避免首屏糊住信号层", () => {
    expect(layerDefinition("NAME").defaultVisible).toBe(false);
    expect(layerDefinition("DIEAREA").defaultVisible).toBe(false);
  });
});

describe("LayerRegistry", () => {
  it("按 layer/datatype 命中内置表，未命中时不猜名字", () => {
    const registry = new LayerRegistry();
    expect(registry.lookup(8, 0)?.name).toBe("Metal1");
    expect(registry.lookup(8, 99)).toBeNull();
    expect(registry.resolve(10, 0).name).toBe("Metal2");
    expect(registry.resolve(189, 4).role).toBe("die-area");
    const unmapped = registry.resolve(7, 3);
    expect(unmapped.name).toBe("GDS 7/3");
    expect(unmapped.gdsLayer).toBe(7);
    expect(unmapped.gdsDatatype).toBe(3);
  });

  it("未映射层彼此错开堆叠高度，免得几层完全共面看不出来", () => {
    const registry = new LayerRegistry();
    const first = registry.resolve(200, 0);
    const second = registry.resolve(201, 0);
    expect(first.level).not.toBe(second.level);
    // 错开量必须远小于一个真实层间隔，不能把堆叠顺序打乱。
    expect(Math.abs(first.level - second.level)).toBeLessThan(0.1);
  });

  it("同名解析走缓存，第二次拿到的是同一个对象", () => {
    const registry = new LayerRegistry();
    expect(registry.fromName("Metal3")).toBe(registry.fromName("Metal3"));
    expect(registry.resolve(30, 0)).toBe(registry.resolve(30, 0));
    expect(registry.fromName("Metal3").role).toBe("wire");
    expect(registry.fromName("Via1").level).toBeLessThan(registry.fromName("Metal2").level);
  });

  it("replace 换成空表后原有键不再命中", () => {
    const registry = new LayerRegistry();
    registry.replace([]);
    expect(registry.size).toBe(0);
    expect(registry.resolve(8, 0).name).toBe("GDS 8/0");
  });

  it("widthHint 有实测用实测，没有则退回示意宽度", () => {
    const registry = new LayerRegistry();
    expect(registry.widthHint("Metal2", new Map([["Metal2", 200]]))).toBe(200);
    expect(registry.widthHint("Metal2", new Map([["Metal2", 0]]))).toBe(FALLBACK_LAYER_WIDTH_DBU);
    expect(registry.widthHint("Metal2", new Map())).toBe(FALLBACK_LAYER_WIDTH_DBU);
  });
});

describe("estimateLayerWidths", () => {
  it("取细长矩形短边的中位数，样本不足 3 条的层不给结论", () => {
    const widths = estimateLayerWidths([
      rect("Metal2", 200, 600),
      rect("Metal2", 200, 900),
      rect("Metal2", 100, 500),
      rect("Metal2", 200, 620),
      rect("Metal2", 300, 900),
      // 只有 2 条样本的层：中位数没有统计意义，宁缺毋滥。
      rect("Metal3", 160, 800),
      rect("Metal3", 160, 900),
    ]);
    expect(widths.get("Metal2")).toBe(200);
    expect(widths.has("Metal3")).toBe(false);
  });

  it("近正方形（via 焊盘、器件块）与非 polygon 形状都不当线宽样本", () => {
    const widths = estimateLayerWidths([
      rect("Via1", 200, 200),
      rect("Via1", 220, 220),
      rect("Via1", 210, 210),
      { ...rect("Metal1", 180, 900), kind: "path" },
      { ...rect("Metal1", 180, 900), kind: "path" },
      { ...rect("Metal1", 180, 900), kind: "path" },
    ]);
    expect(widths.has("Via1")).toBe(false);
    expect(widths.has("Metal1")).toBe(false);
  });
});

describe("sortLayers", () => {
  it("先按堆叠 level，再按层名，保证面板列表不跳序", () => {
    const sorted = sortLayers([
      layerDefinition("Metal2"),
      layerDefinition("Via1"),
      layerDefinition("DIEAREA"),
      layerDefinition("Metal1"),
    ]);
    expect(sorted.map((entry) => entry.name)).toEqual(["DIEAREA", "Metal1", "Via1", "Metal2"]);
  });
});
