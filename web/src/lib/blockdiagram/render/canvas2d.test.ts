import { describe, expect, it } from "vitest";
import { emptyDoc } from "../doc";
import { addBlockOps, applyOps, connectOps } from "../ops";
import { buildSceneIndex } from "../spatial";
import { emptyHover } from "./types";
import { Canvas2DRenderer, createCanvas2DRenderer } from "./canvas2d";
import { readPalette } from "./palette";
import { RendererUnavailableError, WebGLRenderer } from "./webgl";
import type { CanvasBlock, CanvasDoc, CanvasIssue, Point, Selection, Viewport } from "../types";
import type { RenderScene, SymbolStyle } from "./types";
import type { ModuleKind } from "../../rtlDesign";

interface Call {
  name: string;
  args: unknown[];
}

function recordingContext(): { ctx: CanvasRenderingContext2D; calls: Call[] } {
  const calls: Call[] = [];
  const base = {
    canvas: { width: 800, height: 600 },
    measureText: (text: string) => ({ width: text.length * 6 }),
  };
  const ctx = new Proxy(base, {
    get(target, property) {
      if (typeof property === "symbol") {
        return undefined;
      }
      if (property in target) {
        return (target as Record<string, unknown>)[property];
      }
      return (...args: unknown[]) => {
        calls.push({ name: String(property), args });
      };
    },
    set() {
      return true;
    },
  }) as unknown as CanvasRenderingContext2D;
  return { ctx, calls };
}

function makeRenderer(width = 800, height = 600) {
  const { ctx, calls } = recordingContext();
  const canvas = document.createElement("canvas");
  Object.defineProperty(canvas, "getContext", { configurable: true, value: () => ctx });
  const renderer = new Canvas2DRenderer(canvas, {
    requestFrame: () => 1,
    cancelFrame: () => undefined,
  });
  renderer.setSize(width, height, 2);
  return { renderer, canvas, calls };
}

interface AddOptions {
  width?: number;
  ioDirection?: "input" | "output";
}

function add(
  doc: CanvasDoc,
  kind: ModuleKind,
  name: string,
  at: Point,
  options: AddOptions = {},
): { doc: CanvasDoc; block: CanvasBlock } {
  const result = addBlockOps(doc, null, kind, at, {
    name,
    ...(options.width === undefined ? {} : { width: options.width }),
    ...(options.ioDirection === undefined ? {} : { ioDirection: options.ioDirection }),
  });
  expect(result.error).toBeNull();
  if (result.block === null) {
    throw new Error("block missing");
  }
  return { doc: applyOps(doc, result.ops), block: result.block };
}

function connect(doc: CanvasDoc, from: CanvasBlock, fromPort: string, to: CanvasBlock, toPort: string): CanvasDoc {
  const fromRef = from.ports.find((port) => port.name === fromPort);
  const toRef = to.ports.find((port) => port.name === toPort);
  const result = connectOps(
    doc,
    null,
    { block: from.id, port: fromRef?.id ?? "" },
    { block: to.id, port: toRef?.id ?? "" },
  );
  expect(result.error).toBeNull();
  return applyOps(doc, result.ops);
}

function scene(
  doc: CanvasDoc,
  options: {
    style?: SymbolStyle;
    viewport?: Viewport;
    selection?: Selection;
    issues?: CanvasIssue[];
  } = {},
): RenderScene {
  return {
    doc,
    scopeId: null,
    index: buildSceneIndex(doc, null),
    viewport: options.viewport ?? { x: 0, y: 0, k: 1 },
    selection: options.selection ?? { blocks: [], net: null },
    hover: emptyHover(),
    issues: options.issues ?? [],
    style: options.style ?? "card",
    palette: readPalette(),
    showGrid: false,
  };
}

function singleBlock(): { doc: CanvasDoc; block: CanvasBlock } {
  const empty = emptyDoc("canvas");
  return add(empty, "logic", "logic_a", { x: 100, y: 100 });
}

describe("Canvas2DRenderer — 尺寸与生命周期", () => {
  it("按 devicePixelRatio 缩放画布，CSS 尺寸保持逻辑像素", () => {
    const { canvas } = makeRenderer(800, 600);
    expect(canvas.width).toBe(1600);
    expect(canvas.height).toBe(1200);
    expect(canvas.style.width).toBe("800px");
    expect(canvas.style.height).toBe("600px");
  });

  it("dispose 之后 flush 不再绘制", () => {
    const { renderer, calls } = makeRenderer();
    renderer.setScene(scene(singleBlock().doc));
    renderer.flush();
    const before = calls.length;
    renderer.dispose();
    renderer.flush();
    expect(calls.length).toBe(before);
  });

  it("没有场景时 flush 只清空画布", () => {
    const { renderer, calls } = makeRenderer();
    renderer.flush();
    expect(calls.some((call) => call.name === "clearRect")).toBe(true);
    expect(calls.some((call) => call.name === "fillText")).toBe(false);
  });

  it("createCanvas2DRenderer 对 null 画布返回 null", () => {
    expect(createCanvas2DRenderer(null)).toBeNull();
  });
});

