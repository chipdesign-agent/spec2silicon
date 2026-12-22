import { describe, expect, it, vi } from "vitest";

import { attachFakeGL, createFakeGL, type FakeGL } from "../../test/webglStub";
import { LayerRegistry } from "./layers";
import { bboxOfPoints, emptyDesign, summarizeLayers, type PhysicalDesign, type PhysicalShape } from "./model";
import { PhysicalViewer, type PhysicalViewerOptions } from "./physicalViewer";
import { LAYER_GAP, physicalShapePickId, SHAPE_HEIGHT } from "./physicalScene";
import { ThreeViewer } from "../gl/viewer";
import type { Scene3D } from "../gl/scene";

/**
 * 物理查看器控制器的测试钉的是"接线与诚实性"，不是像素：
 * - 没有 WebGL / 着色器编译失败 → `create` 必须返回 null（界面才有依据显示不可用）；
 * - 几何只在设计或显示参数变化时重建，纯动相机不重建（真实产物一次构建数万实体）；
 * - 上下文中途丢掉 → 状态 `context-lost` 且停止排帧，不许留黑屏报"已渲染"；
 * - 坐标口径：屏幕↔数据库单位的 y 翻转必须与 `physicalGroundY` 一致，往返闭合。
 */

function makeCanvas(): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = 800;
  canvas.height = 600;
  Object.defineProperty(canvas, "clientWidth", { configurable: true, value: 800 });
  Object.defineProperty(canvas, "clientHeight", { configurable: true, value: 600 });
  return canvas;
}

type Harness = {
  viewer: PhysicalViewer | null;
  fake: FakeGL;
  canvas: HTMLCanvasElement;
  /** 手动驱动的帧队列：断言"排了几帧/取消了几帧"，不依赖 rAF 时序。 */
  pump(): number;
  pendingCount(): number;
  cancelled: number[];
};

function makeViewer(
  options: PhysicalViewerOptions = {},
  fakeOptions: Parameters<typeof createFakeGL>[0] = {},
): Harness {
  const canvas = makeCanvas();
  const fake = createFakeGL(fakeOptions);
  attachFakeGL(canvas, fake);
  const queue: FrameRequestCallback[] = [];
  let seq = 0;
  const cancelled: number[] = [];
  const viewer = PhysicalViewer.create(canvas, {
    ...options,
    requestFrame: (callback) => {
      queue.push(callback);
      seq += 1;
      return seq;
    },
    cancelFrame: (handle) => { cancelled.push(handle); },
    devicePixelRatio: () => 1,
  });
  return {
    viewer,
    fake,
    canvas,
    pump: () => {
      const callbacks = queue.splice(0, queue.length);
      for (const callback of callbacks) callback(Date.now());
      return callbacks.length;
    },
    pendingCount: () => queue.length,
    cancelled,
  };
}

type ShapeInit = Omit<PhysicalShape, "id" | "bbox" | "width" | "widthSource"> &
  Partial<Pick<PhysicalShape, "width" | "widthSource">>;

function mk(id: string, init: ShapeInit): PhysicalShape {
  const bbox = bboxOfPoints(init.points) ?? { minX: 0, minY: 0, maxX: 0, maxY: 0 };
  return { width: 0, widthSource: "explicit", ...init, id, bbox };
}

const rect = (minX: number, minY: number, maxX: number, maxY: number) => [
  { x: minX, y: minY },
  { x: maxX, y: minY },
  { x: maxX, y: maxY },
  { x: minX, y: maxY },
];

/** 与真实产物同构的最小设计：die + Metal1/Via1/Metal2 + 引脚 + TEXT，两根网络。 */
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
      points: [{ x: 1000, y: 1000 }, { x: 5000, y: 1000 }],
    }),
    mk("v1", { layer: "Via1", role: "via", kind: "polygon", net: "clk", points: rect(2900, 900, 3100, 1100) }),
    mk("m2", {
      layer: "Metal2",
      role: "wire",
      kind: "path",
      width: 200,
      widthSource: "explicit",
      net: "clk",
      points: [{ x: 1000, y: 1000 }, { x: 3000, y: 1000 }, { x: 3000, y: 9000 }],
    }),
    mk("pin", { layer: "Metal2", role: "pin", kind: "polygon", net: "din", points: rect(900, 9900, 1100, 10100) }),
    mk("lbl", { layer: "NAME", role: "text", kind: "text", points: [{ x: 400, y: 400 }], label: "u0" }),
  );
  design.ports = [
    { name: "clk", net: "clk", direction: "INPUT", use: "SIGNAL", layer: "Metal2", shapes: [design.shapes[3]!] },
    { name: "din", net: "din", direction: "INPUT", layer: "Metal2", shapes: [design.shapes[4]!] },
  ];
  design.layers = summarizeLayers(design);
  return design;
}

