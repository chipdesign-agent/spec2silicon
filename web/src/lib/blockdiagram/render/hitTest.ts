/**
 * Shared scene hit-testing and channel/order cache helpers.
 *
 * Used by both Canvas2DRenderer and WebGLRenderer so CPU picking and
 * rendered geometry always share the exact same coordinate and LOD rules.
 */
import type { CanvasDoc, Point } from "../types";
import { screenToWorld, worldToScreen } from "../viewport";
import { channelOffsets, distanceToWire, portAnchor, wireShape } from "./geometry";
import type { CanvasMetrics } from "./metrics";
import type { PortHit, RenderScene, SymbolStyle } from "./types";

export class SceneQueryCache {
  private orderCache: { doc: CanvasDoc; index: Map<string, number> } | null = null;
  private channelCache: { doc: CanvasDoc; style: SymbolStyle; map: Map<string, number> } | null = null;
  private portCache: { doc: CanvasDoc; scope: string | null; connected: Set<string> } | null = null;

  orderIndex(scene: RenderScene): Map<string, number> {
    if (this.orderCache !== null && this.orderCache.doc === scene.doc) {
      return this.orderCache.index;
    }
    const index = new Map<string, number>();
    scene.doc.block_order.forEach((id, position) => index.set(id, position));
    this.orderCache = { doc: scene.doc, index };
    return index;
  }

  channelOffset(netId: string, scene: RenderScene, metrics: CanvasMetrics): number {
    const cache = this.channelCache;
    if (cache === null || cache.doc !== scene.doc || cache.style !== scene.style) {
      this.channelCache = {
        doc: scene.doc,
        style: scene.style,
        map: channelOffsets(scene.doc, scene.style, metrics),
      };
    }
    return this.channelCache?.map.get(netId) ?? 0;
  }

  connectedPorts(scene: RenderScene): ReadonlySet<string> {
    const cache = this.portCache;
    if (cache !== null && cache.doc === scene.doc && cache.scope === scene.scopeId) {
      return cache.connected;
    }
    const connected = new Set<string>();
    for (const net of Object.values(scene.doc.nets)) {
      if (net.scope_id !== scene.scopeId) {
        continue;
      }
      connected.add(`${net.from.block}:${net.from.port}`);
      connected.add(`${net.to.block}:${net.to.port}`);
    }
    this.portCache = { doc: scene.doc, scope: scene.scopeId, connected };
    return connected;
  }
}

export function hitTestBlockInScene(
  scene: RenderScene | null,
  screen: Point,
  slack: number,
  cache: SceneQueryCache,
): string | null {
  if (scene === null || scene.viewport.k <= 0) {
    return null;
  }
  const world = screenToWorld(scene.viewport, screen);
  const radius = Math.max(0, slack) / scene.viewport.k;
  const entries = scene.index.blocks.queryPoint(world.x, world.y, radius);
  const order = cache.orderIndex(scene);
  let best: string | null = null;
  let bestOrder = Number.NEGATIVE_INFINITY;
  for (const entry of entries) {
    const value = order.get(entry.id) ?? 0;
    if (value > bestOrder) {
      bestOrder = value;
      best = entry.id;
    }
  }
  return best;
}

export function hitTestNetInScene(
  scene: RenderScene | null,
  screen: Point,
  slack: number,
  metrics: CanvasMetrics,
  cache: SceneQueryCache,
): string | null {
  if (scene === null || scene.viewport.k <= 0) {
    return null;
  }
  const world = screenToWorld(scene.viewport, screen);
  const radius = Math.max(0, slack) / scene.viewport.k;
  const tolerance = radius + metrics.wireWidth / 2;
  const entries = scene.index.nets.queryPoint(world.x, world.y, radius + metrics.wireWidth);
  let best: string | null = null;
  let bestDistance = Number.POSITIVE_INFINITY;
  for (const entry of entries) {
    const net = scene.doc.nets[entry.id];
    if (net === undefined) {
      continue;
    }
    const shape = wireShape(scene.doc, net, scene.style, metrics, {
      offset: cache.channelOffset(net.id, scene, metrics),
    });
    if (shape === null) {
      continue;
    }
    const distance = distanceToWire(shape, world);
    if (distance <= tolerance && distance < bestDistance) {
      bestDistance = distance;
      best = entry.id;
    }
  }
  return best;
}

export function hitTestPortInScene(
  scene: RenderScene | null,
  screen: Point,
  slack: number,
  metrics: CanvasMetrics,
): PortHit | null {
  if (scene === null || scene.viewport.k <= 0) {
    return null;
  }
  const radius = Math.max(metrics.portHitDiameter / 2, Math.max(0, slack));
  const world = screenToWorld(scene.viewport, screen);
  const worldSlack = radius / scene.viewport.k;
  const candidates = scene.index.blocks.queryPoint(world.x, world.y, worldSlack + metrics.blockWidth);
  let best: PortHit | null = null;
  let bestDistance = Number.POSITIVE_INFINITY;
  for (const entry of candidates) {
    const block = scene.doc.blocks[entry.id];
    if (block === undefined) {
      continue;
    }
    for (const port of block.ports) {
      const anchor = portAnchor(block, port.id, scene.style, { metrics });
      if (anchor === null) {
        continue;
      }
      const onScreen = worldToScreen(scene.viewport, anchor.pin);
      const distance = Math.hypot(onScreen.x - screen.x, onScreen.y - screen.y);
      if (distance <= radius && distance < bestDistance) {
        bestDistance = distance;
        best = { block: block.id, port: port.id, direction: port.direction, point: anchor.pin };
      }
    }
  }
  return best;
}
