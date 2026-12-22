import { expect, it, vi } from "vitest";
import { parseDef } from "./def";

it("indexes complete DEF geometry and returns only layer-filtered viewport tiles", async () => {
  const text = [
    "DESIGN tile_test ;", "UNITS DISTANCE MICRONS 1000 ;", "DIEAREA ( 0 0 ) ( 10000 10000 ) ;",
    "NETS 3 ;",
    "- local_a + ROUTED met1 ( 100 100 ) ( 200 100 ) ;",
    "- local_b + ROUTED met2 ( 100 200 ) ( 300 200 ) ;",
    "- remote + ROUTED met1 ( 9000 9000 ) ( 9800 9000 ) ;",
    "END NETS", "END DESIGN",
  ].join("\n");
  const expected = parseDef(text);
  const routeLayer = expected.shapes.find((shape) => shape.net === "local_a")!.layer;
  const postMessage = vi.fn();
  vi.stubGlobal("self", { postMessage });
  vi.resetModules();
  try {
    await import("./def.worker");
    self.onmessage!(new MessageEvent("message", {
      data: { id: 1, type: "index", bytes: new TextEncoder().encode(text).buffer },
    }));
    const indexed = postMessage.mock.calls.find(([payload]) => payload.type === "indexed")?.[0];
    expect(indexed.design.shapes).toEqual([]);
    expect(indexed.parsedShapes).toBe(expected.shapes.length);
    expect(indexed.incomplete).toBe(false);

    postMessage.mockClear();
    self.onmessage!(new MessageEvent("message", {
      data: { id: 2, type: "query", region: { minX: 0, minY: 0, maxX: 800, maxY: 800 }, visibleLayers: [routeLayer] },
    }));
    const tile = postMessage.mock.calls[0]![0];
    expect(tile.type).toBe("tile");
    expect(tile.lod).toBe("detail");
    expect(tile.shapes.map((shape: { net?: string }) => shape.net)).toEqual(["local_a"]);
    expect(tile.shapes.every((shape: { layer: string }) => shape.layer === routeLayer)).toBe(true);
  } finally {
    vi.unstubAllGlobals();
  }
});
