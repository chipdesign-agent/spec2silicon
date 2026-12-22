import { describe, expect, it } from "vitest";
import { blockHeight, emptyDoc } from "../doc";
import { addBlockOps, applyOps } from "../ops";
import { buildSceneIndex } from "../spatial";
import { LOD } from "../viewport";
import { portAnchor } from "./geometry";
import { CANVAS_METRICS } from "./metrics";
import { readPalette } from "./palette";
import { emptyHover } from "./types";
import {
  BLOCK_BUDGET,
  STACK,
  blockPickId,
  buildBlockScene3D,
  cullRectFor,
  netPickId,
  pickIdToBlock,
  pickIdToNet,
  pickIdToPort,
  portPickId,
} from "./scene3d";
import { SceneQueryCache } from "./hitTest";
import type { CanvasBlock, CanvasDoc, CanvasIssue, CanvasNet, CanvasPort } from "../types";
import type { ModuleKind } from "../../rtlDesign";
import type { RenderScene, SymbolStyle } from "./types";

/**
 * 锁的是"3D 与 2D 同源"这条约束：端口锚点、LOD 阈值、可见区裁剪、问题标记语义
 * 都必须与 Canvas 2D 一致，3D 不允许自己发明一套布局或悄悄多画/少画东西。
 */

const SIZE = { width: 800, height: 600 };

type BuildResult = ReturnType<typeof buildBlockScene3D>;

function sceneOf(
  doc: CanvasDoc,
  options: {
    k?: number;
    x?: number;
    y?: number;
    selection?: { blocks: string[]; net: string | null };
    issues?: CanvasIssue[];
    showGrid?: boolean;
    showNetNames?: boolean;
    style?: SymbolStyle;
    hover?: RenderScene["hover"];
  } = {},
): RenderScene {
  return {
    doc,
    scopeId: null,
    index: buildSceneIndex(doc, null),
    viewport: { x: options.x ?? 0, y: options.y ?? 0, k: options.k ?? 1 },
    selection: options.selection ?? { blocks: [], net: null },
    hover: options.hover ?? emptyHover(),
    issues: options.issues ?? [],
    style: options.style ?? "card",
    palette: readPalette(),
    showGrid: options.showGrid ?? false,
    showNetNames: options.showNetNames ?? false,
  };
}

function addBlock(
  doc: CanvasDoc,
  kind: ModuleKind,
  name: string,
  x: number,
  y: number,
): { doc: CanvasDoc; block: CanvasBlock } {
  const result = addBlockOps(doc, null, kind, { x, y }, { name });
  expect(result.error).toBeNull();
  if (result.block === null) {
    throw new Error("block missing");
  }
  return { doc: applyOps(doc, result.ops), block: result.block };
}

function singleBlock(): { doc: CanvasDoc; block: CanvasBlock } {
  return addBlock(emptyDoc("canvas"), "logic", "logic_a", 100, 100);
}

function port(blockId: string, name: string, direction: CanvasPort["direction"], width: number): CanvasPort {
  return { id: `${blockId}:${name}`, name, direction, width };
}

/** 手工造两个块 + 一条线：位宽可控，便于断言 bus 后缀与端口锚点。 */
function driverSink(fromWidth: number, toWidth: number, fromName = "q"): CanvasDoc {
  const from: CanvasBlock = {
    id: "m1",
    parent_id: null,
    name: "driver",
    kind: "logic",
    x: 60,
    y: 60,
    width: fromWidth,
    ports: [port("m1", fromName, "output", fromWidth)],
    collapsed: false,
  };
  const to: CanvasBlock = {
    id: "m2",
    parent_id: null,
    name: "sink",
    kind: "logic",
    x: 460,
    y: 60,
    width: toWidth,
    ports: [port("m2", "d", "input", toWidth)],
    collapsed: false,
  };
  const net: CanvasNet = {
    id: "n1",
    scope_id: null,
    from: { block: "m1", port: "m1:q" },
    to: { block: "m2", port: "m2:d" },
  };
  const doc = emptyDoc("canvas");
  doc.blocks.m1 = from;
  doc.blocks.m2 = to;
  doc.nets.n1 = net;
  doc.block_order = ["m1", "m2"];
  doc.net_order = ["n1"];
  doc.cursor = { block: 2, net: 1 };
  return doc;
}