/** 顶视：与 2D 编辑器逐像素等价，且射线垂直向下，拾取结果唯一好断言。 */
function mountTop(options: PhysicalViewerOptions = {}, fakeOptions: Parameters<typeof createFakeGL>[0] = {}) {
  const harness = makeViewer(options, fakeOptions);
  if (harness.viewer === null) {
    throw new Error("fake GL should yield a viewer");
  }
  const viewer = harness.viewer;
  viewer.camera.setAngles(0, 90);
  return { ...harness, viewer };
}

const sceneOf = (viewer: PhysicalViewer): Scene3D => {
  const scene = viewer.scene;
  if (scene === null) {
    throw new Error("scene missing");
  }
  return scene;
};

/** dbu（y 朝上）→ 屏幕 CSS 像素。 */
function screenOfDbu(viewer: PhysicalViewer, x: number, y: number, z = 0): { x: number; y: number } {
  const point = viewer.camera.projectPoint([x, y, z]);
  if (point === null) {
    throw new Error("point behind camera");
  }
  return { x: point.x, y: point.y };
}

describe("PhysicalViewer.create 的诚实降级", () => {
  it("canvas 为 null 时直接返回 null", () => {
    expect(PhysicalViewer.create(null)).toBeNull();
  });

  it("浏览器给不出 WebGL 上下文时返回 null", () => {
    // 没有 attachFakeGL：jsdom 的 getContext("webgl2") 返回 null。
    expect(PhysicalViewer.create(makeCanvas())).toBeNull();
  });

  it("着色器编译失败也返回 null（而不是一个画不出东西的“成功”查看器）", () => {
    const harness = makeViewer({}, { failCompile: true });
    expect(harness.viewer).toBeNull();
    // 确实试过建上下文并编译过着色器，才能断定“不支持”而不是“未尝试”。
    expect(harness.fake.countOf("createShader")).toBeGreaterThan(0);
  });
});

