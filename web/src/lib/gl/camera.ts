/**
 * 轨道相机（OrbitCamera）。
 *
 * 坐标约定（全项目统一，勿在各处自行翻转）：
 * - 地面坐标 (gx, gy) = 2D 文档世界坐标（x 右、y 下）。
 * - 3D 世界 = `worldOf(gx, gy, h) = [gx, -gy, h]`，h 是挤出高度（越大越靠近观察者）。
 * - 俯视（pitch >= 87°）走轴对齐正交：投影与编辑器 `Viewport` 逐像素等价
 *   （screen = world * k + (w/2 - gx*k, h/2 - gy*k)），因此命中/LOD/minimap 与 2D 同一套规则。
 * - 倾斜视图用透视投影，up 在 (0,1,0)→(0,0,1) 之间随俯角过渡，
 *   保证从俯视连续 tilt 时画面不跳、不镜像。
 */
import {
  mat4Invert,
  mat4LookAt,
  mat4Multiply,
  mat4Perspective,
  type Mat4,
  type Vec3,
} from "./mat4";
import { boxCenter, isBoxEmpty, type Box3 } from "./scene";

export const TOP_PITCH_THRESHOLD = 87;

export type CameraPresetName = "top" | "iso" | "front" | "side";

export const CAMERA_PRESETS: Record<CameraPresetName, { yaw: number; pitch: number }> = {
  top: { yaw: 0, pitch: 90 },
  iso: { yaw: -32, pitch: 54 },
  front: { yaw: 0, pitch: 8 },
  side: { yaw: 90, pitch: 8 },
};

export interface OrbitCameraOptions {
  width: number;
  height: number;
  fovDeg?: number;
  minZoom?: number;
  maxZoom?: number;
}

export interface CameraState {
  gx: number;
  gy: number;
  zoom: number;
  yawDeg: number;
  pitchDeg: number;
  focusZ: number;
}

export interface Ray {
  origin: Vec3;
  direction: Vec3;
}

const DEFAULT_FOV = 42;

export class OrbitCamera {
  private readonly fovDeg: number;
  private readonly minZoom: number;
  private readonly maxZoom: number;
  width: number;
  height: number;
  /** 视口中心对应的地面坐标。 */
  gx = 0;
  gy = 0;
  /** 像素 / 世界单位，与 2D viewport.k 同义。 */
  zoom = 1;
  yawDeg = CAMERA_PRESETS.iso.yaw;
  pitchDeg = CAMERA_PRESETS.iso.pitch;
  /** 观察点高度：物理叠层抬到层堆中部，斜看时视心不会被上层边缘挡住。 */
  focusZ = 0;
  /** 景深半宽（世界单位），由 fit 按场景高度设定。 */
  depthHalf = 2000;

  private view: Mat4 = new Float32Array(16);
  private projection: Mat4 = new Float32Array(16);
  private viewProjection: Mat4 = new Float32Array(16);
  private inverseViewProjection: Mat4 = new Float32Array(16);
  private dirty = true;

  constructor(options: OrbitCameraOptions) {
    this.width = Math.max(1, options.width);
    this.height = Math.max(1, options.height);
    this.fovDeg = options.fovDeg ?? DEFAULT_FOV;
    this.minZoom = options.minZoom ?? 1e-6;
    this.maxZoom = options.maxZoom ?? 1e6;
  }

  get isTopDown(): boolean {
    return this.pitchDeg >= TOP_PITCH_THRESHOLD;
  }

  setSize(width: number, height: number): void {
    const nextWidth = Math.max(1, Math.round(width));
    const nextHeight = Math.max(1, Math.round(height));
    if (nextWidth === this.width && nextHeight === this.height) {
      return;
    }
    this.width = nextWidth;
    this.height = nextHeight;
    this.dirty = true;
  }

  setGroundTarget(gx: number, gy: number): void {
    if (Number.isFinite(gx)) {
      this.gx = gx;
    }
    if (Number.isFinite(gy)) {
      this.gy = gy;
    }
    this.dirty = true;
  }

  setZoom(zoom: number): void {
    if (!Number.isFinite(zoom) || zoom <= 0) {
      return;
    }
    this.zoom = Math.min(this.maxZoom, Math.max(this.minZoom, zoom));
    this.dirty = true;
  }

  setAngles(yawDeg: number, pitchDeg: number): void {
    this.yawDeg = wrapDegrees(yawDeg);
    this.pitchDeg = Math.min(90, Math.max(-8, pitchDeg));
    this.dirty = true;
  }

