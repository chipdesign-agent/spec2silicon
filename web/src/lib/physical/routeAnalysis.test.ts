import {expect,it} from "vitest";
import {parseDef} from "./def";
import {regionDiff} from "./regionReview";
import {gridHeader,overflowGrid,routeChanges} from "./routeAnalysis";

function design(routes:string){
  return parseDef(`DESIGN chip ;
UNITS DISTANCE MICRONS 1000 ;
DIEAREA ( 0 0 ) ( 10000 10000 ) ;
NETS 1 ;
- a + ROUTED met1 ${routes} ;
END NETS
END DESIGN`);
}
const d=design("( 100 100 ) ( 900 100 )");
it("compares clipped wire length and a cell leaving the selected coordinates", async () => {
  const sample=(x:number,y:number)=>parseDef(`DESIGN chip ;
UNITS DISTANCE MICRONS 1000 ;
DIEAREA ( 0 0 ) ( 10000 10000 ) ;
COMPONENTS 1 ;
- u1 BUF + PLACED ( ${x} 100 ) N ;
END COMPONENTS
NETS 1 ;
- a + ROUTED met1 ( 100 ${y} ) ( 900 ${y} ) ;
END NETS
END DESIGN`);
  const region={bbox_dbu:{minX:200,maxX:600,minY:0,maxY:300},um_per_dbu:0.001,def_checksum:"a".repeat(64)};
  const signal=new AbortController().signal;
  const base=sample(300,100), current=sample(700,400);
  const result=await regionDiff(current,base,region,signal);
  expect(result.before).toMatchObject({cells:1, net_names:["a"], instances:[{instance:"u1",cell:"BUF"}]});
  expect(result.before.wire_um).toBeCloseTo(0.4);
  expect(result.after).toMatchObject({cells:0,wire_um:0});
  expect(result.shifted).toMatchObject([{name:"u1",distance:0.4}]);
  expect(result.diff).toMatchObject({removed:1,added:0});
  await expect(regionDiff(current,base,{...region,um_per_dbu:0.01},signal)).rejects.toThrow();
});
it("computes overflow without interpreting missing cells as zero",()=>{
  const csv=gridHeader+"\nmet1,0,0,2,2,10,9\nmet2,0,0,2,2,3,0";
  const g=overflowGrid(csv,d);
  expect(g.peak).toBe(3);
  expect(g.rows[0]?.box.maxX).toBe(2000);
  expect(()=>overflowGrid(csv+"\nmet2,0,0,2,2,3,0",d)).toThrow();
  expect(()=>overflowGrid(csv+"\nmet3,0,0,20,2,3,0",d)).toThrow();
});
it("matches reversed routes and detects displaced ones",async()=>{
  const signal=new AbortController().signal;
  const reversed=design("( 900 100 ) ( 100 100 )");
  expect((await routeChanges(d,reversed,signal)).rows).toHaveLength(0);
  const shifted=design("( 900 200 ) ( 100 200 )");
  expect(await routeChanges(d,shifted,signal)).toMatchObject({added:1,removed:1});
  shifted.limits.shapesTruncated=true;
  await expect(routeChanges(d,shifted,signal)).rejects.toThrow();
});
