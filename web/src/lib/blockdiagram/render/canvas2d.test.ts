import { describe, expect, it } from "vitest";
import { emptyDoc } from "../doc";
import { lintScope } from "../lint";
import { addBlockOps, applyOps, connectOps } from "../ops";
import { buildSceneIndex } from "../spatial";
import { emptyHover } from "./types";
import { Canvas2DRenderer, createCanvas2DRenderer } from "./canvas2d";
import { CANVAS_METRICS, type CanvasMetrics } from "./metrics";
import { readPalette } from "./palette";
import { symbolFor } from "./symbols";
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
    set(_target, property, value) {
      if (typeof property === "string") {
        calls.push({ name: `set:${property}`, args: [value] });
      }
      return true;
    },
  }) as unknown as CanvasRenderingContext2D;
  return { ctx, calls };
}

function makeRenderer(width = 800, height = 600, metrics?: CanvasMetrics) {
  const { ctx, calls } = recordingContext();
  const canvas = document.createElement("canvas");
  Object.defineProperty(canvas, "getContext", { configurable: true, value: () => ctx });
  const renderer = new Canvas2DRenderer(canvas, {
    ...(metrics === undefined ? {} : { metrics }),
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
    showNetNames?: boolean;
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
    showNetNames: options.showNetNames ?? false,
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

describe("Canvas2DRenderer — 引脚与端口（B1）", () => {
  it("放大后不选中也能直接读出端口名与位宽", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("ports-full");
    const memory = add(empty, "memory", "storage_array", { x: 40, y: 40 });
    renderer.setScene(scene(memory.doc, { style: "schematic" }));
    renderer.flush();
    const labels = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(labels).toContain("storage_array");
    expect(labels).toContain("waddr[3:0]");
    expect(labels).toContain("wdata[7:0]");
    expect(labels).toContain("rdata[7:0]");
  });

  it("0.4 倍仍保留块名，但隐藏端口名（端口仍可命中）", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("ports-block");
    const memory = add(empty, "memory", "mem", { x: 40, y: 40 });
    const viewport = { x: 0, y: 0, k: 0.4 };
    renderer.setScene(scene(memory.doc, { style: "schematic", viewport }));
    renderer.flush();
    const labels = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(labels).toContain("mem");
    expect(labels.some((label) => String(label).includes("["))).toBe(false);
    const pin = { x: memory.block.x * viewport.k, y: (memory.block.y + CANVAS_METRICS.portRowStart) * viewport.k };
    expect(renderer.hitTestPort(pin)?.block).toBe(memory.block.id);
  });

  it("0.15 倍退化为色块：既不写文字也不描边框", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("ports-solid");
    const memory = add(empty, "memory", "storage_array", { x: 40, y: 40 });
    renderer.setScene(scene(memory.doc, { style: "schematic", viewport: { x: 0, y: 0, k: 0.15 } }));
    renderer.flush();
    expect(calls.some((call) => call.name === "fillText")).toBe(false);
    expect(calls.some((call) => call.name === "strokeRect")).toBe(false);
    expect(calls.some((call) => call.name === "fillRect")).toBe(true);
  });

  it("引脚短线从 SymbolDef 主体边缘画到槽位边缘", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("pins");
    const register = add(empty, "register", "acc", { x: 200, y: 100 });
    renderer.setScene(scene(register.doc, { style: "schematic" }));
    renderer.flush();
    const def = symbolFor(register.block, "schematic", CANVAS_METRICS);
    const pinY = register.block.y + CANVAS_METRICS.portRowStart;
    // 输入引脚：短路从 body.x 起、到槽位左边缘止。
    expect(calls.some((call) => call.name === "moveTo" && call.args[0] === register.block.x + def.body.x && call.args[1] === pinY)).toBe(true);
    expect(calls.some((call) => call.name === "lineTo" && call.args[0] === register.block.x && call.args[1] === pinY)).toBe(true);
    // 输出引脚：从 body 右边缘到槽位右边缘。
    const outIndex = register.block.ports.findIndex((port) => port.direction === "output");
    const outY = register.block.y + CANVAS_METRICS.portRowStart + outIndex * CANVAS_METRICS.portRowHeight;
    expect(calls.some((call) => call.name === "moveTo" && call.args[0] === register.block.x + def.body.x + def.body.width && call.args[1] === outY)).toBe(true);
    expect(calls.some((call) => call.name === "lineTo" && call.args[0] === register.block.x + CANVAS_METRICS.blockWidth && call.args[1] === outY)).toBe(true);
  });

  it("引脚长度取自 SymbolDef：换一组 metrics 后跟着变", () => {
    const metrics: CanvasMetrics = { ...CANVAS_METRICS, pinLength: 30 };
    const { renderer, calls } = makeRenderer(800, 600, metrics);
    const empty = emptyDoc("pins-metrics");
    const register = add(empty, "register", "acc", { x: 200, y: 100 });
    renderer.setScene(scene(register.doc, { style: "schematic" }));
    renderer.flush();
    expect(symbolFor(register.block, "schematic", metrics).body.x).toBe(30);
    const pinY = register.block.y + metrics.portRowStart;
    expect(calls.some((call) => call.name === "moveTo" && call.args[0] === 230 && call.args[1] === pinY)).toBe(true);
    expect(calls.some((call) => call.name === "lineTo" && call.args[0] === 200 && call.args[1] === pinY)).toBe(true);
  });

  it("门符号的端口名写在主体外侧，不挤在轮廓里", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("gate-ports");
    const gate = add(empty, "logic", "and_gate", { x: 100, y: 100 });
    renderer.setScene(scene(gate.doc, { style: "schematic" }));
    renderer.flush();
    const labels = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(labels).toContain("and_gate");
    expect(labels).toContain("a[7:0]");
    expect(labels).toContain("y[7:0]");
  });
});

