import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { OrfsRunView } from "../../api/orfs";
import type { Placement, RegionContext, PhysicalRiskAdvice, PhysicalRiskEvidence } from "../../api/physicalRisk";
import type { WorkspaceClient } from "../../api/workspace";
import { useT, useI18n } from "../../i18n/I18nContext";
import { CopilotActions, CopilotHistory, followUp, revealReply, useCopilot, type AssistantIntent } from "../AssistantDrawer";
import { WorkspaceModelPicker } from "../WorkspaceModelPicker";
import { PhysicalEvidenceAttachments } from "./PhysicalEvidenceAttachments";
import type { Corner, LayoutNavigator } from "./PhysicalLayoutExplorer";

function requestedCorner(text: string): Corner | null {
  const matches = ([
    ["NE", /右上|东北角|\b(?:top|upper)[ -]?right\b/i],
    ["NW", /左上|西北角|\b(?:top|upper)[ -]?left\b/i],
    ["SE", /右下|东南角|\b(?:bottom|lower)[ -]?right\b/i],
    ["SW", /左下|西南角|\b(?:bottom|lower)[ -]?left\b/i],
  ] as const).filter(([,pattern])=>pattern.test(text));
  return matches.length === 1 ? matches[0]![0] : null;
}

function describePlacement(p: Placement) {
  if (p.kind === 'padding') return `Placement padding · ${p.sites} sites / side`;
  if (p.kind === 'blockage') return 'Placement blockage · hard rectangle';
  return `${p.kind} · ${p.instance} → FIXED (${p.x_um}, ${p.y_um}) µm`;
}

