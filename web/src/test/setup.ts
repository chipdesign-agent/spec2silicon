/** vitest 全局钩子：每个用例后卸载 React 树，清空本地会话状态。 */
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// jsdom 不实现 Blob URL API：预览组件依赖它，这里给一个固定桩。
if (typeof URL.createObjectURL !== "function") {
  URL.createObjectURL = () => "blob:jsdom-stub";
}

if (typeof URL.revokeObjectURL !== "function") {
  URL.revokeObjectURL = () => undefined;
}

// jsdom 没有 canvas 实现：波形渲染只验证"不抛异常"，绘图调用一律 no-op。
const noopContext = new Proxy(
  { canvas: { width: 800, height: 400 } },
  {
    get: (target, prop) => {
      if (prop === "measureText") {
        return () => ({ width: 10 });
      }
      if (prop in target) {
        return (target as Record<string | symbol, unknown>)[prop];
      }
      return () => undefined;
    },
    set: () => true,
  },
) as unknown as CanvasRenderingContext2D;

Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
  configurable: true,
  value: () => noopContext,
});

if (typeof ResizeObserver === "undefined") {
  class NoopResizeObserver {
    observe(): void {}
    unobserve(): void {}
    disconnect(): void {}
  }
  globalThis.ResizeObserver = NoopResizeObserver as unknown as typeof ResizeObserver;
}

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});
