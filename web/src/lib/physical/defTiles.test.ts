import { describe, expect, it } from "vitest";
import { parseDef } from "./def";
import { DefSpatialTileIndex } from "./defTiles";

function designWithRoutes() {
  return parseDef([
    "DESIGN tiles ;", "UNITS DISTANCE MICRONS 1000 ;", "DIEAREA ( 0 0 ) ( 10000 10000 ) ;",
    "NETS 4 ;",
    "- west + ROUTED met1 ( 100 100 ) ( 500 100 ) ;",
    "- west_upper + ROUTED met1 ( 100 200 ) ( 500 200 ) ;",
    "- east + ROUTED met2 ( 9000 9000 ) ( 9500 9000 ) ;",
    "- cross_die + ROUTED met3 ( 100 5000 ) ( 9900 5000 ) ;",
    "END NETS", "END DESIGN",
  ].join("\n"));
}

describe("DEF spatial tiles", () => {
  it("loads complete nearby shapes at detail LOD and filters by layer", () => {
    const design = designWithRoutes();
    const layer = design.shapes.find((shape) => shape.net === "west")!.layer;
    const index = new DefSpatialTileIndex(design);
    const result = index.query({
      region: { minX: 0, minY: 0, maxX: 900, maxY: 900 },
      visibleLayers: [layer],
    });
    expect(result.lod).toBe("detail");
    expect(result.shapes.map((shape) => shape.net)).toEqual(["west", "west_upper"]);
    expect(result.shapes.every((shape) => shape.layer === layer)).toBe(true);
  });

  it("keeps long routes discoverable through the global span index", () => {
    const design = designWithRoutes();
    const layer = design.shapes.find((shape) => shape.net === "cross_die")!.layer;
    const index = new DefSpatialTileIndex(design);
    const result = index.query({
      region: { minX: 4_800, minY: 4_900, maxX: 5_200, maxY: 5_100 },
      visibleLayers: [layer],
    });
    expect(result.shapes.map((shape) => shape.net)).toEqual(["cross_die"]);
  });

  it("marks overview and regional sampling as partial instead of claiming full geometry", () => {
    const index = new DefSpatialTileIndex(designWithRoutes());
    const result = index.query({
      region: { minX: 0, minY: 0, maxX: 10_000, maxY: 10_000 },
      visibleLayers: null,
    });
    expect(result.lod).toBe("overview");
    expect(result.truncated).toBe(true);
    expect(result.shapes).toHaveLength(5);
  });
});