function gridDoc(count: number, columns = 60): CanvasDoc {
  const doc = emptyDoc("canvas");
  for (let index = 0; index < count; index += 1) {
    const id = `m${index + 1}`;
    doc.blocks[id] = {
      id,
      parent_id: null,
      name: `u${index}`,
      kind: "logic",
      x: (index % columns) * 200,
      y: Math.floor(index / columns) * 140,
      width: 1,
      ports: [port(id, "d", "input", 1)],
      collapsed: false,
    };
    doc.block_order.push(id);
  }
  doc.cursor = { block: count, net: 0 };
  return doc;
}

function build(
  render: RenderScene,
  overrides: {
    size?: { width: number; height: number };
    view?: { yawDeg: number; pitchDeg: number };
    maxLabels?: number;
    cache?: SceneQueryCache;
  } = {},
): BuildResult {
  return buildBlockScene3D(render, { size: SIZE, ...overrides });
}

function pickables(result: BuildResult): Map<string, BuildResult["scene"]["pickables"][number]> {
  return new Map(result.scene.pickables.map((entry) => [entry.id, entry]));
}

function batch(result: BuildResult, role: string) {
  return result.scene.solids.find((entry) => entry.role === role);
}

function hasLine(result: BuildResult, role: string): boolean {
  return result.scene.lines.some((entry) => entry.role === role);
}

function issue(blockId: string | null, severity: CanvasIssue["severity"], message: string): CanvasIssue {
  return {
    id: `i-${blockId ?? "global"}-${severity}`,
    severity,
    code: severity === "error" ? "net-direction" : "name-empty",
    message,
    scope_id: null,
    block_id: blockId,
  };
}

describe("pickId 编解码", () => {
  it("三类前缀互不串台，往返一致", () => {
    expect(pickIdToBlock(blockPickId("blk-1"))).toBe("blk-1");
    expect(pickIdToNet(netPickId("net-7"))).toBe("net-7");
    expect(pickIdToPort(portPickId("blk-1", "p_in"))).toEqual({ block: "blk-1", port: "p_in" });
    expect(pickIdToBlock(netPickId("net-7"))).toBeNull();
    expect(pickIdToNet(blockPickId("blk-1"))).toBeNull();
    expect(pickIdToPort(blockPickId("blk-1"))).toBeNull();
    expect(pickIdToPort("p:nocolon")).toBeNull();
  });
});

describe("空输入与非法视口", () => {
  it("viewport.k <= 0 时返回空场景（不猜几何）", () => {
    const result = build(sceneOf(singleBlock().doc, { k: 0 }));
    expect(result.stats).toEqual({ blocks: 0, nets: 0, ports: 0, markers: 0, skippedBlocks: 0 });
    expect(result.scene.solids).toEqual([]);
    expect(result.scene.pickables).toEqual([]);
    expect(result.portHits.size).toBe(0);
  });

  it("空文档只留下空场景", () => {
    const result = build(sceneOf(emptyDoc("canvas")));
    expect(result.scene.solids).toEqual([]);
    expect(result.scene.stats.triangles).toBe(0);
  });
});

