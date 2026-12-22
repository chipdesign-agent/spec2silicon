import {expect,it} from "vitest";
import {areaMap,lefSizes,skySizes} from "./footprints";
import {emptyDesign} from "./model";
import type {GdsLibrary} from "./gds";

const lef="MACRO cell\n SIZE 2 BY 1 ;\nEND cell";
it("rejects technology-only LEF and conflicting definitions",()=>{
  expect(()=>lefSizes("LAYER met1\nEND met1")).toThrow();
  expect(()=>lefSizes(lef+"\n"+lef.replace("2 BY","3 BY"))).toThrow();
});
it("splits rotated placements at grid edges and excludes spacers",()=>{
  const d=emptyDesign("def","chip");
  d.die={minX:0,minY:0,maxX:32000,maxY:32000};
  d.units={...d.units,dbuInMicrons:0.001,plausible:true};
  const c={name:"a",cell:"cell",x:0,y:500,orientation:"FE",placed:true};
  d.components.push(c,{...c,name:"b",cell:"pad",x:5000});
  const sizes=lefSizes(lef+"\nMACRO pad\nCLASS CORE SPACER ;\nSIZE 1 BY 1 ;\nEND pad");
  const result=areaMap(d,sizes);
  expect(result.marks.map(m=>m.label)).toEqual(["100.00%","50.00%","50.00%"]);
  expect(result.marks.every(m=>m.box.minX===0)).toBe(true);
  expect(result.excluded).toBe(1);
  expect(areaMap(d,sizes,true).marks.length).toBe(5);
});
it("accepts duplicate GDS boundaries but refuses conflicting sizes",()=>{
  const rect=(layer:number,w:number)=>({type:"boundary",layer,datatype:layer===81?4:0,
    points:[{x:0,y:0},{x:w,y:0},{x:w,y:2000},{x:0,y:2000}]});
  const elements=[rect(81,1000),rect(236,1000),rect(236,1000)];
  const lib={dbuInMicrons:0.001,cells:new Map([["sky130_fd_sc_hd__inv_1",{elements}]])} as unknown as GdsLibrary;
  expect([...skySizes(lib).values()][0]?.width).toBe(1);
  elements.push(rect(81,2000));
  expect(skySizes(lib).size).toBe(0);
});
