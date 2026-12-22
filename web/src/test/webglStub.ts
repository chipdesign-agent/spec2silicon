/**
 * 测试用 WebGL 上下文桩（jsdom 没有 WebGL 实现）。
 *
 * 只验证调用序列与参数（上传了几批、画了几何没有、缓冲区是否释放），
 * 不假装能读出像素——像素级正确性只能在浏览器里复验。
 */
import type { GL } from "../lib/gl/core";

export interface GlCall {
  name: string;
  args: unknown[];
}

export interface FakeGL {
  gl: GL;
  calls: GlCall[];
  /** 某个方法被调了几次，便于断言"没有重建几何"。 */
  countOf(name: string): number;
  reset(): void;
}

export interface FakeGLOptions {
  /** WebGL1 且没有 OES_element_index_uint 时 getExtension 返回 null。 */
  version?: 1 | 2;
  uint32Extension?: boolean;
  /** 模拟上下文丢失。 */
  contextLost?: boolean;
  /** 让着色器编译失败，走"不支持 3D"的降级分支。 */
  failCompile?: boolean;
  /** 编译通过但 LINK_STATUS 为 false：程序链接失败的分支。 */
  failLink?: boolean;
  /** 让某个 attribute 被优化掉（getAttribLocation 返回 -1）。 */
  droppedAttribute?: string;
}

const SPECIALS = new Set([
  "createShader",
  "createProgram",
  "createBuffer",
  "createTexture",
  "getUniformLocation",
  "getAttribLocation",
  "getShaderParameter",
  "getProgramParameter",
  "getExtension",
  "isContextLost",
  "getError",
  "getParameter",
  "getShaderInfoLog",
  "getProgramInfoLog",
]);

/** 造一个可记录调用的假 GL 上下文：常量返回稳定编号，方法记录后返回合理值。 */
export function createFakeGL(options: FakeGLOptions = {}): FakeGL {
  const version = options.version ?? 2;
  const uint32Extension = options.uint32Extension ?? version === 2;
  const calls: GlCall[] = [];
  const constants = new Map<string, number>();
  let nextConstant = 0x1000;
  let handle = 0;
  let attribSlot = 0;

  const target: Record<string, unknown> = {
    canvas: { width: 800, height: 600, style: {} as Record<string, string> },
    drawingBufferWidth: 800,
    drawingBufferHeight: 600,
  };

  const makeObject = (): Record<string, number> => {
    handle += 1;
    return { __fakeGlHandle: handle };
  };

  /** 常量必须与 get 分支发出去的是同一个值，否则比较永远不相等。 */
  const constantFor = (name: string): number => {
    const cached = constants.get(name);
    if (cached !== undefined) {
      return cached;
    }
    nextConstant += 1;
    constants.set(name, nextConstant);
    return nextConstant;
  };

  const proxy = new Proxy(target, {
    get(current, property) {
      if (typeof property === "symbol") {
        return undefined;
      }
      if (property in current) {
        return current[property];
      }
      if (/^[A-Z0-9_]+$/.test(property)) {
        return constantFor(property);
      }
      if (!SPECIALS.has(property)) {
        return (...args: unknown[]) => {
          calls.push({ name: property, args });
          return undefined;
        };
      }
      return (...args: unknown[]) => {
        calls.push({ name: property, args });
        switch (property) {
          case "createShader":
            return options.failCompile ? null : makeObject();
          case "createProgram":
          case "createBuffer":
          case "createTexture":
            return makeObject();
          case "getShaderParameter":
            return options.failCompile ? false : true;
          case "getProgramParameter":
            if (options.failCompile) {
              return false;
            }
            return !(options.failLink === true && args[1] === constantFor("LINK_STATUS"));
          case "getUniformLocation":
            return options.failCompile ? null : makeObject();
          case "getAttribLocation":
            if (options.failCompile) {
              return -1;
            }
            if (options.droppedAttribute !== undefined && options.droppedAttribute === args[1]) {
              return -1;
            }
            attribSlot += 1;
            return attribSlot - 1;
          case "getExtension":
            return uint32Extension || args[0] !== "OES_element_index_uint" ? makeObject() : null;
          case "isContextLost":
            return options.contextLost === true;
          case "getParameter":
            return 4096;
          default:
            return 0;
        }
      };
    },
    set(current, property, value) {
      if (typeof property === "string") {
        current[property] = value;
      }
      return true;
    },
  }) as unknown as GL;

  return {
    gl: proxy,
    calls,
    countOf: (name: string) => calls.filter((call) => call.name === name).length,
    reset: () => {
      calls.length = 0;
    },
  };
}

/** 把假上下文接到 canvas 上（2D 上下文仍由 setup.ts 的全局桩提供）。 */
export function attachFakeGL(canvas: HTMLCanvasElement, fake: FakeGL): void {
  // 真 GL 上下文的 canvas 指向宿主元素，resize() 会写回 width/height；
  // 桩里必须同样指真元素，否则尺寸断言永远看不到变化。
  (fake.gl as unknown as { canvas: HTMLCanvasElement }).canvas = canvas;
  Object.defineProperty(canvas, "getContext", {
    configurable: true,
    value: (kind: string) => (kind === "webgl2" || kind === "webgl" ? fake.gl : null),
  });
}