export function PhysicalRiskPanel({ api, designId, runId, runStatus, region=null, changeRequest=0, reviewRequest=0, top, locate, runPicker, canManage, onSubmitted }: {
  runPicker?: ReactNode;
  reviewRequest?: number; top?: string; locate?: LayoutNavigator["locate"];
  region?: RegionContext | null; changeRequest?: number;
  canManage?: boolean; onSubmitted?: (run:OrfsRunView)=>void;
  api: WorkspaceClient; designId: string; runId: string; runStatus?: string;
}) {
  const t = useT();
  const zh=useI18n().lang==="zh";
  const [includeLocal,setIncludeLocal]=useState(false);
  const [submitting,setSubmitting]=useState(false);
  const submitted=useRef(false);
  const live=useRef(true);
  useEffect(()=>{live.current=true;return ()=>{live.current=false}},[]);

  const isLocal=(s:string)=>s.startsWith("area ·")||s.startsWith("grid ·");
  const localAvailable=region?.diagnostics.some(isLocal);
  const context=region && {...region,diagnostics:region.diagnostics.filter(s=>includeLocal||!isLocal(s))};
  const [evidence, setEvidence] = useState<PhysicalRiskEvidence | null>(null);
  const [advice, setAdvice] = useState<PhysicalRiskAdvice | null>(null);
  const session = useCopilot();
  const { question, setQuestion, intent, setIntent } = session;
  const input = useRef<HTMLTextAreaElement>(null);
  const [located, setLocated] = useState<Corner | null>(null);
  const [hint, setHint] = useState("");
  const [askedScope, setAskedScope] = useState("");
  const corner = requestedCorner(question);
  const needsLocation = !!locate && corner && (corner !== located || !region);
  const scope = region ? region.selected[0] || (zh ? "当前选区" : "Selection") : (zh ? "整个设计" : "Whole design");
  const bounds = region?.region.bbox_dbu;
  const scopeLabel = bounds ? [scope, Math.round(bounds.minX) + ", " + Math.round(bounds.minY) +
    " → " + Math.round(bounds.maxX) + ", " + Math.round(bounds.maxY) + " dbu"].join(" · ") : scope;

  function navigate(action: Corner | "whole" | "box") {
    if (!locate?.(action)) {
      setHint(zh ? "请先加载校验通过且单位有效的 6_final.def。方位定位还需要芯片边界。" :
        "Load a verified 6_final.def with valid units. Locating a corner also needs die bounds.");
      return;
    }
    setLocated(action === "whole" ? null : action === "box" ? corner : action);
    setHint(action === "box" ? (zh ? "在版图拖框选择目标。" : "Drag a box in the layout.") : "");
  }
  useEffect(() => {
    if (changeRequest) { setIntent("change"); input.current?.focus(); }
  }, [changeRequest, setIntent]);
  useEffect(() => {
    if (reviewRequest) { setIntent("explain"); input.current?.focus(); }
  }, [reviewRequest, setIntent]);
  useEffect(() => {
    if (region) setHint("");
    if (region?.selected.length) setLocated(null);
  }, [region]);
  const [askedIntent, setAskedIntent] = useState<AssistantIntent>("explain");
  const [askedQuestion, setAskedQuestion] = useState("");
  const [includeRtl, setIncludeRtl] = useState(false);
  const [includeReports, setIncludeReports] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [delta, setDelta] = useState(-1);
  const [kind,setKind] = useState<Placement['kind']>('padding');
  const [sites,setSites] = useState(1);
  const [instance,setInstance] = useState('');
  const [x,setX] = useState('');
  const [y,setY] = useState('');
  const [revision,setRevision] = useState('');
  const local: Placement = kind==='padding' ? {kind,sites} : kind==='blockage' ? {kind} :
    {kind,instance:instance.trim(),x_um:Number(x),y_um:Number(y)};
  const controller = useRef<AbortController | null>(null);
  const questionLimit = 1000;
  const pendingQuestion = question.trim();

  useEffect(() => {
    setEvidence(null); setAdvice(null); setError(null);
    if (!runId) return;
    const load = new AbortController();
    api.physicalRisk(designId, runId, load.signal).then((result) => {
      if (!load.signal.aborted) setEvidence(result);
    }).catch((err: unknown) => {
      if (!load.signal.aborted) setError(err instanceof Error ? err.message : String(err));
    });
    return () => load.abort();
  }, [api, designId, runId, runStatus]);

  useEffect(() => {
    if (advice) session.remember({question:askedQuestion,summary:advice.advice.summary,scope:askedScope});
    setBusy(false);setAdvice(null);setRevision('');
    return () => { controller.current?.abort(); };
  }, [api, designId, runId, runStatus, region, includeLocal, includeRtl, includeReports, delta, kind, sites, instance, x, y]);

  const [manualPreview, setManualPreview] = useState(false);
  const previewCurrent = manualPreview || pendingQuestion === askedQuestion;
  const candidate=previewCurrent && askedIntent==="change" ? advice?.proposal : null;
  const target=context?.region;
  const rtl=previewCurrent && askedIntent==='change' && includeRtl ? advice?.rtl_preview : null;
  const selected=candidate?.region ?? rtl?.baseline.region;
  const sameRegion=target && selected
    ? target.def_checksum===selected.def_checksum && target.um_per_dbu===selected.um_per_dbu &&
      (["minX","minY","maxX","maxY"] as const).every(k=>target.bbox_dbu[k]===selected.bbox_dbu[k])
    : !target && !selected;
  const proposal=candidate && sameRegion && candidate.baseline_run_id===runId && candidate.design_id===designId &&
    candidate.revision_id===evidence?.revision_id && evidence?.run_id===runId ? candidate : null;
  async function confirmRtl(){
    if(!rtl || !sameRegion || !canManage || submitted.current || revision) return;
    submitted.current=true;setSubmitting(true);setError(null);
    try {
      const result=await api.commitPhysicalRtl(designId,runId,rtl);
      if(live.current) setRevision(result.revision_id);
    } catch(err) {
      if(live.current) setError(err instanceof Error?err.message:String(err));
    } finally {
      submitted.current=false;
      if(live.current) setSubmitting(false);
    }
  }
  async function confirmTrial(){
    if(!proposal || submitted.current || !canManage || !onSubmitted) return;
    submitted.current=true;setSubmitting(true);setError(null);
    try {
      const {design_id,revision_id,rtl_path,top,platform,clock_port,after}=proposal;
      const created=await api.submitOrfs({design_id,revision_id,rtl_path,top,platform,clock_port,
        ...after,change:{confirmed:true,proposal}});
      if(live.current)onSubmitted(created);
    }catch(err){
      submitted.current=false;
      if(live.current){setError(err instanceof Error?err.message:String(err));setSubmitting(false)}
    }
  }

  async function ask(event: FormEvent, manual: boolean | 'local' = false) {
    event.preventDefault();
    if (!evidence || busy || submitting) return;
    if (manual ? !target || !canManage : pendingQuestion.length < 3 || pendingQuestion.length > questionLimit) return;
    if (!manual && needsLocation) { navigate(corner); return; }
    if (advice) session.remember({question:askedQuestion,summary:advice.advice.summary,scope:askedScope});
    setAskedScope(scopeLabel);
    const request = new AbortController();
    controller.current?.abort();
    controller.current = request; setBusy(true); setError(null); setAdvice(null);
    setManualPreview(!!manual);
    setAskedIntent(manual ? "change" : intent);
    setRevision('');
    setAskedQuestion(manual==='local' ? describePlacement(local) : manual ? `CORE_UTILIZATION Δ ${delta} pp` : pendingQuestion);
    try {
      if (manual==='local' && target) {
        const result=await api.manualPlacement(designId,runId,target,local,request.signal);
        const op=result.proposal?.placement;
        if(!op || describePlacement(op)!==describePlacement(local)) throw Error('Placement mismatch');
        if(!request.signal.aborted) setAdvice(result);
        return;
      }
      if (manual && target) {
        const result = await api.manualPhysicalTrial(designId, runId, target, delta, request.signal);
        const trial = result.proposal;
        if (!trial || trial.after.core_utilization - trial.before.core_utilization !== delta ||
            trial.after.clock_period_ns !== trial.before.clock_period_ns) throw Error(zh ? "试跑参数不符" : "Trial settings mismatch");
        if (!request.signal.aborted) setAdvice(result);
        return;
      }
      const prompt = followUp(pendingQuestion, advice?.advice.summary, questionLimit);
      const result = context || intent==="change"
        ? await api.physicalRiskAdvice(designId,runId,prompt,includeRtl,request.signal,includeReports,
            {intent,region_context:context})
        : includeReports
          ? await api.physicalRiskAdvice(designId, runId, prompt, includeRtl, request.signal, true)
          : await api.physicalRiskAdvice(designId, runId, prompt, includeRtl, request.signal);
      if (!request.signal.aborted) {
        setAdvice(result);
        if (intent === "explain") { setQuestion(""); setIntent(null); }
      }
    } catch (err) {
      if (!request.signal.aborted) setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (!request.signal.aborted) setBusy(false);
    }
  }

  const categories: Record<string, string> = {
    setup: t("physical.risk.setup"), hold: t("physical.risk.hold"), drc: t("physical.risk.drc"),
    power: t("physical.risk.power"), thermal: t("physical.risk.thermal"),
    reliability: t("physical.risk.reliability"), yield: t("physical.risk.yield"),
  };
  return <>
    <div className="assistant-intents">
      <strong>{top || designId.slice(0,12)}</strong>
      <WorkspaceModelPicker />
    </div>
    <div className="assistant-scroll">
    <div className="physical-risk-panel">
    {!runId ? <>
      <p>{t("physical.risk.noRun")}</p>
      {runPicker}
    </> : null}
    {error ? <p ref={revealReply} role="alert" className="inline-error">{error}</p> : null}
    {runId && !evidence && !error ? <p role="status">{t("physical.risk.loading")}</p> : null}
    {evidence ? <>
      <p className="muted" title={`Run ${evidence.run_id} · Revision ${evidence.revision_id}`}>
        Run <code>{evidence.run_id.slice(0, 12)}</code> · Revision <code>{evidence.revision_id.slice(0, 12)}</code> · {evidence.status}
      </p>
      <div className="copilot-actions">
        <strong>{scope}</strong>
        {locate && <>
          {region && <button type="button" className="button small" onClick={()=>navigate("whole")}>{zh?"切回整版":"Use whole design"}</button>}
          <button type="button" className="button small" onClick={()=>navigate("box")}>{zh?"框选":"Select region"}</button>
        </>}
      </div>
      {context && <div className="physical-change">
        <strong>{zh?"选区 · 6_final.def":"Selection · 6_final.def"} · {context.cells} cells · {context.nets} nets · {context.pins} pins · {context.wires} wires</strong>
        {[1,context.region.um_per_dbu].map((scale,i)=>{
          const {minX,minY,maxX,maxY}=context.region.bbox_dbu;
          const point=(x:number,y:number)=>[x,y].map(v=>(v*scale).toFixed(i?3:1)).join(", ");
          return <code key={i}>({point(minX,minY)}) → ({point(maxX,maxY)}) {i?"µm":"dbu"}</code>;
        })}
        <span>{context.origins_per_um2.toPrecision(4)} {zh?"实例原点/µm²":"origins/µm²"} · {context.wire_um.toFixed(2)} µm {zh?"框内中心线":"clipped centerlines"}</span>
        {context.partial && <strong>{zh?"几何数据有截断，统计不完整":"Partial geometry and counts"}</strong>}
        {localAvailable && <label><input type="checkbox" checked={includeLocal} onChange={e=>setIncludeLocal(e.target.checked)}/>
          {zh?"附带本地面积或拥塞摘要":"Include local area or overflow summaries"}</label>}
        <details><summary>{zh?"随问题发送的对象样本和诊断":"Object samples and diagnostics sent with request"}</summary>
          <div>{context.instances.map(c=>c.instance+" ("+c.cell+")").join(", ")}</div>
          <div>Net · {context.net_names.join(", ")||"—"}</div><div>Pin · {context.pin_names.join(", ")||"—"}</div>
          <div>{zh?"选中 / 高亮":"Selected / highlighted"} · {[...context.selected,context.highlighted_net].filter(Boolean).join(", ")||"—"}</div>
          {context.diagnostics.map((s,i)=><div key={i}>{s}</div>)}
        </details>
      </div>}
      {target && canManage && onSubmitted && <details className="physical-change">
        <summary>{zh ? "手动试跑与局部约束" : "Manual trial and placement"}</summary>
        <strong>{zh ? "手动试跑 · 不调用 AI，不发送问题或附件" : "Manual trial · no AI, question or attachments"}</strong>
        <div className="row wrap">
          <label>{zh ? "整版核心利用率调整（百分点）" : "Core utilization change (percentage points)"}
            <select value={delta} disabled={submitting} onChange={e=>setDelta(Number(e.target.value))}>
              {[-5,-4,-3,-2,-1,1,2,3,4,5].map(n=><option key={n} value={n}>{n>0?"+":""}{n}</option>)}
            </select>
          </label>
          <button className="button" type="button" disabled={busy || submitting} onClick={e=>void ask(e,true)}>
            {zh ? "预览手动方案" : "Preview manual trial"}
          </button>
        </div>
        <form className="stack" onSubmit={e=>void ask(e,'local')}>
          <label>{zh?'局部约束':'Local constraint'} <select value={kind} onChange={e=>setKind(e.target.value as Placement['kind'])}>
            <option value="padding">Placement padding</option><option value="blockage">Placement blockage</option>
            <option value="move">Move instance</option><option value="macro">Macro location</option>
          </select></label>
          {kind==='padding' && <label>{zh?'每侧站点数':'Sites per side'} <input type="number" required min={1} max={8} value={sites} onChange={e=>setSites(Number(e.target.value))}/></label>}
          {(kind==='move'||kind==='macro') && <>
            <label>Instance <input list="placement-targets" required maxLength={160} value={instance} onChange={e=>setInstance(e.target.value)}/></label>
            <datalist id="placement-targets">{context?.instances.map(c=><option key={c.instance} value={c.instance}>{c.cell}</option>)}</datalist>
            <label>X (µm) <input required type="number" min="0" step="any" value={x} onChange={e=>setX(e.target.value)}/></label>
            <label>Y (µm) <input required type="number" min="0" step="any" value={y} onChange={e=>setY(e.target.value)}/></label>
            <small>{zh?'框选实例原点。标准单元目标必须对齐行和站点。':'Select the instance origin. Standard cells require row and site alignment.'}</small>
          </>}
          <button className="button" disabled={busy||submitting}>{zh?'预览局部约束':'Preview placement'}</button>
        </form>
      </details>}
      <CopilotHistory turns={session.history} />
      {advice ? <div ref={revealReply} role="status" className="stack assistant-answer">
        <small>{askedScope}</small>
        <p className="assistant-draft muted">{askedQuestion}</p>
        <strong>{advice.advice.summary}</strong>
        {advice.advice.items.map((item, index) => <article key={index}>
          <strong>{item.title}</strong><p>{item.explanation}</p><p>{item.next_step}</p>
          {item.evidence.length ? <small className="muted">{item.evidence.join(" · ")}</small> : null}
        </article>)}
        {rtl && sameRegion && rtl.baseline.baseline_run_id===runId && rtl.baseline.design_id===designId && rtl.baseline.revision_id===evidence.revision_id && <div className="physical-change">
          <strong>RTL · {rtl.baseline.rtl_path}</strong>
          <span>{zh?'替换前':'Before'}</span><pre style={{whiteSpace:'pre-wrap'}}>{rtl.edit.original}</pre>
          <span>{zh?'替换后':'After'}</span><pre style={{whiteSpace:'pre-wrap'}}>{rtl.edit.replacement}</pre>
          <small>{zh?'新版本将成为设计头版本，不改草稿。尚未仿真或验证。':'Updates design head, not drafts. Unverified; run simulation separately.'}</small>
          {revision ? <code>Revision · {revision}</code> : canManage && <button className="button button-primary" disabled={submitting} onClick={()=>void confirmRtl()}>{zh?'确认并创建新版本':'Confirm & create revision'}</button>}
        </div>}
        {proposal && <div className="physical-change">
          {proposal.placement && <><strong>{describePlacement(proposal.placement)}</strong>
            <small>{zh?'仅应用此次约束，不继承旧运行的局部约束。Padding 按新运行详细布局前的位置选取。':'Only this constraint applies. Padding targets cells inside the region before detailed placement in the new run.'}</small></>}
          <strong>{zh?"整版重跑 · 保留原版本和运行":"Whole-design trial · keeps original revision and run"}</strong>
          <code>{proposal.platform} · {proposal.top} · {proposal.rtl_path}</code>
          <table><thead><tr><th>ORFS</th><th>{zh?"当前":"Current"}</th><th>{zh?"建议":"Proposed"}</th></tr></thead>
            <tbody><tr><td>CORE_UTILIZATION (%)</td><td>{proposal.before.core_utilization}</td><td>{proposal.after.core_utilization}</td></tr>
              <tr><td>{proposal.clock_port} (ns)</td><td>{proposal.before.clock_period_ns}</td><td>{proposal.after.clock_period_ns}</td></tr></tbody>
          </table>
          {proposal.before.clock_period_ns!==proposal.after.clock_period_ns &&
            <strong>{zh?"会改变 SDC 时钟目标，不能据此判定原目标下时序改善。":"Changes the SDC target. Slack cannot demonstrate improvement at the old target."}</strong>}
          {canManage && onSubmitted ? <button type="button" className="button button-primary" disabled={submitting}
            onClick={()=>void confirmTrial()}>{submitting?(zh?"提交中…":"Submitting…"):(zh?"确认并新建 ORFS 运行":"Confirm & start ORFS run")}</button>
            : <span>{zh?"当前权限仅能查看方案":"Read-only proposal"}</span>}
        </div>}
        {candidate && !proposal && <small role="alert">{zh?"方案与当前运行或框选不符，请重新生成。":"Run or selection mismatch. Request a new proposal."}</small>}
        {!previewCurrent && askedIntent==="change" && <small>{zh?"问题已改变，请重新生成方案。":"Request changed. Preview again before confirming."}</small>}
        {previewCurrent && askedIntent==="change" && !candidate && !rtl && <small>{zh?"本次仅有建议，未生成可执行方案。":"Advice only. No executable trial proposed."}</small>}
        <small className="muted">{advice.provenance} · {advice.mode}</small>
        {askedIntent === "explain" ? <div><button type="button" className="button small" onClick={() => {
          setQuestion([askedQuestion, advice.advice.summary].join("\n\n").slice(0, questionLimit));
          setIntent("change");
          input.current?.focus();
        }}>{t("assistant.change")}</button></div> : null}
      </div> : null}
      <details className="physical-risk-details"><summary>{t("physical.evidence.findings")} · {evidence.findings.length}</summary>
      <ul className="plain-list physical-risk-findings">
        {evidence.findings.map((finding) => <li key={finding.category}>
          <strong>{categories[finding.category] ?? finding.category}</strong>
          <span data-risk={finding.state}>{t(`physical.risk.${finding.state}`)}</span>
          <p className="muted">{finding.evidence.map((id) => {
            const fact = evidence.facts.find((item) => item.id === id);
            return fact ? `${fact.id}: ${fact.value} ${fact.unit}` : id;
          }).join(" · ")}</p>
          <p>{finding.category === "thermal" ? t("physical.risk.thermalNote")
            : finding.category === "power" ? t("physical.risk.powerNote")
            : finding.category === "drc" ? t("physical.risk.drcNote")
            : finding.category === "reliability" ? t("physical.risk.reliabilityNote")
            : finding.category === "yield" ? t("physical.risk.yieldNote") : null}</p>
        </li>)}
      </ul></details>
      <PhysicalEvidenceAttachments key={`${designId}:${runId}`} api={api} designId={designId} runId={runId} />
    </> : null}
    </div>
    </div>
    {evidence && <div className="copilot-footer">
      <form className="assistant-composer" data-assistant-composer onSubmit={ask}>
        <CopilotActions session={session} disabled={busy || submitting}
          review={region ? (zh?"检查选区的布线和时序风险":"Check routing and timing risks in this selection.")
            : (zh?"帮我检查当前设计":"Check the current design for risks.")} />
        <label className="stack"><span title={scopeLabel}>{scope}{region && !question ? (zh?" · 想分析还是修改这个区域？":" · Analyze or change this area?") : ""}</span>
          <textarea disabled={busy || submitting} ref={input} aria-label={t("physical.risk.question")} rows={3} value={question} maxLength={questionLimit} onChange={(event) => {
              if (requestedCorner(event.target.value) !== corner) setLocated(null);
              if (advice && question.trim() === askedQuestion) setIntent(null);
              setHint("");
              setQuestion(event.target.value);
            }}
            placeholder={t("physical.risk.placeholder")} />
        </label>
        {hint && <small role="status">{hint}</small>}
        {needsLocation && region && <button type="button" className="button small" onClick={()=>setLocated(corner)}>
          {zh?"沿用当前选区":"Keep current selection"}</button>}
        {corner && located===corner && region && <small>{zh ? "请核对高亮范围，可重新框选后再提交。" : "Check the highlighted target or redraw it before sending."}</small>}
        <details><summary>{zh?"附带源码与报告":"Share source or reports"}{includeRtl?" · RTL":""}{includeReports?" · Reports":""}</summary>
        <div className="row wrap">
          <label><input type="checkbox" checked={includeRtl} onChange={(event) => setIncludeRtl(event.target.checked)} />
            {t("physical.risk.includeRtl")}</label>
          <label><input type="checkbox" checked={includeReports} onChange={(event) => setIncludeReports(event.target.checked)} />
            {t("physical.evidence.send")}</label>
        </div>
        </details>
        <div className="row assistant-actions">
          {intent === "change" && <small title={t("assistant.proposePhysical")}>{zh?"仅预览":"Preview only"}</small>}
          <button type="submit" className="button button-primary"
            disabled={busy || submitting || pendingQuestion.length < 3 || pendingQuestion.length > questionLimit}>
            {busy ? t("physical.risk.loading") : needsLocation ? (zh ? "定位目标区域" : "Locate target") : t(intent === "change" ? "assistant.propose" : "physical.risk.ask")}
          </button>
        </div>
      </form>
    </div>}
  </>;
}