  /** 设定视心高度与景深半宽（物理查看器按层堆调用）。 */
  setDepth(focusZ: number, depthHalf: number): void {
    if (Number.isFinite(focusZ)) {
      this.focusZ = focusZ;
    }
    if (Number.isFinite(depthHalf) && depthHalf > 0) {
      this.depthHalf = depthHalf;
    }
    this.dirty = true;
  }

  applyPreset(name: CameraPresetName): void {
    const preset = CAMERA_PRESETS[name];
    this.setAngles(preset.yaw, preset.pitch);
  }

  isPreset(name: CameraPresetName, tolerance = 0.51): boolean {
    const preset = CAMERA_PRESETS[name];
    return (
      Math.abs(wrapDegrees(this.yawDeg - preset.yaw)) <= tolerance &&
      Math.abs(this.pitchDeg - preset.pitch) <= tolerance
    );
  }

  /** 屏幕像素增量 → 轨道旋转（右键/中键拖 = orbit）。 */
  orbitByPixels(dx: number, dy: number, sensitivity = 0.32): void {
    this.setAngles(this.yawDeg - dx * sensitivity, this.pitchDeg - dy * sensitivity);
  }

  /**
   * 屏幕像素增量 → 平移视心。
   *
   * 方向直接取视图矩阵的相机轴（转回地面坐标），因此俯视时退化为
   * `gx -= dx/zoom, gy -= dy/zoom`（与 2D 完全一致），倾斜时仍是"抓住图纸拖动"。
   */
  panByPixels(dx: number, dy: number): void {
    const view = this.viewMatrix();
    const rightGround: [number, number] = [view[0] ?? 1, -(view[4] ?? 0)];
    const downGround: [number, number] = [-(view[1] ?? 0), view[5] ?? 1];
    const scale = 1 / this.zoom;
    this.gx -= (dx * rightGround[0] + dy * downGround[0]) * scale;
    this.gy -= (dx * rightGround[1] + dy * downGround[1]) * scale;
    this.dirty = true;
  }

  /** 以屏幕锚点为中心缩放（滚轮）；锚点下的地面点缩放后仍停在光标下。 */
  dollyBy(factor: number, anchor?: { x: number; y: number }): void {
    if (!Number.isFinite(factor) || factor <= 0) {
      return;
    }
    const before = anchor === undefined ? null : this.screenToGround(anchor);
    const next = Math.min(this.maxZoom, Math.max(this.minZoom, this.zoom * factor));
    if (next === this.zoom) {
      return;
    }
    this.zoom = next;
    this.dirty = true;
    if (before !== null && anchor !== undefined) {
      const after = this.screenToGround(anchor);
      this.gx += before.x - after.x;
      this.gy += before.y - after.y;
      this.dirty = true;
    }
  }

  /** 让 3D 包围盒落入视口（padding 为屏幕像素）。 */
  fitBounds(bounds: Box3, padding = 48): void {
    if (isBoxEmpty(bounds)) {
      return;
    }
    const width = Math.max(1e-6, bounds.maxX - bounds.minX);
    const height = Math.max(1e-6, bounds.maxY - bounds.minY);
    const usableWidth = Math.max(1, this.width - padding * 2);
    const usableHeight = Math.max(1, this.height - padding * 2);
    const center = boxCenter(bounds);
    const depth = bounds.maxZ - bounds.minZ;
    this.gx = center[0];
    this.gy = -center[1];
    this.focusZ = center[2];
    this.depthHalf = Math.max(width, height, depth, 1) * 1.5;
    // 倾斜时竖直方向被压缩，按俯角折算可用高度，避免 fit 后仍然裁掉一边。
    const tilt = this.isTopDown ? 1 : Math.max(0.35, Math.sin((this.pitchDeg * Math.PI) / 180));
    this.zoom = Math.min(usableWidth / width, usableHeight / (height / tilt));
    this.dirty = true;
  }

  eyePosition(): Vec3 {
    const distance = this.cameraDistance();
    if (this.isTopDown) {
      return [this.gx, -this.gy, this.focusZ + distance];
    }
    const pitch = (this.pitchDeg * Math.PI) / 180;
    const yaw = (this.yawDeg * Math.PI) / 180;
    const horizontal = Math.cos(pitch) * distance;
    return [
      this.gx + horizontal * Math.cos(yaw),
      -(this.gy + horizontal * Math.sin(yaw)),
      this.focusZ + Math.sin(pitch) * distance,
    ];
  }