describe("块挤出", () => {
  it("card 风格按 2D 槽位尺寸挤出到 STACK.body，拾取盒与几何同范围", () => {
    const { doc, block } = singleBlock();
    const result = build(sceneOf(doc, { k: 1 }));
    const entry = pickables(result).get(blockPickId(block.id));
    expect(entry?.role).toBe("block-body");
    expect(entry?.detail).toBe(block.name);
    const height = blockHeight(block);
    expect(entry?.bounds.minX).toBeCloseTo(block.x, 6);
    expect(entry?.bounds.maxX).toBeCloseTo(block.x + CANVAS_METRICS.blockWidth, 6);
    // 地面 y∈[block.y, block.y+height] → 世界 y∈[-(y+h), -y]
    expect(entry?.bounds.minY).toBeCloseTo(-(block.y + height), 6);
    expect(entry?.bounds.maxY).toBeCloseTo(-block.y, 6);
    expect(entry?.bounds.minZ).toBe(0);
    expect(entry?.bounds.maxZ).toBe(STACK.body);
    expect(result.stats.blocks).toBe(1);
  });

  it("schematic 风格按主体矩形挤出（比 card 窄 2×pinLength）", () => {
    const doc = singleBlock().doc;
    const card = build(sceneOf(doc, { style: "card" }));
    const schematic = build(sceneOf(doc, { style: "schematic" }));
    const cardBody = batch(card, "block-body");
    const schematicBody = batch(schematic, "block-body");
    const cardWidth = Math.max(...channel(cardBody, 0)) - Math.min(...channel(cardBody, 0));
    const schematicWidth = Math.max(...channel(schematicBody, 0)) - Math.min(...channel(schematicBody, 0));
    expect(cardWidth).toBeCloseTo(CANVAS_METRICS.blockWidth, 3);
    expect(schematicWidth).toBeCloseTo(CANVAS_METRICS.blockWidth - 2 * CANVAS_METRICS.pinLength, 3);
  });

  it("标题盖板只在 k >= LOD.text 出现，堆到 STACK.cap", () => {
    const doc = singleBlock().doc;
    const full = build(sceneOf(doc, { k: 1 }));
    const plain = build(sceneOf(doc, { k: LOD.text - 0.01 }));
    expect(batch(full, "block-title")).toBeDefined();
    expect(batch(plain, "block-title")).toBeUndefined();
    const cap = batch(full, "block-title");
    expect(Math.max(...channel(cap, 2))).toBeCloseTo(STACK.cap, 6);
  });

  it("远离视口的块被裁掉，不占顶点预算", () => {
    const doc = singleBlock().doc;
    const result = build(sceneOf(doc, { k: 1, x: -20000, y: -20000 }));
    expect(result.stats.blocks).toBe(0);
    expect(result.scene.solids).toEqual([]);
  });

  it("超过预算的块降级成扁平板并如实计入 skippedBlocks", () => {
    const count = BLOCK_BUDGET + 6;
    const result = build(sceneOf(gridDoc(count), { k: 0.05 }));
    expect(result.stats.blocks).toBe(count);
    expect(result.stats.skippedBlocks).toBe(6);
    expect(result.stats.ports).toBe(0);
  });
});

describe("端口柱与端口命中", () => {
  it("k >= LOD.ports 时端口锚点等于 2D portAnchor，命中带上 direction", () => {
    const { doc, block } = singleBlock();
    const result = build(sceneOf(doc, { k: 1 }));
    const first = block.ports[0];
    if (first === undefined) {
      throw new Error("gold block must have ports");
    }
    const key = portPickId(block.id, first.id);
    const hit = result.portHits.get(key);
    const anchor = portAnchor(block, first.id, "card", { metrics: CANVAS_METRICS });
    expect(hit).toBeDefined();
    expect(hit?.block).toBe(block.id);
    expect(hit?.port).toBe(first.id);
    expect(hit?.direction).toBe(first.direction);
    expect(hit?.point.x).toBeCloseTo(anchor?.pin.x ?? Number.NaN, 6);
    expect(hit?.point.y).toBeCloseTo(anchor?.pin.y ?? Number.NaN, 6);
    const entry = pickables(result).get(key);
    expect(entry?.role).toBe("port");
    // 端口柱从地面贯通到走线层，斜看时像 via。
    expect(entry?.bounds.minZ).toBe(0);
    expect(entry?.bounds.maxZ).toBe(STACK.wire);
    expect(result.stats.ports).toBe(block.ports.length);
  });

  it("k < LOD.ports 时既不画也不允许点端口（与 2D 同一阈值）", () => {
    const { doc, block } = singleBlock();
    const result = build(sceneOf(doc, { k: LOD.ports - 0.01 }));
    expect(result.stats.ports).toBe(0);
    expect(result.portHits.size).toBe(0);
    expect(batch(result, "port")).toBeUndefined();
    expect(pickables(result).has(portPickId(block.id, block.ports[0]?.id ?? ""))).toBe(false);
  });
});

