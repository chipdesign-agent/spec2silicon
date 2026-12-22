/**
 * 4x4 列主序矩阵（与 WebGL uniformMatrix4fv 的输入布局一致）。
 *
 * 只用 Float32Array，不引入任何矩阵库：3D 块画布与物理版图查看器共用同一套
 * 投影/视图运算，必须能离线单测（纯函数，无 DOM 依赖）。
 */
export type Mat4 = Float32Array;
export type Vec3 = readonly [number, number, number];

export function mat4Identity(out: Mat4 = createMat4()): Mat4 {
  out.fill(0);
  out[0] = 1;
  out[5] = 1;
  out[10] = 1;
  out[15] = 1;
  return out;
}

export function createMat4(): Mat4 {
  return new Float32Array(16);
}

/** out = a * b（列主序；等价于先应用 b 再应用 a）。 */
export function mat4Multiply(a: Mat4, b: Mat4, out: Mat4 = createMat4()): Mat4 {
  for (let column = 0; column < 4; column += 1) {
    for (let row = 0; row < 4; row += 1) {
      let sum = 0;
      for (let k = 0; k < 4; k += 1) {
        sum += (a[k * 4 + row] ?? 0) * (b[column * 4 + k] ?? 0);
      }
      out[column * 4 + row] = sum;
    }
  }
  return out;
}

/** 平移矩阵（列主序，平移量在第 12..14 位）。 */
export function mat4Translation(x: number, y: number, z: number, out: Mat4 = createMat4()): Mat4 {
  mat4Identity(out);
  out[12] = x;
  out[13] = y;
  out[14] = z;
  return out;
}

export function mat4Scale(x: number, y: number, z: number, out: Mat4 = createMat4()): Mat4 {
  out.fill(0);
  out[0] = x;
  out[5] = y;
  out[10] = z;
  out[15] = 1;
  return out;
}

/** 绕 Z 轴旋转（右手，角度制）。3D 里 Z 是挤出高度方向。 */
export function mat4RotationZ(degrees: number, out: Mat4 = createMat4()): Mat4 {
  const rad = (degrees * Math.PI) / 180;
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  out.fill(0);
  out[0] = c;
  out[1] = s;
  out[4] = -s;
  out[5] = c;
  out[10] = 1;
  out[15] = 1;
  return out;
}

/**
 * 透视投影（gl-matrix 同型）。fov 为竖直视角（度），near/far 必须为正。
 * 返回的矩阵把视锥映射到 NDC（z 取 [-1,1]，右手系相机看向 -Z）。
 */
export function mat4Perspective(
  fovDegrees: number,
  aspect: number,
  near: number,
  far: number,
  out: Mat4 = createMat4(),
): Mat4 {
  const safeNear = near > 0 ? near : 1e-4;
  const safeFar = far > safeNear ? far : safeNear * 2;
  const safeAspect = aspect > 0 ? aspect : 1;
  const f = 1 / Math.tan(((fovDegrees > 0 ? fovDegrees : 45) * Math.PI) / 360);
  out.fill(0);
  out[0] = f / safeAspect;
  out[5] = f;
  out[10] = (safeFar + safeNear) / (safeNear - safeFar);
  out[11] = -1;
  out[14] = (2 * safeFar * safeNear) / (safeNear - safeFar);
  return out;
}

/** 正交投影：left/right/bottom/top 为视锥边界（世界单位）。 */
export function mat4Ortho(
  left: number,
  right: number,
  bottom: number,
  top: number,
  near: number,
  far: number,
  out: Mat4 = createMat4(),
): Mat4 {
  const lr = right - left;
  const tb = top - bottom;
  const nf = far - near;
  const safeLr = Math.abs(lr) < 1e-9 ? 1e-9 : lr;
  const safeTb = Math.abs(tb) < 1e-9 ? 1e-9 : tb;
  const safeNf = Math.abs(nf) < 1e-9 ? 1e-9 : nf;
  out.fill(0);
  out[0] = 2 / safeLr;
  out[5] = 2 / safeTb;
  out[10] = -2 / safeNf;
  out[12] = -(right + left) / safeLr;
  out[13] = -(top + bottom) / safeTb;
  out[14] = -(far + near) / safeNf;
  out[15] = 1;
  return out;
}

