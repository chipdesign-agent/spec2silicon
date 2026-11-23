/**
 * WebGL 渲染器占位。
 *
 * 接口已经就位（`Renderer`），但这一轮不实现 WebGL：任何调用都抛
 * `RendererUnavailableError`，由调用方降级到 Canvas 2D。
 * 这样"预留 WebGL 实现位置"是显式的，而不是静默返回空画面。
 */
import type { Point, Rect } from "../types";
import type { PortHit, RenderScene, Renderer } from "./types";

export class RendererUnavailableError extends Error {
  readonly code = "UNSUPPORTED";

  constructor(message = "WebGL renderer is not implemented; use the canvas 2d renderer.") {
    super(message);
    this.name = "RendererUnavailableError";
  }
}

export class WebGLRenderer implements Renderer {
  readonly kind = "webgl" as const;

  constructor(_canvas: HTMLCanvasElement) {}

  setScene(_scene: RenderScene): void {
    throw new RendererUnavailableError();
  }

  setSize(_cssWidth: number, _cssHeight: number, _dpr: number): void {
    throw new RendererUnavailableError();
  }

  invalidate(_region?: Rect): void {
    throw new RendererUnavailableError();
  }

  flush(): void {
    throw new RendererUnavailableError();
  }

  hitTestBlock(_screen: Point, _slack?: number): string | null {
    throw new RendererUnavailableError();
  }

  hitTestNet(_screen: Point, _slack?: number): string | null {
    throw new RendererUnavailableError();
  }

  hitTestPort(_screen: Point, _slack?: number): PortHit | null {
    throw new RendererUnavailableError();
  }

  screenToWorld(_screen: Point): Point {
    throw new RendererUnavailableError();
  }

  worldToScreen(_world: Point): Point {
    throw new RendererUnavailableError();
  }

  dispose(): void {
    // 没有资源需要释放；占位实现保持幂等。
  }
}