describe("走线层", () => {
  it("k >= LOD.nets 铺实体带并登记网络拾取盒", () => {
    const doc = driverSink(1, 1);
    const result = build(sceneOf(doc, { k: 1 }));
    expect(result.stats.nets).toBe(1);
    expect(batch(result, "wire")).toBeDefined();
    const entry = pickables(result).get(netPickId("n1"));
    expect(entry?.role).toBe("wire");
    expect(entry?.detail).toBe("n1");
    expect(entry?.bounds.minZ).toBe(STACK.wire);
    expect(entry?.bounds.maxZ).toBe(STACK.wireTop);
  });

  it("k < LOD.nets 退化成线段批，不再铺带（省顶点，仍然看得见）", () => {
    const doc = driverSink(1, 1);
    const result = build(sceneOf(doc, { k: LOD.nets - 0.01 }));
    expect(batch(result, "wire")).toBeUndefined();
    expect(hasLine(result, "net")).toBe(true);
    expect(result.stats.nets).toBe(1);
    expect(pickables(result).has(netPickId("n1"))).toBe(false);
  });

  it("多位网络标签带 bus 后缀，单位网络不带", () => {
    const bus = build(sceneOf(driverSink(8, 8, "q"), { k: 1, showNetNames: true }));
    const scalar = build(sceneOf(driverSink(1, 1, "q"), { k: 1, showNetNames: true }));
    expect(bus.scene.labels.some((label) => label.text.includes("· bus"))).toBe(true);
    expect(scalar.scene.labels.some((label) => label.text.includes("· bus"))).toBe(false);
  });

  it("showNetNames 关闭时不铺网络标签", () => {
    const on = build(sceneOf(driverSink(1, 1), { k: 1, showNetNames: true }));
    const off = build(sceneOf(driverSink(1, 1), { k: 1, showNetNames: false }));
    expect(on.scene.labels.length).toBeGreaterThan(off.scene.labels.length);
  });
});

describe("选中 / 悬停 / 焦点淡化", () => {
  it("选中与悬停都走 highlight 壳，普通状态没有该批", () => {
    const { doc, block } = singleBlock();
    expect(batch(build(sceneOf(doc, { k: 1 })), "highlight")).toBeUndefined();
    const selected = build(sceneOf(doc, { k: 1, selection: { blocks: [block.id], net: null } }));
    expect(batch(selected, "highlight")).toBeDefined();
    const hovered = build(sceneOf(doc, { k: 1, hover: { ...emptyHover(), block: block.id } }));
    expect(batch(hovered, "highlight")).toBeDefined();
  });

  it("选中网络时非端点块被淡化（alpha 下降）且仍保留几何", () => {
    const doc = gridDoc(3);
    const net: CanvasNet = {
      id: "n1",
      scope_id: null,
      from: { block: "m1", port: "m1:d" },
      to: { block: "m2", port: "m2:d" },
    };
    doc.nets.n1 = net;
    doc.net_order = ["n1"];
    const plain = build(sceneOf(doc, { k: 1 }));
    const focused = build(sceneOf(doc, { k: 1, selection: { blocks: [], net: "n1" } }));
    expect(focused.stats.blocks).toBe(plain.stats.blocks);
    // 按 alpha 去重：选中网线后应多出"被弱化"的那一档不透明度。
    const alphas = (result: BuildResult): string[] => {
      const body = batch(result, "block-body");
      const out: number[] = [];
      if (body !== undefined) {
        for (let index = 3; index < body.colors.length; index += 4) {
          out.push(body.colors[index] ?? 0);
        }
      }
      return [...new Set(out.map((value) => value.toFixed(3)))].sort();
    };
    expect(alphas(focused).length).toBeGreaterThan(alphas(plain).length);
  });
});

describe("网格与标签 LOD", () => {
  it("showGrid 打开且 k >= LOD.grid 才画地面网格", () => {
    const doc = singleBlock().doc;
    expect(hasLine(build(sceneOf(doc, { k: 1, showGrid: true })), "grid")).toBe(true);
    expect(hasLine(build(sceneOf(doc, { k: LOD.grid - 0.01, showGrid: true })), "grid")).toBe(false);
    expect(hasLine(build(sceneOf(doc, { k: 1, showGrid: false })), "grid")).toBe(false);
  });

  it("端口名与类型副标题受 LOD.labels / LOD.detail 控制", () => {
    const { doc } = singleBlock();
    const far = build(sceneOf(doc, { k: LOD.labels - 0.01 }));
    const near = build(sceneOf(doc, { k: LOD.labels + 0.01 }));
    const detailed = build(sceneOf(doc, { k: LOD.detail + 0.01 }));
    expect(near.scene.labels.length).toBeGreaterThan(far.scene.labels.length);
    expect(detailed.scene.labels.length).toBeGreaterThan(near.scene.labels.length);
  });

  it("标签超上限时如实计入 droppedLabels，不静默丢弃", () => {
    const result = buildBlockScene3D(sceneOf(gridDoc(20), { k: 1 }), { size: SIZE, maxLabels: 5 });
    expect(result.scene.labels).toHaveLength(5);
    expect(result.scene.stats.droppedLabels).toBeGreaterThan(0);
  });
});

