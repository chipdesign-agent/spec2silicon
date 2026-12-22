import {ChangeComparison} from "./ChangeComparison";
import {regionDiff,type Diagnostics} from "../../lib/physical/regionReview";
import {useEffect,useRef,useState} from "react";
import {orfsMetricRows,type OrfsArtifactView,type OrfsRunView} from "../../api/orfs";
import {useI18n} from "../../i18n/I18nContext";
import {gridHeader,overflowGrid,routeChanges} from "../../lib/physical/routeAnalysis";
import {areaMap,type Sizes} from "../../lib/physical/footprints";
import {density,markers,moves,timing,type Mark,type Path} from "../../lib/physical/diagnostics";
import {bounds,indexOfDesign} from "../../lib/physical/spatial";
import type {PhysicalDesign,PhysicalBBox} from "../../lib/physical/model";
import type {PhysicalViewerState as State} from "../../lib/physical/physicalViewer";

export function LayoutAnalysis({design:d,runs,runId,state,patch,load,onDiagnostics,verifiedFinal=false}:{
  design:PhysicalDesign; runs:readonly OrfsRunView[];runId:string;state:State;
  onDiagnostics?:(data:Diagnostics)=>void;
  verifiedFinal?:boolean;
  patch:(p:Partial<State>)=>void;
  load:(id:string,ref:OrfsArtifactView,signal:AbortSignal)=>Promise<PhysicalDesign|string|Uint8Array>;
}){
  const zh=useI18n().lang==="zh";
  const current=runs.find(r=>r.runId===runId);
  const report=current?.report??null;
  const trial=current?.change;
  const [baseId,setBase]=useState(trial?.baseline_run_id??"");
  const [local,setLocal]=useState<Awaited<ReturnType<typeof regionDiff>>|null>(null);
  const base=runs.find(r=>r.runId===baseId);
  const [tab,setTab]=useState("");
  const [message,note]=useState("");
  const [grid,setGrid]=useState<Mark[]>([]);
  const [metal,setMetal]=useState("");
  const [rows,setRows]=useState<Mark[]>([]);
  const [paths,setPaths]=useState<Path[]>([]);
  const [changes,setChanges]=useState<ReturnType<typeof moves>>([]);
  const [query,search]=useState("");
  const [library,setLibrary]=useState<{sizes:Sizes;source:string;truncated:boolean}|null>(null);
  const [fillers,setFillers]=useState(false);
  const controller=useRef<AbortController|null>(null);
  useEffect(()=>()=>controller.current?.abort(),[]);
  useEffect(()=>{
    if ((rows.length || paths.length) && (tab.endsWith(".rpt") || tab==="area" || tab==="grid"))
      onDiagnostics?.({source:tab,rows,paths});
  },[onDiagnostics,tab,rows,paths]);
  useEffect(()=>{
    if (!trial?.region || !base || base.runId!==trial.baseline_run_id || current?.status!=="succeeded") return;
    // 自动比较只更新面板，不能把历史框选变成当前画布的过滤条件。
    void open("region", true);
    return ()=>controller.current?.abort();
    // 只在基准或版图变化时启动，不响应相机和选择更新。
  },[d,base,trial,current?.status]);
  const ui=state.display??{};
  const cleared={...ui,marks:[],lines:[],region:ui.region,focus:undefined,mode:"normal" as const};
  // 框选发生在异步加载期间时，不让旧结果覆盖用户的新区域。
  useEffect(()=>()=>controller.current?.abort(),[ui.region]);
  function reset(next=""){
    controller.current?.abort();
    setLocal(null);setGrid([]);setTab(next);note("");setRows([]);setPaths([]);setChanges([]);search("");
    patch({display:{...cleared,region:next ? ui.region : undefined},selectedShapeIds:null,highlightNet:null});
  }
  function showArea(lib:NonNullable<typeof library>,include:boolean){
    const result=areaMap(d,lib.sizes,include);
    setRows(result.marks);
    note(lib.source+" · "+(zh?"匹配 ":"Matched ")+result.matched+"/"+result.placed+
      (zh?" · 排除填充 ":" · Excluded spacers ")+result.excluded+
      (lib.truncated||d.limits.instancesTruncated||result.missing.length?(zh?" · 部分数据":" · Partial data"):"")+
      (result.missing.length?" · "+result.missing.slice(0,3).join(", "):""));
    patch({display:{...cleared,marks:result.marks},selectedShapeIds:null,highlightNet:null});
  }
  async function readLibrary(file?:File){
    reset("area");setLibrary(null);
    const ctrl=new AbortController(); controller.current=ctrl;
    note(zh?"正在匹配单元…":"Matching cells…");
    try{
      let bytes:Uint8Array;
      if(file){
        if(file.size>64*1024*1024)throw Error("LEF > 64 MiB");
        bytes=new Uint8Array(await file.arrayBuffer());
      }else{
        const ref=report?.artifacts.find(a=>a.name==="6_final.gds");
        if(!ref)throw Error("6_final.gds unavailable");
        const data=await load(runId,ref,ctrl.signal);
        if(!(data instanceof Uint8Array))throw Error("Invalid GDS");
        bytes=data;
      }
      if(ctrl.signal.aborted)return;
      const worker=new Worker(new URL("../../lib/physical/footprints.worker.ts",import.meta.url),{type:"module"});
      const dispose=()=>worker.terminate();
      ctrl.signal.addEventListener("abort",dispose,{once:true});
      worker.onerror=e=>{dispose();if(!ctrl.signal.aborted)note(e.message)};
      worker.onmessage=e=>{
        dispose();
        if(ctrl.signal.aborted)return;
        try{
          if(e.data.error)throw Error(e.data.error);
          const lib={sizes:e.data.sizes as Sizes,source:file?.name??(zh?"GDS 边界推断":"GDS boundary estimate"),truncated:!!e.data.truncated};
          showArea(lib,fillers);setLibrary(lib);
        }catch(error){note(String(error))}
      };
      worker.postMessage({bytes,lef:!!file,top:d.designName},[bytes.buffer]);
    }catch(error){if(!ctrl.signal.aborted)note(String(error))}
  }
  function focus(box:PhysicalBBox){
    const pad=Math.max(2/d.units.dbuInMicrons,(box.maxX-box.minX)*0.15,(box.maxY-box.minY)*0.15);
    return {minX:box.minX-pad,minY:box.minY-pad,maxX:box.maxX+pad,maxY:box.maxY+pad};
  }
  function locate(p:Path){
    const idx=indexOfDesign(d);
    const cells=new Set([p.start,...p.cells,p.end]);
    const pts=[...cells].flatMap(n=>{const c=idx.cells.get(n);return c?.placed?[c]:[]});
    const shapes=p.nets.flatMap(n=>idx.byNet.get(n)??[]);
    const ids=new Set([...pts.map(c=>"@"+c.name),...shapes.map(s=>s.id)]);
    const box=bounds(shapes);
    const xs=pts.map(c=>c.x),ys=pts.map(c=>c.y);
    if(box){xs.push(box.minX,box.maxX);ys.push(box.minY,box.maxY)}
    if(!xs.length){note(zh?"路径未匹配 DEF 对象":"No DEF match");patch({display:cleared,selectedShapeIds:null});return}
    note((zh?"匹配实例 ":"Matched cells ")+pts.length+" / "+cells.size+" · "+shapes.length+" shapes");
    patch({highlightNet:null,selectedShapeIds:ids,display:{...cleared,mode:"dim",
      focus:focus({minX:Math.min(...xs),minY:Math.min(...ys),maxX:Math.max(...xs),maxY:Math.max(...ys)})}});
  }
  function showLayer(list:Mark[],layer:string){
    const bins=list.filter(r=>r.layer===layer);
    setMetal(layer);setRows(bins);
    note((zh?"最大溢出 ":"Peak overflow ")+(bins[0]?.label.split(" ")[0]??"—")+" · "+bins.length+(zh?" 格，最多显示 4096 格":" bins, up to 4096 drawn"));
    patch({display:{...cleared,marks:bins.slice(0,4096)}});
  }
  async function readGrid(file:File){
    reset("grid");
    const ctrl=new AbortController();controller.current=ctrl;
    try{
      if(file.size>8*1024*1024)throw Error("CSV > 8 MiB");
      const text=await file.text();
      if(ctrl.signal.aborted)return;
      const list=overflowGrid(text,d).rows;
      setGrid(list);showLayer(list,list[0]!.layer);
    }catch(error){if(!ctrl.signal.aborted)note(String(error))}
  }
  async function open(next:string, background=false){
    if (background) {
      controller.current?.abort();
      setLocal(null);setRows([]);setChanges([]);setTab(next);
    } else reset(next);
    const ctrl=new AbortController();controller.current=ctrl;
    if(next==="region" && (!verifiedFinal || current?.status!=="succeeded" || base?.status!=="succeeded")){
      note(zh?"区域对比需要两次成功运行和已校验的最终 DEF。":"Region comparison requires successful runs and a verified final DEF.");
      return;
    }
    const compare=next==="compare"||next==="routes"||next==="region";
    const owner=compare?base:current;
    const ref=owner?.report?.artifacts.find(a=>a.name===(compare?"6_final.def":next));
    if(!owner||!ref){
      note(next==="5_route_drc.rpt"&&report?.routeDrcViolations===0?"DRC · 0":zh?"未归档该报告":"Artifact not archived");return;
    }
    note(zh?"校验中…":"Verifying…");
    try{
      const data=await load(owner.runId,ref,ctrl.signal);
      if(ctrl.signal.aborted)return;
      note("");
      if(data instanceof Uint8Array)throw Error("Unexpected binary report");
      if(typeof data!=="string"){
        if(next==="region" && trial?.region){
          if(ref.checksum!==trial.region.def_checksum || owner.revisionId!==current?.revisionId ||
             owner.designId!==current?.designId || owner.platform!==current?.platform ||
             owner.runId!==trial.baseline_run_id) throw Error("Baseline mismatch");
          const result=await regionDiff(d,data,trial.region,ctrl.signal);
          if(ctrl.signal.aborted)return;
          const {diff,shifted}=result;
          setLocal(result);setRows(diff.rows);setChanges(shifted);
          const region=trial.region.bbox_dbu;
          if (!background) patch({display:{...cleared,region,focus:focus(region),marks:diff.rows,
            lines:shifted.slice(0,500).map(m=>[m.from,m.to])}});
          note((zh?"图元相交 · 绿 +":"Primitive hits · green +")+diff.added+(zh?" · 红 −":" · red −")+diff.removed+
            (zh?" · 位移 ":" · moves ")+shifted.length+(zh?" · 最多绘制 5000 框、500 条位移":" · up to 5000 boxes, 500 vectors"));
          return;
        }
        if(data===d){
          note(zh?"两份 DEF 的 SHA-256 校验一致，文件内容相同。":"Both DEF files verified against the same SHA-256.");
          return;
        }
        if(next==="routes"){
          note(zh?"逐层比较中…":"Comparing layers…");
          const diff=await routeChanges(d,data,ctrl.signal);
          if(ctrl.signal.aborted)return;
          setRows(diff.rows);
          note((zh?"绿 + 新增 ":"Green + added ")+diff.added+(zh?" · 红 − 移除 ":" · Red − removed ")+diff.removed+
            (zh?" · DEF 图元包围盒，最多 5000 条":" · DEF primitive boxes, first 5000"));
          patch({display:{...cleared,marks:diff.rows}});
          return;
        }
        const list=moves(d,data);
        setChanges(list);
        note((zh?"同名同型号实例位移 ":"Matched cell movements ")+list.length+(zh?" · 最多绘制 500 条":" · up to 500 vectors"));
        patch({display:{...cleared,lines:list.slice(0,500).map(m=>[m.from,m.to])}});
      }else if(next==="6_finish.rpt"){
        const list=timing(data);setPaths(list);
        if(!list.length)note(zh?"未识别到完整时序路径":"No supported timing paths");
      }else{
        const list=markers(data,d.units.dbuInMicrons);
        const congestion=next.startsWith("congestion");
        if(congestion)for(const item of list){item.fill=true;item.color="#f79842"}
        setRows(list);
        note(list.length?(congestion?(zh?"拥塞区域 · 非溢出量":"Congestion regions · no overflow magnitude"):"DRC")+" · "+list.length:
          zh?"报告无可识别的坐标":"No recognized coordinates");
        patch({display:{...cleared,marks:list.slice(0,1000)}});
      }
    }catch(e){if(!ctrl.signal.aborted)note(String(e))}
  }
  const metrics=orfsMetricRows(report), previous=orfsMetricRows(base?.report??null);
  const matches=(text:string)=>text.toLowerCase().includes(query.toLowerCase());
  return <div className="layout-tools layout-analysis">
    <strong>{zh?"版图分析":"Layout analysis"} · {runId.slice(0,8)}</strong>
    {current && trial && baseId===trial.baseline_run_id && <>
      <ChangeComparison run={current} base={base} local={local}/>
      {trial.region && <button disabled={!base} onClick={()=>void open("region")}>{zh?"回到原框选区域":"Compare original region"}</button>}
    </>}
    <div>{[["5_route_drc.rpt","DRC"],["6_finish.rpt",zh?"时序":"Timing"]].map(([key,label])=>
      <button key={key} aria-pressed={tab===key} onClick={()=>void open(key!)}>{label}</button>)}
      <button aria-pressed={tab==="density"} onClick={()=>{
        reset("density");const list=density(d);setRows(list);
        note(zh?"实例原点数 / 格 · 蓝低红高 · 非面积利用率":"Origins/bin · blue to red · not utilization");
        patch({display:{...cleared,marks:list}});
      }}>{zh?"密度":"Density"}</button>
      <button onClick={()=>reset()}>{zh?"清除":"Clear"}</button></div>
    <details>
      <summary>{zh?"单元面积占比":"Cell area fraction"} · 32 × 32</summary>
      <label>{zh?"本地单元库（不上传）":"Local cell library (offline)"}
        <input type="file" accept=".lef" onChange={e=>{
          const file=e.target.files?.[0];e.target.value="";if(file)void readLibrary(file);
        }}/></label>
      {current?.platform.startsWith("sky130")&&<button onClick={()=>void readLibrary()}>{zh?"从本次 GDS 推断边界":"Estimate from run GDS"}</button>}
      <label><input type="checkbox" checked={fillers} onChange={e=>{
        setFillers(e.target.checked);
        if(library){reset("area");showArea(library,e.target.checked)}
      }}/>{zh?"含填充单元":"Include spacers"}</label>
      {library&&<button onClick={()=>{reset("area");showArea(library,fillers)}}>{zh?"显示面积图":"Show area map"}</button>}
      <small>{zh?"单元矩形与网格相交面积之和 ÷ 格面积，重叠重复计入。非 ORFS 核心利用率。":"Summed cell overlap / bin area. Overlaps count twice. Not ORFS core utilization."}</small>
      <div>{["<40%","40–70%","70–90%","≥90%"].map((s,i)=><small key={s} style={{borderTop:"3px solid "+["#5788cc","#42b8a7","#eda94b","#e95a49"][i]}}>{s}</small>)}</div>
    </details>
    <select aria-label="Congestion" value={tab.startsWith("congestion")?tab:""} onChange={e=>void open(e.target.value)}>
      <option value="" disabled>{zh?"拥塞报告":"Congestion"}</option>
      {["congestion.rpt","congestion_post_repair_design.rpt","congestion_post_repair_timing.rpt"].map(n=><option key={n}>{n}</option>)}
    </select>
    <details>
      <summary>{zh?"量化拥塞 · 本地 CSV":"Overflow · local CSV"}</summary>
      <code>{gridHeader}</code>
      <input type="file" accept=".csv" aria-label="Congestion CSV" onChange={e=>{
        const f=e.target.files?.[0];e.target.value="";if(f)void readGrid(f);
      }}/>
      <small>{zh?"请核对运行与坐标。红色溢出，橙色使用率 ≥90%，灰色无容量，青色其余。":"Check run and origin. Red overflow, amber ≥90%, gray no capacity, teal otherwise."}</small>
      {grid.length>0&&<select aria-label="Overflow layer" value={metal} onChange={e=>showLayer(grid,e.target.value)}>
        {[...new Set(grid.map(m=>m.layer))].map(layer=><option key={layer}>{layer}</option>)}
      </select>}
    </details>
    <select aria-label="Baseline run" value={baseId} onChange={e=>{reset();setBase(e.target.value)}}>
      <option value="">{zh?"对比基准运行":"Baseline run"}</option>
      {runs.filter(r=>r.runId!==runId&&r.designId===current?.designId&&r.report).map(r=>
        <option key={r.runId} value={r.runId}>{r.topModule} · {r.platform} · {r.runId.slice(0,8)}</option>)}
    </select>
    {base&&<button disabled={base.platform!==current?.platform||base.topModule!==current?.topModule}
      onClick={()=>void open("compare")}>{zh?"叠加实例位移（同工艺与顶层）":"Overlay moves (same platform & top)"}</button>}
    {base&&<button disabled={base.platform!==current?.platform||base.topModule!==current?.topModule}
      onClick={()=>void open("routes")}>{zh?"对比走线、过孔及引脚":"Compare routes, vias & pins"}</button>}
    {message&&<small role="status">{message}</small>}
    {!!(rows.length||paths.length||changes.length)&&<>
      <input type="search" placeholder={zh?"筛选 · 前 100 条":"Filter · first 100"} value={query} onChange={e=>search(e.target.value)}/>
      <section>
        {rows.filter(r=>matches(r.layer+r.label)).slice(0,100).map((r,i)=><button key={i}
          title={r.label} onClick={()=>patch({display:{...cleared,marks:[{...r,fill:false}],focus:focus(r.box)}})}>
          {r.layer} {r.label} · {[r.box.minX,r.box.minY].map(x=>(x*d.units.dbuInMicrons).toFixed(3)).join(", ")} µm</button>)}
        {paths.filter(p=>matches(p.start+p.end+p.kind)).slice(0,100).map((p,i)=><button key={i}
          title={p.start+" → "+p.end} onClick={()=>locate(p)}>{p.kind} {p.slack} ns · {p.start} → {p.end}</button>)}
        {changes.filter(m=>matches(m.name)).slice(0,100).map(m=><button key={m.name} title={m.name} onClick={()=>{
          const {from:a,to:b}=m;
          patch({selectedShapeIds:new Set(["@"+m.name]),display:{...cleared,lines:[[a,b]],focus:focus({
            minX:Math.min(a.x,b.x),maxX:Math.max(a.x,b.x),minY:Math.min(a.y,b.y),maxY:Math.max(a.y,b.y)})}});
        }}>{m.distance.toFixed(3)} µm · {m.name}</button>)}
      </section></>}
    {base&&baseId!==trial?.baseline_run_id&&<table><thead><tr><th>PPA</th><th>{zh?"基准":"Base"}</th><th>{zh?"当前":"Current"}</th></tr></thead>
      <tbody>{metrics.map(m=><tr key={m.label}><td>{m.label}</td>
        <td>{previous.find(x=>x.label===m.label)?.value??"—"}</td><td>{m.value}</td></tr>)}</tbody></table>}
  </div>;
}
