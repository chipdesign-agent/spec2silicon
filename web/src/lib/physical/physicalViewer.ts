/**
 * 物理版图 3D 查看器控制器：`PhysicalDesign` → WebGL 场景 + 轨道相机 + 拾取。
 *
 * 与 `lib/blockdiagram/render/webgl.ts` 的分工：那边服务块图编辑器（沿用文档坐标、
 * LOD 与 2D 命中规则），这里服务版图查看器（数据库单位、按真实层堆叠、层可见性与
 * 网络高亮决定几何）。两者共用 `ThreeViewer` / `OrbitCamera`，不重复造渲染层。
 *
 * 三条诚实性约束：
 * 1. 拿不到 WebGL 上下文（或着色器编译失败）时 `PhysicalViewer.create` 返回 null，
 *    界面必须显示「3D 不可用」，不允许用截图或占位方块冒充 3D 结果。
 * 2. 上下文跑中途丢掉（上传抛错 / `isContextLost`）→ 状态记为 `context-lost`
 *    并停止排帧，界面据此提示；不能留一块黑屏还报「已渲染」。
 * 3. 几何只在 design 或显示参数真的变化时重建，平移/缩放只动相机——真实产物一次
 *    构建是数万实体，把它挂在 pointermove 上等于自毁。构建耗时如实带在 stats 里。
 */
import { ThreeViewer, type ViewerStats } from "../gl/viewer";
import { emptyBox3, type Scene3D } from "../gl/scene";
import type { CameraPresetName } from "../gl/camera";
import { parseCssColor, type RgbaColor } from "../blockdiagram/render/color";
import { LayerRegistry } from "./layers";
import type { PhysicalBBox, PhysicalDesign } from "./model";
import {
  buildPhysicalScene,
  withPhysicalOverlays,
  type PhysicalSceneResult,
  physicalLayerEntries,
  PHYSICAL_LABEL_BUDGET,
  shapeIdFromPickId,
  type PhysicalLayerEntry,
  type PhysicalSceneStats,
} from "./physicalScene";

export type PhysicalViewerStatus = "empty" | "ok" | "context-lost";

/** 会影响几何的显示参数；相机不在内（动相机不重建场景）。 */
export interface PhysicalViewerState {
  display?: import("./spatial").Display;
  /** null = 按各层 `defaultVisible`；否则只显示集合内的层名。 */
  visibleLayers: ReadonlySet<string> | null;
  /** null = 按设计尺寸自适应（`autoZScale`）。 */
  zScale: number | null;
  highlightNet: string | null;
  selectedShapeIds: ReadonlySet<string> | null;
  showPlacementRows: boolean;
  showPortLabels: boolean;
}

export const DEFAULT_PHYSICAL_VIEWER_STATE: PhysicalViewerState = {
  visibleLayers: null,
  zScale: null,
  highlightNet: null,
  selectedShapeIds: null,
  showPlacementRows: true,
  showPortLabels: true, display: {},
};

export interface PhysicalViewerOptions {
  registry?: LayerRegistry;
  /** 清屏色（CSS 颜色串）；必须来自主题令牌，不在此处写死。 */
  background?: string;
  maxShapes?: number;
  maxLabels?: number;
  fovDeg?: number;
  state?: Partial<PhysicalViewerState>;
  requestFrame?: (callback: FrameRequestCallback) => number;
  cancelFrame?: (handle: number) => void;
  devicePixelRatio?: () => number;
}

/** 拾取命中：形状 id + 一行说明 + 数据库单位坐标（y 朝上，与 DEF/GDS 一致）。 */
export interface PhysicalPick {
  shapeId: string;
  detail: string;
  role: string;
  at: { x: number; y: number };
  height: number;
}

export interface PhysicalViewerStats {
  status: PhysicalViewerStatus;
  /** 场景是否已构建（未构建时 `scene` 为 null，界面应显示空态而不是 0）。 */
  built: boolean;
  buildMs: number;
  scene: PhysicalSceneStats | null;
  drawn: ViewerStats | null;
  camera: { x: number; y: number; zoom: number; yawDeg: number; pitchDeg: number };
  /** XY envelope currently visible through the camera, used to request DEF tiles after motion. */
  viewport: PhysicalBBox;
}

