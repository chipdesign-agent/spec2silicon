import { describe, expect, it } from "vitest";
import { ThreeViewer } from "./viewer";
import { SceneBuilder } from "./scene";
import { createFakeGL, attachFakeGL, type FakeGL } from "../../test/webglStub";
import type { ViewerOptions } from "./viewer";

function makeCanvas(): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = 800;
  canvas.height = 600;
  Object.defineProperty(canvas, "clientWidth", { configurable: true, value: 800 });
  Object.defineProperty(canvas, "clientHeight", { configurable: true, value: 600 });
  return canvas;
}

function makeViewer(
  options: ViewerOptions = {},
  fakeOptions: Parameters<typeof createFakeGL>[0] = {},
): { viewer: ThreeViewer | null; fake: FakeGL; canvas: HTMLCanvasElement } {
  const canvas = makeCanvas();
  const fake = createFakeGL(fakeOptions);
  attachFakeGL(canvas, fake);
  return { viewer: ThreeViewer.create(canvas, options), fake, canvas };
}

function sampleScene() {
  const builder = new SceneBuilder();
  builder.addBox(-50, -50, 100, 100, 0, 20, [1, 0, 0, 1], "block-body", { pickId: "b:1", detail: "u1" });
  builder.addSegment([-400, 0, -4], [400, 0, -4], [0, 1, 0, 1], "grid");
  builder.addLabel({ x: 0, y: 0, z: 30, text: "logic_a", sizePx: 12, color: [1, 1, 1, 1], align: "center", priority: 0 });
  return builder.finish();
}

/** 顶视 + 视口中心落在地面 (0,0)：屏幕 (400,300) 就是盒心，便于逐像素断言。 */
function makeTopViewer(): { viewer: ThreeViewer; fake: FakeGL } {
  const { viewer, fake } = makeViewer();
  if (viewer === null) {
    throw new Error("fake GL should yield a viewer");
  }
  viewer.resize(800, 600, 1);
  viewer.camera.setAngles(0, 90);
  viewer.camera.fromViewport2D({ x: 400, y: 300, k: 1 });
  return { viewer, fake };
}

describe("ThreeViewer.create 的诚实降级", () => {
  it("没有 canvas 时返回 null", () => {
    expect(ThreeViewer.create(null, {})).toBeNull();
  });

  it("着色器编译失败时 supported=false，绘制不产生任何三角形", () => {
    const { viewer, fake } = makeViewer({}, { failCompile: true });
    expect(viewer).not.toBeNull();
    expect(viewer?.supported).toBe(false);
    viewer?.setScene(sampleScene());
    expect(() => viewer?.render()).not.toThrow();
    expect(fake.countOf("drawElements")).toBe(0);
    expect(viewer?.stats.triangles).toBe(0);
    // 程序不可用时不假装画了字：一个都没画出去，但如实计入丢弃。
    expect(viewer?.stats.labels).toBe(0);
    expect(viewer?.stats.droppedLabels).toBeGreaterThan(0);
  });
});

