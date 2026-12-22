/**
 * ThreeViewer：Scene3D + OrbitCamera 的 WebGL 绘制器（块画布与物理版图共用）。
 *
 * 通道顺序固定为 solid → line → label：
 * - solid：深度测试开、混合开，法线来自构建器（顶亮侧暗，替代 2D 的描边层次）；
 * - line：网格/轮廓等 1px 辅助线；
 * - label：屏幕像素空间铺四边形，字号恒定，带贪心避让，超出图集上限如实丢弃。
 *
 * 拿不到 WebGL 上下文时 `ThreeViewer.create` 返回 null，调用方必须显式降级，
 * 不允许画占位图冒充 3D。
 */
import { acquireGL, compileProgram, SHADERS, type CompiledProgram, type GL, type GlContext } from "./core";
import { floats, indices, solidGroups } from "./gpuBatches";
import { OrbitCamera } from "./camera";
import { LabelAtlas } from "./labels";
import { inflateBox, pickNearest, pointOnRay, rayBoxEntry, type PickHit } from "./picking";
import { isBoxEmpty, type Pickable3D, type Scene3D, type LineBatch, type SolidBatch } from "./scene";
import type { RgbaColor } from "../blockdiagram/render/color";

export interface ViewerOptions {
  /** Only for immutable scenes. Combine compatible draws and reuse unchanged GPU channels. */
  cacheGeometry?: boolean;
  /** 清屏色；缺省用透明（主题色由调用方经 Palette 令牌传入）。 */
  background?: RgbaColor;
  lightDir?: readonly [number, number, number];
  ambient?: number;
  labelFont?: string;
  minZoom?: number;
  maxZoom?: number;
  fovDeg?: number;
  /** 单次绘制的最多标签数（保护帧时间）。 */
  maxLabels?: number;
}

export interface ViewerStats {
  triangles: number;
  segments: number;
  labels: number;
  droppedLabels: number;
  pickables: number;
}

const LABEL_VERTEX_FLOATS = 8;
const LABEL_VERTICES = 6;

interface GpuGeometry {
  boxes: WebGLBuffer | null;
  instances: number;
  positions: WebGLBuffer | null;
  normals: WebGLBuffer | null;
  colors: WebGLBuffer | null;
  indices: WebGLBuffer | null;
  indexCount: number;
  indexFormat: number;
}

export class ThreeViewer {
  readonly gl: GL;
  readonly camera: OrbitCamera;
  readonly instanceBoxes: boolean;
  private readonly contextInfo: GlContext;
  private readonly solidProgram: CompiledProgram | null;
  private readonly lineProgram: CompiledProgram | null;
  private readonly labelProgram: CompiledProgram | null;
  private readonly atlas: LabelAtlas | null;
  private readonly options: ViewerOptions;
  private geometry: Array<{ parts: SolidBatch[]; gpu: GpuGeometry }> = [];
  private lineBuffers: Array<{ parts: LineBatch[]; positions: WebGLBuffer; colors: WebGLBuffer; count: number }> = [];
  private labelBuffer: WebGLBuffer | null = null;
  private labelCapacity = 0;
  private scene: Scene3D | null = null;
  private disposed = false;
  private dpr = 1;
  private cssWidth = 0;
  private cssHeight = 0;
  /** 诊断计数：便于 UI 如实显示"丢了多少标签/画了多少三角"。 */
  private drawn = { triangles: 0, segments: 0, labels: 0, droppedLabels: 0 };

  private constructor(canvas: HTMLCanvasElement, context: GlContext, options: ViewerOptions) {
    this.contextInfo = context;
    this.gl = context.gl;
    this.options = options;
    this.camera = new OrbitCamera({
      width: Math.max(1, canvas.clientWidth || canvas.width || 1),
      height: Math.max(1, canvas.clientHeight || canvas.height || 1),
      fovDeg: options.fovDeg,
      minZoom: options.minZoom,
      maxZoom: options.maxZoom,
    });
    const candidate = options.cacheGeometry && context.version === 2 &&
      typeof (this.gl as WebGL2RenderingContext).drawElementsInstanced === "function" && typeof (this.gl as WebGL2RenderingContext).vertexAttribDivisor === "function"
      ? compileProgram(this.gl, SHADERS.boxes.vertex, SHADERS.boxes.fragment) : null;
    this.instanceBoxes = !!candidate && candidate.attributes["aMin"] !== undefined &&
      candidate.attributes["aMax"] !== undefined && candidate.uniforms["uBoxes"] != null;
    if (candidate && !this.instanceBoxes) this.gl.deleteProgram(candidate.program);
    this.solidProgram = this.instanceBoxes ? candidate : compileProgram(this.gl, SHADERS.solid.vertex, SHADERS.solid.fragment);
    this.lineProgram = compileProgram(this.gl, SHADERS.line.vertex, SHADERS.line.fragment);
    this.labelProgram = compileProgram(this.gl, SHADERS.label.vertex, SHADERS.label.fragment);
    this.atlas = LabelAtlas.create(this.gl, { fontFamily: options.labelFont });
  }