const FIT_PADDING_PX = 48;

function defaultRequestFrame(): (callback: FrameRequestCallback) => number {
  if (typeof requestAnimationFrame === "function") {
    return (callback) => requestAnimationFrame(callback);
  }
  return (callback) => setTimeout(() => callback(Date.now()), 16) as unknown as number;
}

function defaultCancelFrame(): (handle: number) => void {
  if (typeof cancelAnimationFrame === "function") {
    return (handle) => cancelAnimationFrame(handle);
  }
  return (handle) => clearTimeout(handle as unknown as ReturnType<typeof setTimeout>);
}

export class PhysicalViewer {
  private readonly viewer: ThreeViewer;
  private readonly registry: LayerRegistry;
  private readonly background: RgbaColor | undefined;
  private readonly maxShapes?: number;
  private readonly maxLabels: number;
  private readonly requestFrame: (callback: FrameRequestCallback) => number;
  private readonly cancelFrame: (handle: number) => void;
  private readonly readDpr: () => number;
  private state: PhysicalViewerState;
  private design: PhysicalDesign | null = null;
  private sceneStats: PhysicalSceneStats | null = null;
  private dirty = true;
  private baseScene?: PhysicalSceneResult;
  /** 需要重新取景：换设计、换视角预设、手动 fit。与 `dirty` 分开，因为纯转视角不重建几何。 */
  private needsFit = true;
  private buildMs = 0;
  private status: PhysicalViewerStatus = "empty";
  private frame: number | null = null;
  private disposed = false;

  private constructor(options: PhysicalViewerOptions, viewer: ThreeViewer) {
    this.viewer = viewer;
    this.registry = options.registry ?? new LayerRegistry();
    this.background = options.background === undefined ? undefined : parseCssColor(options.background, 1);
    this.maxShapes = options.maxShapes;
    this.maxLabels = options.maxLabels ?? PHYSICAL_LABEL_BUDGET;
    this.requestFrame = options.requestFrame ?? defaultRequestFrame();
    this.cancelFrame = options.cancelFrame ?? defaultCancelFrame();
    this.readDpr = options.devicePixelRatio ?? defaultDevicePixelRatio;
    this.state = { ...DEFAULT_PHYSICAL_VIEWER_STATE, ...options.state };
    if (this.background !== undefined) {
      this.viewer.setBackground(this.background);
    }
  }

  /** 拿不到可用 WebGL 时返回 null：调用方必须显式降级，不得画占位图冒充。 */
  static create(canvas: HTMLCanvasElement | null, options: PhysicalViewerOptions = {}): PhysicalViewer | null {
    if (canvas === null) {
      return null;
    }
    const viewer = ThreeViewer.create(canvas, {
      cacheGeometry: true,
      fovDeg: options.fovDeg ?? 42,
      maxLabels: options.maxLabels ?? PHYSICAL_LABEL_BUDGET,
      minZoom: 1e-5,
      maxZoom: 4000,
    });
    if (viewer === null || !viewer.supported) {
      viewer?.dispose();
      return null;
    }
    return new PhysicalViewer(options, viewer);
  }

  /**
   * 换清屏色（主题切换时由组件层喂 Palette 令牌的值）。
   * 只影响背景，不重建几何；解析不出来的字符串直接忽略，保持上一次的清屏色。
   */
  setBackgroundColor(raw: string | null): void {
    if (this.disposed) {
      return;
    }
    const color = raw === null ? undefined : parseCssColor(raw, 1);
    if (color === undefined) {
      return;
    }
    this.viewer.setBackground(color);
    this.invalidate();
  }

  get camera() {
    return this.viewer.camera;
  }

  /** 当前已上传的场景（未构建时 null）：状态栏与测试都读这个，不另存一份。 */
  get scene(): Scene3D | null {
    return this.viewer.sceneRef;
  }

  get currentDesign(): PhysicalDesign | null {
    return this.design;
  }

  get currentState(): PhysicalViewerState {
    return this.state;
  }

