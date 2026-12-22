/**
 * WebGL 资源薄封装。
 *
 * 只做三件事：拿上下文、编译着色器、上传缓冲。拿不到上下文时**返回 null**
 * 而不是假装成功——调用方据此降级到 Canvas 2D，这是渲染层的诚实契约。
 */
export type GL = WebGLRenderingContext | WebGL2RenderingContext;

export interface GlContext {
  gl: GL;
  /** WebGL2 原生支持 32 位索引；WebGL1 需要 OES_element_index_uint。 */
  uint32Indices: boolean;
  version: 1 | 2;
}

function solidVertex(instanced: boolean) {
  return `
attribute vec3 aPosition;
attribute vec3 aNormal;
attribute vec4 aColor;
${instanced ? "attribute vec3 aMin; attribute vec4 aMax; uniform float uBoxes;" : ""}
uniform mat4 uViewProj;
varying vec4 vColor;
varying vec3 vNormal;
void main() {
  vColor = aColor;
  vNormal = aNormal;
  vec3 position = aPosition;
  ${instanced ? `if (uBoxes > 0.5) {
    bool swapXY = aMax.w >= 4.0;
    vec2 flip = mod(floor(aMax.w / vec2(1.0, 2.0)), 2.0);
    vec2 corner = swapXY ? aPosition.yx : aPosition.xy;
    position = mix(aMin, aMax.xyz, vec3(abs(corner - flip), aPosition.z));
    vec2 axis = 1.0 - 2.0 * flip;
    vNormal.xy = (swapXY ? -aNormal.yx : aNormal.xy) * axis.yx;
  }` : ""}
  gl_Position = uViewProj * vec4(position, 1.0);
}
`;
}

const FRAGMENT_SOLID = `
precision mediump float;
varying vec4 vColor;
varying vec3 vNormal;
uniform vec3 uLightDir;
uniform float uAmbient;
uniform float uFlat;
void main() {
  float ndl = max(dot(normalize(vNormal), normalize(uLightDir)), 0.0);
  float shade = mix(uAmbient + (1.0 - uAmbient) * ndl, 1.0, uFlat);
  gl_FragColor = vec4(vColor.rgb * shade, vColor.a);
}
`;

const VERTEX_LINE = `
attribute vec3 aPosition;
attribute vec4 aColor;
uniform mat4 uViewProj;
varying vec4 vColor;
void main() {
  vColor = aColor;
  gl_Position = uViewProj * vec4(aPosition, 1.0);
}
`;

const FRAGMENT_LINE = `
precision mediump float;
varying vec4 vColor;
void main() {
  gl_FragColor = vColor;
}
`;

/** 文字标签走屏幕像素空间：顶点已是像素偏移，避免透视变形。 */
const VERTEX_LABEL = `
attribute vec2 aOffset;
attribute vec2 aUv;
attribute vec4 aColor;
uniform vec2 uViewport;
varying vec2 vUv;
varying vec4 vColor;
void main() {
  vUv = aUv;
  vColor = aColor;
  vec2 ndc = vec2(aOffset.x / uViewport.x * 2.0 - 1.0, 1.0 - aOffset.y / uViewport.y * 2.0);
  gl_Position = vec4(ndc, 0.0, 1.0);
}
`;

const FRAGMENT_LABEL = `
precision mediump float;
uniform sampler2D uAtlas;
varying vec2 vUv;
varying vec4 vColor;
void main() {
  float alpha = texture2D(uAtlas, vUv).a;
  if (alpha < 0.02) {
    discard;
  }
  gl_FragColor = vec4(vColor.rgb, vColor.a * alpha);
}
`;

export interface ProgramUniforms {
  [name: string]: WebGLUniformLocation | null;
}

export interface ProgramAttributes {
  [name: string]: number;
}

export interface CompiledProgram {
  program: WebGLProgram;
  uniforms: ProgramUniforms;
  attributes: ProgramAttributes;
}

