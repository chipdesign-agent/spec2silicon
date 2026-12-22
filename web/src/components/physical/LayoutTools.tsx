import {useMemo,useState} from "react";
import {useI18n} from "../../i18n/I18nContext";
import {bounds,indexOfDesign,type Display} from "../../lib/physical/spatial";
import type {PhysicalDesign,PhysicalShape} from "../../lib/physical/model";
import type {PhysicalViewerState as State} from "../../lib/physical/physicalViewer";
import type {PhysicalLayerEntry} from "../../lib/physical/physicalScene";

export function LayoutTools({design:d,state,patch,layers,inspect}:{
  design:PhysicalDesign; state:State; patch:(p:Partial<State>)=>void;
  layers:PhysicalLayerEntry[]; inspect:(s?:PhysicalShape)=>void;
}){
  const zh=useI18n().lang==="zh";
  const ui=state.display??{}, idx=indexOfDesign(d);
  const change=(p:Display)=>patch({display:{...ui,...p}});
  const [query,setQuery]=useState("");
  const [kind,setKind]=useState("Net");
  const [layer,setLayer]=useState("");
  const current=layers.find(l=>l.name===layer)??layers[0];
  const flip=(a:string[]=[],s:string)=>a.includes(s)?a.filter(x=>x!==s):[...a,s];
  const names=useMemo(()=>{
    if(kind==="Net")return [...new Set([...idx.byNet.keys(),...d.nets.map(n=>n.name)])];
    if(kind==="Pin")return d.ports.map(p=>p.name);
    return [...new Set([...idx.cells.keys(),...d.shapes.flatMap(s=>s.instance?[s.instance]:[])])];
  },[kind,d,idx]);
  const results=useMemo(()=>names.filter(n=>n.toLowerCase().includes(query.trim().toLowerCase())).sort((a,b)=>Number(b===query)-Number(a===query)).slice(0,60),[names,query]);
  const net=d.nets.find(n=>n.name===state.highlightNet);
  const selected=[...(state.selectedShapeIds??[])].find(id=>id.startsWith("@"));
  const cell=selected?idx.cells.get(selected.slice(1)):undefined;
  const drive=cell?.cell.match(/^sky130_fd_sc_.*_(\d+)$/i)?.[1];
  function locate(type:string,name:string){
    const pin=type==="Pin"?d.ports.find(p=>p.name===name):undefined;
    const c=type==="Instance"?idx.cells.get(name):undefined;
    const n=type==="Net"?name:pin?.net??null;
    const shapes=type==="Net"?idx.byNet.get(name)??[]:pin?.shapes??d.shapes.filter(s=>s.instance===name);
    const ids=new Set(shapes.map(s=>s.id));
    if(c)ids.add("@"+name);
    const focus=c?.placed?{minX:c.x,maxX:c.x,minY:c.y,maxY:c.y}:bounds(shapes);
    patch({highlightNet:n,selectedShapeIds:ids,display:{...ui,focus,region:undefined}});
    inspect(shapes[0]);
  }
  const region=ui.region;
  const counts=useMemo(()=>{
    if(!region)return null;
    const hits=idx.query(region);
    const cells=d.components.filter(c=>c.placed&&c.x>=region.minX&&c.x<=region.maxX&&c.y>=region.minY&&c.y<=region.maxY);
    return [cells.length||new Set(hits.flatMap(s=>s.instance?[s.instance]:[])).size,
      new Set(hits.flatMap(s=>s.net?[s.net]:[])).size,hits.filter(s=>s.role==="wire").length];
  },[d,idx,region]);
  return <div className="layout-tools">
    <div><select aria-label="Object" value={kind} onChange={e=>setKind(e.target.value)}>
      {["Net","Pin","Instance"].map(k=><option key={k}>{k}</option>)}</select>
      <input type="search" placeholder={zh?"搜索并定位":"Find object"} value={query} onChange={e=>setQuery(e.target.value)}
        onKeyDown={e=>{if(e.key==="Enter"&&results[0])locate(kind,results[0])}}/></div>
    <section>{results.map(n=><button key={n} title={n} onClick={()=>locate(kind,n)}>{n}</button>)}
      {!results.length&&(zh?"无匹配对象":"No matches")}</section>
    <div>{(["normal","dim","only"] as const).map((m,i)=><button key={m} aria-pressed={(ui.mode??"normal")===m}
      onClick={()=>change({mode:m})}>{(zh?["高亮","淡化其余","仅选中"]:["Highlight","Dim","Solo"])[i]}</button>)}
      <button onClick={()=>{patch({selectedShapeIds:null,highlightNet:null,display:{...ui,mode:"normal",region:undefined,focus:undefined}});inspect()}}>{zh?"清除":"Clear"}</button></div>
    {counts&&<div>{zh?"区域 · 包围盒相交 / 实例原点":"Region · bbox hits / origins"}<br/>Cells {counts[0]} · Nets {counts[1]} · Wires {counts[2]}
      <button onClick={()=>change({region:undefined})}>{zh?"退出区域":"Exit region"}</button></div>}
    {cell&&<code>{cell.name} · {cell.cell} · {drive?"X"+drive+(zh?"（名称推断）":" (name hint)"):"Drive —"} · {cell.placed?cell.x+", "+cell.y+" dbu · "+[cell.x,cell.y].map(v=>(v*d.units.dbuInMicrons).toFixed(3)).join(", ")+" µm · "+cell.orientation:"Unplaced"}</code>}
    {net&&!idx.byNet.has(net.name)&&<small>{zh?"无已解析的布线几何":"No parsed routing geometry"}</small>}
    {net&&<details open><summary>{net.name} · {net.terms}</summary>
      <label><input type="checkbox" checked={!!ui.trace} onChange={()=>change({trace:!ui.trace})}/>{zh?"实例飞线示意 · 内部方向未知":"Origin guides · internal direction unknown"}</label>
      <section>{d.connectivity?.get(net.name)?.endpoints.map((t,i)=>{
        const [inst,pin]=t.split(" ");
        const port=inst==="PIN";
        return <button key={i} disabled={!port&&!idx.cells.has(inst!)} onClick={()=>locate(port?"Pin":"Instance",port?pin!:inst!)}>{t} {port?d.ports.find(p=>p.name===pin)?.direction:""}</button>
      })}</section></details>}
    <details><summary>{zh?"对象与图层样式":"Objects & layer style"}</summary>
      <div>{["wire","via","pin","PDN","instance","StdCell","Macro","Instance","fill","device","text"].map(k=>
        <label key={k}><input type="checkbox" checked={!ui.hidden?.includes(k)} onChange={()=>change({hidden:flip(ui.hidden,k)})}/>{k==="instance"?"Cells":k==="Instance"?"Other":k}</label>)}</div>
      <small>{zh?"单元分组按库名推断":"Cell groups inferred from names"}</small>
      <label><input type="checkbox" checked={!!ui.origins} onChange={()=>change({origins:!ui.origins})}/>{zh?"显示实例原点":"Placement origins"}</label>
      {current&&<div><select aria-label="Layer style" value={current.name} onChange={e=>setLayer(e.target.value)}>{layers.map(l=><option key={l.name}>{l.name}</option>)}</select>
        <input aria-label="Color" type="color" value={ui.colors?.[current.name]??current.color} onChange={e=>change({colors:{...ui.colors,[current.name]:e.target.value}})}/>
        <label><input type="checkbox" checked={!!ui.outline?.includes(current.name)} onChange={()=>change({outline:flip(ui.outline,current.name)})}/>{zh?"轮廓":"Outline"}</label></div>}
      <label>{zh?"不透明度":"Opacity"}<input type="range" min={0.1} max={1} step={0.1} value={ui.opacity??1} onChange={e=>change({opacity:Number(e.target.value)})}/></label>
      <button onClick={()=>patch({visibleLayers:new Set(layers.filter(l=>!l.visible).map(l=>l.name))})}>{zh?"反选图层":"Invert layers"}</button>
    </details>
  </div>;
}