  targetPosition(): Vec3 {
    return [this.gx, -this.gy, this.focusZ];
  }

  cameraDistance(): number {
    const half = this.height / 2;
    if (this.isTopDown) {
      return Math.max(this.depthHalf * 4, half / Math.max(this.zoom, 1e-9));
    }
    const tan = Math.tan((this.fovDeg * Math.PI) / 360);
    return Math.max(1e-3, half / (Math.max(this.zoom, 1e-9) * Math.max(tan, 1e-6)));
  }

  viewMatrix(): Mat4 {
    this.ensureMatrices();
    return this.view;
  }

  projectionMatrix(): Mat4 {
    this.ensureMatrices();
    return this.projection;
  }

  viewProjectionMatrix(): Mat4 {
    this.ensureMatrices();
    return this.viewProjection;
  }

  inverseViewProjectionMatrix(): Mat4 {
    this.ensureMatrices();
    return this.inverseViewProjection;
  }

  /** 世界点 → 屏幕 CSS 像素（y 向下）；点在相机后方返回 null。 */
  projectPoint(point: Vec3): { x: number; y: number; depth: number } | null {
    const matrix = this.viewProjectionMatrix();
    const [x, y, z] = point;
    const clipW =
      (matrix[3] ?? 0) * x + (matrix[7] ?? 0) * y + (matrix[11] ?? 0) * z + (matrix[15] ?? 1);
    if (clipW <= 1e-9) {
      return null;
    }
    const ndcX =
      ((matrix[0] ?? 0) * x + (matrix[4] ?? 0) * y + (matrix[8] ?? 0) * z + (matrix[12] ?? 0)) /
      clipW;
    const ndcY =
      ((matrix[1] ?? 0) * x + (matrix[5] ?? 0) * y + (matrix[9] ?? 0) * z + (matrix[13] ?? 0)) /
      clipW;
    const ndcZ =
      ((matrix[2] ?? 0) * x + (matrix[6] ?? 0) * y + (matrix[10] ?? 0) * z + (matrix[14] ?? 0)) /
      clipW;
    return {
      x: (ndcX * 0.5 + 0.5) * this.width,
      y: (0.5 - ndcY * 0.5) * this.height,
      depth: ndcZ,
    };
  }

  /** 屏幕点 → 世界射线。 */
  screenRay(screen: { x: number; y: number }): Ray {
    const matrix = this.inverseViewProjectionMatrix();
    const ndcX = (screen.x / this.width) * 2 - 1;
    const ndcY = 1 - (screen.y / this.height) * 2;
    const near = ndcToWorld(matrix, ndcX, ndcY, -1);
    const far = ndcToWorld(matrix, ndcX, ndcY, 1);
    const direction: Vec3 = [far[0] - near[0], far[1] - near[1], far[2] - near[2]];
    const length = Math.hypot(direction[0], direction[1], direction[2]) || 1;
    const unit: Vec3 = [direction[0] / length, direction[1] / length, direction[2] / length];
    return this.isTopDown ? { origin: near, direction: unit } : { origin: this.eyePosition(), direction: unit };
  }

  /** 屏幕点 → 与高度平面 h 的交点，返回 2D 世界坐标。 */
  screenToGround(screen: { x: number; y: number }, h = 0): { x: number; y: number } {
    const ray = this.screenRay(screen);
    if (Math.abs(ray.direction[2]) < 1e-9) {
      return { x: ray.origin[0], y: -ray.origin[1] };
    }
    const t = (h - ray.origin[2]) / ray.direction[2];
    if (!Number.isFinite(t) || t < 0) {
      return { x: ray.origin[0], y: -ray.origin[1] };
    }
    return {
      x: ray.origin[0] + ray.direction[0] * t,
      y: -(ray.origin[1] + ray.direction[1] * t),
    };
  }

  /** 与编辑器 `Viewport` 双向同步：screen = world * k + (x, y)。 */
  toViewport2D(): { x: number; y: number; k: number } {
    return {
      x: this.width / 2 - this.gx * this.zoom,
      y: this.height / 2 - this.gy * this.zoom,
      k: this.zoom,
    };
  }

  fromViewport2D(viewport: { x: number; y: number; k: number }): void {
    const k = Number.isFinite(viewport.k) && viewport.k > 0 ? viewport.k : this.zoom;
    this.zoom = Math.min(this.maxZoom, Math.max(this.minZoom, k));
    this.gx = (this.width / 2 - viewport.x) / k;
    this.gy = (this.height / 2 - viewport.y) / k;
    this.dirty = true;
  }

