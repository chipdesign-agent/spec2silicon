import { describe, expect, it } from "vitest";
import {
  createMat4,
  mat4Identity,
  mat4Invert,
  mat4LookAt,
  mat4Multiply,
  mat4Ortho,
  mat4Perspective,
  mat4RotationZ,
  mat4Scale,
  mat4TransformDirection,
  mat4TransformPoint,
  mat4Translation,
  vec3Cross,
  vec3Normalize,
  vec3Sub,
} from "./mat4";

/** 断言列主序矩阵接近单位阵。 */
function expectIdentity(matrix: Float32Array): void {
  for (let index = 0; index < 16; index += 1) {
    const expected = index % 5 === 0 ? 1 : 0;
    expect(matrix[index] ?? Number.NaN).toBeCloseTo(expected, 5);
  }
}

describe("mat4 基础", () => {
  it("identity / translation / scale 写入的槽位符合列主序约定", () => {
    expectIdentity(mat4Identity());
    expect(createMat4().length).toBe(16);
    const move = mat4Translation(3, -4, 5);
    expect([move[12], move[13], move[14]]).toEqual([3, -4, 5]);
    expectIdentity(mat4Multiply(mat4Scale(2, 2, 2), mat4Scale(0.5, 0.5, 0.5)));
  });

  it("绕 Z 旋转 90° 把 +X 转到 +Y（右手，Z 是挤出方向）", () => {
    const rotated = mat4RotationZ(90);
    const point = mat4TransformPoint(rotated, [1, 0, 0]);
    expect(point[0]).toBeCloseTo(0, 5);
    expect(point[1]).toBeCloseTo(1, 5);
    expect(point[2]).toBeCloseTo(0, 5);
  });

  it("mat4Multiply 顺序：先 b 后 a", () => {
    const scale = mat4Scale(2, 2, 2);
    const move = mat4Translation(10, 0, 0);
    // 先平移再缩放 == scale * translate
    const composed = mat4Multiply(scale, move);
    const point = mat4TransformPoint(composed, [1, 1, 1]);
    expect(point[0]).toBeCloseTo(22, 4);
    expect(point[1]).toBeCloseTo(2, 4);
  });
});

describe("投影矩阵", () => {
  it("正交把视锥边界映到 NDC [-1,1]", () => {
    const ortho = mat4Ortho(-40, 40, -30, 30, 1, 100);
    expect(mat4TransformPoint(ortho, [40, 30, -1])[0]).toBeCloseTo(1, 4);
    expect(mat4TransformPoint(ortho, [-40, -30, -1])[0]).toBeCloseTo(-1, 4);
    expect(mat4TransformPoint(ortho, [0, 0, -1])[1]).toBeCloseTo(0, 4);
    // 正交不产生透视除法效应：屏幕位置与深度无关。
    expect(mat4TransformPoint(ortho, [20, 0, -50])[0]).toBeCloseTo(
      mat4TransformPoint(ortho, [20, 0, -2])[0],
      4,
    );
  });

  it("正交拒绝零宽高视锥（退化输入不产生 Infinity）", () => {
    const ortho = mat4Ortho(5, 5, 3, 3, 0, 0);
    for (const value of ortho) {
      expect(Number.isFinite(value)).toBe(true);
    }
  });

  it("透视：近裁剪面映到 z=-1，远离中心的点屏幕位移更大", () => {
    const near = 2;
    const persp = mat4Perspective(45, 16 / 9, near, 1000);
    expect(mat4TransformPoint(persp, [0, 0, -near])[2]).toBeCloseTo(-1, 3);
    expect(mat4TransformPoint(persp, [0, 0, -1000])[2]).toBeCloseTo(1, 3);
    const nearOffset = Math.abs(mat4TransformPoint(persp, [10, 0, -near * 2])[0]);
    const farOffset = Math.abs(mat4TransformPoint(persp, [10, 0, -200])[0]);
    expect(nearOffset).toBeGreaterThan(farOffset);
  });

  it("透视对非法参数保持有限值", () => {
    const persp = mat4Perspective(0, 0, -1, -2);
    for (const value of persp) {
      expect(Number.isFinite(value)).toBe(true);
    }
  });
});