export function acquireGL(canvas: HTMLCanvasElement | null): GlContext | null {
  if (canvas === null) {
    return null;
  }
  const attributes: WebGLContextAttributes = {
    alpha: false,
    antialias: true,
    depth: true,
    stencil: false,
    premultipliedAlpha: false,
    preserveDrawingBuffer: false,
    failIfMajorPerformanceCaveat: false,
  };
  const attempts: Array<{ name: "webgl2" | "webgl"; version: 1 | 2 }> = [
    { name: "webgl2", version: 2 },
    { name: "webgl", version: 1 },
  ];
  for (const attempt of attempts) {
    let context: GL | null = null;
    try {
      context = canvas.getContext(attempt.name, attributes) as GL | null;
    } catch {
      context = null;
    }
    if (context === null || typeof context.getParameter !== "function") {
      continue;
    }
    let uint32Indices = attempt.version === 2;
    if (!uint32Indices) {
      uint32Indices = context.getExtension("OES_element_index_uint") !== null;
    }
    return { gl: context, uint32Indices, version: attempt.version };
  }
  return null;
}

export function compileProgram(gl: GL, vertexSource: string, fragmentSource: string): CompiledProgram | null {
  const vertex = compileShader(gl, gl.VERTEX_SHADER, vertexSource);
  const fragment = vertex === null ? null : compileShader(gl, gl.FRAGMENT_SHADER, fragmentSource);
  if (vertex === null || fragment === null) {
    return null;
  }
  const program = gl.createProgram();
  if (program === null) {
    return null;
  }
  gl.attachShader(program, vertex);
  gl.attachShader(program, fragment);
  gl.linkProgram(program);
  const linked = gl.getProgramParameter(program, gl.LINK_STATUS);
  if (linked !== true) {
    gl.deleteProgram(program);
    return null;
  }
  const uniforms: ProgramUniforms = {};
  const attributes: ProgramAttributes = {};
  const uniformNames = collectNames(vertexSource, fragmentSource, "uniform");
  for (const name of uniformNames) {
    uniforms[name] = gl.getUniformLocation(program, name);
  }
  const attributeNames = new Set<string>([
    ...collectNames(vertexSource, "", "attribute"),
  ]);
  for (const name of attributeNames) {
    const location = gl.getAttribLocation(program, name);
    if (location >= 0) {
      attributes[name] = location;
    }
  }
  return { program, uniforms, attributes };
}

function compileShader(gl: GL, type: number, source: string): WebGLShader | null {
  const shader = gl.createShader(type);
  if (shader === null) {
    return null;
  }
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  const ok = gl.getShaderParameter(shader, gl.COMPILE_STATUS);
  if (ok !== true) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

function collectNames(vertexSource: string, fragmentSource: string, qualifier: "uniform" | "attribute"): string[] {
  const source = `${vertexSource}\n${fragmentSource}`;
  const pattern = new RegExp(`${qualifier}\\s+\\w+\\s+(\\w+)\\s*;`, "g");
  const names = new Set<string>();
  let match = pattern.exec(source);
  while (match !== null) {
    const name = match[1];
    if (name !== undefined) {
      names.add(name);
    }
    match = pattern.exec(source);
  }
  return [...names];
}

export function createStaticBuffer(gl: GL, data: ArrayBufferView): WebGLBuffer | null {
  const buffer = gl.createBuffer();
  if (buffer === null) {
    return null;
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  return buffer;
}

export function createIndexBuffer(gl: GL, data: ArrayBufferView): WebGLBuffer | null {
  const buffer = gl.createBuffer();
  if (buffer === null) {
    return null;
  }
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, data, gl.STATIC_DRAW);
  return buffer;
}

export function indexType(gl: GL, indices: Uint16Array | Uint32Array): number {
  return indices instanceof Uint32Array ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT;
}

export const SHADERS = {
  solid: { vertex: solidVertex(false), fragment: FRAGMENT_SOLID },
  boxes: { vertex: solidVertex(true), fragment: FRAGMENT_SOLID },
  line: { vertex: VERTEX_LINE, fragment: FRAGMENT_LINE },
  label: { vertex: VERTEX_LABEL, fragment: FRAGMENT_LABEL },
} as const;

/** 上传到 GPU 的几何块（顶点属性分仓，方便按需释放）。 */
export interface GpuBatch {
  positions: WebGLBuffer;
  normals: WebGLBuffer | null;
  colors: WebGLBuffer;
  indices: WebGLBuffer | null;
  indexCount: number;
  vertexCount: number;
  indexFormat: number;
}
