/**
 * WebGL 渲染器：把同一份 `RenderScene` 挤成 3D 实体后交给 `ThreeViewer` 绘制。
 *
 * 契约（与 Canvas 2D 对齐，组件层不需要区分自己是 2D 还是 3D）：
 * - `setScene/invalidate/flush` 只描述"要重画"，几何重建按内容指纹节流，纯平移/缩放
 *   只动相机（可见区窗口有 padding，不会露出被裁掉的块）；
 * - 命中测试优先走 3D 射线（斜视角准确），未命中再回落到与 2D 完全相同的
 *   `hitTest*InScene`，因此"看得见"和"点得中"始终是同一套规则；
 * - 顶视（俯角 >= 87°）走轴对齐正交，投影与编辑器的 2D 视口逐像素等价；
 * - 拿不到 WebGL 上下文时 `createWebGLRenderer` 返回 null，由调用方显式降级到
 *   Canvas 2D；直接用 `new WebGLRenderer` 而上下文不可用时会抛
 *   `RendererUnavailableError`，绝不静默画一张空图冒充 3D。
 */
import { CANVAS_METRICS, type CanvasMetrics } from "./metrics";
import {
  STACK,
  buildBlockScene3D,
  pickIdToBlock,
  pickIdToNet,
} from "./scene3d";
import { hitTestBlockInScene, hitTestNetInScene, hitTestPortInScene, SceneQueryCache } from "./hitTest";
import { parseCssColor } from "./color";
import { paletteSignature } from "./palette";
import { LOD } from "../viewport";
import { ThreeViewer } from "../../gl/viewer";
import { TOP_PITCH_THRESHOLD } from "../../gl/camera";
import type { Pickable3D, Scene3D } from "../../gl/scene";
import type { Point, Rect } from "../types";
import type { HoverState, PortHit, RenderScene, Renderer } from "./types";

export class RendererUnavailableError extends Error {
  readonly code = "UNSUPPORTED";

  constructor(message = "WebGL context is unavailable in this browser; fall back to the canvas 2d renderer.") {
    super(message);
    this.name = "RendererUnavailableError";
  }
}

export interface WebGLRendererOptions {
  metrics?: CanvasMetrics;
  /** 相机角度（度）。缺省顶视，即与 2D 完全同一视角，切换不跳画面。 */
  view?: { yawDeg: number; pitchDeg: number };
  fovDeg?: number;
  maxLabels?: number;
  requestFrame?: (callback: FrameRequestCallback) => number;
  cancelFrame?: (handle: number) => void;
}

export interface WebGLRenderStats {
  triangles: number;
  segments: number;
  labels: number;
  droppedLabels: number;
  pickables: number;
  blocks: number;
  nets: number;
  ports: number;
  markers: number;
  /** 因顶点预算被降级成扁平块的数目（如实上报，不假装全画了）。 */
  skippedBlocks: number;
}

/** 可见区窗口挪动超过该比例才重建几何。 */
const REBUILD_SHIFT = 0.4;
const REBUILD_ZOOM_RATIO = 4 / 3;

/**
 * 对象身份 → 稳定编号。
 *
 * `String({})` 恒为 `"[object Object]"`，靠 join 拼对象是测不出内容变化的；
 * 文档/索引/选择都是不可变对象，编辑一次就换引用，所以身份变化即等价于"要重建"。
 * WeakMap 不阻止回收。
 */
const objectIds = new WeakMap<object, number>();
let nextObjectId = 0;

function identityOf(value: unknown): string {
  if (value === null || typeof value !== "object") {
    return String(value);
  }
  const known = objectIds.get(value);
  if (known !== undefined) {
    return String(known);
  }
  nextObjectId += 1;
  objectIds.set(value, nextObjectId);
  return String(nextObjectId);
}

/**
 * 当前比例落在哪些 LOD 档上。
 *
 * 指纹里只写 `Math.round(k * 8)` 会漏掉阈值穿越（0.23 → 0.24 同属一个 bucket，
 * 但端口这一档刚从"不画"变成"该画"），所以把每档的布尔状态单独记一项。
 */
function lodState(k: number): string {
  return [LOD.ports, LOD.nets, LOD.text, LOD.labels, LOD.detail, LOD.grid]
    .map((threshold) => (k >= threshold ? "1" : "0"))
    .join("");
}

