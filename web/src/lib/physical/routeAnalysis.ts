import {overlaps} from "./spatial";
import type {PhysicalBBox, PhysicalDesign, PhysicalShape} from "./model";
import type {Mark} from "./diagnostics";

export const gridHeader="layer,x_min_um,y_min_um,x_max_um,y_max_um,demand,capacity";

export function overflowGrid(text:string,d:PhysicalDesign){
  const scale=d.units.dbuInMicrons,die=d.die;
  if(!die||!d.units.plausible||!(scale>0))throw Error("DEF: invalid units / die");
  const [header,...lines]=text.trim().split(/\r?\n/);
  if(header!==gridHeader)throw Error("CSV: "+gridHeader);
  const keys=new Set<string>();
  const rows:Mark[]=[];
  let peak=0;
  for(const [i,line] of lines.entries()){
    if(!line.trim())continue;
    const [layer,...values]=line.split(",").map(v=>v.trim());
    const invalid=()=>new Error("CSV: "+(i+2));
    if(!layer||values.length!==6||values.some(v=>!v||!Number.isFinite(Number(v))))throw invalid();
    const [x,y,u,v,demand,capacity]=values.map(Number) as [number,number,number,number,number,number];
    if(x>=u||y>=v||demand<0||capacity<0||x/scale<die.minX-0.01||u/scale>die.maxX+0.01||
       y/scale<die.minY-0.01||v/scale>die.maxY+0.01)throw invalid();
    const key=JSON.stringify([layer,x,y,u,v]);
    if(keys.has(key))throw invalid();
    keys.add(key);
    if(keys.size>100000)throw Error("CSV > 100000 bins");
    const overflow=Math.max(0,demand-capacity);
    peak=Math.max(peak,overflow);
    rows.push({layer,box:{minX:x/scale,minY:y/scale,maxX:u/scale,maxY:v/scale},
      label:overflow+" · "+demand+"/"+capacity,fill:true,
      color:overflow>0?"#f06048":capacity===0?"#77808a":demand/capacity>=0.9?"#efae48":"#409cac"});
  }
  if(!rows.length)throw Error("CSV: empty");
  rows.sort((a,b)=>parseFloat(b.label)-parseFloat(a.label));
  return {rows,peak};
}

// Compare DEF primitives, not polygon unions. A routing split changes the primitive set.
function signature(s:PhysicalShape){
  const p=s.points.map(a=>a.x+","+a.y);
  if(s.kind==="polygon"&&p.length>1&&p[0]===p[p.length-1])p.pop();
  const canonical=(points:string[])=>{
    if(s.kind!=="polygon")return points.join(" ");
    let start=0;
    for(let i=1;i<points.length;i++)if(points[i]!<points[start]!)start=i;
    return points.slice(start).concat(points.slice(0,start)).join(" ");
  };
  const a=canonical(p),b=canonical(p.reverse());
  return JSON.stringify([s.role,s.net,s.kind,s.widthSource==="explicit"||s.widthSource==="rule"?s.width:null,
    s.role==="via"?s.label:null,a<b?a:b]);
}

export async function routeChanges(current:PhysicalDesign,base:PhysicalDesign,signal:AbortSignal,region?:PhysicalBBox){
  for(const d of [current,base]){
    if(d.limits.shapesTruncated||d.limits.verticesTruncated||!d.units.plausible)
      throw Error("Incomplete DEF geometry or invalid units");
  }
  if(current.units.dbuInMicrons!==base.units.dbuInMicrons||current.designName!==base.designName)
    throw Error("DEF units / design mismatch");
  const groups=(d:PhysicalDesign)=>{
    const map=new Map<string,PhysicalShape[]>();
    for(const s of d.shapes){
      if(region&&!overlaps(s.bbox,region))continue;
      if(s.role!=="wire"&&s.role!=="via"&&s.role!=="pin"&&!s.net)continue;
      const group=map.get(s.layer)??[];
      group.push(s);map.set(s.layer,group);
    }
    return map;
  };
  const now=groups(current),old=groups(base);
  const rows:Mark[]=[];
  let added=0,removed=0;
  const record=(s:PhysicalShape,plus:boolean)=>{
    if(plus)added++;else removed++;
    if(rows.length<5000)rows.push({box:s.bbox,layer:s.layer,color:plus?"#41cfab":"#fb735b",
      label:(plus?"+ ":"− ")+(s.net??s.label??s.role)});
  };
  let count=0;
  const pause=async()=>{await new Promise(resolve=>setTimeout(resolve,0));signal.throwIfAborted()};
  for(const layer of new Set([...old.keys(),...now.keys()])){
    const pending=new Map<string,PhysicalShape[]>();
    for(const s of old.get(layer)??[]){
      if(++count%10000===0)await pause();
      const k=signature(s),items=pending.get(k)??[];
      items.push(s);pending.set(k,items);
    }
    for(const s of now.get(layer)??[]){
      if(++count%10000===0)await pause();
      if(!pending.get(signature(s))?.pop())record(s,true);
    }
    for(const items of pending.values())for(const s of items)record(s,false);
  }
  return {rows,added,removed};
}
