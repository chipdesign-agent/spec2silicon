import type { GdsLibrary } from "./gds";
import type { PhysicalDesign } from "./model";
import type { Mark } from "./diagnostics";

export type Sizes = Map<string, { width:number; height:number; spacer:boolean }>;

export function lefSizes(text:string):Sizes {
  const sizes:Sizes=new Map();
  let name="", width=0, height=0, spacer=false;
  for(const raw of text.split(/\r?\n/)){
    const line=raw.split("#",1)[0]!.trim();
    const start=line.match(/^MACRO\s+(\S+)$/i);
    if(start){
      name=start[1]!;
      width=height=0;
      spacer=false;
      continue;
    }
    if(!name)continue;
    const size=line.match(/^SIZE\s+([\d.eE+-]+)\s+BY\s+([\d.eE+-]+)\s*;/i);
    if(size){width=Number(size[1]);height=Number(size[2])}
    if(/^CLASS\s+CORE\s+SPACER\b/i.test(line))spacer=true;
    if(line.match(/^END\s+(\S+)$/i)?.[1]!==name)continue;
    if(width>0&&height>0&&Number.isFinite(width+height)){
      const previous=sizes.get(name);
      if(previous&&(previous.width!==width||previous.height!==height||previous.spacer!==spacer))
        throw Error("Conflicting LEF MACRO: "+name);
      sizes.set(name,{width,height,spacer});
    }
    name="";
  }
  if(!sizes.size)throw Error("LEF: no complete MACRO / SIZE definitions");
  return sizes;
}

// Require paired rectangles except for SKY130 fill/tap cells with only 81/4.
// Geometry outside the placement boundary (e.g. wells) must not enlarge the footprint.
export function skySizes(lib:GdsLibrary):Sizes {
  const sizes:Sizes=new Map();
  for(const [name,cell] of lib.cells){
    if(!name.startsWith("sky130_fd_sc_"))continue;
    const boxes=new Map<number,string>();
    for(const e of cell.elements){
      if(e.type!=="boundary"||e.points.length!==4||
        !(e.layer===236&&e.datatype===0||e.layer===81&&e.datatype===4))continue;
      const w=Math.max(...e.points.map(p=>p.x)),h=Math.max(...e.points.map(p=>p.y));
      const corners=new Set(e.points.map(p=>p.x+","+p.y));
      if(w>0&&h>0&&["0,0",w+",0","0,"+h,w+","+h].every(k=>corners.has(k)))
        boxes.set(e.layer,boxes.has(e.layer)&&boxes.get(e.layer)!==w+","+h?"ambiguous":w+","+h);
    }
    const key=boxes.get(236)??(/__(fill|tapvpwrvgnd)_\d+$/.test(name)?boxes.get(81):undefined);
    if(!key||key==="ambiguous"||key!==boxes.get(81))continue;
    const [w,h]=key.split(",").map(Number);
    sizes.set(name,{width:w!*lib.dbuInMicrons,height:h!*lib.dbuInMicrons,spacer:/__fill_/.test(name)});
  }
  return sizes;
}

export function areaMap(d:PhysicalDesign,sizes:Sizes,includeSpacers=false){
  const die=d.die, scale=d.units.dbuInMicrons;
  if(!die||!d.units.plausible||!(scale>0))throw Error("DEF: DIEAREA / UNITS unavailable");
  const cols=32, w=(die.maxX-die.minX)/cols,h=(die.maxY-die.minY)/cols;
  if(!(w>0&&h>0))throw Error("Invalid DIEAREA");
  const bins=new Float64Array(cols*cols);
  const missing=new Set<string>();
  let placed=0,matched=0,excluded=0;
  for(const c of d.components){
    if(!c.placed)continue;
    placed++;
    const size=sizes.get(c.cell);
    if(!size||!/^F?[NSEW]$/.test(c.orientation)){missing.add(c.cell);continue}
    matched++;
    if(!includeSpacers&&size.spacer){excluded++;continue}
    const swap=/[EW]$/.test(c.orientation);
    const x=c.x-die.minX,y=c.y-die.minY;
    const right=x+(swap?size.height:size.width)/scale;
    const top=y+(swap?size.width:size.height)/scale;
    for(let i=Math.max(0,Math.floor(x/w));i<cols&&i*w<right;i++){
      for(let j=Math.max(0,Math.floor(y/h));j<cols&&j*h<top;j++){
        const dx=Math.min(right,(i+1)*w)-Math.max(x,i*w);
        const dy=Math.min(top,(j+1)*h)-Math.max(y,j*h);
        bins[j*cols+i]!+=dx*dy;
      }
    }
  }
  const marks:Mark[]=[];
  for(const [k,area] of bins.entries()){
    if(area<=0)continue;
    const minX=die.minX+k%cols*w,minY=die.minY+Math.floor(k/cols)*h;
    const ratio=area/(w*h);
    marks.push({box:{minX,minY,maxX:minX+w,maxY:minY+h},label:(100*ratio).toFixed(2)+"%",layer:"",
      fill:true,color:ratio>=.9?"#e95a49":ratio>=.7?"#eda94b":ratio>=.4?"#42b8a7":"#5788cc"});
  }
  marks.sort((a,b)=>parseFloat(b.label)-parseFloat(a.label));
  return {marks,placed,matched,excluded,missing:[...missing]};
}