function defaultRequestFrame(): ((callback: FrameRequestCallback) => number) | null {
  return typeof requestAnimationFrame === "function" ? (callback) => requestAnimationFrame(callback) : null;
}

function defaultCancelFrame(): ((handle: number) => void) | null {
  return typeof cancelAnimationFrame === "function" ? (handle) => cancelAnimationFrame(handle) : null;
}

interface BuildState {
  /** 内容指纹（对象身份拼接，O(1)，不遍历文档）。 */
  fingerprint: string;
  /** 构建时使用的视口中心与比例，用于判断可见区是否已经挪走。 */
  centerX: number;
  centerY: number;
  k: number;
}

function groundCenter(scene: RenderScene, width: number, height: number): { x: number; y: number } {
  const k = scene.viewport.k === 0 ? 1 : scene.viewport.k;
  return {
    x: (width / 2 - scene.viewport.x) / k,
    y: (height / 2 - scene.viewport.y) / k,
  };
}

export class WebGLRenderer implements Renderer {
  readonly kind = "webgl" as const;

  private readonly metrics: CanvasMetrics;
  private readonly requestFrame: ((callback: FrameRequestCallback) => number) | null;
  private readonly cancelFrame: ((handle: number) => void) | null;
  private readonly queryCache = new SceneQueryCache();
  private viewer: ThreeViewer | null;
  private scene: RenderScene | null = null;
  private built: Scene3D | null = null;
  private portHits = new Map<string, PortHit>();
  private build: BuildState | null = null;
  private buildStats = { blocks: 0, nets: 0, ports: 0, markers: 0, skippedBlocks: 0 };
  private width = 0;
  private height = 0;
  private dpr = 1;
  private dirty = true;
  private frame: number | null = null;
  private disposed = false;
  private view: { yawDeg: number; pitchDeg: number };

  constructor(canvas: HTMLCanvasElement, options: WebGLRendererOptions = {}) {
    this.metrics = options.metrics ?? CANVAS_METRICS;
    this.requestFrame = options.requestFrame ?? defaultRequestFrame();
    this.cancelFrame = options.cancelFrame ?? defaultCancelFrame();
    this.view = {
      yawDeg: options.view?.yawDeg ?? 0,
      pitchDeg: options.view?.pitchDeg ?? 90,
    };
    this.viewer = ThreeViewer.create(canvas, {
      fovDeg: options.fovDeg ?? 42,
      labelFont: undefined,
      maxLabels: options.maxLabels ?? 900,
      minZoom: 1e-4,
      maxZoom: 64,
    });
  }

  /** WebGL 是否真的可用；UI 据此显示"3D 不可用"而不是黑屏。 */
  get available(): boolean {
    return this.viewer !== null && this.viewer.supported;
  }

  get isTopDown(): boolean {
    return this.view.pitchDeg >= TOP_PITCH_THRESHOLD;
  }

  get stats(): WebGLRenderStats {
    const viewer = this.viewer?.stats;
    return {
      triangles: viewer?.triangles ?? 0,
      segments: viewer?.segments ?? 0,
      labels: viewer?.labels ?? 0,
      droppedLabels: viewer?.droppedLabels ?? 0,
      pickables: viewer?.pickables ?? 0,
      blocks: this.buildStats.blocks,
      nets: this.buildStats.nets,
      ports: this.buildStats.ports,
      markers: this.buildStats.markers,
      skippedBlocks: this.buildStats.skippedBlocks,
    };
  }

  setView(view: { yawDeg?: number; pitchDeg?: number }): void {
    const next = {
      yawDeg: view.yawDeg ?? this.view.yawDeg,
      pitchDeg: view.pitchDeg ?? this.view.pitchDeg,
    };
    if (next.yawDeg === this.view.yawDeg && next.pitchDeg === this.view.pitchDeg) {
      return;
    }
    this.view = next;
    // 倾角改变可见地面窗口，必须重建；同时清掉构建状态，别用旧窗口做判断。
    this.build = null;
    this.invalidate();
  }

  setScene(scene: RenderScene): void {
    const viewer = this.requireViewer();
    this.scene = scene;
    viewer.setBackground(parseCssColor(scene.palette.background));
    this.syncCamera(scene, viewer);
    this.invalidate();
  }