describe("构建与排帧", () => {
  it("setDesign 只排一帧，flush 后统计与直接 buildPhysicalScene 完全一致", () => {
    const { viewer, pump, pendingCount } = mountTop({ state: { zScale: 1 } });
    const design = fixture();
    viewer.setDesign(design);
    expect(pendingCount()).toBe(1);
    expect(viewer.stats().built).toBe(false);
    expect(viewer.stats().scene).toBeNull();
    pump();
    const stats = viewer.stats();
    expect(stats.status).toBe("ok");
    expect(stats.scene).toMatchObject({ shapes: 6, drawn: 4, layers: 3, labels: 2, degenerate: 0, centerLines: 0 });
    expect(stats.scene?.zScale).toBe(1);
    expect(stats.drawn?.triangles).toBeGreaterThan(0);
    expect(stats.buildMs).toBeGreaterThanOrEqual(0);
    // 排完帧就不该再留悬挂帧，否则 rAF 会变成常驻循环。
    expect(pendingCount()).toBe(0);
  });

  it("切换标注和布局行只更新叠加层，换层后重新生成实体", () => {
    const { viewer, fake, pump } = mountTop({
      state: { showPlacementRows: true, showPortLabels: true, visibleLayers: new Set(["Metal1", "Metal2", "Via1", "NAME"]) },
    });
    const design = fixture();
    design.rows.push({ name: "r", site: "s", x: 0, y: 0, countX: 20, countY: 1, stepX: 10, stepY: 0, orientation: "N" });
    viewer.setDesign(design);
    pump();
    const initial = sceneOf(viewer);
    expect(initial.labels.map(l => l.text)).toContain("din");
    fake.reset();
    viewer.setState({ showPortLabels: false });
    pump();
    expect(sceneOf(viewer).solids).toBe(initial.solids);
    expect(sceneOf(viewer).pickables).toBe(initial.pickables);
    expect(sceneOf(viewer).labels.map(l => l.text)).toEqual(["u0"]);
    const staticUploads = () => fake.calls.filter(c => c.name === "bufferData" && c.args[2] === fake.gl.STATIC_DRAW);
    expect(staticUploads()).toHaveLength(0);
    viewer.setState({ showPlacementRows: false });
    pump();
    expect(sceneOf(viewer).stats.segments).toBe(initial.stats.segments - 1);
    expect(sceneOf(viewer).solids).toBe(initial.solids);
    expect(staticUploads()).toHaveLength(2);
    viewer.setState({ visibleLayers: new Set(["Metal1"]), showPortLabels: true });
    pump();
    expect(sceneOf(viewer).solids).not.toBe(initial.solids);
    expect(sceneOf(viewer).labels).toHaveLength(0);
    expect(sceneOf(viewer).pickables.map(p => p.id)).toEqual(["s:m1"]);
  });

  it("uses one instanced draw for rectangles and falls back when the box shader is unavailable", () => {
    const design = emptyDesign("def", "array");
    for (let i = 0; i < 256; i++) {
      const points = rect(i * 20, 5, i * 20 + 12, 25);
      if (i % 2) points.reverse();
      const wire = i % 3 === 0;
      design.shapes.push(mk(String(i), {
        layer: wire ? "Metal1" : "Via1",
        role: wire ? "wire" : "via",
        kind: wire ? "path" : "polygon",
        width: wire ? 4 : 0,
        points: wire ? points.slice(0, 2) : points,
      }));
    }
    const fast = mountTop();
    const fallback = makeViewer({}, { droppedAttribute: "aMin" });
    const slow = fallback.viewer!;
    for (const v of [fast.viewer, slow]) v.setDesign(design);
    fast.pump();
    fallback.pump();
    const result = sceneOf(fast.viewer);
    const reference = sceneOf(slow);
    expect(result.bounds).toEqual(reference.bounds);
    expect(result.pickables).toEqual(reference.pickables);
    expect(result.stats).toEqual(reference.stats);
    expect(fast.viewer.stats().drawn?.triangles).toBe(256 * 12);
    expect(slow.stats().drawn?.triangles).toBe(256 * 12);
    expect(fallback.fake.countOf("drawElementsInstanced")).toBe(0);
    expect(fallback.fake.countOf("drawElements")).toBe(1);
    const { fake, viewer, pump } = fast;
    expect(fake.calls.filter(c => c.name === "drawElementsInstanced").map(c => c.args[4])).toEqual([256]);
    expect(fake.calls.filter(c => c.name === "vertexAttribDivisor").map(c => c.args[1])).toEqual([1, 1, 1, 0, 0, 0]);
    fake.reset();
    viewer.setState({ display: { colors: { Via1: "#a044aa" } } });
    pump();
    expect(fake.calls.filter(c => c.name === "bufferData").map(c => (c.args[1] as Float32Array).length)).toEqual([256 * 4]);
    fake.reset();
    viewer.setDesign(fixture());
    pump();
    expect(fake.countOf("drawElementsInstanced")).toBe(0);
    expect(fake.countOf("drawElements")).toBe(1);
    expect(fake.countOf("deleteBuffer")).toBe(1);
    viewer.dispose();
    slow.dispose();
  });

  it("连续多次 setState 只重建一次几何", () => {
    const { viewer, fake, pump, pendingCount } = mountTop({ state: { zScale: 1 } });
    viewer.setDesign(fixture());
    pump();
    fake.reset();
    const uploads = vi.spyOn(ThreeViewer.prototype, "setScene");
    viewer.setState({ showPlacementRows: false });
    viewer.setState({ highlightNet: "clk" });
    viewer.setState({ selectedShapeIds: new Set(["pin"]) });
    expect(pendingCount()).toBe(1);
    pump();
    expect(uploads).toHaveBeenCalledTimes(1);
    uploads.mockRestore();
    expect(fake.countOf("createBuffer")).toBe(0);
    expect(fake.countOf("deleteBuffer")).toBe(0);
    expect(fake.countOf("drawElements")).toBe(1);
    expect(viewer.stats().drawn?.triangles).toBe(viewer.scene?.stats.triangles);
  });

  it("大图复用首帧与顶视缓冲区，越界或累计缩放后才更新几何", () => {
    vi.useFakeTimers();
    const builds = vi.spyOn(ThreeViewer.prototype, "setScene");
    const { viewer, fake, pump } = mountTop();
    try {
      const design = fixture();
      for (let i = 0; i < 12001; i++) {
        design.shapes.push(mk("small-" + i, {
          kind: "polygon", layer: "Metal1", role: "wire",
          points: rect(10000, 10000, 10001, 10001),
        }));
      }
      const settle = () => {
        pump();
        vi.advanceTimersByTime(150);
        pump();
      };
      viewer.setDesign(design);
      settle();
      expect(viewer.stats().scene?.skippedShapes).toBeGreaterThanOrEqual(12001);
      expect(fake.countOf("deleteBuffer")).toBe(0);
      expect(builds).toHaveBeenCalledTimes(1);
      builds.mockClear();
      viewer.zoomBy(2);
      settle();
      expect(builds).toHaveBeenCalledTimes(1);
      builds.mockClear();
      expect(fake.countOf("deleteBuffer")).toBe(0);
      viewer.panByPixels(30, 0);
      settle();
      viewer.zoomBy(1.1);
      settle();
      expect(builds).not.toHaveBeenCalled();
      expect(fake.countOf("deleteBuffer")).toBe(0);
      viewer.zoomBy(1.1);
      settle();
      expect(builds).toHaveBeenCalledTimes(1);
      builds.mockClear();
      expect(fake.countOf("deleteBuffer")).toBe(0);
      viewer.panByPixels(220, 0);
      pump();
      viewer.panByPixels(-220, 0);
      settle();
      expect(builds).not.toHaveBeenCalled();
      expect(fake.countOf("deleteBuffer")).toBe(0);
      viewer.panByPixels(220, 0);
      settle();
      expect(builds).toHaveBeenCalledTimes(1);
      builds.mockClear();
      expect(fake.countOf("deleteBuffer")).toBe(0);
      viewer.camera.setAngles(20, 45);
      viewer.invalidate();
      settle();
      expect(builds).toHaveBeenCalledTimes(1);
      builds.mockClear();
    } finally {
      viewer.dispose();
      builds.mockRestore();
      vi.useRealTimers();
    }
  });

  it("reduces physical pixel work during slow wheel frames and restores it after the last input", () => {
    vi.useFakeTimers();
    const { viewer, canvas, pump } = mountTop();
    try {
      const design = fixture();
      const shape = design.shapes[1]!;
      for (let i = 0; i < 12001; i++) design.shapes.push({ ...shape, id: `m1-${i}` });
      viewer.setDesign(design);
      pump();
      const width = canvas.width;
      const scene = viewer.scene;
      viewer.zoomBy(1.1);
      pump();
      const movingWidth = canvas.width;
      expect(movingWidth).toBeLessThan(width);
      for (let i = 0; i < 3; i++) {
        vi.advanceTimersByTime(40);
        viewer.zoomBy(1.1);
        pump();
      }
      expect(canvas.width).toBeLessThan(movingWidth);
      expect(viewer.scene).toBe(scene);
      vi.advanceTimersByTime(130);
      pump();
      expect(canvas.width).toBe(width);
      expect(viewer.scene).not.toBe(scene);
    } finally {
      viewer.dispose();
      vi.useRealTimers();
    }
  });

  it("纯平移/缩放不动几何：不重建、不重传", () => {
    const { viewer, fake, pump, pendingCount } = mountTop();
    viewer.setDesign(fixture());
    pump();
    fake.reset();
    viewer.panByPixels(20, 10);
    viewer.zoomBy(1.4);
    viewer.orbitByPixels(12, -4);
    expect(pendingCount()).toBe(1);
    pump();
    // 相机变化不应上传静态顶点或索引。
    expect(fake.countOf("deleteBuffer")).toBe(0);
    expect(fake.calls.filter(c => c.name === "bufferData" && c.args[2] === fake.gl.STATIC_DRAW)).toHaveLength(0);
    expect(fake.countOf("bufferData")).toBeGreaterThan(0); // 屏幕空间标注仍按相机更新。
  });

  it("同值 setState 是空操作：不排帧也不重建", () => {
    const { viewer, pump, pendingCount } = mountTop();
    viewer.setDesign(fixture());
    pump();
    viewer.setState({ highlightNet: "clk" });
    pump();
    pendingCount();
    viewer.setState({ highlightNet: "clk" });
    viewer.setState({ visibleLayers: null });
    expect(pendingCount()).toBe(0);
  });

  it("隐藏层会真的少画：drawn 随可见集合下降", () => {
    const { viewer, pump } = mountTop({ state: { zScale: 1 } });
    viewer.setDesign(fixture());
    pump();
    expect(viewer.stats().scene?.drawn).toBe(4);
    viewer.setState({ visibleLayers: new Set(["Metal2"]) });
    pump();
    expect(viewer.stats().scene?.drawn).toBe(2);
    expect(viewer.stats().scene?.layers).toBe(1);
  });

  it("setDesign(null) 回到空态：scene 统计清空且不画三角形", () => {
    const { viewer, fake, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    fake.reset();
    viewer.setDesign(null);
    pump();
    const stats = viewer.stats();
    expect(stats.status).toBe("empty");
    expect(stats.built).toBe(false);
    expect(stats.scene).toBeNull();
    expect(fake.countOf("drawElements")).toBe(0);
  });

  it("上下文丢掉时状态记为 context-lost 并停止排帧", () => {
    const { viewer, fake, pump, pendingCount } = mountTop({}, { contextLost: true });
    viewer.setDesign(fixture());
    pump();
    expect(viewer.stats().status).toBe("context-lost");
    expect(viewer.stats().drawn?.triangles ?? 0).toBe(0);
    fake.reset();
    viewer.panByPixels(10, 10);
    expect(pendingCount()).toBe(0);
    pump();
    expect(fake.countOf("deleteBuffer")).toBe(0);
  });

  it("dispose 取消未执行的帧，并不再接受新的绘制", () => {
    const { viewer, fake, cancelled, pendingCount } = mountTop();
    viewer.setDesign(fixture());
    viewer.panByPixels(4, 4);
    expect(pendingCount()).toBe(1);
    fake.reset();
    viewer.dispose();
    viewer.setDesign(fixture());
    viewer.invalidate();
    viewer.flush();
    expect(pendingCount()).toBe(1);      // 只留 dispose 前那一帧
    expect(cancelled).toEqual([1]);       // 排好的帧被取消
    expect(fake.countOf("createBuffer")).toBe(0);
  });
});

describe("相机", () => {
  it("首次构建自动取景，之后重建不再抢相机", () => {
    const { viewer, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    const first = viewer.stats().camera;
    expect(first.zoom).toBeGreaterThan(0);
    const moved = { ...first };
    viewer.zoomBy(2);
    pump();
    expect(viewer.stats().camera.zoom).toBeCloseTo(moved.zoom * 2, 6);
    viewer.setState({ showPortLabels: false });
    pump();
    expect(viewer.stats().camera.zoom).toBeCloseTo(moved.zoom * 2, 6);
  });

  it("换设计会重新取景", () => {
    const { viewer, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    const wide = viewer.stats().camera.zoom;
    const small = fixture();
    small.die = { minX: 0, minY: 0, maxX: 2000, maxY: 2000 };
    small.shapes.length = 0;
    small.shapes.push(mk("m1", {
      layer: "Metal1", role: "wire", kind: "path", width: 180, widthSource: "rule",
      points: [{ x: 0, y: 0 }, { x: 2000, y: 0 }],
    }));
    small.layers = summarizeLayers(small);
    viewer.setDesign(small);
    pump();
    expect(viewer.stats().camera.zoom).toBeGreaterThan(wide);
  });

  it("applyPreset 转角度并重新取景，fit 可手动复位", () => {
    const { viewer, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    viewer.applyPreset("front");
    pump();
    expect(viewer.camera.pitchDeg).toBeCloseTo(8, 3);
    viewer.fit();
    pump();
    expect(viewer.camera.isPreset("front")).toBe(true);
  });

  it("fit 后 die 中心落在画布中心，且世界 y 与物理 y 同号", () => {
    const { viewer, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    const center = screenOfDbu(viewer, 10000, 10000, 2000);
    expect(center.x).toBeCloseTo(400, 1);
    expect(center.y).toBeCloseTo(300, 1);
  });
});

describe("坐标口径", () => {
  it("测量点在 XY 平面往返，侧向视角不产生虚假距离", () => {
    const { viewer, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    const projected = viewer.projectMeasurePoint({ x: 3000, y: 9000 });
    expect(projected).not.toBeNull();
    const point = viewer.measurePlanePoint(projected!);
    expect(point?.x).toBeCloseTo(3000, 1);
    expect(point?.y).toBeCloseTo(9000, 1);
    viewer.camera.setAngles(0, 0);
    expect(viewer.measurePlanePoint({ x: 400, y: 300 })).toBeNull();
  });

  it("screenToDbu 与 projectPoint 往返闭合（y 不再翻第二次）", () => {
    const { viewer, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    for (const [x, y] of [[1000, 1000], [3000, 9000], [900, 10100]] as const) {
      const screen = screenOfDbu(viewer, x, y, 0);
      const back = viewer.screenToDbu(screen, 0);
      expect(back.x).toBeCloseTo(x, 1);
      expect(back.y).toBeCloseTo(y, 1);
    }
  });

  it("层面板的 z 区间与实体堆叠一致，且随 zScale 线性缩放", () => {
    const { viewer, pump } = mountTop({ state: { zScale: 1 } });
    viewer.setDesign(fixture());
    pump();
    const entries = viewer.layerEntries();
    const metal1 = entries.find((entry) => entry.name === "Metal1");
    expect(metal1).toMatchObject({ level: 3, role: "wire", visible: true, shapes: 1, vertices: 2 });
    expect(metal1?.zMin).toBe(3 * LAYER_GAP);
    expect(metal1?.zMax).toBe(3 * LAYER_GAP + SHAPE_HEIGHT);
    const scene = sceneOf(viewer);
    const pick = scene.pickables.find((entry) => entry.id === physicalShapePickId("m1"));
    expect(pick?.bounds.minZ).toBeCloseTo(metal1!.zMin, 3);
    viewer.setState({ zScale: 2 });
    pump();
    expect(viewer.layerEntries().find((entry) => entry.name === "Metal1")?.zMin).toBe(6 * LAYER_GAP);
  });

  it("层面板与画面共用可见性：默认隐藏 DIEAREA/NAME，只列出画得出的层", () => {
    const { viewer, pump } = mountTop({ state: { zScale: 1 } });
    viewer.setDesign(fixture());
    pump();
    const defaults = viewer.layerEntries();
    expect(defaults.map((entry) => entry.name)).toEqual(["DIEAREA", "Metal1", "Via1", "Metal2", "NAME"]);
    expect(defaults.filter((entry) => entry.visible).map((entry) => entry.name)).toEqual(["Metal1", "Via1", "Metal2"]);
    viewer.setState({ visibleLayers: new Set(["Metal2"]) });
    pump();
    expect(viewer.layerEntries().map((entry) => `${entry.name}:${entry.visible}`))
      .toEqual(["DIEAREA:false", "Metal1:false", "Via1:false", "Metal2:true", "NAME:false"]);
  });
});

describe("拾取", () => {
  it("顶视点击走线交点：命中最高层的 Metal2，而不是压在下面的 Via1", () => {
    const { viewer, pump } = mountTop({ state: { zScale: 1 } });
    viewer.setDesign(fixture());
    pump();
    const screen = screenOfDbu(viewer, 3000, 1000, 4000);
    const hit = viewer.pickAt(screen);
    expect(hit?.shapeId).toBe("m2");
    expect(hit?.detail).toContain("Metal2");
    expect(hit?.at.x).toBeCloseTo(3000, 0);
    expect(hit?.at.y).toBeCloseTo(1000, 0);
  });

  it("pickStack 按距离升序列出叠层，引脚单独点击只命中自己", () => {
    const { viewer, pump } = mountTop({ state: { zScale: 1 } });
    viewer.setDesign(fixture());
    pump();
    const stack = viewer.pickStack(screenOfDbu(viewer, 3000, 1000, 4000));
    expect(stack.map((entry) => entry.shapeId)).toEqual(["m2", "v1", "m1"]);
    const pin = viewer.pickStack(screenOfDbu(viewer, 1000, 10000, 5000));
    expect(pin.map((entry) => entry.shapeId)).toEqual(["pin"]);
  });

  it("点空白返回 null，不把 die 轮廓线当对象", () => {
    const { viewer, pump } = mountTop({ state: { zScale: 1 } });
    viewer.setDesign(fixture());
    pump();
    // die 上沿之外：那里只有贴地轮廓线，没有可拾取实体。
    expect(viewer.pickAt(screenOfDbu(viewer, 26000, 10000, 0))).toBeNull();
  });

  it("隐藏层之后点不到它的形状，slack 让近邻仍可命中", () => {
    const { viewer, pump } = mountTop({ state: { zScale: 1, visibleLayers: new Set(["Metal2"]) } });
    viewer.setDesign(fixture());
    pump();
    const viaScreen = screenOfDbu(viewer, 3000, 1000, 4000);
    expect(viewer.pickAt(viaScreen)?.shapeId).toBe("m2");
    // 走线端点之外的 Metal1：层已隐藏，拾取候选也不该出现。
    const m1Screen = screenOfDbu(viewer, 4500, 1000, 800);
    expect(viewer.pickAt(m1Screen)).toBeNull();
    expect(viewer.pickAt(m1Screen, { slack: 200 })).toBeNull();
  });

  it("高亮/选中只加轮廓线，不改实体颜色", () => {
    const { viewer, pump } = mountTop({ state: { zScale: 1 } });
    const design = fixture();
    viewer.setDesign(design);
    pump();
    const before = sceneOf(viewer);
    const beforeSolids = before.solids.reduce((sum, batch) => sum + batch.positions.length, 0);
    viewer.setState({ highlightNet: "din" });
    pump();
    const after = sceneOf(viewer);
    const selection = after.lines.find((batch) => batch.role === "selection");
    expect(selection).toBeDefined();
    expect((selection?.positions.length ?? 0) / 6).toBe(4);
    expect(after.solids.reduce((sum, batch) => sum + batch.positions.length, 0)).toBe(beforeSolids);
  });
});

describe("网络与形状索引", () => {
  it("netNames 去重且保序，shapeIdsOfNet 找出整根网络", () => {
    const { viewer, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    expect(viewer.netNames()).toEqual(["clk", "din"]);
    expect(viewer.netNames(1)).toEqual(["clk"]);
    expect(viewer.shapeIdsOfNet("clk")).toEqual(["m1", "v1", "m2"]);
    expect(viewer.shapeIdsOfNet("nope")).toEqual([]);
  });

  it("选中整根网络后每根走线都有描边", () => {
    const { viewer, pump } = mountTop();
    viewer.setDesign(fixture());
    pump();
    const ids = viewer.shapeIdsOfNet("clk");
    viewer.setState({ selectedShapeIds: new Set(ids) });
    pump();
    const selection = sceneOf(viewer).lines.find((batch) => batch.role === "selection");
    // m1 折线 1 段 + v1 矩形 4 段 + m2 折线 2 段
    expect((selection?.positions.length ?? 0) / 6).toBe(7);
  });

  it("没有设计时索引接口返回空而不是报错", () => {
    const { viewer } = mountTop();
    expect(viewer.netNames()).toEqual([]);
    expect(viewer.shapeIdsOfNet("clk")).toEqual([]);
    expect(viewer.layerEntries()).toEqual([]);
    expect(viewer.pickAt({ x: 10, y: 10 })).toBeNull();
  });

  it("注册表可注入：换映射表就换层名与颜色", () => {
    const registry = new LayerRegistry();
    vi.spyOn(registry, "fromName");
    const { viewer, pump } = mountTop({ registry, state: { zScale: 1 } });
    viewer.setDesign(fixture());
    pump();
    expect(registry.fromName).toHaveBeenCalled();
    expect(viewer.stats().scene?.drawn).toBe(4);
  });
});

describe("尺寸跟随容器", () => {
  it("容器变宽时重画到容器宽度，不被自己写回的像素钉死", () => {
    const { viewer, canvas } = mountTop();
    // 复现实测的卡死态：层面板折下去后容器已到 1200px，但 canvas 的布局宽
    // 仍停在首次量到的 249px（底层把像素写进了 style）。
    Object.defineProperty(canvas, "clientWidth", { configurable: true, value: 249 });
    const host = document.createElement("div");
    Object.defineProperty(host, "clientWidth", { configurable: true, value: 1200 });
    Object.defineProperty(host, "clientHeight", { configurable: true, value: 460 });
    host.appendChild(canvas);

    viewer.resize();
    expect(canvas.width).toBe(1200);
    expect(canvas.height).toBe(460);
  });

  it("canvas 不在任何容器里时退回量自身", () => {
    const { viewer, canvas } = mountTop();
    viewer.resize();
    // makeCanvas 给了 800×600 且无父节点：尺寸必须原样保持，不能缩成 0。
    expect(canvas.width).toBe(800);
    expect(canvas.height).toBe(600);
  });
});
