import { describe, expect, it } from "vitest";
import { emptyDoc } from "../doc";
import { addBlockOps, applyOps, connectOps } from "../ops";
import { buildSceneIndex } from "../spatial";
import { emptyHover } from "./types";
import { readPalette } from "./palette";
import { portAnchor } from "./geometry";
import { CANVAS_METRICS } from "./metrics";
import { RendererUnavailableError, WebGLRenderer, createWebGLRenderer } from "./webgl";
import { createFakeGL, attachFakeGL, type FakeGL } from "../../../test/webglStub";
import type { CanvasBlock, CanvasDoc, Point, Viewport } from "../types";
import type { RenderScene, SymbolStyle } from "./types";
import type { ModuleKind } from "../../rtlDesign";

const SIZE = { width: 800, height: 600 };

function makeCanvas(): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  Object.defineProperty(canvas, "clientWidth", { configurable: true, value: SIZE.width });
  Object.defineProperty(canvas, "clientHeight", { configurable: true, value: SIZE.height });
  return canvas;
}

/**
 * 真 3D 分支需要假 GL：默认 jsdom 环境拿不到可用上下文，`createWebGLRenderer` 必然返回 null。
 */
function makeRenderer(
  view: { yawDeg: number; pitchDeg: number } = { yawDeg: 0, pitchDeg: 90 },
  fakeOptions: Parameters<typeof createFakeGL>[0] = {},
): { renderer: WebGLRenderer | null; fake: FakeGL; canvas: HTMLCanvasElement } {
  const canvas = makeCanvas();
  const fake = createFakeGL(fakeOptions);
  attachFakeGL(canvas, fake);
  const renderer = createWebGLRenderer(canvas, {
    view,
    requestFrame: () => 1,
    cancelFrame: () => undefined,
  });
  renderer?.setSize(SIZE.width, SIZE.height, 1);
  return { renderer, fake, canvas };
}

/** 只在 setScene 之后的静态上传里计数：高亮缓冲每帧都重传，混进来会让断言失去意义。 */
function staticUploads(fake: FakeGL): number {
  return fake.calls.filter(
    (call) => call.name === "bufferData" && call.args[2] === fake.gl.STATIC_DRAW,
  ).length;
}

function add(
  doc: CanvasDoc,
  kind: ModuleKind,
  name: string,
  at: Point,
  options: { width?: number } = {},
): { doc: CanvasDoc; block: CanvasBlock } {
  const result = addBlockOps(doc, null, kind, at, {
    name,
    ...(options.width === undefined ? {} : { width: options.width }),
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

/**
 * 场景底座：doc/index/selection/issues/palette 都固定为同一批对象引用，
 * 这样"换个视口再 setScene"才只测试视口移动，不会被对象身份干扰。
 */
function sceneBase(doc: CanvasDoc, style: SymbolStyle = "card"): Omit<RenderScene, "viewport"> {
  return {
    doc,
    scopeId: null,
    index: buildSceneIndex(doc, null),
    selection: { blocks: [], net: null },
    hover: emptyHover(),
    issues: [],
    style,
    palette: readPalette(),
    showGrid: false,
    showNetNames: false,
  };
}

function withViewport(base: Omit<RenderScene, "viewport">, viewport: Viewport): RenderScene {
  return { ...base, viewport };
}

function singleBlock(): { doc: CanvasDoc; block: CanvasBlock } {
  return add(emptyDoc("canvas"), "logic", "logic_a", { x: 100, y: 100 });
}

describe("createWebGLRenderer 的诚实降级", () => {
  it("没有 canvas 时返回 null", () => {
    expect(createWebGLRenderer(null)).toBeNull();
  });

  it("jsdom 里没有可用 WebGL：工厂返回 null，构造出来的实例标记不可用", () => {
    const renderer = new WebGLRenderer(makeCanvas(), {
      requestFrame: () => 1,
      cancelFrame: () => undefined,
    });
    expect(renderer.available).toBe(false);
    expect(createWebGLRenderer(makeCanvas())).toBeNull();
    // 不假装画了东西：统计全是 0。
    expect(renderer.stats.triangles).toBe(0);
    expect(renderer.stats.blocks).toBe(0);
    renderer.dispose();
  });

  it("上下文不可用时同步入口抛 RendererUnavailableError，异步入口不排帧", () => {
    const renderer = new WebGLRenderer(makeCanvas(), {
      requestFrame: () => {
        throw new Error("must not schedule a frame");
      },
      cancelFrame: () => undefined,
    });
    const { doc } = singleBlock();
    expect(() => renderer.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }))).toThrow(
      RendererUnavailableError,
    );
    expect(() => renderer.flush()).toThrow(RendererUnavailableError);
    // invalidate 若仍排帧，rAF 回调里的异常无人捕获 → 页面级未处理拒绝。
    expect(() => renderer.invalidate()).not.toThrow();
    renderer.dispose();
  });

  it("着色器编译失败时 available=false（不静默留一张空画布）", () => {
    const { renderer } = makeRenderer({ yawDeg: 0, pitchDeg: 90 }, { failCompile: true });
    expect(renderer).toBeNull();
  });

  it("无网格扩展（WebGL1 且缺 OES_element_index_uint）时仍可用", () => {
    const { renderer } = makeRenderer({ yawDeg: 0, pitchDeg: 90 }, { version: 1, uint32Extension: false });
    expect(renderer?.available).toBe(true);
    renderer?.dispose();
  });
});