describe("问题标记", () => {
  it("error/warning 生成标记柱 + 拾取盒，detail 带原文", () => {
    const { doc, block } = singleBlock();
    const result = build(sceneOf(doc, { k: 1, issues: [issue(block.id, "error", "driver missing")] }));
    expect(result.stats.markers).toBe(1);
    expect(batch(result, "pin")).toBeDefined();
    const entries = result.scene.pickables.filter((entry) => entry.role === "pin");
    expect(entries[0]?.detail).toBe("driver missing");
    expect(entries[0]?.id).toBe(blockPickId(block.id));
  });

  it("info 级别、无块归属、块在视口外都不生成标记", () => {
    const { doc, block } = singleBlock();
    const result = build(
      sceneOf(doc, {
        k: 1,
        issues: [issue(block.id, "info", "note"), issue(null, "error", "global"), issue("missing", "error", "gone")],
      }),
    );
    expect(result.stats.markers).toBe(0);
    expect(batch(result, "pin")).toBeUndefined();
  });
});

describe("可见区裁剪窗口", () => {
  it("俯视窗口 = 2D visibleWorldRect 加一点余量", () => {
    const render = sceneOf(singleBlock().doc, { k: 0.5 });
    const rect = cullRectFor(render, SIZE, { yawDeg: 0, pitchDeg: 90 });
    expect(rect.width).toBeGreaterThan(SIZE.width / 0.5);
    expect(rect.height).toBeGreaterThan(SIZE.height / 0.5);
  });

  it("越倾斜扩得越多（否则斜看时块会被裁掉边）", () => {
    const render = sceneOf(singleBlock().doc, { k: 0.5 });
    const top = cullRectFor(render, SIZE, { yawDeg: 0, pitchDeg: 90 });
    const tilted = cullRectFor(render, SIZE, { yawDeg: 0, pitchDeg: 30 });
    expect(tilted.height).toBeGreaterThan(top.height);
    expect(tilted.width).toBeGreaterThan(top.width);
  });

  it("非法角度退回俯视，不产生 NaN", () => {
    const render = sceneOf(singleBlock().doc, { k: 0.5 });
    const rect = cullRectFor(render, SIZE, { yawDeg: Number.NaN, pitchDeg: Number.NaN });
    expect(Number.isFinite(rect.width)).toBe(true);
    expect(Number.isFinite(rect.height)).toBe(true);
  });
});

describe("构建复用与确定性", () => {
  it("同一个 SceneQueryCache 连用两次结果一致（缓存不污染）", () => {
    const render = sceneOf(driverSink(4, 4), { k: 1 });
    const cache = new SceneQueryCache();
    const first = buildBlockScene3D(render, { size: SIZE, cache });
    const second = buildBlockScene3D(render, { size: SIZE, cache });
    expect(second.stats).toEqual(first.stats);
    expect(second.scene.pickables.map((entry) => entry.id)).toEqual(first.scene.pickables.map((entry) => entry.id));
  });

  it("顶点/三角形计数与统计同源，不伪造", () => {
    const result = build(sceneOf(driverSink(4, 4), { k: 1 }));
    const triangles = result.scene.solids.reduce((sum, entry) => sum + entry.indices.length / 3, 0);
    expect(result.scene.stats.triangles).toBe(triangles);
    expect(result.scene.stats.pickables).toBe(result.scene.pickables.length);
    expect(result.scene.stats.labels).toBe(result.scene.labels.length);
  });
});

// ---- 局部工具 ----

function channel(entry: { positions: Float32Array } | undefined, axis: 0 | 1 | 2): number[] {
  if (entry === undefined) {
    return [];
  }
  const out: number[] = [];
  for (let index = axis; index < entry.positions.length; index += 3) {
    out.push(entry.positions[index] ?? Number.NaN);
  }
  return out;
}
