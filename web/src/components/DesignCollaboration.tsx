import { createContext, useContext, useEffect, useRef, useState } from "react";
import { checkoutTokens } from "../api/enterprise";
import type { WorkspaceClient } from "../api/workspace";
import type { PhysicalBBox } from "../lib/physical/model";
import { useI18n } from "../i18n/I18nContext";
import { errorMessage } from "../lib/errors";
import "./DesignCollaboration.css";

type Evidence = {run_id:string; checksum:string; artifact:string};
type Issue = {
  id:string; version:number; title:string; state:string; gate:string; assignee?:string;
  anchor:Evidence & {bbox_dbu:PhysicalBBox}; candidate?:Evidence;
  comments:{actor:string;text:string}[];
};
export type CollaborationState = {
  managed:boolean; generation:number; seconds:number; holder:string|null; fence:string|null;
  rights:{edit:boolean;review:boolean;decide:boolean;force:boolean}; issues:Issue[];
};
type Command = Record<string,unknown>;
export function useCollaboration(api:WorkspaceClient, id:string, root:string) {
  const path = "/api/v3"+root+"/designs/"+encodeURIComponent(id);
  const [snapshot,setSnapshot]=useState<{path:string;data:CollaborationState}>();
  const data=snapshot?.path===path?snapshot.data:undefined;
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const pending=useRef(false);
  const active=useRef(path);
  active.current=path;
  async function send(body?:Command) {
    if(!id || !api.collaboration || pending.current) return false;
    pending.current=true;
    if(body) setBusy(true);
    try {
      const result=await api.collaboration(id,body);
      if(active.current!==path) return false;
      if(result.fence) checkoutTokens.set(path,result.fence);
      else checkoutTokens.delete(path);
      setSnapshot({path,data:result});
      if(body) setError("");
      return true;
    } catch(e) {
      if(active.current===path) setError(errorMessage(e));
      return false;
    } finally { pending.current=false; setBusy(false); }
  }
  const refresh=useRef(send);
  refresh.current=send;
  useEffect(()=>{
    if(!id || !api.collaboration) return;
    setError("");
    void refresh.current();
    const timer=window.setInterval(()=>{
      void refresh.current(checkoutTokens.has(path) && document.visibilityState==="visible" && document.hasFocus()
        ? {op:"renew"} : undefined);
    },60000);
    const poll=window.setInterval(()=>{if(!checkoutTokens.has(path) && !document.hidden) void refresh.current();},15000);
    const tick=window.setInterval(()=>setSnapshot(s=>s?.data.seconds?{...s,data:{...s.data,seconds:s.data.seconds-1}}:s),1000);
    return ()=>{clearInterval(timer);clearInterval(poll);clearInterval(tick);};
  },[path,api,id]);
  return {data,error,busy,send,locked:!!data?.managed && (!data.fence || !data.seconds)};
}
type Session=ReturnType<typeof useCollaboration>;
export const ReviewContext=createContext<Session|null>(null);

export function CheckoutBar({session:s}:{session:Session}) {
  const {lang}=useI18n();
  const zh=lang==="zh";
  const d=s.data;
  if(!d && !s.error) return null;
  return <div className="checkout-strip">
    {d && <>
      <span>{zh?"共享草稿":"Shared draft"} · {d.holder && d.seconds ?
        d.holder+" · "+Math.floor(d.seconds/60)+":"+String(d.seconds%60).padStart(2,"0") :
        d.managed?(zh?"未持锁":"Unlocked"):(zh?"版本检查":"Version check")}</span>
      {d.rights.edit && (!d.holder || d.fence) && <button className="button small" disabled={s.busy} onClick={()=>{
        if(!d.managed && !window.confirm(zh?"启用独占编辑后，所有成员每次写入都需要持锁。继续？":"Require checkout for future writes to this design?")) return;
        void s.send({op:d.fence?"release":"acquire"});
      }}>{d.fence?(zh?"释放":"Release"):(zh?"申请编辑锁":"Check out")}</button>}
      {d.holder && d.rights.force && !d.fence && <button className="button small" disabled={s.busy} onClick={()=>{
        const text=window.prompt(zh?"强制解锁原因":"Reason for force release");
        if(text?.trim()) void s.send({op:"force",text,version:d.generation});
      }}>{zh?"强制解锁":"Force release"}</button>}
    </>}
    {s.error && <span role="alert">{s.error}</span>}
  </div>;
}

