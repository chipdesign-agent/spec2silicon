import type { PhysicalBBox as Box, PhysicalDesign, PhysicalShape as Shape } from "./model";

export type LayoutProfile = "full" | "performance" | "routing" | "silicon";
export type Display = {
  profile?: LayoutProfile;
  marks?: import("./diagnostics").Mark[];
  lines?: {x:number;y:number}[][];
  origins?: boolean;
  hidden?: string[];
  colors?: Record<string,string>;
  outline?: string[];
  opacity?: number;
  mode?: "normal"|"dim"|"only";
  region?: Box;
  focus?: Box;
  trace?: boolean;
};
export function overlaps(a:Box,b:Box){
  return a.minX<=b.maxX && a.minY<=b.maxY && a.maxX>=b.minX && a.maxY>=b.minY;
}
export function bounds(items: Shape[]): Box | undefined {
  if (!items.length) return;
  const b={...items[0]!.bbox};
  for(const {bbox:q} of items){
    b.minX=Math.min(b.minX,q.minX); b.minY=Math.min(b.minY,q.minY);
    b.maxX=Math.max(b.maxX,q.maxX); b.maxY=Math.max(b.maxY,q.maxY);
  }
  return b;
}
export function cellGroup(cell=""){
  if (/^sky130_fd_sc_|^gf180mcu_fd_sc_/i.test(cell)) return "StdCell";
  if (/sram|rom_macro|ram_macro/i.test(cell)) return "Macro";
  return "Instance";
}
const cache=new WeakMap<PhysicalDesign,ReturnType<typeof build>>();
export function indexOfDesign(d:PhysicalDesign){
  let idx=cache.get(d);
  if(!idx){ idx=build(d); cache.set(d,idx); }
  return idx;
}
function build(d:PhysicalDesign){
  const byNet=new Map<string,Shape[]>(), cells=new Map(d.components.map(c=>[c.name,c]));
  const pdn=new Set([...(d.connectivity??[])].filter(([,n])=>n.use==="POWER"||n.use==="GROUND").map(([name])=>name));
  const grid=new Map<number,Shape[]>(), large:Shape[]=[];
  const die=d.die??bounds(d.shapes)??{minX:0,minY:0,maxX:1,maxY:1};
  const size=Math.max(1,die.maxX-die.minX,die.maxY-die.minY)/64;
  function visit(b:Box,fn:(key:number)=>void,limit:number){
    const x=Math.floor((b.minX-die.minX)/size), y=Math.floor((b.minY-die.minY)/size);
    const w=Math.floor((b.maxX-die.minX)/size)-x, h=Math.floor((b.maxY-die.minY)/size)-y;
    if(!Number.isFinite(w+h)||(w+1)*(h+1)>limit)return false;
    for(let i=0;i<=w;i++)for(let j=0;j<=h;j++)fn((x+i)*65536+y+j);
    return true;
  }
  for(const s of d.shapes){
    if(s.net){const a=byNet.get(s.net)??[];a.push(s);byNet.set(s.net,a);}
    if(!visit(s.bbox,k=>{const a=grid.get(k)??[];a.push(s);grid.set(k,a)},16))large.push(s);
  }
  function query(b:Box){
    const hits=new Set<Shape>();
    const add=(s:Shape)=>{if(overlaps(s.bbox,b))hits.add(s)};
    if(!visit(b,k=>grid.get(k)?.forEach(add),4096))return d.shapes.filter(s=>overlaps(s.bbox,b));
    large.forEach(add); return [...hits];
  }
  return {query,byNet,cells,pdn,die};
}
export function ruler(a:{x:number;y:number},b:{x:number;y:number},scale:number){
  const x=b.x-a.x,y=b.y-a.y;
  const fmt=(n:number)=>Number(n.toFixed(2))+" dbu / "+(n*scale).toFixed(3)+" µm";
  return "ΔX "+fmt(x)+" · ΔY "+fmt(y)+" · L1 "+fmt(Math.abs(x)+Math.abs(y))+" · ΔXY "+(Math.hypot(x,y)*scale).toFixed(3)+" µm ("+Number(Math.hypot(x,y).toFixed(2))+" dbu)";
}