describe("Canvas2DRenderer — LOD", () => {
  it("完整比例绘制标题文字", () => {
    const { renderer, calls } = makeRenderer();
    const { doc } = singleBlock();
    renderer.setScene(scene(doc));
    renderer.flush();
    expect(calls.some((call) => call.name === "fillText" && call.args[0] === "logic_a")).toBe(true);
  });

  it("缩小到 0.4 仍画块与标题，但省略端口圆点", () => {
    const { renderer, calls } = makeRenderer();
    const { doc } = singleBlock();
    renderer.setScene(scene(doc, { viewport: { x: 0, y: 0, k: 0.4 } }));
    renderer.flush();
    expect(calls.some((call) => call.name === "fillText" && call.args[0] === "logic_a")).toBe(true);
    expect(calls.some((call) => call.name === "arc")).toBe(false);
  });

  it("缩小到色块级别时不画任何文字", () => {
    const { renderer, calls } = makeRenderer();
    const { doc } = singleBlock();
    renderer.setScene(scene(doc, { viewport: { x: 0, y: 0, k: 0.1 } }));
    renderer.flush();
    expect(calls.some((call) => call.name === "fillText")).toBe(false);
    expect(calls.some((call) => call.name === "fillRect")).toBe(true);
  });
});

describe("Canvas2DRenderer — 原理图", () => {
  it("寄存器画方框、引脚与时钟三角", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("schematic");
    const placed = add(empty, "register", "acc", { x: 100, y: 100 });
    renderer.setScene(scene(placed.doc, { style: "schematic" }));
    renderer.flush();
    expect(calls.some((call) => call.name === "strokeRect")).toBe(true);
    expect(calls.some((call) => call.name === "lineTo")).toBe(true);
    expect(calls.filter((call) => call.name === "fillText").length).toBeGreaterThan(0);
    const names = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(names).toContain("d[7:0]");
    expect(names).toContain("clk");
  });

  it("时钟线画虚线，总线画位宽标注", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("schematic-nets");
    const clock = add(empty, "io", "clk_in", { x: 0, y: 0 }, { ioDirection: "input" });
    let doc = clock.doc;
    const register = add(doc, "register", "acc", { x: 400, y: 0 });
    doc = register.doc;
    doc = connect(doc, clock.block, "clk_in", register.block, "clk");
    renderer.setScene(scene(doc, { style: "schematic" }));
    renderer.flush();
    expect(calls.some((call) => call.name === "setLineDash" && Array.isArray(call.args[0])
      && (call.args[0] as number[]).join(",") === "4,3")).toBe(true);
  });

  it("多比特连线带 name[msb:lsb] 标注", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("bus");
    const din = add(empty, "io", "din", { x: 0, y: 0 }, { ioDirection: "input", width: 8 });
    let doc = din.doc;
    const register = add(doc, "register", "acc", { x: 400, y: 0 });
    doc = register.doc;
    doc = connect(doc, din.block, "din", register.block, "d");
    renderer.setScene(scene(doc, { style: "schematic" }));
    renderer.flush();
    const labels = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(labels).toContain("din[7:0]");
  });
});

describe("Canvas2DRenderer — 命中测试", () => {
  it("屏幕坐标 ↔ 世界坐标往返一致", () => {
    const { renderer } = makeRenderer();
    renderer.setScene(scene(singleBlock().doc, { viewport: { x: 40, y: 20, k: 2 } }));
    const world = renderer.screenToWorld({ x: 240, y: 220 });
    expect(world).toEqual({ x: 100, y: 100 });
    expect(renderer.worldToScreen(world)).toEqual({ x: 240, y: 220 });
  });

  it("块命中返回最上层块，空白处返回 null", () => {
    const { renderer } = makeRenderer();
    renderer.setScene(scene(singleBlock().doc));
    expect(renderer.hitTestBlock({ x: 150, y: 150 })).toBe("m1");
    expect(renderer.hitTestBlock({ x: 10, y: 10 })).toBeNull();
  });

  it("端口命中半径固定为屏幕 10px，不随缩放变化", () => {
    const { renderer } = makeRenderer();
    const { doc } = singleBlock();
    renderer.setScene(scene(doc, { viewport: { x: 0, y: 0, k: 3 } }));
    const hit = renderer.hitTestPort({ x: 305, y: 426 });
    expect(hit?.port).not.toBeUndefined();
    expect(hit?.direction).toBe("input");
    renderer.setScene(scene(doc, { viewport: { x: 0, y: 0, k: 1 } }));
    expect(renderer.hitTestPort({ x: 150, y: 142 })).toBeNull();
  });

  it("连线命中沿绘制路径判定", () => {
    const { renderer } = makeRenderer();
    const empty = emptyDoc("hitnet");
    const first = add(empty, "logic", "src", { x: 0, y: 0 });
    let doc = first.doc;
    const second = add(doc, "logic", "dst", { x: 400, y: 0 });
    doc = second.doc;
    doc = connect(doc, first.block, "y", second.block, "a");
    renderer.setScene(scene(doc));
    const net = doc.nets[doc.net_order[0] ?? ""];
    expect(net).toBeDefined();
    expect(renderer.hitTestNet({ x: 295, y: 62 }, 2)).toBe(net?.id);
    expect(renderer.hitTestNet({ x: 295, y: 400 }, 2)).toBeNull();
  });
});

describe("WebGL 占位", () => {
  it("调用即抛 UNSUPPORTED，而不是静默空画面", () => {
    const canvas = document.createElement("canvas");
    const renderer = new WebGLRenderer(canvas);
    expect(renderer.kind).toBe("webgl");
    expect(() => renderer.setScene(scene(singleBlock().doc))).toThrow(RendererUnavailableError);
    expect(() => renderer.flush()).toThrow(/not implemented/);
    expect(() => renderer.dispose()).not.toThrow();
  });
});