export function ReviewTools({runId,name,hash,region,locate,net}:{runId:string;name:string;hash:string|null;region?:PhysicalBBox|null;locate:(box:PhysicalBBox)=>void;net?:string|null}) {
  const s=useContext(ReviewContext);
  const {lang}=useI18n();
  const zh=lang==="zh";
  const [open,setOpen]=useState(false);
  const [text,setText]=useState("");
  const [selected,select]=useState("");
  if(!s?.data) return null;
  const {rights,issues}=s.data;
  const matches=issues.filter(i=>i.anchor.run_id===runId || i.candidate?.run_id===runId);
  const item=issues.find(i=>i.id===selected);
  const send=async (body:Command)=>{if(await s.send(body)){setText("");if(body.op==="open")select("");}};
  const action=(op:string,label:string)=><button type="button" className="button small" disabled={s.busy}
    onClick={()=>void send({op,text,issue_id:item?.id,version:item?.version,...(op==="submit"?{run_id:runId,artifact:name}:{})})}>{label}</button>;
  return <>
    <button type="button" className="button small" aria-expanded={open} onClick={()=>{setOpen(!open);if(!open)void s.send();}}>
      {zh?"评审":"Review"} · {matches.length}
    </button>
    {open && <aside className="review-dock" onPointerDown={e=>e.stopPropagation()}>
      <header><strong>{zh?"设计评审":"Design review"} · {issues.length}</strong>
        <button type="button" onClick={()=>setOpen(false)}>×</button></header>
      <select value={selected} onChange={e=>{select(e.target.value);setText("");}}>
        <option value="">{zh?"当前选区":"Current region"}</option>
        {issues.map(i=><option key={i.id} value={i.id}>{i.anchor.run_id.slice(0,8)} · {i.title.slice(0,48)}</option>)}
      </select>
      {item && <>
        <strong>{item.title}</strong>
        <small>{item.state} · {item.gate} · {item.assignee}</small>
        <code title={item.anchor.checksum}>{item.anchor.artifact} · {item.anchor.run_id.slice(0,8)} · {item.anchor.checksum.slice(0,17)}</code>
        {item.candidate && <code title={item.candidate.checksum}>→ {item.candidate.run_id}</code>}
        {item.anchor.run_id===runId && item.anchor.artifact===name && item.anchor.checksum==="sha256:"+hash ?
          <button className="button small" onClick={()=>locate(item.anchor.bbox_dbu)}>{zh?"定位选区":"Locate region"}</button> :
          <small>{zh?"切换至原运行与版图后可定位":"Select the original run and layout to locate"}</small>}
        {item.comments.map((c,i)=><div key={i}><b>{c.actor}</b> {c.text}</div>)}
      </>}
      {rights.review && <>
        <textarea rows={3} maxLength={2000} value={text} onChange={e=>setText(e.target.value)}
          placeholder={item?(zh?"留言或审批原因":"Comment or decision reason"):(zh?"框选版图并描述问题":"Select a region and describe the issue")}/>
        <footer>
          {!item && <button className="button small" disabled={s.busy || !region || !hash || !text.trim()}
            onClick={()=>void send({op:"open",run_id:runId,artifact:name,checksum:"sha256:"+hash,bbox_dbu:region,net,text})}>{zh?"创建工单":"Create issue"}</button>}
          {item && action("comment",zh?"留言":"Comment")}
          {item?.state==="open" && action("start",zh?"接单":"Start")}
          {item?.state==="in_progress" && rights.edit && (runId!==item.anchor.run_id?
            action("submit",zh?"提交当前运行复核":"Submit current run"):<small>{zh?"切换到候选运行后提交":"Select a candidate run"}</small>)}
          {rights.decide && item?.state==="pending_verify" && <>
            {action("approve",zh?"通过":"Approve")}{action("block",zh?"阻塞":"Block")}
            {action("retest",zh?"复测":"Retest")}{action("waive",zh?"豁免":"Waive")}
          </>}
          {rights.decide && item && ["closed","waived"].includes(item.state) && action("reopen",zh?"重开":"Reopen")}
        </footer>
      </>}
      {s.error && <span role="alert">{s.error}</span>}
    </aside>}
  </>;
}
