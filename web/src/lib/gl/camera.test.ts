import { describe, expect, it } from "vitest";
import {
  CAMERA_PRESETS,
  OrbitCamera,
  TOP_PITCH_THRESHOLD,
  worldOf,
} from "./camera";
import { boxFromRect, emptyBox3, flipBoxY } from "./scene";

const SIZE = { width: 800, height: 600 };

function topCamera(overrides: { gx?: number; gy?: number; zoom?: number } = {}): OrbitCamera {
  const camera = new OrbitCamera({ ...SIZE });
  camera.setAngles(0, 90);
  camera.setGroundTarget(overrides.gx ?? 0, overrides.gy ?? 0);
  camera.setZoom(overrides.zoom ?? 0.4);
  return camera;
}

function tiltedCamera(pitch = 54, yaw = -32): OrbitCamera {
  const camera = new OrbitCamera({ ...SIZE });
  camera.setAngles(yaw, pitch);
  camera.setZoom(0.5);
  return camera;
}

describe("俯视正交与 2D 视口逐像素等价", () => {
  it("isTopDown 以 TOP_PITCH_THRESHOLD 为界", () => {
    const camera = new OrbitCamera({ ...SIZE });
    camera.setAngles(0, TOP_PITCH_THRESHOLD);
    expect(camera.isTopDown).toBe(true);
    camera.setAngles(0, TOP_PITCH_THRESHOLD - 1);
    expect(camera.isTopDown).toBe(false);
  });

  it("projectPoint 等于编辑器的 screen = world * k + (x, y)", () => {
    const camera = topCamera({ gx: 123.5, gy: -67.25, zoom: 0.4 });
    const view = camera.toViewport2D();
    expect(view.k).toBeCloseTo(0.4);
    for (const [gx, gy] of [[0, 0], [190, 64], [-400, 900]] as const) {
      const projected = camera.projectPoint(worldOf(gx, gy, 0));
      expect(projected).not.toBeNull();
      expect(projected!.x).toBeCloseTo(gx * view.k + view.x, 3);
      expect(projected!.y).toBeCloseTo(gy * view.k + view.y, 3);
    }
  });

  it("挤出高度不改变俯视屏幕位置，只让深度更小（更靠近观察者）", () => {
    const camera = topCamera();
    const flat = camera.projectPoint(worldOf(40, 30, 0));
    const raised = camera.projectPoint(worldOf(40, 30, 60));
    expect(raised!.x).toBeCloseTo(flat!.x, 4);
    expect(raised!.y).toBeCloseTo(flat!.y, 4);
    expect(raised!.depth).toBeLessThan(flat!.depth);
  });

  it("screenToGround 是 projectPoint 的逆", () => {
    const camera = topCamera({ gx: -55, gy: 210, zoom: 0.7 });
    const ground = camera.screenToGround({ x: 311, y: 227 });
    const screen = camera.projectPoint(worldOf(ground.x, ground.y, 0));
    expect(screen!.x).toBeCloseTo(311, 3);
    expect(screen!.y).toBeCloseTo(227, 3);
  });

  it("panByPixels 在俯视下退化为 2D 平移（dx/zoom）", () => {
    const camera = topCamera({ gx: 100, gy: -40, zoom: 0.5 });
    const before = { x: camera.gx, y: camera.gy };
    camera.panByPixels(50, -20);
    expect(camera.gx).toBeCloseTo(before.x - 50 / 0.5, 4);
    expect(camera.gy).toBeCloseTo(before.y - -20 / 0.5, 4);
  });
});