describe("flush：绘制与重建节流", () => {
  it("首次 flush 挤出实体并绘制，统计如实反映块/端口/三角形", () => {
    const { renderer, fake } = makeRenderer();
    if (renderer === null) {
      throw new Error("fake GL should be available");
    }
    const { doc, block } = singleBlock();
    fake.reset();
    renderer.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    renderer.flush();
    expect(fake.countOf("drawElements")).toBeGreaterThan(0);
    expect(staticUploads(fake)).toBeGreaterThan(0);
    const stats = renderer.stats;
    expect(stats.blocks).toBe(1);
    expect(stats.ports).toBe(block.ports.length);
    expect(stats.triangles).toBeGreaterThan(0);
    expect(stats.pickables).toBeGreaterThan(0);
    expect(stats.skippedBlocks).toBe(0);
  });

  it("未标脏时再次 flush 不提交任何 GL 调用", () => {
    const { renderer, fake } = makeRenderer();
    const { doc } = singleBlock();
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    fake.reset();
    renderer?.flush();
    expect(fake.calls).toHaveLength(0);
  });

  it("可见区窗口内的小幅平移只动相机，不重新上传几何", () => {
    const { renderer, fake } = makeRenderer();
    const base = sceneBase(singleBlock().doc);
    renderer?.setScene(withViewport(base, { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    const uploads = staticUploads(fake);
    expect(uploads).toBeGreaterThan(0);
    fake.reset();
    // 800px 宽、k=1 时窗口阈值是 0.4 * 800 = 320 世界单位，平移 60px 远在窗口内。
    renderer?.setScene(withViewport(base, { x: -60, y: -20, k: 1 }));
    renderer?.flush();
    expect(staticUploads(fake)).toBe(0);
    expect(fake.countOf("drawElements")).toBeGreaterThan(0);
  });

  it("平移超出窗口（>40%）就重建几何，新窗口里的块才拿得到拾取盒", () => {
    const { renderer, fake } = makeRenderer();
    const near = add(emptyDoc("cull"), "logic", "logic_a", { x: 100, y: 100 });
    const far = add(near.doc, "logic", "logic_b", { x: 1200, y: 100 });
    const base = sceneBase(far.doc);
    renderer?.setScene(withViewport(base, { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    // 800px 宽、k=1 的可见窗口只有 x∈[-400,400]，远处的块根本不该进场景。
    expect(renderer?.stats.blocks).toBe(1);
    expect(renderer?.hitTestBlock({ x: 195, y: 132 })).toBe(near.block.id);
    fake.reset();
    // 往左拖 1000px，远超 0.4 * 800 的窗口余量，必须重建。
    renderer?.setScene(withViewport(base, { x: -1000, y: 0, k: 1 }));
    renderer?.flush();
    expect(staticUploads(fake)).toBeGreaterThan(0);
    expect(renderer?.stats.blocks).toBe(1);
    expect(renderer?.hitTestBlock({ x: 295, y: 132 })).toBe(far.block.id);
  });

  it("换文档内容会重建：对象身份变了就不能沿用旧几何", () => {
    const { renderer, fake } = makeRenderer();
    const first = singleBlock();
    renderer?.setScene(withViewport(sceneBase(first.doc), { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    expect(renderer?.stats.blocks).toBe(1);
    fake.reset();
    const moved = add(first.doc, "logic", "logic_b", { x: 600, y: 400 });
    renderer?.setScene(withViewport(sceneBase(moved.doc), { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    expect(staticUploads(fake)).toBeGreaterThan(0);
    expect(renderer?.stats.blocks).toBe(2);
  });

  it("跨越 LOD 阈值（0.23 → 0.24）即使比例 bucket 不变也必须重建出端口", () => {
    const { renderer } = makeRenderer();
    const { doc, block } = singleBlock();
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 0.23 }));
    renderer?.flush();
    expect(renderer?.stats.ports).toBe(0);
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 0.24 }));
    renderer?.flush();
    expect(renderer?.stats.ports).toBe(block.ports.length);
  });

  it("setView 改倾角强制重建，并切换 isTopDown", () => {
    const { renderer, fake } = makeRenderer();
    const base = sceneBase(singleBlock().doc);
    expect(renderer?.isTopDown).toBe(true);
    renderer?.setScene(withViewport(base, { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    fake.reset();
    renderer?.setView({ pitchDeg: 55 });
    expect(renderer?.isTopDown).toBe(false);
    renderer?.flush();
    expect(staticUploads(fake)).toBeGreaterThan(0);
    // 同角度重复设置是 no-op，不该把场景标脏。
    fake.reset();
    renderer?.setView({ pitchDeg: 55 });
    expect(fake.calls).toHaveLength(0);
  });

  it("没有场景或尺寸非正时 flush 不画任何东西", () => {
    const { renderer, fake } = makeRenderer();
    fake.reset();
    renderer?.flush();
    expect(fake.countOf("drawElements")).toBe(0);
    const { doc } = singleBlock();
    renderer?.setSize(0, 0, 1);
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    fake.reset();
    renderer?.flush();
    expect(fake.countOf("drawElements")).toBe(0);
  });
});

describe("命中测试：3D 射线优先，未命中回落 2D", () => {
  it("顶视下块体中心命中同一块，空白处不命中", () => {
    const { renderer } = makeRenderer();
    const { doc, block } = singleBlock();
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    expect(renderer?.hitTestBlock({ x: 195, y: 132 })).toBe(block.id);
    expect(renderer?.hitTestBlock({ x: 780, y: 30 })).toBeNull();
  });

  it("还没构建几何时（未 flush）仍然点得中——回落路径与 2D 同源", () => {
    const { renderer } = makeRenderer();
    const { doc, block } = singleBlock();
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    expect(renderer?.hitTestBlock({ x: 195, y: 132 })).toBe(block.id);
  });

  it("端口命中带 direction，且锚点与 2D portAnchor 一致", () => {
    const { renderer } = makeRenderer();
    const { doc, block } = singleBlock();
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    const first = block.ports[0];
    if (first === undefined) {
      throw new Error("gold block must have ports");
    }
    const anchor = portAnchor(block, first.id, "card", { metrics: CANVAS_METRICS });
    expect(anchor).not.toBeNull();
    const hit = renderer?.hitTestPort({ x: anchor?.pin.x ?? 0, y: anchor?.pin.y ?? 0 });
    expect(hit?.block).toBe(block.id);
    expect(hit?.port).toBe(first.id);
    expect(hit?.direction).toBe(first.direction);
  });

  it("斜视下穿过挤出体的射线仍命中同一块（拾取盒带 z 方向厚度）", () => {
    const { renderer } = makeRenderer({ yawDeg: 20, pitchDeg: 55 });
    const { doc, block } = singleBlock();
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    const center = renderer?.worldToScreen({ x: 195, y: 132 }) ?? { x: NaN, y: NaN };
    expect(Number.isFinite(center.x)).toBe(true);
    expect(renderer?.hitTestBlock(center)).toBe(block.id);
  });

  it("网线中点命中 net id，落在线上的空白处不误判成块", () => {
    const { renderer } = makeRenderer();
    const empty = emptyDoc("hitnet");
    const src = add(empty, "logic", "src", { x: 0, y: 0 });
    const dst = add(src.doc, "logic", "dst", { x: 400, y: 0 });
    const doc = connect(dst.doc, src.block, "y", dst.block, "a");
    const netId = doc.net_order[0] ?? "";
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    expect(renderer?.stats.nets).toBe(1);
    const mid = { x: 295, y: 62 };
    expect(renderer?.hitTestNet(mid, 2)).toBe(netId);
    expect(renderer?.hitTestBlock(mid)).toBeNull();
  });
});

describe("屏幕/世界换算与 2D 逐像素等价", () => {
  it("顶视 worldToScreen 等于 screen = world * k + (x, y)，且可往返", () => {
    const { renderer } = makeRenderer();
    const viewport: Viewport = { x: 120, y: -40, k: 0.5 };
    renderer?.setScene(withViewport(sceneBase(singleBlock().doc), viewport));
    renderer?.flush();
    for (const world of [{ x: 0, y: 0 }, { x: 195, y: 132 }, { x: -800, y: 900 }] as const) {
      const screen = renderer?.worldToScreen(world) ?? { x: NaN, y: NaN };
      expect(screen.x).toBeCloseTo(world.x * viewport.k + viewport.x, 3);
      expect(screen.y).toBeCloseTo(world.y * viewport.k + viewport.y, 3);
      const back = renderer?.screenToWorld(screen) ?? { x: NaN, y: NaN };
      expect(back.x).toBeCloseTo(world.x, 3);
      expect(back.y).toBeCloseTo(world.y, 3);
    }
  });

  it("斜视下屏幕点对应射线与地面的交点，不再等价于 2D 恒等映射", () => {
    const viewport: Viewport = { x: 0, y: 0, k: 1 };
    const screen = { x: 400, y: 120 };
    // 2D 映射：world = (screen - offset) / k
    const flat = { x: screen.x - viewport.x, y: screen.y - viewport.y };
    const { renderer } = makeRenderer({ yawDeg: 0, pitchDeg: 55 });
    renderer?.setScene(withViewport(sceneBase(singleBlock().doc), viewport));
    renderer?.flush();
    const ground = renderer?.screenToWorld(screen) ?? { x: NaN, y: NaN };
    expect(Math.abs(ground.x - flat.x) > 1 || Math.abs(ground.y - flat.y) > 1).toBe(true);
  });

  it("panGroundByPixels 在顶视退化为 2D 平移，零位移返回 null", () => {
    const { renderer } = makeRenderer();
    const viewport: Viewport = { x: -300, y: 80, k: 0.8 };
    renderer?.setScene(withViewport(sceneBase(singleBlock().doc), viewport));
    renderer?.flush();
    expect(renderer?.panGroundByPixels(0, 0)).toBeNull();
    const next = renderer?.panGroundByPixels(30, -20);
    expect(next?.x).toBeCloseTo(viewport.x + 30, 4);
    expect(next?.y).toBeCloseTo(viewport.y - 20, 4);
    expect(next?.k).toBeCloseTo(viewport.k, 6);
  });

  it("没有场景时换算退化为透传，panGroundByPixels 返回 null（不崩）", () => {
    const { renderer } = makeRenderer();
    expect(renderer?.screenToWorld({ x: 12, y: 7 })).toEqual({ x: 12, y: 7 });
    expect(renderer?.worldToScreen({ x: 12, y: 7 })).toEqual({ x: 12, y: 7 });
    expect(renderer?.panGroundByPixels(10, 10)).toBeNull();
  });
});

describe("生命周期", () => {
  it("dispose 后 flush 不再画，重复 dispose 幂等", () => {
    const { renderer, fake } = makeRenderer();
    const { doc } = singleBlock();
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    renderer?.flush();
    renderer?.dispose();
    fake.reset();
    renderer?.invalidate();
    renderer?.dispose();
    expect(fake.calls).toHaveLength(0);
    expect(renderer?.available).toBe(false);
  });

  it("上下文丢失时 render 直接返回，不提交绘制", () => {
    const { renderer, fake } = makeRenderer({ yawDeg: 0, pitchDeg: 90 }, { contextLost: true });
    const { doc } = singleBlock();
    renderer?.setScene(withViewport(sceneBase(doc), { x: 0, y: 0, k: 1 }));
    fake.reset();
    renderer?.flush();
    expect(fake.countOf("drawElements")).toBe(0);
    expect(fake.countOf("clear")).toBe(0);
  });
});
