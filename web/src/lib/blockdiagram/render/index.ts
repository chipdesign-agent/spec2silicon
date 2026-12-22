/** 渲染层入口：Canvas 2D 与 WebGL（3D）共用 `Renderer` 契约，后者拿不到上下文时返回 null。 */
import { Canvas2DRenderer, createCanvas2DRenderer } from "./canvas2d";
import { WebGLRenderer, createWebGLRenderer, type WebGLRendererOptions } from "./webgl";
import type { Renderer, RendererKind } from "./types";

export function createRenderer(
  kind: RendererKind,
  canvas: HTMLCanvasElement | null,
  options: { webgl?: WebGLRendererOptions } = {},
): Renderer | null {
  if (canvas === null) {
    return null;
  }
  switch (kind) {
    case "canvas2d":
      return createCanvas2DRenderer(canvas);
    case "webgl":
      return createWebGLRenderer(canvas, options.webgl);
  }
}

export { Canvas2DRenderer, WebGLRenderer, createCanvas2DRenderer, createWebGLRenderer };
export { RendererUnavailableError } from "./webgl";
export { buildBlockScene3D, STACK } from "./scene3d";
export type { BlockScene3DOptions, BlockScene3DResult, BlockScene3DView } from "./scene3d";
export { CANVAS_METRICS } from "./metrics";
export type { CanvasMetrics } from "./metrics";
export { readPalette, paletteSignature } from "./palette";
export { symbolFor, portLabel, kindBadge, inferGate, gateFor } from "./symbols";
export type { SymbolDef, SymbolShape, PathCommand } from "./symbols";
export { orthogonalRoute, junctionPoints, routeAll, distanceToPolyline } from "./routing";
export type { RouteTask, Segment } from "./routing";
export { portAnchor, wireShape, netPorts, wireMidpoint, distanceToWire } from "./geometry";
export type { PinAnchor, WireShape } from "./geometry";
export { emptyHover } from "./types";
export type {
  HoverState,
  Palette,
  PortHit,
  RenderScene,
  Renderer,
  RendererFactory,
  RendererKind as RendererKindType,
  SymbolStyle,
} from "./types";
