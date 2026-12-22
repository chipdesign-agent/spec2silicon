/**
 * WebGL 资源层的单元测试：契约是"拿不到就返回 null"，绝不假装成功。
 *
 * 用假上下文桩钉调用序列与参数（问的是哪个 API 版本、绑的是哪个 target、
 * 链接失败有没有把 program 删掉），像素结果只能在浏览器里复验。
 */
import { afterEach, describe, expect, it } from "vitest";
import { createFakeGL } from "../../test/webglStub";
import {
  acquireGL,
  compileProgram,
  createIndexBuffer,
  createStaticBuffer,
  indexType,
  SHADERS,
} from "./core";
import type { GL } from "./core";

function canvasAsking(handler: (kind: string, attributes?: WebGLContextAttributes) => unknown): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  Object.defineProperty(canvas, "getContext", { configurable: true, value: handler });
  return canvas;
}

const baseGetContext = HTMLCanvasElement.prototype.getContext;

afterEach(() => {
  Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
    configurable: true,
    value: baseGetContext,
  });
});

describe("acquireGL — 上下文获取与降级", () => {
  it("没有 canvas 时返回 null，不抛异常", () => {
    expect(acquireGL(null)).toBeNull();
  });

  it("优先要 webgl2，并按关闭 alpha/保留缓冲的属性申请", () => {
    const fake = createFakeGL();
    const asked: Array<{ kind: string; attributes?: WebGLContextAttributes }> = [];
    const result = acquireGL(canvasAsking((kind, attributes) => {
      asked.push({ kind, ...(attributes === undefined ? {} : { attributes }) });
      return fake.gl;
    }));
    expect(asked.map((entry) => entry.kind)).toEqual(["webgl2"]);
    expect(result?.version).toBe(2);
    expect(result?.uint32Indices).toBe(true);
    // alpha:false → 画布不透明，合成更快；antialias:true → 挤出块的棱边不锯齿。
    expect(asked[0]?.attributes).toMatchObject({
      alpha: false,
      antialias: true,
      depth: true,
      stencil: false,
      preserveDrawingBuffer: false,
    });
  });

  it("webgl2 拿不到时退回 webgl，32 位索引取决于扩展", () => {
    const fake = createFakeGL({ version: 1, uint32Extension: true });
    const asked: string[] = [];
    const result = acquireGL(canvasAsking((kind) => {
      asked.push(kind);
      return kind === "webgl2" ? null : fake.gl;
    }));
    expect(asked).toEqual(["webgl2", "webgl"]);
    expect(result?.version).toBe(1);
    expect(result?.uint32Indices).toBe(true);
    expect(fake.calls.some((call) => call.name === "getExtension" && call.args[0] === "OES_element_index_uint")).toBe(true);
  });

  it("WebGL1 没有 OES_element_index_uint 时如实报不支持 32 位索引", () => {
    const fake = createFakeGL({ version: 1, uint32Extension: false });
    const result = acquireGL(canvasAsking((kind) => (kind === "webgl2" ? null : fake.gl)));
    expect(result?.version).toBe(1);
    expect(result?.uint32Indices).toBe(false);
  });

  it("getContext 抛错（浏览器禁用 WebGL）时不向外传播，两个版本都试过才放弃", () => {
    const asked: string[] = [];
    const result = acquireGL(canvasAsking((kind) => {
      asked.push(kind);
      throw new Error("WebGL context creation was refused");
    }));
    expect(asked).toEqual(["webgl2", "webgl"]);
    expect(result).toBeNull();
  });

  it("返回的对象不是 WebGL 上下文（没有 getParameter）时视为不可用", () => {
    const lookalike = { createShader: () => null } as unknown as GL;
    expect(acquireGL(canvasAsking(() => lookalike))).toBeNull();
  });
});

