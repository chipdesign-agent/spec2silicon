/**
 * 文字图集的单元测试。
 *
 * WebGL 没有文本绘制，字形先烘到 Canvas2D 图集再当纹理用。这里钉的是：
 * 建档参数（字体串、留白、货架推进）、溢出记账（放不下必须算 dropped）、
 * 脏标记与纹理重传的对应关系、以及上下文坏掉时不抛穿渲染循环。
 * 字形像素是否清晰只能在浏览器里复验，桩里不假装读得出画面。
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { createFakeGL } from "../../test/webglStub";
import { LabelAtlas } from "./labels";
import type { GL } from "./core";

interface Call {
  name: string;
  args: unknown[];
}

const baseGetContext = HTMLCanvasElement.prototype.getContext;
let drawCalls: Call[] = [];

/** 记录 2D 绘制调用的上下文桩（measureText 给确定宽度，便于精确算格子）。 */
function installRecording2D(): void {
  drawCalls = [];
  Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
    configurable: true,
    value: function (this: HTMLCanvasElement, kind: string): unknown {
      if (kind !== "2d") {
        return baseGetContext.call(this, kind);
      }
      const record = drawCalls;
      const state: Record<string, unknown> = {};
      return new Proxy(state, {
        get(target, property) {
          if (typeof property === "symbol") {
            return undefined;
          }
          if (property === "measureText") {
            return (text: string) => ({ width: String(text).length * 6 });
          }
          if (property in target) {
            return target[property];
          }
          return (...args: unknown[]) => {
            record.push({ name: String(property), args });
          };
        },
        set(target, property, value) {
          if (typeof property === "string") {
            record.push({ name: `set:${property}`, args: [value] });
            target[property] = value;
          }
          return true;
        },
      });
    } as unknown as typeof HTMLCanvasElement.prototype.getContext,
  });
}

function restoreGetContext(): void {
  Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
    configurable: true,
    value: baseGetContext,
  });
}

function makeAtlas(options: Parameters<typeof LabelAtlas.create>[1] = {}) {
  // 每个用例只看自己那张图集：上下文代理在 create 里捕获当前数组。
  drawCalls = [];
  const fake = createFakeGL();
  const atlas = LabelAtlas.create(fake.gl, options);
  if (atlas === null) {
    throw new Error("atlas missing");
  }
  return { fake, atlas };
}

/** 只统计画字形的次数，set 记录混进来会让断言失去意义。 */
const fillCount = (): number => drawCalls.filter((call) => call.name === "fillText").length;
const fontStrings = (): unknown[] => drawCalls.filter((call) => call.name === "set:font").map((call) => call.args[0]);

// 每个用例重新接上录制桩：中间有用例会故意把 getContext 改成别的实现。
beforeEach(installRecording2D);
afterEach(restoreGetContext);

describe("LabelAtlas — 初始化", () => {
  it("创建时就分配纹理并设好线性过滤 + 边缘钳制", () => {
    const { fake, atlas } = makeAtlas({ size: 256 });
    expect(atlas.ready).toBe(true);
    expect(atlas.textureId).not.toBeNull();
    expect(fake.countOf("createTexture")).toBe(1);
    expect(fake.calls.some((call) => call.name === "bindTexture")).toBe(true);
    expect(fake.calls.filter((call) => call.name === "texParameteri")).toHaveLength(4);
    expect(fake.calls.some((call) => call.name === "texParameteri" && call.args[2] === fake.gl.CLAMP_TO_EDGE)).toBe(true);
    // 预乘 alpha 会把字形边缘算黑，图集必须按非预乘上传。
    expect(fake.calls.some((call) => call.name === "pixelStorei" && call.args[1] === false)).toBe(true);
    // 构造时先传一张空白：9 参数形式（宽高+格式+TypedArray）。
    const blank = fake.calls.find((call) => call.name === "texImage2D");
    expect(blank?.args).toHaveLength(9);
    expect(atlas.entryCount).toBe(0);
    expect(fillCount()).toBe(0);
  });

  it("环境给不出 2D 上下文时返回 null，让调用方跳过文字通道", () => {
    Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
      configurable: true,
      value: (kind: string) => (kind === "2d" ? null : createFakeGL().gl),
    });
    const fake = createFakeGL();
    expect(LabelAtlas.create(fake.gl)).toBeNull();
  });
});

