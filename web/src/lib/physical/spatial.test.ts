import {it,expect} from "vitest";
import {parseDef} from "./def";
import {indexOfDesign,ruler,overlaps} from "./spatial";
import {buildPhysicalScene} from "./physicalScene";
const design=parseDef(`DESIGN chip ;
UNITS DISTANCE MICRONS 1000 ;
DIEAREA ( 0 0 ) ( 10000 10000 ) ;
NETS 2 ;
- data ( PIN data ) ( u1 A ) + ROUTED met1 ( 100 100 ) ( 900 100 ) ;
- vdd ( u1 VPWR ) + USE POWER + ROUTED met2 ( 5000 5000 ) ( 9000 5000 ) ;
END NETS
END DESIGN`);
it("keeps declared terminals and PDN use",()=>{
  expect(design.connectivity?.get("data")?.endpoints).toEqual(["PIN data","u1 A"]);
  expect(indexOfDesign(design).pdn.has("vdd")).toBe(true);
});
it("queries crossing geometry once and prioritizes selected nets",()=>{
  const box={minX:400,minY:0,maxX:600,maxY:200};
  const hits=indexOfDesign(design).query(box);
  expect(hits.filter(s=>s.role!=="die-area")).toHaveLength(1);
  expect(new Set(hits)).toEqual(new Set(design.shapes.filter(s=>overlaps(s.bbox,box))));
  expect(buildPhysicalScene(design,{display:{hidden:["PDN"]}}).stats.drawn).toBe(1);
  expect(buildPhysicalScene(design,{display:{mode:"only"},highlightNet:"vdd"}).stats.drawn).toBe(1);
});
it("reports signed deltas and both distances",()=>{
  const value=ruler({x:3,y:0},{x:0,y:4},0.001);
  expect(value).toContain("ΔX -3 dbu");
  expect(value).toContain("L1 7 dbu");
  expect(value).toContain("ΔXY 0.005 µm");
});