  static create(canvas: HTMLCanvasElement | null, options: ViewerOptions): ThreeViewer | null {
    const context = acquireGL(canvas);
    if (context === null || canvas === null) {
      return null;
    }
    if (context.gl === undefined || context.gl === null) {
      return null;
    }
    try {
      return new ThreeViewer(canvas, context, options);
    } catch {
      return null;
    }
  }

  get supported(): boolean {
    return this.solidProgram !== null;
  }

  get stats(): ViewerStats {
    return {
      triangles: this.drawn.triangles,
      segments: this.drawn.segments,
      labels: this.drawn.labels,
      droppedLabels: this.drawn.droppedLabels + (this.atlas?.droppedCount ?? 0),
      pickables: this.scene?.pickables.length ?? 0,
    };
  }

  get uint32Indices(): boolean {
    return this.contextInfo.uint32Indices;
  }

  get sceneRef(): Scene3D | null {
    return this.scene;
  }

  /** 主题切换时更新清屏色（颜色必须来自 Palette 令牌）。 */
  setBackground(color: RgbaColor): void {
    this.options.background = color;
  }

  resize(cssWidth: number, cssHeight: number, dpr: number): void {
    const ratio = Number.isFinite(dpr) && dpr > 0 ? dpr : 1;
    const width = Math.max(0, Math.floor(cssWidth * ratio));
    const height = Math.max(0, Math.floor(cssHeight * ratio));
    this.dpr = ratio;
    this.cssWidth = cssWidth;
    this.cssHeight = cssHeight;
    const canvas = this.gl.canvas as HTMLCanvasElement | null;
    if (canvas !== null && (canvas.width !== width || canvas.height !== height) && width > 0 && height > 0) {
      canvas.width = width;
      canvas.height = height;
      if (canvas.style !== undefined) {
        canvas.style.width = `${cssWidth}px`;
        canvas.style.height = `${cssHeight}px`;
      }
    }
    this.camera.setSize(Math.max(1, cssWidth), Math.max(1, cssHeight));
  }

  setScene(scene: Scene3D): void {
    if (this.disposed) {
      return;
    }
    this.scene = scene;
    this.uploadScene(scene);
  }

  render(): void {
    const gl = this.gl;
    if (this.disposed || gl.isContextLost()) {
      return;
    }
    const scene = this.scene;
    const width = Math.max(1, Math.floor(this.cssWidth * this.dpr) || gl.drawingBufferWidth);
    const height = Math.max(1, Math.floor(this.cssHeight * this.dpr) || gl.drawingBufferHeight);
    gl.viewport(0, 0, width, height);
    const background = this.options.background;
    gl.clearColor(background?.[0] ?? 0, background?.[1] ?? 0, background?.[2] ?? 0, background?.[3] ?? 1);
    gl.enable(gl.DEPTH_TEST);
    // 场景是"地面坐标录入 + finish 时统一翻转 Y"，反射会翻转绕序，因此不背面剔除。
    gl.disable(gl.CULL_FACE);
    gl.depthMask(true);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (scene === null || isBoxEmpty(scene.bounds)) {
      this.drawn = { triangles: 0, segments: 0, labels: 0, droppedLabels: 0 };
      return;
    }
    const viewProj = this.camera.viewProjectionMatrix();
    this.drawn = { triangles: 0, segments: 0, labels: 0, droppedLabels: 0 };
    this.drawSolids(viewProj);
    this.drawLines(viewProj);
    this.drawLabels(scene);
  }

  /** 射线拾取：返回最近命中（含 id/role/detail）。 */
  pick(screen: { x: number; y: number }, options: { slack?: number; filter?: (entry: Pickable3D) => boolean } = {}): PickHit<Pickable3D> | null {
    const scene = this.scene;
    if (scene === null) {
      return null;
    }
    const ray = this.camera.screenRay({ x: screen.x / this.dprScale(), y: screen.y / this.dprScale() });
    return pickNearest(ray, scene.pickables, { slack: options.slack ?? 0, filter: options.filter });
  }