describe("Canvas2DRenderer — 块类型视觉区分（B3）", () => {
  it("方框用 kind 令牌着色，并在右下角标出类型", () => {
    const { renderer, calls } = makeRenderer(1400, 700);
    let doc = emptyDoc("kinds");
    doc = add(doc, "memory", "mem", { x: 40, y: 40 }).doc;
    doc = add(doc, "fifo", "fifo0", { x: 300, y: 40 }).doc;
    doc = add(doc, "counter", "cnt", { x: 560, y: 40 }).doc;
    doc = add(doc, "register", "reg", { x: 820, y: 40 }).doc;
    doc = add(doc, "io", "din", { x: 1080, y: 40 }, { ioDirection: "input" }).doc;
    renderer.setScene(scene(doc, { style: "schematic" }));
    renderer.flush();
    const labels = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(labels).toContain("RAM");
    expect(labels).toContain("FIFO");
    expect(labels).toContain("CNT");
    expect(labels).toContain("REG");
    expect(labels).toContain("IN");
    const palette = readPalette();
    const fills = calls.filter((call) => call.name === "set:fillStyle").map((call) => call.args[0]);
    const strokes = calls.filter((call) => call.name === "set:strokeStyle").map((call) => call.args[0]);
    expect(fills).toContain(palette.kind.memory.fill);
    expect(strokes).toContain(palette.kind.memory.stroke);
  });

  it("0.4 倍仍按类型着色，但不写角标", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("kinds-block");
    const memory = add(empty, "memory", "mem", { x: 40, y: 40 });
    renderer.setScene(scene(memory.doc, { style: "schematic", viewport: { x: 0, y: 0, k: 0.4 } }));
    renderer.flush();
    const labels = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(labels).toContain("mem");
    expect(labels).not.toContain("RAM");
    const fills = calls.filter((call) => call.name === "set:fillStyle").map((call) => call.args[0]);
    expect(fills).toContain(readPalette().kind.memory.fill);
  });

  it("门与 Mux 复用标准轮廓，不画类型角标", () => {
    const { renderer, calls } = makeRenderer(800, 600);
    let doc = emptyDoc("std-symbols");
    doc = add(doc, "logic", "and_gate", { x: 40, y: 40 }).doc;
    doc = add(doc, "mux", "mux0", { x: 400, y: 40 }).doc;
    renderer.setScene(scene(doc, { style: "schematic" }));
    renderer.flush();
    const labels = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(labels).not.toContain("&");
    expect(labels).not.toContain("MUX");
  });
});