  setSize(cssWidth: number, cssHeight: number, dpr: number): void {
    const width = Number.isFinite(cssWidth) ? Math.max(0, cssWidth) : 0;
    const height = Number.isFinite(cssHeight) ? Math.max(0, cssHeight) : 0;
    const ratio = Number.isFinite(dpr) && dpr > 0 ? dpr : 1;
    if (width === this.width && height === this.height && ratio === this.dpr) {
      return;
    }
    this.width = width;
    this.height = height;
    this.dpr = ratio;
    this.viewer?.resize(width, height, ratio);
    this.build = null;
    this.invalidate();
  }

  /** 3D 不做脏区域局部重绘（整帧由 GPU 合成），region 参数仅为满足 Renderer 契约。 */
  invalidate(_region?: Rect): void {
    const viewer = this.viewer;
    // 上下文不可用时直接不排帧：否则 flush 会在 rAF 回调里抛 RendererUnavailableError，
    // 变成无人捕获的异步异常。同步入口（setScene/flush）才负责抛错。
    if (this.disposed || viewer === null || !viewer.supported) {
      return;
    }
    this.dirty = true;
    this.schedule();
  }

  flush(): void {
    if (this.disposed) {
      return;
    }
    const viewer = this.requireViewer();
    if (this.frame !== null) {
      this.cancelFrame?.(this.frame);
      this.frame = null;
    }
    const scene = this.scene;
    if (scene === null || this.width <= 0 || this.height <= 0) {
      return;
    }
    if (!this.dirty) {
      return;
    }
    this.dirty = false;
    viewer.resize(this.width, this.height, this.dpr);
    this.syncCamera(scene, viewer);
    if (this.needsRebuild(scene)) {
      const result = buildBlockScene3D(scene, {
        metrics: this.metrics,
        size: { width: this.width, height: this.height },
        view: this.view,
        uint32Indices: viewer.uint32Indices,
        cache: this.queryCache,
      });
      this.built = result.scene;
      this.portHits = result.portHits;
      this.buildStats = result.stats;
      const center = groundCenter(scene, this.width, this.height);
      this.build = {
        fingerprint: this.fingerprintOf(scene),
        centerX: center.x,
        centerY: center.y,
        k: scene.viewport.k,
      };
      viewer.setScene(result.scene);
    }
    viewer.render();
  }

  hitTestBlock(screen: Point, slack = 0): string | null {
    for (const entry of this.pickRoles(screen, slack, ["block-body", "block-title", "pin"])) {
      const id = pickIdToBlock(entry.id);
      if (id !== null) {
        return id;
      }
    }
    return hitTestBlockInScene(this.scene, screen, slack, this.queryCache);
  }

  hitTestNet(screen: Point, slack = 0): string | null {
    for (const entry of this.pickRoles(screen, slack, ["wire"])) {
      const id = pickIdToNet(entry.id);
      if (id !== null) {
        return id;
      }
    }
    return hitTestNetInScene(this.scene, screen, slack, this.metrics, this.queryCache);
  }

  hitTestPort(screen: Point, slack = 0): PortHit | null {
    for (const entry of this.pickRoles(screen, slack, ["port"])) {
      const hit = this.portHits.get(entry.id);
      if (hit !== undefined) {
        return hit;
      }
      // 拾取盒命中但映射表没有（例如超预算降级）：回落到 2D 端口命中，不猜 direction。
    }
    return hitTestPortInScene(this.scene, screen, slack, this.metrics);
  }

  /** 顶视与 2D 逐像素等价；斜视时取射线与地面（z=0）的交点。 */
  screenToWorld(screen: Point): Point {
    const viewer = this.viewer;
    if (viewer === null || this.scene === null) {
      return { x: screen.x, y: screen.y };
    }
    return viewer.camera.screenToGround(screen, 0);
  }

  worldToScreen(world: Point): Point {
    const viewer = this.viewer;
    if (viewer === null || this.scene === null) {
      return { x: world.x, y: world.y };
    }
    const projected = viewer.camera.projectPoint([world.x, -world.y, 0]);
    if (projected === null || !Number.isFinite(projected.x) || !Number.isFinite(projected.y)) {
      return { x: Number.NEGATIVE_INFINITY, y: Number.NEGATIVE_INFINITY };
    }
    return { x: projected.x, y: projected.y };
  }

