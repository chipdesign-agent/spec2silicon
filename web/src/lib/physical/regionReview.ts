import type { RegionContext, RegionRef } from "../../api/physicalRisk";
import type { PhysicalBBox as Box, PhysicalDesign, PhysicalPoint } from "./model";
import { moves, type Mark, type Path } from "./diagnostics";
import { routeChanges } from "./routeAnalysis";
import { indexOfDesign, overlaps } from "./spatial";

export type Diagnostics = { source: string; rows: readonly Mark[]; paths: readonly Path[] };
const inside = (p: PhysicalPoint, b: Box) =>
  p.x>=b.minX && p.x<=b.maxX && p.y>=b.minY && p.y<=b.maxY;
const short = (name:string) => Array.from(name).slice(0,160).join("") || "?";

// Clip each centerline parametrically, including non-Manhattan segments.
export function clippedLength(a:PhysicalPoint, b:PhysicalPoint, box:Box):number {
  let lo=0, hi=1;
  for(const [start, delta, min, max] of [
    [a.x,b.x-a.x,box.minX,box.maxX], [a.y,b.y-a.y,box.minY,box.maxY],
  ] as const) {
    if (!delta) {
      if (start<min || start>max) return 0;
      continue;
    }
    const u=(min-start)/delta, v=(max-start)/delta;
    lo=Math.max(lo,Math.min(u,v));
    hi=Math.min(hi,Math.max(u,v));
    if (hi<=lo) return 0;
  }
  return (hi-lo)*Math.hypot(b.x-a.x,b.y-a.y);
}

export function summarizeRegion(d:PhysicalDesign, region:RegionRef, loaded:readonly Diagnostics[]=[],
    selected: string[]=[], highlight:string|null=null):RegionContext {
  const box=region.bbox_dbu, scale=d.units.dbuInMicrons;
  const area=(box.maxX-box.minX)*(box.maxY-box.minY)*scale*scale;
  const names=new Set<string>(), pins=new Set<string>(), nets=new Map<string,number>();
  const instances:RegionContext["instances"]=[];
  for (const c of d.components) {
    if (!c.placed || !inside(c,box)) continue;
    names.add(c.name);
    if (instances.length<12) instances.push({instance:short(c.name),cell:short(c.cell)});
  }
  let wires=0, length=0;
  for (const s of indexOfDesign(d).query(box)) {
    if (s.role==="pin" && s.label) pins.add(s.label);
    if (s.role==="wire") wires++;
    let segment=0;
    if (s.kind==="path" && s.net) {
      for(let i=1;i<s.points.length;i++) segment+=clippedLength(s.points[i-1]!,s.points[i]!,box);
      length+=segment;
    }
    if (s.net) nets.set(s.net,(nets.get(s.net)??0)+segment);
  }
  const diagnostics:string[]=[];
  for (const {source,rows,paths} of loaded) {
    const hits=rows.filter(m=>overlaps(m.box,box));
    const timing=paths.filter(p=>[p.start,...p.cells,p.end].some(n=>names.has(n)||pins.has(n))
      ||p.nets.some(n=>nets.has(n)));
    diagnostics.push(short(source+" · "+(hits.length+timing.length)+" matches"));
    for (const m of hits.slice(0,3)) diagnostics.push(short(source+" · "+m.layer+" "+m.label));
    for (const p of timing.slice(0,3)) diagnostics.push(short(p.kind+" "+p.slack+" ns "+p.start+" → "+p.end));
  }
  return {region, cells:names.size, wires, nets:nets.size, pins:pins.size, instances,
    origins_per_um2:names.size/area, wire_um:length*scale,
    net_names:[...nets].sort((a,b)=>b[1]-a[1]).slice(0,16).map(([n])=>short(n)),
    pin_names:[...pins].slice(0,12).map(short), highlighted_net:highlight?short(highlight):null,
    selected:selected.slice(0,8).map(short), diagnostics:diagnostics.slice(0,20),
    partial:d.limits.shapesTruncated||d.limits.verticesTruncated||d.limits.instancesTruncated};
}

export async function regionDiff(current:PhysicalDesign, base:PhysicalDesign, region:RegionRef, signal:AbortSignal) {
  const box=region.bbox_dbu;
  if (region.um_per_dbu!==base.units.dbuInMicrons || current.limits.instancesTruncated || base.limits.instancesTruncated)
    throw Error("Incomplete placement or incompatible DEF units");
  const diff=await routeChanges(current,base,signal,box);
  signal.throwIfAborted();
  const shifted=moves(current,base).filter(m=>inside(m.from,box)||inside(m.to,box));
  const before=summarizeRegion(base,region), after=summarizeRegion(current,region);
  return {diff, shifted, before, after};
}