describe("Canvas2DRenderer — 总线与连接点（B2）", () => {
  it("多比特线更粗，用总线色并带斜杠位宽标注", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("bus-width");
    const din = add(empty, "io", "din", { x: 0, y: 0 }, { ioDirection: "input", width: 8 });
    let doc = din.doc;
    const register = add(doc, "register", "acc", { x: 400, y: 0 });
    doc = register.doc;
    doc = connect(doc, din.block, "din", register.block, "d");
    renderer.setScene(scene(doc, { style: "schematic" }));
    renderer.flush();
    const palette = readPalette();
    const widths = calls.filter((call) => call.name === "set:lineWidth").map((call) => call.args[0]);
    expect(widths).toContain(CANVAS_METRICS.busWidth);
    expect(widths).toContain(CANVAS_METRICS.wireWidth);
    expect(calls.some((call) => call.name === "set:strokeStyle" && call.args[0] === palette.bus)).toBe(true);
    const labels = calls.filter((call) => call.name === "fillText").map((call) => call.args[0]);
    expect(labels).toContain("din[7:0]");
  });

  it("位宽不匹配的线保持标红", () => {
    const { renderer, calls } = makeRenderer();
    const empty = emptyDoc("mismatch");
    const din = add(empty, "io", "din", { x: 0, y: 0 }, { ioDirection: "input", width: 8 });
    let doc = din.doc;
    const dout = add(doc, "io", "dout", { x: 400, y: 0 }, { ioDirection: "output", width: 4 });
    doc = dout.doc;
    doc = connect(doc, din.block, "din", dout.block, "dout");
    const issues = lintScope(doc, null);
    expect(issues.some((issue) => issue.code === "net-width" && issue.severity === "error")).toBe(true);
    renderer.setScene(scene(doc, { style: "schematic", issues }));
    renderer.flush();
    expect(calls.some((call) => call.name === "set:strokeStyle" && call.args[0] === readPalette().error)).toBe(true);
  });

  it("三条线共用端点画实心连接点，只有两条时不画", () => {
    const build = (count: number): RenderScene => {
      const empty = emptyDoc(`junction-${count}`);
      const source = add(empty, "io", "clk_in", { x: 0, y: 0 }, { ioDirection: "input" });
      let doc = source.doc;
      const registers: CanvasBlock[] = [];
      for (let index = 0; index < count; index += 1) {
        const placed = add(doc, "register", `r${index}`, { x: 400, y: index * 200 });
        doc = placed.doc;
        registers.push(placed.block);
      }
      for (const register of registers) {
        doc = connect(doc, source.block, "clk_in", register, "clk");
      }
      return scene(doc, { style: "schematic" });
    };
    const three = makeRenderer();
    three.renderer.setScene(build(3));
    three.renderer.flush();
    const dots = (calls: Call[]): number =>
      calls.filter((call) => call.name === "arc" && call.args[2] === CANVAS_METRICS.junctionRadius).length;
    expect(dots(three.calls)).toBe(1);
    const two = makeRenderer();
    two.renderer.setScene(build(2));
    two.renderer.flush();
    expect(dots(two.calls)).toBe(0);
  });
});

describe("Canvas2DRenderer — 连线可读性（B4）", () => {
  /** r0(0,0).q → and.a，r1(0,200).q → and.b：两条线共享 midX=295。 */
  function crossing(): { doc: CanvasDoc; nets: string[] } {
    const empty = emptyDoc("channels");
    const first = add(empty, "register", "r0", { x: 0, y: 0 });
    let doc = first.doc;
    const second = add(doc, "register", "r1", { x: 0, y: 200 });
    doc = second.doc;
    const dst = add(doc, "logic", "and_gate", { x: 400, y: 0 });
    doc = dst.doc;
    doc = connect(doc, first.block, "q", dst.block, "a");
    doc = connect(doc, second.block, "q", dst.block, "b");
    return { doc, nets: [...doc.net_order] };
  }

  it("共享竖直段的两条线被错到不同通道，命中也跟着通道走", () => {
    const { renderer, calls } = makeRenderer();
    const { doc, nets } = crossing();
    renderer.setScene(scene(doc, { style: "schematic" }));
    renderer.flush();
    const half = CANVAS_METRICS.channelStep / 2;
    const midX = (CANVAS_METRICS.blockWidth + 400) / 2;
    const xs = calls
      .filter((call) => call.name === "lineTo" || call.name === "moveTo")
      .map((call) => call.args[0]);
    expect(xs).toContain(midX - half);
    expect(xs).toContain(midX + half);
    const first = nets[0] ?? "";
    expect(renderer.hitTestNet({ x: midX - half, y: 72 }, 1)).toBe(first);
  });

  it("可选网名：高倍长单线写网名，关闭后不写", () => {
    const build = (): CanvasDoc => {
      const empty = emptyDoc("net-names");
      const source = add(empty, "register", "acc0", { x: 0, y: 0 }, { width: 1 });
      let doc = source.doc;
      const sink = add(doc, "register", "acc1", { x: 600, y: 0 }, { width: 1 });
      doc = sink.doc;
      return connect(doc, source.block, "q", sink.block, "d");
    };
    // 端口名写在块内（x < 300 或 x > 600）；网名写在两块的中间段。
    const netNames = (calls: Call[]): number =>
      calls.filter((call) => call.name === "fillText" && call.args[0] === "q"
        && typeof call.args[1] === "number" && call.args[1] > 300 && call.args[1] < 600).length;
    const on = makeRenderer();
    on.renderer.setScene(scene(build(), { style: "schematic", showNetNames: true }));
    on.renderer.flush();
    expect(netNames(on.calls)).toBe(1);

    const off = makeRenderer();
    off.renderer.setScene(scene(build(), { style: "schematic", showNetNames: false }));
    off.renderer.flush();
    expect(netNames(off.calls)).toBe(0);
  });
});