describe("上传与绘制", () => {
  it("每个实体批一次 drawElements，三角形数与场景统计一致", () => {
    const { viewer, fake } = makeViewer();
    expect(viewer?.supported).toBe(true);
    const scene = sampleScene();
    viewer?.setScene(scene);
    fake.reset();
    viewer?.render();
    expect(fake.countOf("drawElements")).toBe(scene.solids.length);
    expect(viewer?.stats.triangles).toBe(scene.stats.triangles);
    expect(fake.countOf("drawArrays")).toBeGreaterThanOrEqual(scene.lines.length);
    expect(viewer?.stats.segments).toBe(scene.stats.segments);
  });

  it("开深度测试、关背面剔除（地面坐标翻转会把绕序翻过来）", () => {
    const { viewer, fake } = makeViewer();
    viewer?.setScene(sampleScene());
    fake.reset();
    viewer?.render();
    const names = fake.calls.map((call) => call.name);
    expect(names).toContain("enable");
    expect(names).toContain("disable");
    const disabled = fake.calls.filter((call) => call.name === "disable").map((call) => call.args[0]);
    expect(disabled).toContain(fake.gl.CULL_FACE);
  });

  it("背景色来自 Palette，透传成 clearColor 分量", () => {
    const { viewer, fake } = makeViewer({ background: [0.25, 0.5, 0.75, 1] });
    viewer?.setScene(sampleScene());
    fake.reset();
    viewer?.render();
    const clear = fake.calls.find((call) => call.name === "clearColor");
    expect(clear?.args).toEqual([0.25, 0.5, 0.75, 1]);
  });

  it("空场景只清屏，不画几何", () => {
    const { viewer, fake } = makeViewer();
    viewer?.setScene(new SceneBuilder().finish());
    fake.reset();
    viewer?.render();
    expect(fake.countOf("drawElements")).toBe(0);
    expect(fake.countOf("drawArrays")).toBe(0);
    expect(viewer?.stats.triangles).toBe(0);
  });

  it("换场景时释放旧缓冲，不无限累积显存", () => {
    const { viewer, fake } = makeViewer();
    viewer?.setScene(sampleScene());
    const created = fake.countOf("createBuffer");
    viewer?.setScene(sampleScene());
    expect(fake.countOf("deleteBuffer")).toBeGreaterThan(0);
    expect(fake.countOf("createBuffer")).toBeGreaterThan(created);
  });
});

describe("尺寸与上下文丢失", () => {
  it("resize 按 dpr 放大绘制缓冲并同步相机尺寸", () => {
    const { viewer, canvas } = makeViewer();
    viewer?.resize(640, 400, 2);
    expect(canvas.width).toBe(1280);
    expect(canvas.height).toBe(800);
    expect(viewer?.camera.width).toBe(640);
    expect(viewer?.camera.height).toBe(400);
  });

  it("上下文丢失时 render 直接返回（不提交任何调用）", () => {
    const { viewer, fake } = makeViewer({}, { contextLost: true });
    viewer?.setScene(sampleScene());
    fake.reset();
    viewer?.render();
    expect(fake.countOf("clear")).toBe(0);
    expect(fake.countOf("drawElements")).toBe(0);
  });
});

describe("射线拾取", () => {
  it("顶视下按屏幕像素命中拾取盒，空白处不命中", () => {
    const { viewer } = makeTopViewer();
    viewer.setScene(sampleScene());
    const hit = viewer.pick({ x: 400, y: 300 });
    expect(hit?.entry.id).toBe("b:1");
    expect(hit?.entry.detail).toBe("u1");
    expect(viewer.pick({ x: 40, y: 40 })).toBeNull();
  });

  it("pickAll 按距离升序返回同类候选，filter/limit 生效", () => {
    const { viewer } = makeTopViewer();
    const builder = new SceneBuilder();
    builder.addBox(-50, -50, 100, 100, 0, 20, [1, 0, 0, 1], "block-body", { pickId: "b:low" });
    builder.addBox(-50, -50, 100, 100, 30, 40, [0, 1, 0, 1], "block-body", { pickId: "b:high" });
    builder.addSegment([-400, 0, -4], [400, 0, -4], [0, 1, 0, 1], "grid");
    viewer.setScene(builder.finish());
    const hits = viewer.pickAll({ x: 400, y: 300 }, { filter: (entry) => entry.role === "block-body" });
    expect(hits.map((hit) => hit.entry.id)).toEqual(["b:high", "b:low"]);
    expect(viewer.pickAll({ x: 400, y: 300 }, { filter: (entry) => entry.role === "grid" })).toEqual([]);
    expect(viewer.pickAll({ x: 400, y: 300 }, { limit: 1 })).toHaveLength(1);
  });

  it("slack 让 1px 宽的端口柱也能点中", () => {
    const { viewer } = makeTopViewer();
    const builder = new SceneBuilder();
    builder.addBox(-2.5, -2.5, 5, 5, 0, 44, [1, 1, 1, 1], "port", { pickId: "p:1" });
    viewer.setScene(builder.finish());
    expect(viewer.pick({ x: 410, y: 300 })).toBeNull();
    expect(viewer.pick({ x: 410, y: 300 }, { slack: 12 })?.entry.id).toBe("p:1");
  });
});