  /**
   * 射线拾取（全部命中，按距离升序）。
   *
   * 叠层场景里同一个像素下常有多个候选（走线压在块上、块上再叠高亮壳），
   * 调用方需要按角色挑自己的那一类，所以这里不做"只留最近"。
   */
  pickAll(
    screen: { x: number; y: number },
    options: { slack?: number; filter?: (entry: Pickable3D) => boolean; limit?: number } = {},
  ): Array<PickHit<Pickable3D>> {
    const scene = this.scene;
    if (scene === null) {
      return [];
    }
    const ray = this.camera.screenRay({ x: screen.x / this.dprScale(), y: screen.y / this.dprScale() });
    const slack = Math.max(0, options.slack ?? 0);
    const hits: Array<PickHit<Pickable3D>> = [];
    for (const entry of scene.pickables) {
      if (options.filter !== undefined && !options.filter(entry)) {
        continue;
      }
      const box = slack > 0 ? inflateBox(entry.bounds, slack) : entry.bounds;
      const t = rayBoxEntry(ray, box);
      if (t === null) {
        continue;
      }
      hits.push({ entry, t, point: pointOnRay(ray, t) });
    }
    hits.sort((a, b) => a.t - b.t);
    const limit = options.limit ?? hits.length;
    return limit > 0 ? hits.slice(0, limit) : hits;
  }

  dispose(): void {
    if (this.disposed) {
      return;
    }
    this.disposed = true;
    const gl = this.gl;
    for (const entry of this.geometry) {
      this.freeGpu(entry.gpu);
    }
    this.geometry = [];
    for (const buffer of this.lineBuffers) {
      gl.deleteBuffer(buffer.positions);
      gl.deleteBuffer(buffer.colors);
    }
    this.lineBuffers = [];
    if (this.labelBuffer !== null) {
      gl.deleteBuffer(this.labelBuffer);
      this.labelBuffer = null;
    }
    this.atlas?.dispose(gl);
    for (const program of [this.solidProgram, this.lineProgram, this.labelProgram]) {
      if (program !== null) {
        gl.deleteProgram(program.program);
      }
    }
    this.scene = null;
  }

  private dprScale(): number {
    // 屏幕坐标一律用 CSS 像素；相机也按 CSS 像素建模。
    return 1;
  }

