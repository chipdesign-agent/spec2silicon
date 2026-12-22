import type {PhysicalBBox as Box, PhysicalDesign, PhysicalPoint} from "./model";


export type Mark = {box:Box; label:string; layer:string; color:string; fill?:boolean};
export type Path = {start:string; end:string; slack:number; kind:string; cells:string[]; nets:string[]};

export function markers(text:string, scale:number):Mark[]{
  const out:Mark[]=[];
  let rule="",src="";
  for(const line of text.split(/\r?\n/)){
    const header=line.match(/^\s*violation type:\s*(.+)/i);
    if(header){rule=header[1]!.trim();src="";continue}
    if(line.trimStart().startsWith("srcs:"))src=line.trim().slice(5).trim();
    const m=line.match(/bbox\s*=\s*\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\)\s*-\s*\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\)\s*(?:on Layer\s+(\S+))?/i);
    if(!m||!rule)continue;
    const [x,y,u,v]=m.slice(1,5).map(n=>Number(n)/scale) as [number,number,number,number];
    if(![x,y,u,v].every(Number.isFinite))continue;
    out.push({box:{minX:Math.min(x,u),minY:Math.min(y,v),maxX:Math.max(x,u),maxY:Math.max(y,v)},
      label:rule+" "+src,layer:m[5]??"",color:"#ff765d"});
  }
  return out;
}

export function timing(text:string):Path[]{
  const paths:Path[]=[];
  for(const block of text.split(/^Startpoint:\s*/m).slice(1)){
    const start=block.match(/^(\S+)/)?.[1],end=block.match(/^Endpoint:\s*(\S+)/m)?.[1];
    const kind=block.match(/^Path Type:\s*(min|max)/m)?.[1];
    const slack=block.match(/^\s*(-?\d+(?:\.\d+)?)\s+slack\s+\((?:MET|VIOLATED)\)/m)?.[1];
    if(!start||!end||!kind||!slack)continue;
    const cells=new Set<string>(),nets=new Set<string>();
    let started=false;
    for(const line of block.split("data arrival time")[0]!.split("\n")){
      const pin=line.match(/[\^v]\s+(\S+)\s+\(/)?.[1];
      if(pin===start||pin?.startsWith(start+"/"))started=true;
      if(!started)continue;
      if(pin?.includes("/"))cells.add(pin.slice(0,pin.lastIndexOf("/")));
      const net=line.match(/^\s*(\S+)\s+\(net\)/)?.[1];
      if(net)nets.add(net);
    }
    paths.push({start,end,kind:kind==="min"?"Hold":"Setup",slack:Number(slack),cells:[...cells],nets:[...nets]});
  }
  const unique=new Map<string,Path>();
  for(const path of paths){
    const key=JSON.stringify([path.start,path.end,path.kind,path.slack,path.cells]);
    const old=unique.get(key);
    if(!old||old.nets.length<path.nets.length)unique.set(key,path);
  }
  return [...unique.values()].sort((a,b)=>a.slack-b.slack);
}

export function density(d:PhysicalDesign):Mark[]{
  const die=d.die;
  if(!die)return [];
  const w=(die.maxX-die.minX)/32,h=(die.maxY-die.minY)/32;
  if(w<=0||h<=0)return [];
  const bins=new Uint32Array(1024);
  for(const c of d.components){
    if(!c.placed)continue;
    const x=Math.floor((c.x-die.minX)/w),y=Math.floor((c.y-die.minY)/h);
    if(x>=0&&y>=0&&x<32&&y<32)bins[y*32+x]!++;
  }
  const max=Math.max(...bins);
  return Array.from(bins).flatMap((n,i)=>{
    if(!n)return [];
    const minX=die.minX+i%32*w,minY=die.minY+Math.floor(i/32)*h;
    return [{box:{minX,minY,maxX:minX+w,maxY:minY+h},label:String(n),layer:"",
      color:n/max>.75?"#f06b46":n/max>.5?"#edbb55":n/max>.25?"#51b9aa":"#498ccc",fill:true}];
  }).sort((a,b)=>Number(b.label)-Number(a.label));
}

export function moves(current:PhysicalDesign,base:PhysicalDesign){
  const old=new Map(base.components.map(c=>[c.name,c]));
  const result:{name:string;from:PhysicalPoint;to:PhysicalPoint;distance:number}[]=[];
  const ratio=base.units.dbuInMicrons/current.units.dbuInMicrons;
  for(const c of current.components){
    const prev=old.get(c.name);
    if(!prev?.placed||!c.placed||prev.cell!==c.cell)continue;
    const from={x:prev.x*ratio,y:prev.y*ratio};
    const distance=Math.hypot(from.x-c.x,from.y-c.y)*current.units.dbuInMicrons;
    if(distance>1e-8)result.push({name:c.name,from,to:{x:c.x,y:c.y},distance});
  }
  return result.sort((a,b)=>b.distance-a.distance);
}