describe("immutable scene batching", () => {
  function geometry(red = 1, x = 0, uint32Indices = true) {
    const b = new SceneBuilder({ uint32Indices });
    b.addBox(x, 0, 10, 10, 0, 1, [red, 0, 0, 1], "wire", { pickId: "one" });
    b.addBox(15, 0, 10, 10, 0, 1, [0, 1, 0, 1], "via", { pickId: "two" });
    b.addSegment([0, 0, 0], [1, 1, 0], [1, 1, 1, 1], "grid");
    b.addSegment([0, 0, 2], [1, 1, 2], [1, 1, 0, 1], "selection");
    return b.finish();
  }

  it("rebases indices, retains pick IDs, and only uploads changed channels", () => {
    const { viewer, fake } = makeViewer({ cacheGeometry: true });
    const scene = geometry();
    viewer!.setScene(scene);
    viewer!.render();
    expect(fake.countOf("drawElements")).toBe(1);
    expect(fake.countOf("drawArrays")).toBe(1);
    expect(viewer!.stats.triangles).toBe(scene.stats.triangles);
    expect(viewer!.stats.segments).toBe(2);
    expect(viewer!.sceneRef?.pickables.map(p => p.id)).toEqual(["one", "two"]);
    const index = fake.calls.find(c => c.name === "bufferData" && c.args[0] === fake.gl.ELEMENT_ARRAY_BUFFER);
    const [a, b] = scene.solids;
    expect(Array.from(index!.args[1] as Uint32Array)).toEqual([
      ...a!.indices, ...Array.from(b!.indices, i => i + a!.vertexCount),
    ]);
    fake.reset();
    viewer!.setScene(geometry());
    expect(fake.countOf("bufferData")).toBe(0);
    viewer!.setScene(geometry(0.5));
    expect(fake.countOf("bufferData")).toBe(1);
    viewer!.setScene(geometry(0.5, 2));
    expect(fake.countOf("bufferData")).toBe(2);
    expect(fake.countOf("createBuffer")).toBe(0);
    viewer!.setScene(new SceneBuilder().finish());
    expect(fake.countOf("deleteBuffer")).toBe(6);
    viewer!.dispose();
    expect(fake.countOf("deleteBuffer")).toBe(6);
  });

  it("keeps 16-bit batches separate and honors highlight depth state", () => {
    const { viewer, fake } = makeViewer({ cacheGeometry: true });
    viewer!.setScene(geometry(1, 0, false));
    viewer!.render();
    expect(fake.calls.filter(c => c.name === "drawElements").map(c => c.args[2]))
      .toEqual([fake.gl.UNSIGNED_SHORT, fake.gl.UNSIGNED_SHORT]);
    fake.reset();
    const scene = geometry();
    scene.solids[1]!.role = "highlight";
    viewer!.setScene(scene);
    viewer!.render();
    expect(fake.countOf("drawElements")).toBe(2);
    expect(fake.countOf("polygonOffset")).toBe(1);
    expect(fake.calls.filter(c => c.name === "drawElements").map(c => c.args[2]))
      .toEqual([fake.gl.UNSIGNED_INT, fake.gl.UNSIGNED_INT]);
  });
});

describe("dispose", () => {
  it("释放缓冲后 render/setScene 都成 no-op", () => {
    const { viewer, fake } = makeViewer();
    viewer?.setScene(sampleScene());
    viewer?.dispose();
    fake.reset();
    viewer?.render();
    viewer?.setScene(sampleScene());
    expect(fake.countOf("drawElements")).toBe(0);
    expect(fake.countOf("clear")).toBe(0);
    expect(() => viewer?.dispose()).not.toThrow();
  });
});