  state(): CameraState {
    return {
      gx: this.gx,
      gy: this.gy,
      zoom: this.zoom,
      yawDeg: this.yawDeg,
      pitchDeg: this.pitchDeg,
      focusZ: this.focusZ,
    };
  }

  restore(state: CameraState): void {
    this.gx = state.gx;
    this.gy = state.gy;
    this.focusZ = state.focusZ ?? 0;
    this.setZoom(state.zoom);
    this.setAngles(state.yawDeg, state.pitchDeg);
  }

  private ensureMatrices(): void {
    if (!this.dirty) {
      return;
    }
    const halfWidth = this.width / 2 / this.zoom;
    const halfHeight = this.height / 2 / this.zoom;
    if (this.isTopDown) {
      this.view = identityInto(this.view);
      this.projection = topOrthoInto(
        this.projection,
        this.gx,
        this.gy,
        this.focusZ,
        halfWidth,
        halfHeight,
        Math.max(this.depthHalf, halfHeight * 4),
      );
    } else {
      const eye = this.eyePosition();
      const target = this.targetPosition();
      const pitch = (this.pitchDeg * Math.PI) / 180;
      // up 随俯角在 屏幕上=图纸上方(0,1,0) 与 屏幕上=高度(0,0,1) 之间连续过渡。
      const up: Vec3 = [0, Math.sin(pitch), Math.cos(pitch)];
      this.view = mat4LookAt(eye, target, up, this.view);
      const distance = this.cameraDistance();
      const near = Math.max(1e-4, distance * 0.01);
      const far = Math.max(distance * 8, this.depthHalf * 12, near * 200);
      this.projection = mat4Perspective(this.fovDeg, this.width / this.height, near, far, this.projection);
    }
    this.viewProjection = mat4Multiply(this.projection, this.view, this.viewProjection);
    this.inverseViewProjection = mat4Invert(this.viewProjection, this.inverseViewProjection);
    this.dirty = false;
  }
}

function identityInto(out: Mat4): Mat4 {
  out.fill(0);
  out[0] = 1;
  out[5] = 1;
  out[10] = 1;
  out[15] = 1;
  return out;
}

/**
 * 俯视正交：地面 (gx, gy) 直接映射到屏幕，高度取负使 "挤出更高的更近"。
 * 中心用世界坐标 (gx, -gy, focusZ)，与 `worldOf` 一致。
 */
function topOrthoInto(
  out: Mat4,
  gx: number,
  gy: number,
  focusZ: number,
  halfWidth: number,
  halfHeight: number,
  halfDepth: number,
): Mat4 {
  const safeW = Math.max(1e-9, halfWidth);
  const safeH = Math.max(1e-9, halfHeight);
  const safeD = Math.max(1e-9, halfDepth);
  out.fill(0);
  out[0] = 1 / safeW;
  out[5] = 1 / safeH;
  out[10] = -1 / safeD;
  out[12] = -gx / safeW;
  out[13] = gy / safeH;
  out[14] = focusZ / safeD;
  out[15] = 1;
  return out;
}

function ndcToWorld(matrix: Mat4, ndcX: number, ndcY: number, ndcZ: number): Vec3 {
  const x = ndcX;
  const y = ndcY;
  const z = ndcZ;
  const wx = (matrix[0] ?? 0) * x + (matrix[4] ?? 0) * y + (matrix[8] ?? 0) * z + (matrix[12] ?? 0);
  const wy = (matrix[1] ?? 0) * x + (matrix[5] ?? 0) * y + (matrix[9] ?? 0) * z + (matrix[13] ?? 0);
  const wz = (matrix[2] ?? 0) * x + (matrix[6] ?? 0) * y + (matrix[10] ?? 0) * z + (matrix[14] ?? 0);
  const ww = (matrix[3] ?? 0) * x + (matrix[7] ?? 0) * y + (matrix[11] ?? 0) * z + (matrix[15] ?? 1);
  const safe = Math.abs(ww) < 1e-12 ? 1 : ww;
  return [wx / safe, wy / safe, wz / safe];
}

function wrapDegrees(value: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  let out = value % 360;
  if (out > 180) {
    out -= 360;
  }
  if (out < -180) {
    out += 360;
  }
  return out;
}

/** 2D 地面点 + 高度 → 3D 世界点（符号换算集中在这里）。 */
export function worldOf(gx: number, gy: number, height = 0): Vec3 {
  return [gx, -gy, height];
}