  resize(): void {
    const canvas = this.viewer.gl.canvas as HTMLCanvasElement | null;
    if (canvas === null || this.disposed) {
      return;
    }
    // 量容器而不是量 canvas：底层会把量到的像素写回 `canvas.style.width`，
    // 于是容器变宽（层面板折到下一行）时 canvas.clientWidth 已被自己钉死，永远回不来。
    const host = canvas.parentElement;
    const width = (host !== null ? host.clientWidth : 0) || canvas.clientWidth || canvas.width;
    const height = (host !== null ? host.clientHeight : 0) || canvas.clientHeight || canvas.height;
    if (width > 0 && height > 0) {
      this.viewer.resize(width, height, this.readDpr() * this.renderScale);
    }
  }

  /** 换一份设计：清掉旧几何与相机取景，下一次 flush 重新 fit。 */
  setDesign(design: PhysicalDesign | null, fit = true): void {
    if (this.disposed) {
      return;
    }
    this.design = design;
    this.needsFit = fit;
    this.markDirty();
  }

  setState(patch: Partial<PhysicalViewerState>): void {
    if (this.disposed) {
      return;
    }
    if (sameState(this.state, patch)) {
      return;
    }
    const b=patch.display?.focus;
    if(b && b!==this.state.display?.focus){
      this.needsFit=false;
      const cam=this.camera;
      cam.applyPreset("top");
      cam.setGroundTarget((b.minX+b.maxX)/2,-(b.minY+b.maxY)/2);
      cam.setZoom(0.65*Math.min(cam.width/Math.max(100,b.maxX-b.minX),cam.height/Math.max(100,b.maxY-b.minY)));
    }
    const { showPlacementRows, showPortLabels, ...geometry } = patch;
    const overlaysOnly = sameState(this.state, geometry);
    this.state = { ...this.state, ...patch };
    this.markDirty(overlaysOnly);
  }

  /** 层面板的单一数据源：与画面上真正画出来的层完全一致。 */
  layerEntries(): PhysicalLayerEntry[] {
    if (this.design === null) {
      return [];
    }
    return physicalLayerEntries(
      this.design,
      this.registry,
      this.state.visibleLayers,
      this.sceneStats?.zScale ?? this.state.zScale ?? 1,
    );
  }

  /** 当前设计里出现过的网络名（高亮下拉用），按形状顺序去重。 */
  netNames(limit = 400): string[] {
    if (this.design === null) {
      return [];
    }
    const seen: string[] = [];
    const used = new Set<string>();
    for (const shape of this.design.shapes) {
      const net = shape.net;
      if (net === undefined || net === "" || used.has(net)) {
        continue;
      }
      used.add(net);
      seen.push(net);
      if (seen.length >= limit) {
        break;
      }
    }
    return seen;
  }

  /** 某根网络包含的形状 id（点选走线即整根网络进 `selectedShapeIds`）。 */
  shapeIdsOfNet(net: string): string[] {
    if (this.design === null) {
      return [];
    }
    const ids: string[] = [];
    for (const shape of this.design.shapes) {
      if (shape.net === net) {
        ids.push(shape.id);
      }
    }
    return ids;
  }

  stats(): PhysicalViewerStats {
    const camera = this.viewer.camera;
    return {
      status: this.status,
      built: this.sceneStats !== null,
      buildMs: this.buildMs,
      scene: this.sceneStats,
      drawn: this.sceneStats === null ? null : this.viewer.stats,
      camera: {
        x: camera.gx,
        y: -camera.gy,
        zoom: camera.zoom,
        yawDeg: camera.yawDeg,
        pitchDeg: camera.pitchDeg,
      },
      viewport: this.cameraViewport(),
    };
  }

  private cameraViewport(): PhysicalBBox {
    const points = [
      { x: 0, y: 0 },
      { x: this.camera.width, y: 0 },
      { x: 0, y: this.camera.height },
      { x: this.camera.width, y: this.camera.height },
    ].map((point) => this.screenToDbu(point));
    return {
      minX: Math.min(...points.map((point) => point.x)),
      minY: Math.min(...points.map((point) => point.y)),
      maxX: Math.max(...points.map((point) => point.x)),
      maxY: Math.max(...points.map((point) => point.y)),
    };
  }