  /** 沿地面轴平移（斜视时"抓住图纸"的方向），结果换算回 2D 视口交给编辑器。 */
  panGroundByPixels(dx: number, dy: number): { x: number; y: number; k: number } | null {
    const viewer = this.viewer;
    if (viewer === null || this.scene === null) {
      return null;
    }
    const before = { ...viewer.camera.toViewport2D() };
    viewer.camera.setAngles(this.view.yawDeg, this.view.pitchDeg);
    viewer.camera.fromViewport2D(this.scene.viewport);
    viewer.camera.panByPixels(dx, dy);
    const next = viewer.camera.toViewport2D();
    if (next.x === before.x && next.y === before.y) {
      return null;
    }
    this.invalidate();
    return next;
  }

  dispose(): void {
    if (this.disposed) {
      return;
    }
    this.disposed = true;
    if (this.frame !== null) {
      this.cancelFrame?.(this.frame);
      this.frame = null;
    }
    this.viewer?.dispose();
    this.viewer = null;
    this.scene = null;
    this.built = null;
    this.build = null;
    this.portHits.clear();
  }

  private syncCamera(scene: RenderScene, viewer: ThreeViewer): void {
    viewer.camera.setAngles(this.view.yawDeg, this.view.pitchDeg);
    viewer.camera.fromViewport2D(scene.viewport);
    const k = scene.viewport.k === 0 ? 1 : scene.viewport.k;
    const span = Math.max(this.width, this.height) / k;
    viewer.camera.setDepth(STACK.wire / 2, Math.max(span * 1.5, STACK.wireTop * 4));
  }

  private pickRoles(screen: Point, slack: number, roles: readonly string[]): Pickable3D[] {
    const viewer = this.viewer;
    const scene = this.scene;
    if (viewer === null || scene === null || scene.viewport.k <= 0) {
      return [];
    }
    const hits = viewer.pickAll(screen, {
      slack: Math.max(0, slack) / Math.max(scene.viewport.k, 1e-6),
      filter: (entry) => roles.includes(entry.role),
    });
    return hits.map((hit) => hit.entry);
  }

  private needsRebuild(scene: RenderScene): boolean {
    const build = this.build;
    if (build === null || this.built === null) {
      return true;
    }
    if (this.fingerprintOf(scene) !== build.fingerprint) {
      return true;
    }
    const k = scene.viewport.k === 0 ? 1 : scene.viewport.k;
    const center = groundCenter(scene, this.width, this.height);
    if (
      Math.abs(center.x - build.centerX) > (this.width / k) * REBUILD_SHIFT ||
      Math.abs(center.y - build.centerY) > (this.height / k) * REBUILD_SHIFT
    ) {
      return true;
    }
    return k < build.k / REBUILD_ZOOM_RATIO || k > build.k * REBUILD_ZOOM_RATIO;
  }

  private fingerprintOf(scene: RenderScene): string {
    return [
      identityOf(scene.doc),
      scene.scopeId,
      identityOf(scene.index),
      identityOf(scene.selection),
      hoverKey(scene.hover),
      identityOf(scene.issues),
      scene.style,
      paletteSignature(scene.palette),
      scene.showGrid,
      scene.showNetNames,
      Math.round(scene.viewport.k * 8),
      lodState(scene.viewport.k),
      this.view.pitchDeg,
      this.view.yawDeg,
      `${this.width}x${this.height}`,
    ].join("|");
  }

  private schedule(): void {
    if (this.frame !== null || this.requestFrame === null) {
      return;
    }
    this.frame = this.requestFrame(() => {
      this.frame = null;
      this.flush();
    });
  }

  private requireViewer(): ThreeViewer {
    if (this.disposed || this.viewer === null || !this.viewer.supported) {
      throw new RendererUnavailableError();
    }
    return this.viewer;
  }
}

function hoverKey(hover: HoverState): string {
  return `${hover.block}|${hover.net}|${hover.port?.block ?? ""}:${hover.port?.port ?? ""}`;
}

/**
 * 工厂：拿不到 WebGL 就返回 null，让调用方显式降级到 Canvas 2D，
 * 而不是留一张空白画布冒充 3D。
 */
export function createWebGLRenderer(
  canvas: HTMLCanvasElement | null,
  options: WebGLRendererOptions = {},
): WebGLRenderer | null {
  if (canvas === null) {
    return null;
  }
  const renderer = new WebGLRenderer(canvas, options);
  if (!renderer.available) {
    renderer.dispose();
    return null;
  }
  return renderer;
}