describe("Viewport 双向同步", () => {
  it("fromViewport2D → toViewport2D 往返一致", () => {
    const camera = new OrbitCamera({ ...SIZE });
    camera.setAngles(0, 90);
    camera.fromViewport2D({ x: -1234.5, y: 640, k: 1.25 });
    const out = camera.toViewport2D();
    expect(out.x).toBeCloseTo(-1234.5, 2);
    expect(out.y).toBeCloseTo(640, 2);
    expect(out.k).toBeCloseTo(1.25, 6);
  });

  it("非法 viewport.k 不破坏已有缩放", () => {
    const camera = topCamera({ zoom: 0.8 });
    camera.fromViewport2D({ x: 0, y: 0, k: Number.NaN });
    expect(camera.zoom).toBeCloseTo(0.8, 6);
    camera.fromViewport2D({ x: 0, y: 0, k: 0 });
    expect(camera.zoom).toBeCloseTo(0.8, 6);
  });

  it("视口中心对应的地面点在屏幕中心", () => {
    const camera = topCamera({ gx: 300, gy: 150, zoom: 0.6 });
    const screen = camera.projectPoint(worldOf(300, 150, 0));
    expect(screen!.x).toBeCloseTo(SIZE.width / 2, 3);
    expect(screen!.y).toBeCloseTo(SIZE.height / 2, 3);
  });
});

describe("角度与缩水的钳制", () => {
  it("pitch 夹到 [-8, 90]，yaw 绕回 [-180, 180]", () => {
    const camera = new OrbitCamera({ ...SIZE });
    camera.setAngles(0, 400);
    expect(camera.pitchDeg).toBe(90);
    camera.setAngles(0, -90);
    expect(camera.pitchDeg).toBe(-8);
    camera.setAngles(270, 40);
    expect(camera.yawDeg).toBeCloseTo(-90, 6);
    camera.setAngles(Number.NaN, 45);
    expect(camera.yawDeg).toBe(0);
  });

  it("setZoom 拒绝非法值，minZoom/maxZoom 生效", () => {
    const camera = new OrbitCamera({ ...SIZE, minZoom: 0.1, maxZoom: 2 });
    camera.setZoom(0.0001);
    expect(camera.zoom).toBeCloseTo(0.1, 6);
    camera.setZoom(99);
    expect(camera.zoom).toBeCloseTo(2, 6);
    const before = camera.zoom;
    camera.setZoom(-1);
    camera.setZoom(Number.NaN);
    expect(camera.zoom).toBe(before);
  });

  it("setSize 至少保留 1px，避免投影除零", () => {
    const camera = new OrbitCamera({ width: 0, height: 0 });
    expect(camera.width).toBe(1);
    expect(camera.height).toBe(1);
    camera.setSize(-5, 2.4);
    expect(camera.width).toBe(1);
    expect(camera.height).toBe(2);
  });
});

describe("斜视投影与射线", () => {
  it("相机后方的点返回 null（不得画出镜像残影）", () => {
    const camera = tiltedCamera();
    expect(camera.projectPoint([camera.gx, -camera.gy, 0])).not.toBeNull();
    const eye = camera.eyePosition();
    const target = camera.targetPosition();
    const away: [number, number, number] = [eye[0] - target[0], eye[1] - target[1], eye[2] - target[2]];
    const length = Math.hypot(away[0], away[1], away[2]) || 1;
    const behind: [number, number, number] = [
      eye[0] + (away[0] / length) * 5000,
      eye[1] + (away[1] / length) * 5000,
      eye[2] + (away[2] / length) * 5000,
    ];
    expect(camera.projectPoint(behind)).toBeNull();
  });

  it("screenRay 返回单位方向，俯视时为 -Z", () => {
    const top = topCamera();
    const ray = top.screenRay({ x: 400, y: 300 });
    expect(Math.hypot(ray.direction[0], ray.direction[1], ray.direction[2])).toBeCloseTo(1, 6);
    expect(ray.direction[2]).toBeCloseTo(-1, 5);
    const tilted = tiltedCamera();
    const tiltedRay = tilted.screenRay({ x: 120, y: 480 });
    expect(Math.hypot(tiltedRay.direction[0], tiltedRay.direction[1], tiltedRay.direction[2])).toBeCloseTo(1, 6);
  });

  it("斜视下 screenToGround(h) 与 projectPoint 在任意高度平面互逆", () => {
    const camera = tiltedCamera(48, 20);
    for (const h of [0, 26, 50]) {
      const screen = camera.projectPoint(worldOf(-260, 140, h));
      expect(screen).not.toBeNull();
      const ground = camera.screenToGround({ x: screen!.x, y: screen!.y }, h);
      expect(ground.x).toBeCloseTo(-260, 1);
      expect(ground.y).toBeCloseTo(140, 1);
    }
  });

  it("连续 tilt 不改变视心地面坐标（画面不跳）", () => {
    const camera = tiltedCamera();
    const target = camera.targetPosition();
    expect(target[0]).toBeCloseTo(camera.gx, 6);
    expect(target[1]).toBeCloseTo(-camera.gy, 6);
    camera.setAngles(-32, 80);
    const next = camera.targetPosition();
    expect(next[0]).toBeCloseTo(target[0], 6);
    expect(next[1]).toBeCloseTo(target[1], 6);
  });
});