describe("Canvas2DRenderer — 选中联动（B5）", () => {
  /** r0(0,0).q → and.a、r1(0,200).q → and.b：选 r0 只会亮第一条，选网只留两端块。 */
  function pair(): { doc: CanvasDoc; first: CanvasBlock; other: CanvasBlock; nets: string[] } {
    const empty = emptyDoc("focus");
    const first = add(empty, "register", "r0", { x: 0, y: 0 }, { width: 1 });
    let doc = first.doc;
    const other = add(doc, "register", "r1", { x: 0, y: 200 }, { width: 1 });
    doc = other.doc;
    const dst = add(doc, "logic", "and_gate", { x: 400, y: 0 }, { width: 1 });
    doc = dst.doc;
    doc = connect(doc, first.block, "q", dst.block, "a");
    doc = connect(doc, other.block, "q", dst.block, "b");
    return { doc, first: first.block, other: other.block, nets: [...doc.net_order] };
  }

  it("选中块：相连线提到 accent + 悬停线宽，其余线淡出", () => {
    const { renderer, calls } = makeRenderer();
    const { doc, first } = pair();
    const palette = readPalette();
    renderer.setScene(scene(doc, { style: "schematic", selection: { blocks: [first.id], net: null } }));
    renderer.flush();
    // 单线相连后线宽提到 hoverWidth（选块自身的高亮用 selectedWidth，不会混淆）。
    const thickened = calls.filter((call) => call.name === "set:lineWidth" && call.args[0] === CANVAS_METRICS.hoverWidth);
    expect(thickened).toHaveLength(1);
    expect(calls.some((call) => call.name === "set:strokeStyle" && call.args[0] === palette.accent)).toBe(true);
    expect(calls.some((call) => call.name === "set:globalAlpha" && call.args[0] === 0.3)).toBe(true);
  });

  it("选中线：两端块画聚焦环与引脚圈，其余块与线淡出", () => {
    const { renderer, calls } = makeRenderer();
    const { doc, nets } = pair();
    const palette = readPalette();
    const netId = nets[0] ?? "";
    renderer.setScene(scene(doc, { style: "schematic", selection: { blocks: [], net: netId } }));
    renderer.flush();
    // 整条网用 selection 色；两端块各一圈、两个引脚各一圈，均用 accent。
    expect(calls.some((call) => call.name === "set:strokeStyle" && call.args[0] === palette.selection)).toBe(true);
    const accent = calls.filter((call) => call.name === "set:strokeStyle" && call.args[0] === palette.accent).length;
    expect(accent).toBeGreaterThanOrEqual(3);
    const pins = calls.filter(
      (call) => call.name === "arc" && call.args[2] === CANVAS_METRICS.portDiameter / 2 + 3,
    );
    expect(pins).toHaveLength(2);
    expect(calls.some((call) => call.name === "set:globalAlpha" && call.args[0] === 0.3)).toBe(true);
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

describe("WebGL 渲染器在不可用上下文下的降级", () => {
  it("同步入口抛 RendererUnavailableError，而不是静默留一张空画面", () => {
    const canvas = document.createElement("canvas");
    const renderer = new WebGLRenderer(canvas);
    expect(renderer.kind).toBe("webgl");
    expect(renderer.available).toBe(false);
    expect(() => renderer.setScene(scene(singleBlock().doc))).toThrow(RendererUnavailableError);
    expect(() => renderer.flush()).toThrow(RendererUnavailableError);
    expect(() => renderer.dispose()).not.toThrow();
  });
});
