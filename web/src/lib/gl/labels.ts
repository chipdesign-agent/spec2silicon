/**
 * 文字标签图集（Canvas2D → WebGL 纹理）。
 *
 * WebGL 本身没有文本绘制；专业 EDA 的标注始终屏幕恒定大小、不受透视影响，
 * 所以这里把字形烘进图集，绘制时按像素空间铺四边形（见 viewer.ts 的标签通道）。
 * 图集放不下时如实计入 `dropped`，不做省略号假装有字。
 */
import type { GL } from "./core";

export interface LabelAtlasOptions {
  /** 图集边长（像素）。 */
  size?: number;
  /** 字体族；默认取 CSS 变量 --font-ui 的兜底栈。 */
  fontFamily?: string;
  padding?: number;
  shelfGap?: number;
}

export interface GlyphRect {
  u0: number;
  v0: number;
  u1: number;
  v1: number;
  width: number;
  height: number;
}

export interface GlyphKey {
  text: string;
  sizePx: number;
  bold?: boolean;
}

/** measureText 在无字体的环境（jsdom）里返回 0，这里给一个确定的估算宽度兜底。 */
function estimateWidth(text: string, sizePx: number): number {
  return Math.max(sizePx * 0.5, text.length * sizePx * 0.62);
}

export class LabelAtlas {
  readonly size: number;
  private readonly canvas: HTMLCanvasElement;
  private readonly context: CanvasRenderingContext2D | null;
  private readonly texture: WebGLTexture | null;
  private readonly glyphs = new Map<string, GlyphRect>();
  private readonly fontFamily: string;
  private readonly padding: number;
  private readonly shelfGap: number;
  private cursorX = 0;
  private cursorY = 0;
  private shelfHeight = 0;
  private dirty = false;
  private dropped = 0;
  private disposed = false;

  private constructor(gl: GL, options: LabelAtlasOptions) {
    this.size = options.size ?? 1024;
    this.fontFamily = options.fontFamily ?? "system-ui, sans-serif";
    this.padding = options.padding ?? 2;
    this.shelfGap = options.shelfGap ?? 2;
    const canvas = document.createElement("canvas");
    canvas.width = this.size;
    canvas.height = this.size;
    this.canvas = canvas;
    this.context = canvas.getContext("2d");
    this.texture = gl.createTexture();
    if (this.texture !== null) {
      gl.bindTexture(gl.TEXTURE_2D, this.texture);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      this.uploadBlank(gl);
    }
  }

  /** 环境缺 2D 上下文（无 document / 无字体后端）时返回 null，由调用方跳过文字通道。 */
  static create(gl: GL, options: LabelAtlasOptions = {}): LabelAtlas | null {
    if (typeof document === "undefined") {
      return null;
    }
    try {
      const atlas = new LabelAtlas(gl, options);
      return atlas.context === null ? null : atlas;
    } catch {
      return null;
    }
  }

  get ready(): boolean {
    return this.texture !== null && this.context !== null;
  }

  get textureId(): WebGLTexture | null {
    return this.texture;
  }

  get droppedCount(): number {
    return this.dropped;
  }

  get entryCount(): number {
    return this.glyphs.size;
  }

  has(key: GlyphKey): boolean {
    return this.glyphs.get(this.keyFor(key)) !== undefined;
  }

  /** 登记字形（惰性：真正绘制前调用 `upload`）。已存在直接返回。 */
  ensure(key: GlyphKey): GlyphRect | null {
    const existing = this.glyphs.get(this.keyFor(key));
    if (existing !== undefined) {
      return existing;
    }
    if (this.context === null) {
      return null;
    }
    const context = this.context;
    context.font = this.fontFor(key);
    const measured = context.measureText(key.text);
    const width = Math.ceil(
      Number.isFinite(measured?.width) && (measured?.width ?? 0) > 0
        ? (measured?.width ?? 0) + this.padding * 2
        : estimateWidth(key.text, key.sizePx) + this.padding * 2,
    );
    const height = Math.ceil(key.sizePx * 1.5 + this.padding);
    if (width <= 0 || height <= 0) {
      this.dropped += 1;
      return null;
    }
    if (this.cursorX + width > this.size) {
      this.cursorX = 0;
      this.cursorY += this.shelfHeight + this.shelfGap;
      this.shelfHeight = 0;
    }
    if (this.cursorY + height > this.size) {
      this.dropped += 1;
      return null;
    }
    context.clearRect(this.cursorX, this.cursorY, width, height);
    context.fillStyle = "#ffffff";
    context.textBaseline = "alphabetic";
    context.font = this.fontFor(key);
    context.fillText(key.text, this.cursorX + this.padding, this.cursorY + key.sizePx + this.padding / 2);
    const rect: GlyphRect = {
      u0: this.cursorX / this.size,
      v0: this.cursorY / this.size,
      u1: (this.cursorX + width) / this.size,
      v1: (this.cursorY + height) / this.size,
      width,
      height,
    };
    this.glyphs.set(this.keyFor(key), rect);
    this.cursorX += width + this.shelfGap;
    this.shelfHeight = Math.max(this.shelfHeight, height);
    this.dirty = true;
    return rect;
  }

  rectFor(key: GlyphKey): GlyphRect | null {
    return this.glyphs.get(this.keyFor(key)) ?? null;
  }

  /** 有新字形时整张重传（图集不大，逐字形子上传反而更容易出错）。 */
  upload(gl: GL): boolean {
    if (!this.dirty || this.context === null || this.texture === null) {
      return false;
    }
    gl.bindTexture(gl.TEXTURE_2D, this.texture);
    try {
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, this.canvas);
    } catch {
      // 上下文没了：回清空白（这一步也可能失败），清掉脏标记后返回 false。
      // 文字通道坏掉不值得把整帧 3D 炸掉，调用方按 ready/dropped 处理。
      this.dirty = false;
      try {
        this.uploadBlank(gl);
      } catch {
        // 连空白都传不上去：等上下文恢复后下一次 ensure 会重新标脏。
      }
      return false;
    }
    this.dirty = false;
    return true;
  }

  dispose(gl: GL | null): void {
    if (this.disposed) {
      return;
    }
    this.disposed = true;
    if (gl !== null && this.texture !== null) {
      gl.deleteTexture(this.texture);
    }
    this.glyphs.clear();
  }

  private fontFor(key: GlyphKey): string {
    return `${key.bold ? "600 " : ""}${Math.max(6, Math.round(key.sizePx))}px ${this.fontFamily}`;
  }

  private keyFor(key: GlyphKey): string {
    return `${key.bold ? "b" : "r"}|${Math.round(key.sizePx)}|${key.text}`;
  }

  private uploadBlank(gl: GL): void {
    const empty = new Uint8Array(this.size * this.size * 4);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, this.size, this.size, 0, gl.RGBA, gl.UNSIGNED_BYTE, empty);
  }
}
