/** 渲染层入口：Canvas 2D 为当前实现，WebGL 为显式占位。 */
import { Canvas2DRenderer, createCanvas2DRenderer } from "./canvas2d";
import { WebGLRenderer } from "./webgl";
import type { Renderer, RendererKind } from "./types";

export function createRenderer(kind: RendererKind, canvas: HTMLCanvasElement | null): Renderer | null {
  if (canvas === null) {
    return null;
  }
  switch (kind) {
    case "canvas2d":
      return createCanvas2DRenderer(canvas);
    case "webgl":
      return new WebGLRenderer(canvas);
  }
}

export { Canvas2DRenderer, WebGLRenderer, createCanvas2DRenderer };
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