describe("交互辅助", () => {
  it("dollyBy 保持锚点下的地面点停在光标下", () => {
    const camera = topCamera({ gx: 40, gy: -80, zoom: 0.4 });
    const anchor = { x: 610, y: 190 };
    const before = camera.screenToGround(anchor);
    camera.dollyBy(1.6, anchor);
    const after = camera.screenToGround(anchor);
    expect(after.x).toBeCloseTo(before.x, 2);
    expect(after.y).toBeCloseTo(before.y, 2);
    expect(camera.zoom).toBeGreaterThan(0.4);
  });

  it("orbitByPixels 拖右增加 yaw 的反方向（抓住图纸转动）", () => {
    const camera = tiltedCamera();
    const before = camera.yawDeg;
    camera.orbitByPixels(100, 0);
    expect(camera.yawDeg).toBeCloseTo(before - 100 * 0.32, 4);
  });

  it("applyPreset / isPreset 与 CAMERA_PRESETS 一致", () => {
    const camera = new OrbitCamera({ ...SIZE });
    camera.applyPreset("iso");
    expect(camera.isPreset("iso")).toBe(true);
    expect(camera.isPreset("top")).toBe(false);
    camera.applyPreset("top");
    expect(camera.pitchDeg).toBe(CAMERA_PRESETS.top.pitch);
    expect(camera.isTopDown).toBe(true);
    camera.applyPreset("front");
    expect(camera.isTopDown).toBe(false);
    expect(camera.isPreset("side")).toBe(false);
  });

  it("fitBounds 把盒中心设为视心并按盒尺寸定缩放", () => {
    const camera = topCamera();
    // fitBounds 吃的是世界坐标盒（SceneBuilder.finish() 的输出），这里手动翻转。
    camera.fitBounds(flipBoxY(boxFromRect(100, 200, 400, 300, 0, 60)), 40);
    expect(camera.gx).toBeCloseTo(300, 4);
    expect(camera.gy).toBeCloseTo(350, 4);
    expect(camera.focusZ).toBeCloseTo(30, 4);
    // 400x300 的盒在 720x520 可用区内 → 受高度限制。
    expect(camera.zoom).toBeCloseTo(520 / 300, 3);
  });

  it("fitBounds 忽略空盒，不产生 NaN", () => {
    const camera = topCamera();
    const before = { ...camera.state() };
    camera.fitBounds(emptyBox3());
    expect(camera.state()).toEqual(before);
  });

  it("state / restore 往返（用于视图持久化）", () => {
    const camera = tiltedCamera(61, -17);
    camera.setGroundTarget(900, -400);
    const snapshot = camera.state();
    const next = new OrbitCamera({ ...SIZE });
    next.restore(snapshot);
    expect(next.state()).toEqual(snapshot);
  });
});