  /** 屏幕坐标 → 指定高度平面上的数据库坐标（y 已翻回物理口径，朝上为正）。 */
  screenToDbu(screen: { x: number; y: number }, height = 0): { x: number; y: number } {
    const ground = this.viewer.camera.screenToGround(screen, height);
    return { x: ground.x, y: -ground.y };
  }

  /** Measure on the XY plane. An edge-on ray has no reliable plane intersection. */
  measurePlanePoint(screen: { x: number; y: number }): { x: number; y: number } | null {
    const ray = this.viewer.camera.screenRay(screen);
    const dz = ray.direction[2];
    if (Math.abs(dz) < 0.02) return null;
    const distance = -ray.origin[2] / dz;
    if (!Number.isFinite(distance) || distance < 0) return null;
    return this.screenToDbu(screen);
  }

  projectMeasurePoint(point: { x: number; y: number }): { x: number; y: number } | null {
    return this.viewer.camera.projectPoint([point.x, point.y, 0]);
  }

  /**
   * 射线拾取。只接受物理形状批次（`s:` 前缀）——轮廓线、行基线一类的辅助几何
   * 没有独立可拾取语义，命中它们等于报出一个不存在的对象。
   */
  pickAt(screen: { x: number; y: number }, options: { slack?: number } = {}): PhysicalPick | null {
    const hit = this.viewer.pickAll(screen, {
      slack: options.slack ?? 0,
      filter: (entry) => shapeIdFromPickId(entry.id) !== null,
      limit: 1,
    })[0];
    if (hit === undefined) {
      return null;
    }
    const shapeId = shapeIdFromPickId(hit.entry.id);
    if (shapeId === null) {
      return null;
    }
    return {
      shapeId,
      detail: hit.entry.detail ?? "",
      role: hit.entry.role,
      // 世界 y 与物理 y 同号（`physicalGroundY` + `finish()` 的 flipY 已抵消），不能再翻一次。
      at: { x: hit.point[0], y: hit.point[1] },
      height: hit.point[2],
    };
  }

  /** 同一像素下的多个候选（叠层时按距离升序列出，供「这点上还有什么」用）。 */
  pickStack(screen: { x: number; y: number }, options: { slack?: number; limit?: number } = {}): PhysicalPick[] {
    const hits = this.viewer.pickAll(screen, {
      slack: options.slack ?? 0,
      limit: options.limit ?? 12,
      filter: (entry) => shapeIdFromPickId(entry.id) !== null,
    });
    const out: PhysicalPick[] = [];
    for (const hit of hits) {
      const shapeId = shapeIdFromPickId(hit.entry.id);
      if (shapeId === null) {
        continue;
      }
      out.push({
        shapeId,
        detail: hit.entry.detail ?? "",
        role: hit.entry.role,
        at: { x: hit.point[0], y: hit.point[1] },
        height: hit.point[2],
      });
    }
    return out;
  }

  panByPixels(dx: number, dy: number): void {
    this.viewer.camera.panByPixels(dx, dy);
    this.cameraMoved();
  }

  orbitByPixels(dx: number, dy: number): void {
    this.viewer.camera.orbitByPixels(dx, dy);
    this.cameraMoved();
  }

  zoomBy(factor: number, anchor?: { x: number; y: number }): void {
    this.viewer.camera.dollyBy(factor, anchor);
    this.cameraMoved();
  }

  /**
   * 视角预设。除转角度外还重新取景：front/side 的可见范围与俯视完全不同，
   * 只转角度不 fit 会把整块 die 转出画面，看起来像「按钮没生效」。
   */
  applyPreset(name: CameraPresetName): void {
    this.viewer.camera.applyPreset(name);
    this.needsFit = true;
    this.invalidate();
  }

  fit(): void {
    this.needsFit = true;
    this.invalidate();
  }

  setViewAngles(yawDeg: number, pitchDeg: number): void {
    this.viewer.camera.setAngles(yawDeg, pitchDeg);
    this.invalidate();
  }

  /** 标记需要重建几何，并排一帧。 */
  private markDirty(overlaysOnly = false): void {
    if (!overlaysOnly) this.baseScene = undefined;
    this.dirty = true;
    this.invalidate();
  }

