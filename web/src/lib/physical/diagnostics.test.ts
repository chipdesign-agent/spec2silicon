import {expect,it} from "vitest";
import {density,markers,moves,timing} from "./diagnostics";
import {emptyDesign} from "./model";

it("preserves layers and maps microns into the selected DEF units",()=>{
  const list=markers("violation type: Short\nsrcs: net:a net:b\nbbox = (1.2, -2) - (3, 4) on Layer met1",0.001);
  expect(list[0]).toMatchObject({layer:"met1",box:{minX:1200,minY:-2000,maxX:3000,maxY:4000}});
  expect(markers("no coordinates",0.001)).toEqual([]);
});
it("separates clock and data segments and ignores incomplete paths",()=>{
  expect(timing(`Startpoint: a
Endpoint: b
Path Type: max
 clk0 (net)
 ^ a/Q (ff)
 data (net)
 ^ b/D (ff)
 data arrival time
 clk1 (net)
 -0.04 slack (VIOLATED)
Startpoint: incomplete`)).toEqual([{start:"a",end:"b",kind:"Setup",cells:["a","b"],nets:["data"],slack:-0.04}]);
});
it("compares consistent physical units and counts placed origins",()=>{
  const d=emptyDesign("def","chip");
  d.units.dbuInMicrons=0.001;
  d.die={minX:0,minY:0,maxX:10000,maxY:10000};
  d.components.push({name:"u",cell:"ff",placed:true,x:1000,y:0,orientation:"N"});
  const base=structuredClone(d);
  base.units.dbuInMicrons=0.002;
  expect(moves(d,base)[0]?.distance).toBe(1);
  expect(density(d)[0]?.label).toBe("1");
});
