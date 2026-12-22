import { parseDef } from "./def";
import { decodeDefText } from "./defBytes";
import { DefSpatialTileIndex } from "./defTiles";
import type { PhysicalBBox, PhysicalDesign } from "./model";

type Request =
  | { id: number; type: "index"; bytes: ArrayBuffer }
  | { id: number; type: "query"; region: PhysicalBBox; visibleLayers: string[] | null };

let index: DefSpatialTileIndex | undefined;
let design: PhysicalDesign | undefined;

function post(payload: Record<string, unknown>, id: number): void {
  self.postMessage({ id, ...payload });
}

self.onmessage = (event: MessageEvent<Request>) => {
  const message = event.data;
  try {
    if (message.type === "index") {
      const started = Date.now();
      post({ type: "progress", stage: "parse", percent: 5 }, message.id);
      design = parseDef(decodeDefText(new Uint8Array(message.bytes)), {
        // The legacy 550k budget is for an all-at-once canvas. Keep a separate, explicit
        // safety ceiling for the worker index; visible tile responses have a much smaller cap.
        maxShapes: 3_000_000,
        maxShapesPerLayer: 2_500_000,
        maxVertices: 18_000_000,
      });
      post({ type: "progress", stage: "index", percent: 75, parsedShapes: design.stats.shapes }, message.id);
      index = new DefSpatialTileIndex(design);
      const summary = { ...design, shapes: [] };
      post({
        type: "indexed",
        design: summary,
        parsedShapes: design.stats.shapes,
        vertices: design.stats.vertices,
        incomplete: design.limits.shapesTruncated || design.limits.verticesTruncated,
        elapsedMs: Date.now() - started,
      }, message.id);
      return;
    }
    if (!index || !design) throw Error("DEF tile index is not ready");
    const result = index.query({ region: message.region, visibleLayers: message.visibleLayers });
    post({ type: "tile", ...result }, message.id);
  } catch (error) {
    post({ type: "error", error: String(error) }, message.id);
  }
};