/** 右手系 lookAt：相机位于 eye，看向 target，up 指向世界上方。 */
export function mat4LookAt(eye: Vec3, target: Vec3, up: Vec3, out: Mat4 = createMat4()): Mat4 {
  let fx = target[0] - eye[0];
  let fy = target[1] - eye[1];
  let fz = target[2] - eye[2];
  const forwardLength = Math.hypot(fx, fy, fz);
  if (forwardLength < 1e-9) {
    fz = -1;
  } else {
    fx /= forwardLength;
    fy /= forwardLength;
    fz /= forwardLength;
  }
  // s = forward × up
  let sx = fy * up[2] - fz * up[1];
  let sy = fz * up[0] - fx * up[2];
  let sz = fx * up[1] - fy * up[0];
  const sideLength = Math.hypot(sx, sy, sz);
  if (sideLength < 1e-9) {
    // up 与前轴共线：退化时挑一个不共线的前置向量，保证矩阵可逆。
    sx = 1;
    sy = 0;
    sz = 0;
  } else {
    sx /= sideLength;
    sy /= sideLength;
    sz /= sideLength;
  }
  // u = s × forward
  const ux = sy * fz - sz * fy;
  const uy = sz * fx - sx * fz;
  const uz = sx * fy - sy * fx;
  out[0] = sx;
  out[1] = ux;
  out[2] = -fx;
  out[3] = 0;
  out[4] = sy;
  out[5] = uy;
  out[6] = -fy;
  out[7] = 0;
  out[8] = sz;
  out[9] = uz;
  out[10] = -fz;
  out[11] = 0;
  out[12] = -(sx * eye[0] + sy * eye[1] + sz * eye[2]);
  out[13] = -(ux * eye[0] + uy * eye[1] + uz * eye[2]);
  out[14] = fx * eye[0] + fy * eye[1] + fz * eye[2];
  out[15] = 1;
  return out;
}

/** 一般 4x4 求逆（余子式法）；奇异矩阵返回单位矩阵而不是 NaN 污染下游。 */
export function mat4Invert(source: Mat4, out: Mat4 = createMat4()): Mat4 {
  const a00 = source[0] ?? 0;
  const a01 = source[1] ?? 0;
  const a02 = source[2] ?? 0;
  const a03 = source[3] ?? 0;
  const a10 = source[4] ?? 0;
  const a11 = source[5] ?? 0;
  const a12 = source[6] ?? 0;
  const a13 = source[7] ?? 0;
  const a20 = source[8] ?? 0;
  const a21 = source[9] ?? 0;
  const a22 = source[10] ?? 0;
  const a23 = source[11] ?? 0;
  const a30 = source[12] ?? 0;
  const a31 = source[13] ?? 0;
  const a32 = source[14] ?? 0;
  const a33 = source[15] ?? 0;
  const b00 = a00 * a11 - a01 * a10;
  const b01 = a00 * a12 - a02 * a10;
  const b02 = a00 * a13 - a03 * a10;
  const b03 = a01 * a12 - a02 * a11;
  const b04 = a01 * a13 - a03 * a11;
  const b05 = a02 * a13 - a03 * a12;
  const b06 = a20 * a31 - a21 * a30;
  const b07 = a20 * a32 - a22 * a30;
  const b08 = a20 * a33 - a23 * a30;
  const b09 = a21 * a32 - a22 * a31;
  const b10 = a21 * a33 - a23 * a31;
  const b11 = a22 * a33 - a23 * a32;
  let determinant =
    b00 * b11 - b01 * b10 + b02 * b09 + b03 * b08 - b04 * b07 + b05 * b06;
  // 奇异性只能按“真的不可逆”判，不能按行列式的绝对量级判：版图坐标是数万 dbu、
  // 正交缩放因子又只有 1e-5 量级，det 天然落在 1e-12 附近。旧的绝对阈值会把这种
  // 完全正常的相机矩阵当成奇异，逆矩阵退化成单位阵——界面表现就是“看得见但点不中、
  // 坐标读数永远是 0”。
  if (!Number.isFinite(determinant) || determinant === 0) {
    return mat4Identity(out);
  }
  determinant = 1 / determinant;
  out[0] = (a11 * b11 - a12 * b10 + a13 * b09) * determinant;
  out[1] = (a02 * b10 - a01 * b11 - a03 * b09) * determinant;
  out[2] = (a31 * b05 - a32 * b04 + a33 * b03) * determinant;
  out[3] = (a22 * b04 - a21 * b05 - a23 * b03) * determinant;
  out[4] = (a12 * b08 - a10 * b11 - a13 * b07) * determinant;
  out[5] = (a00 * b11 - a02 * b08 + a03 * b07) * determinant;
  out[6] = (a32 * b02 - a30 * b05 - a33 * b01) * determinant;
  out[7] = (a20 * b05 - a22 * b02 + a23 * b01) * determinant;
  out[8] = (a10 * b10 - a11 * b08 + a13 * b06) * determinant;
  out[9] = (a01 * b08 - a00 * b10 - a03 * b06) * determinant;
  out[10] = (a30 * b04 - a31 * b02 + a33 * b00) * determinant;
  out[11] = (a21 * b02 - a20 * b04 - a23 * b00) * determinant;
  out[12] = (a11 * b07 - a10 * b09 - a12 * b06) * determinant;
  out[13] = (a00 * b09 - a01 * b07 + a02 * b06) * determinant;
  out[14] = (a31 * b01 - a30 * b03 - a32 * b00) * determinant;
  out[15] = (a20 * b03 - a21 * b01 + a22 * b00) * determinant;
  // 元素上溢说明数值上仍然不可用：退回单位阵，不把 Infinity 传进 uniform 与拾取射线。
  for (let index = 0; index < 16; index += 1) {
    if (!Number.isFinite(out[index] ?? 0)) {
      return mat4Identity(out);
    }
  }
  return out;
}