describe("LabelAtlas — 字形建档", () => {
  it("按 measureText 的宽度加留白占位，UV 归一到图集边长", () => {
    const { atlas } = makeAtlas({ size: 256 });
    const rect = atlas.ensure({ text: "clk", sizePx: 11 });
    // 宽度 3*6 + padding*2 = 22；高度 ceil(11*1.5 + 2) = 19。
    expect(rect).toMatchObject({ width: 22, height: 19, u0: 0, v0: 0 });
    expect(rect?.u1).toBeCloseTo(22 / 256, 10);
    expect(rect?.v1).toBeCloseTo(19 / 256, 10);
    expect(atlas.has({ text: "clk", sizePx: 11 })).toBe(true);
    expect(fontStrings()).toContain("11px system-ui, sans-serif");
    // 基线在字号行内、左侧留出 padding，否则字形会被切掉半像素。
    expect(drawCalls.find((call) => call.name === "fillText")?.args)
      .toEqual(["clk", 2, 11 + 1]);
  });

  it("同一 key 复用已有条目，不重复占用图集", () => {
    const { atlas } = makeAtlas({ size: 256 });
    const first = atlas.ensure({ text: "q", sizePx: 11 });
    const again = atlas.ensure({ text: "q", sizePx: 11 });
    expect(again).toBe(first);
    expect(atlas.entryCount).toBe(1);
    expect(fillCount()).toBe(1);
    // 取整后同档：11.4 与 11 共用一份字形。
    expect(atlas.ensure({ text: "q", sizePx: 11.4 })).toBe(first);
    expect(atlas.entryCount).toBe(1);
  });

  it("粗体与常规分开建档，下一个字形沿货架推进", () => {
    const { atlas } = makeAtlas({ size: 256 });
    const regular = atlas.ensure({ text: "ab", sizePx: 12 });
    const bold = atlas.ensure({ text: "ab", sizePx: 12, bold: true });
    expect(bold).not.toBe(regular);
    expect(atlas.entryCount).toBe(2);
    expect(fontStrings()).toContain("600 12px system-ui, sans-serif");
    // 货架间距 2：第二个格子从 width + gap 之后开始。
    expect(regular?.width).toBe(16);
    expect(bold?.u0).toBeCloseTo((16 + 2) / 256, 10);
    // 小字号下限 6px，别让 CSS 传 0 导致字体串非法。
    atlas.ensure({ text: "tiny", sizePx: 2 });
    expect(fontStrings()).toContain("6px system-ui, sans-serif");
  });

  it("图集放不下时如实计入 dropped，不假装画上了", () => {
    const { atlas } = makeAtlas({ size: 64 });
    let placed = 0;
    for (let index = 0; index < 40; index += 1) {
      if (atlas.ensure({ text: `label-${index}`, sizePx: 11 }) !== null) {
        placed += 1;
      }
    }
    expect(placed).toBeGreaterThan(0);
    expect(atlas.droppedCount).toBeGreaterThan(0);
    expect(atlas.entryCount).toBe(placed);
    // 被丢弃的文本不建档：rectFor 拿不到东西，视图层据此计入 droppedLabels。
    expect(atlas.rectFor({ text: "label-39", sizePx: 11 })).toBeNull();
  });
});

describe("LabelAtlas — 纹理重传与释放", () => {
  it("只有新字形才重传，重复上传不重复占带宽", () => {
    const { fake, atlas } = makeAtlas({ size: 256 });
    const uploads = (): number => fake.calls.filter((call) => call.name === "texImage2D").length;
    const afterBlank = uploads();
    expect(atlas.upload(fake.gl)).toBe(false);
    expect(uploads()).toBe(afterBlank);
    atlas.ensure({ text: "full", sizePx: 11 });
    expect(atlas.upload(fake.gl)).toBe(true);
    // 整张重传走 canvas 重载：6 参数。
    const texCalls = fake.calls.filter((call) => call.name === "texImage2D");
    expect(texCalls[texCalls.length - 1]?.args).toHaveLength(6);
    expect(atlas.upload(fake.gl)).toBe(false);
    expect(uploads()).toBe(afterBlank + 1);
  });

  it("上传失败返回 false 而不是把整帧 3D 炸掉", () => {
    const fake = createFakeGL();
    let broken = false;
    const gl = new Proxy(fake.gl as unknown as object, {
      get(target, property, receiver) {
        if (property === "texImage2D" && broken) {
          return () => {
            throw new Error("OUT_OF_MEMORY");
          };
        }
        return Reflect.get(target, property, receiver);
      },
    }) as unknown as GL;
    const atlas = LabelAtlas.create(gl);
    if (atlas === null) {
      throw new Error("atlas missing");
    }
    broken = true;
    atlas.ensure({ text: "clk", sizePx: 11 });
    expect(() => atlas.upload(gl)).not.toThrow();
    expect(atlas.upload(gl)).toBe(false);
    // 脏标记已清：不会每帧重试同一张传不上去的图集。
    expect(atlas.upload(gl)).toBe(false);
  });

  it("dispose 释放纹理并清空建档，重复调用幂等", () => {
    const { fake, atlas } = makeAtlas({ size: 256 });
    atlas.ensure({ text: "clk", sizePx: 11 });
    const texture = atlas.textureId;
    atlas.dispose(fake.gl);
    expect(fake.calls.some((call) => call.name === "deleteTexture" && call.args[0] === texture)).toBe(true);
    expect(atlas.entryCount).toBe(0);
    expect(atlas.has({ text: "clk", sizePx: 11 })).toBe(false);
    atlas.dispose(fake.gl);
    expect(fake.countOf("deleteTexture")).toBe(1);
  });
});