  private uploadScene(scene: Scene3D): void {
    const gl = this.gl;
    const cache = this.options.cacheGeometry === true;
    const previous = this.geometry;
    const lines = this.lineBuffers;
    this.geometry = [];
    this.lineBuffers = [];

    const groups = solidGroups(scene.solids, cache && this.uint32Indices);
    for (const [i, parts] of groups.entries()) {
      const old = cache ? previous[i] : undefined;
      const gpu: GpuGeometry = old?.gpu ?? {
        boxes: null, instances: 0,
        positions: gl.createBuffer(), normals: gl.createBuffer(),
        colors: gl.createBuffer(), indices: gl.createBuffer(),
        indexCount: 0, indexFormat: gl.UNSIGNED_SHORT,
      };
      if (!gpu.positions || !gpu.normals || !gpu.colors || !gpu.indices) {
        this.freeGpu(gpu);
        continue;
      }
      const isBox = !!parts[0]!.boxes;
      const prior = !!old?.parts[0]?.boxes === isBox ? old?.parts : undefined;
      if (isBox) {
        gpu.boxes ??= gl.createBuffer();
        if (!gpu.boxes) {
          this.freeGpu(gpu);
          continue;
        }
        this.upload(gpu.boxes, floats(parts, prior, p => p.boxes!));
      } else if (gpu.boxes) {
        gl.deleteBuffer(gpu.boxes);
        gpu.boxes = null;
      }
      gpu.instances = isBox ? parts.reduce((n, p) => n + p.boxes!.length / 7, 0) : 0;
      // All box roles share the same unit mesh. Only concatenate their instance data.
      const mesh = isBox ? parts.slice(0, 1) : parts;
      const oldMesh = isBox ? prior?.slice(0, 1) : prior;
      this.upload(gpu.positions, floats(mesh, oldMesh, p => p.positions));
      this.upload(gpu.normals, floats(mesh, oldMesh, p => p.normals));
      this.upload(gpu.colors, floats(parts, prior, p => p.colors));
      const elements = indices(mesh, oldMesh);
      if (elements) {
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gpu.indices);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, elements, gl.STATIC_DRAW);
        gpu.indexCount = elements.length;
        gpu.indexFormat = elements instanceof Uint32Array ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT;
      }
      this.geometry.push({ parts, gpu });
    }
    for (const entry of previous.slice(cache ? groups.length : 0)) this.freeGpu(entry.gpu);

    const visible = scene.lines.filter(line => line.positions.length > 0);
    const lineGroups = cache && visible.length ? [visible] : visible.map(line => [line]);
    for (const [i, parts] of lineGroups.entries()) {
      const old = cache ? lines[i] : undefined;
      const positions = old?.positions ?? gl.createBuffer();
      const colors = old?.colors ?? gl.createBuffer();
      if (!positions || !colors) {
        if (positions) gl.deleteBuffer(positions);
        if (colors) gl.deleteBuffer(colors);
        continue;
      }
      this.upload(positions, floats(parts, old?.parts, p => p.positions));
      this.upload(colors, floats(parts, old?.parts, p => p.colors));
      const count = parts.reduce((n, p) => n + p.positions.length / 3, 0);
      this.lineBuffers.push({ parts, positions, colors, count });
    }
    for (const line of lines.slice(cache ? lineGroups.length : 0)) {
      gl.deleteBuffer(line.positions);
      gl.deleteBuffer(line.colors);
    }
  }

  private upload(buffer: WebGLBuffer, data: Float32Array | null): void {
    if (data === null) return;
    const gl = this.gl;
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  }

  private freeGpu(gpu: GpuGeometry): void {
    const gl = this.gl;
    if (gpu.boxes) gl.deleteBuffer(gpu.boxes);
    if (gpu.positions !== null) {
      gl.deleteBuffer(gpu.positions);
    }
    if (gpu.normals !== null) {
      gl.deleteBuffer(gpu.normals);
    }
    if (gpu.colors !== null) {
      gl.deleteBuffer(gpu.colors);
    }
    if (gpu.indices !== null) {
      gl.deleteBuffer(gpu.indices);
    }
  }

  private drawSolids(viewProj: Float32Array): void {
    const gl = this.gl;
    const compiled = this.solidProgram;
    if (compiled === null) {
      return;
    }
    gl.useProgram(compiled.program);
    const positionLocation = compiled.attributes["aPosition"] ?? -1;
    const normalLocation = compiled.attributes["aNormal"] ?? -1;
    const colorLocation = compiled.attributes["aColor"] ?? -1;
    gl.uniformMatrix4fv(compiled.uniforms["uViewProj"] ?? null, false, viewProj);
    const light = this.options.lightDir ?? [0.35, -0.55, 0.75];
    gl.uniform3f(compiled.uniforms["uLightDir"] ?? null, light[0], light[1], light[2]);
    gl.uniform1f(compiled.uniforms["uAmbient"] ?? null, this.options.ambient ?? 0.62);
    gl.uniform1f(compiled.uniforms["uFlat"] ?? null, 0);
    for (const { parts, gpu } of this.geometry) {
      if (gpu.indices === null || gpu.indexCount === 0) continue;
      const batch = parts[0]!;
      if (batch.role === "highlight") {
        // 高亮层用半透明覆盖，写入深度会让它把选中块"顶掉"，这里关掉深度写入。
        gl.depthMask(false);
        gl.polygonOffset(-1, -1);
        gl.enable(gl.POLYGON_OFFSET_FILL);
      }
      if (gpu.positions !== null && positionLocation >= 0) {
        gl.bindBuffer(gl.ARRAY_BUFFER, gpu.positions);
        gl.enableVertexAttribArray(positionLocation);
        gl.vertexAttribPointer(positionLocation, 3, gl.FLOAT, false, 0, 0);
      }
      if (gpu.normals !== null && normalLocation >= 0) {
        gl.bindBuffer(gl.ARRAY_BUFFER, gpu.normals);
        gl.enableVertexAttribArray(normalLocation);
        gl.vertexAttribPointer(normalLocation, 3, gl.FLOAT, false, 0, 0);
      }
      if (gpu.colors !== null && colorLocation >= 0) {
        gl.bindBuffer(gl.ARRAY_BUFFER, gpu.colors);
        gl.enableVertexAttribArray(colorLocation);
        gl.vertexAttribPointer(colorLocation, 4, gl.FLOAT, false, 0, 0);
      }
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gpu.indices);
      if (gpu.boxes && this.instanceBoxes) {
        const gl2 = gl as WebGL2RenderingContext;
        const low = compiled.attributes["aMin"]!, high = compiled.attributes["aMax"]!;
        gl.uniform1f(compiled.uniforms["uBoxes"]!, 1);
        gl.bindBuffer(gl.ARRAY_BUFFER, gpu.boxes);
        gl.enableVertexAttribArray(low);
        gl.enableVertexAttribArray(high);
        gl.vertexAttribPointer(low, 3, gl.FLOAT, false, 28, 0);
        gl.vertexAttribPointer(high, 4, gl.FLOAT, false, 28, 12);
        gl2.vertexAttribDivisor(low, 1);
        gl2.vertexAttribDivisor(high, 1);
        gl2.vertexAttribDivisor(colorLocation, 1);
        gl2.drawElementsInstanced(gl.TRIANGLES, gpu.indexCount, gpu.indexFormat, 0, gpu.instances);
        gl2.vertexAttribDivisor(low, 0);
        gl2.vertexAttribDivisor(high, 0);
        gl2.vertexAttribDivisor(colorLocation, 0);
        gl.disableVertexAttribArray(low);
        gl.disableVertexAttribArray(high);
        gl.uniform1f(compiled.uniforms["uBoxes"]!, 0);
      } else {
        gl.drawElements(gl.TRIANGLES, gpu.indexCount, gpu.indexFormat, 0);
      }
      this.drawn.triangles += gpu.indexCount / 3 * (gpu.instances || 1);
      if (batch.role === "highlight") {
        gl.depthMask(true);
        gl.disable(gl.POLYGON_OFFSET_FILL);
      }
    }
    if (normalLocation >= 0) {
      gl.disableVertexAttribArray(normalLocation);
    }
  }

  private drawLines(viewProj: Float32Array): void {
    const gl = this.gl;
    const compiled = this.lineProgram;
    if (compiled === null || this.lineBuffers.length === 0) {
      return;
    }
    gl.useProgram(compiled.program);
    gl.uniformMatrix4fv(compiled.uniforms["uViewProj"] ?? null, false, viewProj);
    const positionLocation = compiled.attributes["aPosition"] ?? -1;
    const colorLocation = compiled.attributes["aColor"] ?? -1;
    for (const entry of this.lineBuffers) {
      if (positionLocation >= 0) {
        gl.bindBuffer(gl.ARRAY_BUFFER, entry.positions);
        gl.enableVertexAttribArray(positionLocation);
        gl.vertexAttribPointer(positionLocation, 3, gl.FLOAT, false, 0, 0);
      }
      if (colorLocation >= 0) {
        gl.bindBuffer(gl.ARRAY_BUFFER, entry.colors);
        gl.enableVertexAttribArray(colorLocation);
        gl.vertexAttribPointer(colorLocation, 4, gl.FLOAT, false, 0, 0);
      }
      gl.drawArrays(gl.LINES, 0, entry.count);
      this.drawn.segments += entry.count / 2;
    }
    if (positionLocation >= 0) {
      gl.disableVertexAttribArray(positionLocation);
    }
    if (colorLocation >= 0) {
      gl.disableVertexAttribArray(colorLocation);
    }
  }

  /**
   * 标签通道：投影 → 视口裁剪 → 贪心避让 → 一次 drawArrays。
   *
   * 图集缺字（超限）时计入 droppedLabels，界面可如实提示"文字已截断"。
   */
  private drawLabels(scene: Scene3D): void {
    const gl = this.gl;
    const compiled = this.labelProgram;
    const atlas = this.atlas;
    if (compiled === null || atlas === null || scene.labels.length === 0) {
      if (this.labelProgram === null || this.atlas === null) {
        this.drawn.droppedLabels = scene.labels.length;
      }
      return;
    }
    const limit = Math.min(this.options.maxLabels ?? 900, scene.labels.length);
    const ordered = [...scene.labels].sort((a, b) => a.priority - b.priority);
    const taken: Array<{ x0: number; y0: number; x1: number; y1: number }> = [];
    const data: number[] = [];
    for (const label of ordered) {
      if (data.length / (LABEL_VERTEX_FLOATS * LABEL_VERTICES) >= limit) {
        break;
      }
      const projected = this.camera.projectPoint([label.x, -label.y, label.z]);
      if (projected === null || !Number.isFinite(projected.x) || !Number.isFinite(projected.y)) {
        continue;
      }
      if (projected.x < -200 || projected.y < -200 || projected.x > this.cssWidth + 200 || projected.y > this.cssHeight + 200) {
        continue;
      }
      const rect = atlas.ensure({ text: label.text, sizePx: label.sizePx, bold: label.priority < 1 });
      if (rect === null) {
        this.drawn.droppedLabels += 1;
        continue;
      }
      const scale = 1;
      const width = rect.width * scale;
      const height = rect.height * scale;
      const anchorX =
        label.align === "center" ? projected.x - width / 2 : label.align === "right" ? projected.x - width : projected.x;
      const anchorY = projected.y - height / 2;
      const box = { x0: anchorX, y0: anchorY, x1: anchorX + width, y1: anchorY + height };
      const overlaps = taken.some((other) => box.x0 < other.x1 && other.x0 < box.x1 && box.y0 < other.y1 && other.y0 < box.y1);
      if (overlaps) {
        continue;
      }
      taken.push(box);
      pushLabelQuad(data, box, rect, label.color);
      this.drawn.labels += 1;
    }
    if (data.length === 0) {
      return;
    }
    atlas.upload(gl);
    const floats = data.length;
    if (this.labelBuffer === null || floats > this.labelCapacity) {
      if (this.labelBuffer !== null) {
        gl.deleteBuffer(this.labelBuffer);
      }
      this.labelBuffer = gl.createBuffer();
      this.labelCapacity = Math.max(floats, 4096);
      if (this.labelBuffer === null) {
        return;
      }
    }
    gl.useProgram(compiled.program);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.labelBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.DYNAMIC_DRAW);
    gl.depthMask(false);
    gl.disable(gl.DEPTH_TEST);
    gl.activeTexture(gl.TEXTURE0);
    if (atlas.textureId !== null) {
      gl.bindTexture(gl.TEXTURE_2D, atlas.textureId);
    }
    gl.uniform1i(compiled.uniforms["uAtlas"] ?? null, 0);
    gl.uniform2f(compiled.uniforms["uViewport"] ?? null, Math.max(1, this.cssWidth), Math.max(1, this.cssHeight));
    const offsetLocation = compiled.attributes["aOffset"] ?? -1;
    const uvLocation = compiled.attributes["aUv"] ?? -1;
    const colorLocation = compiled.attributes["aColor"] ?? -1;
    const stride = LABEL_VERTEX_FLOATS * 4;
    if (offsetLocation >= 0) {
      gl.enableVertexAttribArray(offsetLocation);
      gl.vertexAttribPointer(offsetLocation, 2, gl.FLOAT, false, stride, 0);
    }
    if (uvLocation >= 0) {
      gl.enableVertexAttribArray(uvLocation);
      gl.vertexAttribPointer(uvLocation, 2, gl.FLOAT, false, stride, 8);
    }
    if (colorLocation >= 0) {
      gl.enableVertexAttribArray(colorLocation);
      gl.vertexAttribPointer(colorLocation, 4, gl.FLOAT, false, stride, 16);
    }
    gl.drawArrays(gl.TRIANGLES, 0, floats / LABEL_VERTEX_FLOATS);
    if (uvLocation >= 0) {
      gl.disableVertexAttribArray(uvLocation);
    }
    if (colorLocation >= 0) {
      gl.disableVertexAttribArray(colorLocation);
    }
    gl.enable(gl.DEPTH_TEST);
    gl.depthMask(true);
  }
}

function pushLabelQuad(
  out: number[],
  box: { x0: number; y0: number; x1: number; y1: number },
  rect: { u0: number; v0: number; u1: number; v1: number },
  color: RgbaColor,
): void {
  const vertex = (x: number, y: number, u: number, v: number): void => {
    out.push(x, y, u, v, color[0] ?? 0, color[1] ?? 0, color[2] ?? 0, color[3] ?? 1);
  };
  vertex(box.x0, box.y0, rect.u0, rect.v0);
  vertex(box.x1, box.y0, rect.u1, rect.v0);
  vertex(box.x1, box.y1, rect.u1, rect.v1);
  vertex(box.x0, box.y0, rect.u0, rect.v0);
  vertex(box.x1, box.y1, rect.u1, rect.v1);
  vertex(box.x0, box.y1, rect.u0, rect.v1);
}