  invalidate(): void {
    if (this.disposed || this.status === "context-lost" || this.frame !== null) {
      return;
    }
    this.frame = this.requestFrame((timestamp) => {
      this.frame = null;
      this.updateRenderScale(timestamp);
      this.flush();
    });
  }

  /** 立即完成本帧（重建几何 + 绘制）。测试与手动重绘都走这里。 */
  private detailTimer?: ReturnType<typeof setTimeout>;
  private detail?: { pixels: number; scale: number; top: boolean; viewport?: PhysicalBBox };
  private motionTimer?: ReturnType<typeof setTimeout>;
  private renderScale = 1;
  private lastMotionFrame?: number;
  private frameDuration = 20;

  private cameraMoved(): void {
    if ((this.design?.shapes.length ?? 0) > 12000 && !this.disposed && this.status !== "context-lost") {
      if (!this.motionTimer) {
        this.renderScale = 0.85;
        this.frameDuration = 20;
        this.lastMotionFrame = undefined;
        clearTimeout(this.detailTimer);
      }
      clearTimeout(this.motionTimer);
      this.motionTimer = setTimeout(() => {
        this.motionTimer = undefined;
        this.renderScale = 1;
        if (!this.coversCamera()) this.markDirty();
        else this.invalidate();
      }, 130);
    }
    this.invalidate();
  }

  private updateRenderScale(timestamp: number): void {
    if (!this.motionTimer) return;
    const previous = this.lastMotionFrame;
    this.lastMotionFrame = timestamp;
    if (previous === undefined) return;
    const elapsed = timestamp - previous;
    if (elapsed < 1) return;
    this.frameDuration = 0.75 * this.frameDuration + 0.25 * Math.min(elapsed, 60);
    if (this.frameDuration > 24) this.renderScale = Math.max(0.5, this.renderScale - 0.1);
    else if (this.frameDuration < 18) this.renderScale = Math.min(1, this.renderScale + 0.05);
  }

  private topViewport(padding: number): PhysicalBBox {
    const { width, height } = this.camera;
    const a = this.screenToDbu({ x: -padding * width, y: -padding * height });
    const b = this.screenToDbu({ x: (1 + padding) * width, y: (1 + padding) * height });
    return {
      minX: Math.min(a.x, b.x), maxX: Math.max(a.x, b.x),
      minY: Math.min(a.y, b.y), maxY: Math.max(a.y, b.y),
    };
  }