describe("mat4LookAt", () => {
  it("相机原点落到视图空间 (0,0,0)，观察目标落到 -Z", () => {
    const view = mat4LookAt([0, 0, 5], [0, 0, 0], [0, 1, 0]);
    const eye = mat4TransformPoint(view, [0, 0, 5]);
    expect(eye[0]).toBeCloseTo(0, 5);
    expect(eye[1]).toBeCloseTo(0, 5);
    expect(eye[2]).toBeCloseTo(0, 5);
    expect(mat4TransformPoint(view, [0, 0, 0])[2]).toBeLessThan(0);
  });

  it("屏幕右方是 +X、上方是 +Y（与 2D 画布方向一致）", () => {
    const view = mat4LookAt([0, 0, 5], [0, 0, 0], [0, 1, 0]);
    const right = mat4TransformPoint(view, [1, 0, 5]);
    const up = mat4TransformPoint(view, [0, 1, 5]);
    expect(right[0]).toBeGreaterThan(0);
    expect(right[1]).toBeCloseTo(0, 5);
    expect(up[1]).toBeGreaterThan(0);
    expect(up[0]).toBeCloseTo(0, 5);
  });

  it("up 与前轴共线时不退化成 NaN", () => {
    const view = mat4LookAt([0, 0, 10], [0, 0, 0], [0, 0, 1]);
    for (const value of view) {
      expect(Number.isFinite(value)).toBe(true);
    }
  });

  it("eye 与 target 重合时仍返回可用矩阵", () => {
    const view = mat4LookAt([1, 2, 3], [1, 2, 3], [0, 1, 0]);
    expect(Number.isFinite(view[12] ?? Number.NaN)).toBe(true);
  });
});

describe("mat4Invert", () => {
  it("M * M⁻¹ = I（含旋转+平移+缩放组合）", () => {
    const model = mat4Multiply(mat4Translation(4, -2, 1), mat4RotationZ(37));
    model[0] = (model[0] ?? 1) * 2;
    const inv = mat4Invert(model);
    expectIdentity(mat4Multiply(model, inv));
  });

  it("奇异矩阵返回单位阵而不是 NaN，避免污染下游 uniform", () => {
    const singular = createMat4(); // 全零 = 行列式为 0
    expectIdentity(mat4Invert(singular));
  });

  it("行列式量级极小但可逆的矩阵仍正常求逆（版图坐标 × 小正交尺度）", () => {
    // 物理版图的真实工况：平移量 1e4 dbu，缩放因子 1e-5 量级，det ≈ 1e-12。
    // 早先按绝对阈值判奇异会让屏幕→世界的逆矩阵退化成单位阵，拾取全盘失效。
    const ortho = createMat4();
    ortho[0] = 1 / 15873;
    ortho[5] = 1 / 11904;
    ortho[10] = -1 / 47619;
    ortho[12] = -10000 / 15873;
    ortho[13] = -10000 / 11904;
    ortho[14] = 2492 / 47619;
    ortho[15] = 1;
    const inv = mat4Invert(ortho);
    expectIdentity(mat4Multiply(ortho, inv));
    expect(mat4TransformPoint(inv, [0, 0, 0])[0]).toBeCloseTo(10000, 0);
  });

  it("正交视图的逆矩阵还原相机位置", () => {
    const view = mat4LookAt([3, 4, 5], [0, 0, 0], [0, 1, 0]);
    const inv = mat4Invert(view);
    const restored = mat4TransformPoint(inv, [0, 0, 0]);
    expect(restored[0]).toBeCloseTo(3, 4);
    expect(restored[1]).toBeCloseTo(4, 4);
    expect(restored[2]).toBeCloseTo(5, 4);
  });
});

describe("向量工具", () => {
  it("normalize 对零向量返回 +Z 而不是 NaN", () => {
    expect(vec3Normalize([0, 0, 0])).toEqual([0, 0, 1]);
    const unit = vec3Normalize([3, 0, 4]);
    expect(Math.hypot(unit[0], unit[1], unit[2])).toBeCloseTo(1, 6);
  });

  it("cross / sub 满足右手系", () => {
    expect(vec3Cross([1, 0, 0], [0, 1, 0])).toEqual([0, 0, 1]);
    expect(vec3Sub([5, 5, 5], [2, 3, 4])).toEqual([3, 2, 1]);
  });

  it("transformDirection 忽略平移分量", () => {
    const move = mat4Translation(100, 100, 100);
    expect(mat4TransformDirection(move, [1, 0, 0])).toEqual([1, 0, 0]);
  });
});