describe("compileProgram — 编译与资源回收", () => {
  it("从顶点与片元两段源码里收集 uniform，属性名齐全", () => {
    const fake = createFakeGL();
    const compiled = compileProgram(fake.gl, SHADERS.solid.vertex, SHADERS.solid.fragment);
    expect(compiled).not.toBeNull();
    expect(Object.keys(compiled?.uniforms ?? {}).sort()).toEqual(
      ["uAmbient", "uFlat", "uLightDir", "uViewProj"].sort(),
    );
    expect(Object.keys(compiled?.attributes ?? {}).sort()).toEqual(
      ["aColor", "aNormal", "aPosition"].sort(),
    );
    // uLightDir 只在片元里声明：漏掉第二段源码就会拿不到它。
    expect(compiled?.uniforms["uLightDir"]).not.toBeNull();
    expect(fake.countOf("linkProgram")).toBe(1);
  });

  it("标签着色器用像素空间的 uniform，纹理采样名也收进来", () => {
    const fake = createFakeGL();
    const compiled = compileProgram(fake.gl, SHADERS.label.vertex, SHADERS.label.fragment);
    expect(Object.keys(compiled?.uniforms ?? {}).sort()).toEqual(["uAtlas", "uViewport"].sort());
    expect(Object.keys(compiled?.attributes ?? {}).sort()).toEqual(["aColor", "aOffset", "aUv"].sort());
  });

  it("着色器创建失败时直接返回 null，不去 link 一个空程序", () => {
    const fake = createFakeGL({ failCompile: true });
    expect(compileProgram(fake.gl, SHADERS.solid.vertex, SHADERS.solid.fragment)).toBeNull();
    expect(fake.countOf("createProgram")).toBe(0);
    expect(fake.countOf("linkProgram")).toBe(0);
  });

  it("链接失败时删掉 program，避免泄漏 GPU 对象", () => {
    const fake = createFakeGL({ failLink: true });
    expect(compileProgram(fake.gl, SHADERS.solid.vertex, SHADERS.solid.fragment)).toBeNull();
    const deleted = fake.calls.filter((call) => call.name === "deleteProgram");
    expect(deleted).toHaveLength(1);
    expect(fake.countOf("getUniformLocation")).toBe(0);
  });

  it("被优化掉的 attribute（location -1）不写进映射表", () => {
    const fake = createFakeGL({ droppedAttribute: "aNormal" });
    const compiled = compileProgram(fake.gl, SHADERS.solid.vertex, SHADERS.solid.fragment);
    expect(Object.keys(compiled?.attributes ?? {})).toEqual(["aPosition", "aColor"]);
    expect(compiled?.attributes["aNormal"]).toBeUndefined();
  });
});

describe("缓冲上传与索引类型", () => {
  it("顶点缓冲绑到 ARRAY_BUFFER 并按静态用途上传", () => {
    const fake = createFakeGL();
    const data = new Float32Array([0, 0, 0, 1, 0, 0]);
    const buffer = createStaticBuffer(fake.gl, data);
    expect(buffer).not.toBeNull();
    expect(fake.calls.filter((call) => call.name === "bindBuffer").map((call) => call.args[0]))
      .toEqual([fake.gl.ARRAY_BUFFER]);
    const upload = fake.calls.find((call) => call.name === "bufferData");
    expect(upload?.args[1]).toBe(data);
    expect(upload?.args[2]).toBe(fake.gl.STATIC_DRAW);
  });

  it("索引缓冲绑到 ELEMENT_ARRAY_BUFFER", () => {
    const fake = createFakeGL();
    const indices = new Uint16Array([0, 1, 2]);
    expect(createIndexBuffer(fake.gl, indices)).not.toBeNull();
    expect(fake.calls.filter((call) => call.name === "bindBuffer").map((call) => call.args[0]))
      .toEqual([fake.gl.ELEMENT_ARRAY_BUFFER]);
    expect(fake.calls.find((call) => call.name === "bufferData")?.args[0]).toBe(fake.gl.ELEMENT_ARRAY_BUFFER);
  });

  it("createBuffer 返回 null（显存耗尽）时不伪造缓冲句柄", () => {
    const fake = createFakeGL();
    Object.defineProperty(fake.gl, "createBuffer", { configurable: true, value: () => null });
    expect(createStaticBuffer(fake.gl, new Float32Array([1]))).toBeNull();
    expect(createIndexBuffer(fake.gl, new Uint16Array([1]))).toBeNull();
    // 没有句柄就不该产生绑定与上传。
    expect(fake.countOf("bindBuffer")).toBe(0);
    expect(fake.countOf("bufferData")).toBe(0);
  });

  it("索引类型跟数组实际宽度走", () => {
    const fake = createFakeGL();
    expect(indexType(fake.gl, new Uint32Array([0]))).toBe(fake.gl.UNSIGNED_INT);
    expect(indexType(fake.gl, new Uint16Array([0]))).toBe(fake.gl.UNSIGNED_SHORT);
  });
});