  private coversCamera(): boolean {
    if (!this.detail) return false;
    const { scale, viewport, pixels } = this.detail;
    if (this.viewer.instanceBoxes && this.maxShapes === undefined &&
        Math.abs(this.camera.width * this.camera.height - pixels) > pixels * 0.1) return false;
    // Compare against the last mesh, so small wheel steps accumulate.
    if (this.camera.zoom > scale * 1.15 || this.camera.zoom < scale / 1.15) return false;
    if (this.detail.top !== this.camera.isTopDown) return false;
    if (!viewport) return true;
    const view = this.topViewport(0);
    return viewport.minX <= view.minX && viewport.minY <= view.minY &&
      viewport.maxX >= view.maxX && viewport.maxY >= view.maxY;
  }
  flush(): void {
    if (this.disposed || this.status === "context-lost") {
      return;
    }
    const design = this.design;
    this.resize();
    const cam = this.camera;
    const big = design && design.shapes.length > 12000;
    clearTimeout(this.detailTimer);
    if (this.dirty) {
      this.dirty = false;
      if (!this.baseScene) this.detail = undefined;
      if (design === null) {
        this.sceneStats = null;
        this.buildMs = 0;
        this.status = "empty";
        this.viewer.setScene(emptySceneHint());
      } else {
        const started = Date.now();
        // Estimate first-frame LOD from DIEAREA before allocating GPU buffers.
        // Final camera fitting still uses the actual scene including layer heights.
        if (!this.baseScene && big && this.needsFit && design.die) {
          const die = design.die;
          cam.fitBounds({ ...die, minZ: 0, maxZ: 0 }, FIT_PADDING_PX);
        }
        if (!this.baseScene && big && (!this.needsFit || design.die)) {
          this.detail = {
            pixels: cam.width * cam.height,
            scale: cam.zoom,
            top: cam.isTopDown,
            viewport: !this.needsFit && cam.isTopDown ? this.topViewport(0.2) : undefined,
          };
        }
        const options = {
          display:this.state.display,
          pixelScale: this.detail?.scale,
          viewport: this.detail?.viewport,
          registry: this.registry,
          visibleLayers: this.state.visibleLayers,
          zScale: this.state.zScale ?? undefined,
          highlightNet: this.state.highlightNet,
          selectedShapeIds: this.state.selectedShapeIds,
          showPlacementRows: this.state.showPlacementRows,
          showPortLabels: this.state.showPortLabels,
          maxShapes: this.maxShapes,
          viewportPixels: cam.width * cam.height,
          maxLabels: this.maxLabels,
          uint32Indices: this.viewer.uint32Indices,
          instanceBoxes: this.viewer.instanceBoxes,
        };
        this.baseScene ??= buildPhysicalScene(design, {
          ...options, showPlacementRows: false, showPortLabels: false,
        });
        const { scene, stats } = withPhysicalOverlays(this.baseScene, design, options);
        this.buildMs = Date.now() - started;
        this.sceneStats = stats;
        this.status = "ok";
        this.viewer.setScene(scene);
      }
    }
    // 取景放在脏检查之外：只转视角（front / side）不重建几何，但同样要重新框住版图，
    // 否则按钮看起来像没生效。
    if (this.needsFit) {
      const scene = this.viewer.sceneRef;
      if (scene !== null) {
        this.viewer.camera.fitBounds(scene.bounds, FIT_PADDING_PX);
      }
      this.needsFit = false;
    }
    if (big && !this.motionTimer && !this.coversCamera()) {
      this.detailTimer = setTimeout(() => {
        if (!this.disposed && !this.coversCamera()) this.markDirty();
      }, 130);
    }
    try {
      this.viewer.render();
    } catch {
      // 上下文跑中途丢了：记下来并停止后续排帧，由界面显示不可用。
      this.status = "context-lost";
      return;
    }
    if (this.viewer.gl.isContextLost()) {
      this.status = "context-lost";
    }
  }

  dispose(): void {
    clearTimeout(this.detailTimer);
    clearTimeout(this.motionTimer);
    if (this.disposed) {
      return;
    }
    this.disposed = true;
    if (this.frame !== null) {
      this.cancelFrame(this.frame);
      this.frame = null;
    }
    this.baseScene = undefined;
    this.viewer.dispose();
  }
}

function defaultDevicePixelRatio(): number {
  if (typeof window === "undefined") {
    return 1;
  }
  const ratio = window.devicePixelRatio;
  return Number.isFinite(ratio) && ratio > 0 ? ratio : 1;
}

/** 集合相等：层可见性与选中集是 Set，顺序无关。 */
function sameSets(left: ReadonlySet<string> | null, right: ReadonlySet<string> | null): boolean {
  if (left === right) {
    return true;
  }
  if (left === null || right === null) {
    return false;
  }
  if (left.size !== right.size) {
    return false;
  }
  for (const value of left) {
    if (!right.has(value)) {
      return false;
    }
  }
  return true;
}

function sameState(current: PhysicalViewerState, patch: Partial<PhysicalViewerState>): boolean {
  for (const [key, value] of Object.entries(patch)) {
    const name = key as keyof PhysicalViewerState;
    const before = current[name];
    if (before instanceof Set || value instanceof Set) {
      if (!sameSets(before as ReadonlySet<string> | null, value as ReadonlySet<string> | null)) {
        return false;
      }
      continue;
    }
    if (before !== value) {
      return false;
    }
  }
  return true;
}

/** 没有设计时也要给渲染器一个合法空场景，避免上一份设计的几何留在屏上。 */
function emptySceneHint(): Scene3D {
  return {
    solids: [],
    lines: [],
    labels: [],
    pickables: [],
    // 空包围盒（min > max）：`ThreeViewer.render` 据此直接清屏返回，不画任何东西。
    bounds: emptyBox3(),
    stats: { solids: 0, pickables: 0, labels: 0, droppedLabels: 0, triangles: 0, segments: 0 },
  };
}