/** 用行主序的 (x, y, z, w=1) 变换一个点，返回透视除法后的三维坐标。 */
export function mat4TransformPoint(matrix: Mat4, point: Vec3, out: [number, number, number] = [0, 0, 0]): [number, number, number] {
  const [x, y, z] = point;
  const w = (matrix[3] ?? 0) * x + (matrix[7] ?? 0) * y + (matrix[11] ?? 0) * z + (matrix[15] ?? 1);
  const safeW = Math.abs(w) < 1e-9 ? 1e-9 : w;
  out[0] = ((matrix[0] ?? 0) * x + (matrix[4] ?? 0) * y + (matrix[8] ?? 0) * z + (matrix[12] ?? 0)) / safeW;
  out[1] = ((matrix[1] ?? 0) * x + (matrix[5] ?? 0) * y + (matrix[9] ?? 0) * z + (matrix[13] ?? 0)) / safeW;
  out[2] = ((matrix[2] ?? 0) * x + (matrix[6] ?? 0) * y + (matrix[10] ?? 0) * z + (matrix[14] ?? 0)) / safeW;
  return out;
}

/** 只取旋转部分变换方向向量（平移不影响方向）。 */
export function mat4TransformDirection(matrix: Mat4, vector: Vec3, out: [number, number, number] = [0, 0, 0]): [number, number, number] {
  out[0] = (matrix[0] ?? 0) * vector[0] + (matrix[4] ?? 0) * vector[1] + (matrix[8] ?? 0) * vector[2];
  out[1] = (matrix[1] ?? 0) * vector[0] + (matrix[5] ?? 0) * vector[1] + (matrix[9] ?? 0) * vector[2];
  out[2] = (matrix[2] ?? 0) * vector[0] + (matrix[6] ?? 0) * vector[1] + (matrix[10] ?? 0) * vector[2];
  return out;
}

export function vec3Normalize(vector: Vec3, out: [number, number, number] = [0, 0, 0]): [number, number, number] {
  const length = Math.hypot(vector[0], vector[1], vector[2]);
  if (length < 1e-9) {
    out[0] = 0;
    out[1] = 0;
    out[2] = 1;
    return out;
  }
  out[0] = vector[0] / length;
  out[1] = vector[1] / length;
  out[2] = vector[2] / length;
  return out;
}

export function vec3Cross(a: Vec3, b: Vec3, out: [number, number, number] = [0, 0, 0]): [number, number, number] {
  out[0] = a[1] * b[2] - a[2] * b[1];
  out[1] = a[2] * b[0] - a[0] * b[2];
  out[2] = a[0] * b[1] - a[1] * b[0];
  return out;
}

export function vec3Sub(a: Vec3, b: Vec3, out: [number, number, number] = [0, 0, 0]): [number, number, number] {
  out[0] = a[0] - b[0];
  out[1] = a[1] - b[1];
  out[2] = a[2] - b[2];
  return out;
}
