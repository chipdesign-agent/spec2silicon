/** 物理 Agent：对话生成可审批计划，执行由服务端账本驱动。 */
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import type { OrfsRunView } from "../../api/orfs";
import type { RegionContext } from "../../api/physicalRisk";
import type { WorkspaceClient } from "../../api/workspace";
import { ApiError } from "../../api/shared";
import { DEFAULT_OPTIMIZATION_BUDGET, DEFAULT_OPTIMIZATION_TARGETS, type OptimizationPlan, type OptimizationView } from "../../api/physicalOptimization";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { usePhysicalOptimization } from "../../hooks/usePhysicalOptimization";
import { WorkspaceModelPicker } from "../WorkspaceModelPicker";
import { useProductSession } from "../ProductSessionContext";
import CodeDiff from "../CodeDiff";
import "./PhysicalOptimizationPanel.css";

const active = new Set(["QUEUED", "ANALYZING", "APPROVED", "EXECUTING", "STOP_AFTER_CURRENT"]);

export function PhysicalOptimizationPanel({ api, designId, selected, canManage, region, onOpenRun }: {
  api: WorkspaceClient; designId: string; selected: OrfsRunView | null; canManage: boolean;
  region: RegionContext | null; onOpenRun: (run: OrfsRunView) => void;
}) {
  const { session } = useProductSession();
  const [params, setParams] = useSearchParams();
  const sid = params.get("optimization") ?? "";
  const state = usePhysicalOptimization(api, designId, sid);
  const recent = useAbortableLoad(signal => api.optimizationSessions(designId, signal), [api, designId]);
  const history = useAbortableLoad(signal => api.orfsRuns(100, signal, designId), [api, designId]);
  const [baseline, setBaseline] = useState(selected?.runId ?? "");
  const verification = useAbortableLoad(signal => api.runs({ design_id: designId, states: ["PASSED", "FAILED"], limit: 100 }, signal), [api, designId]);
  const [verificationId, setVerificationId] = useState("");
  const [historyIds, setHistoryIds] = useState<string[]>([]);
  const [question, setQuestion] = useState("");
  const [targets, setTargets] = useState(DEFAULT_OPTIMIZATION_TARGETS);
  const [budget, setBudget] = useState(DEFAULT_OPTIMIZATION_BUDGET);
  const [shareRtl, setShareRtl] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [allowRtl, setAllowRtl] = useState(false);
  const [auto, setAuto] = useState(false);
  const [editing, setEditing] = useState(false);
  const [planText, setPlanText] = useState("");
  const [evidence, setEvidence] = useState<Record<string, unknown> | null>(null);
  const [diffError, setDiffError] = useState("");
  const key = useRef({ request: "", value: crypto.randomUUID() });
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const view = state.view;
  const current = view?.session;
  const plan = view?.plan;
  const writable = canManage && (!sid || (!!current && current.actor === session.data?.subject));
  const executing = !!current && active.has(current.status);
  useEffect(() => { setChosen([]); setAllowRtl(false); setAuto(false); setEditing(false); setEvidence(null); }, [sid, plan?.checksum]);
  useEffect(() => { setError(null); setQuestion(""); }, [api, designId, sid]);

  function selectSession(value: string) {
    setParams(old => { const next = new URLSearchParams(old); if (value) next.set("optimization", value); else next.delete("optimization"); return next; });
  }
  async function action(work: () => Promise<OptimizationView>) {
    if (busy) return;
    setBusy(true); setError(null);
    try { const result = await work(); if (alive.current) { state.setView(result); state.refresh(); recent.refresh(); } }
    catch (cause) { if (alive.current) { setError(cause); if (cause instanceof ApiError && [401,403,404].includes(cause.status)) state.setView(null); } }
    finally { if (alive.current) setBusy(false); }
  }
  async function send(event: FormEvent) {
    event.preventDefault();
    if (question.trim().length < 3 || !writable) return;
    const text = question.trim();
    if (current) {
      await action(() => api.optimizationMessage(designId, current.session_id, text, current.version));
    } else {
      await action(async () => {
        const body = { baseline_run_id: baseline, verification_run_id: verificationId || null,
          history_run_ids: historyIds, question: text, targets, budget, include_rtl: shareRtl, region_context: region };
        const fingerprint = JSON.stringify(body);
        if (key.current.request !== fingerprint) key.current = { request: fingerprint, value: crypto.randomUUID() };
        const result = await api.createOptimization(designId, body, key.current.value);
        selectSession(result.session.session_id); key.current = { request: "", value: crypto.randomUUID() }; return result;
      });
    }
  }
  async function loadEvidence() {
    if (!sid) return;
    try { setEvidence(await api.optimizationEvidence(designId, sid)); }
    catch (cause) { setError(cause); }
  }
  const message = error ?? state.error ?? recent.error ?? history.error ?? verification.error;
  const runs = [...(history.data ?? [])];
  if (selected?.designId === designId && !runs.some(run => run.runId === selected.runId)) runs.unshift(selected);
  const base = runs.find(run => run.runId === baseline) ?? selected;

  return <section className="physical-agent" aria-label="Physical optimization agent">
    <header className="physical-agent-heading">
      <div><strong>Physical optimization</strong><small>{current ? `${current.status} · Round ${current.round}` : "Audit → Review → Execute"}</small></div>
      <WorkspaceModelPicker />
      <button type="button" className="button small" onClick={() => { state.refresh(); recent.refresh(); }}>Refresh</button>
    </header>
    <div className="physical-agent-context">
      <select aria-label="Optimization session" value={sid} onChange={event => selectSession(event.target.value)}>
        <option value="">New session</option>
        {sid && !recent.data?.items.some(item => item.session_id === sid) ? <option value={sid}>{sid.slice(0, 8)}</option> : null}
        {recent.data?.items.map(item => <option key={item.session_id} value={item.session_id}>{item.session_id.slice(0, 8)} · {item.status}</option>)}
      </select>
      {current ? <span>ORFS {current.total_runs}/{current.request.budget.orfs_runs} · Calls {current.model_calls}/{current.request.budget.model_calls_per_round}</span> : null}
      {state.disconnected ? <span role="status">Live updates disconnected; refreshing snapshots.</span> : null}
    </div>
    {message ? <p role="alert" className="inline-error">{message instanceof Error ? message.message : String(message)}</p> : null}
    <div className="physical-agent-transcript">
      {!sid ? <>
        <h3>What would you like to improve?</h3>
        <p className="muted">Audit past failures and unmet targets. Review every change before tools run. No sign-off claims.</p>
        <div className="physical-agent-prompts">{["Audit historical failures and suggest the smallest fix.", "Improve timing without increasing power.", "Compare previous attempts and propose a better strategy."].map(text =>
          <button key={text} type="button" onClick={() => setQuestion(text)}>{text}</button>)}</div>
        <details open><summary>Baseline, history & execution limits</summary>
          <label>Physical baseline<select value={baseline} onChange={event => { setBaseline(event.target.value); setVerificationId(""); setHistoryIds([]); }}>
            <option value="">Select a run</option>{runs.map(run => <option key={run.runId} value={run.runId}>{run.runId.slice(0, 8)} · {run.status} · {run.platform}</option>)}</select></label>
          <label>Verified revision<select value={verificationId} onChange={event => setVerificationId(event.target.value)}><option value="">Audit only until verification is selected</option>
            {verification.data?.items.filter(run => run.design_revision_id === base?.revisionId).map(run => <option key={run.run_id} value={run.run_id}>{run.run_id.slice(0, 8)} · {run.state}</option>)}</select></label>
          <details><summary>Historical evidence ({historyIds.length}/8)</summary>{runs.filter(run => run.runId !== baseline).map(run => <label className="physical-agent-check" key={run.runId}>
            <input type="checkbox" checked={historyIds.includes(run.runId)} disabled={historyIds.length >= 8 && !historyIds.includes(run.runId)}
              onChange={event => setHistoryIds(old => event.target.checked ? [...old, run.runId] : old.filter(id => id !== run.runId))} />{run.runId.slice(0, 8)} · {run.status}</label>)}</details>
          <label>Objective<select value={targets.objective} onChange={event => setTargets(old => ({ ...old, objective: event.target.value as typeof targets.objective }))}>{["balanced", "area", "power", "timing"].map(value => <option key={value}>{value}</option>)}</select></label>
          <div className="physical-agent-fields">
            <label>Max instance area (µm²)<input type="number" min="0" value={targets.instance_area_max_um2 ?? ""} onChange={e => setTargets(old => ({ ...old, instance_area_max_um2: e.target.value ? Number(e.target.value) : null }))} /></label>
            <label>Max power (W)<input type="number" min="0" step="any" value={targets.power_max_w ?? ""} onChange={e => setTargets(old => ({ ...old, power_max_w: e.target.value ? Number(e.target.value) : null }))} /></label>
            <label>Max ORFS runs<input type="number" min="1" max="6" value={budget.orfs_runs} onChange={e => setBudget(old => ({ ...old, orfs_runs: Number(e.target.value) }))} /></label>
            <label>Max rounds<input type="number" min="1" max="3" value={budget.rounds} onChange={e => setBudget(old => ({ ...old, rounds: Number(e.target.value) }))} /></label>
          </div>
          <label className="physical-agent-check"><input type="checkbox" checked={shareRtl} onChange={e => setShareRtl(e.target.checked)} />Share the frozen RTL excerpt with the selected model</label>
          <small>Clock, platform, tests and assertions remain unchanged. Single-file ORFS only; unsupported projects are rejected.</small>
        </details>
      </> : null}
      {view?.messages.map(item => <article key={item.seq} className={`physical-agent-message ${item.role}`}><small>{item.role === "user" ? "You" : "Agent"}</small><p>{item.text}</p></article>)}
      {current?.reason ? <div className="physical-agent-card"><strong>Blocked: {current.reason}</strong><p>No successful result has been inferred.</p>
        {writable && current.status === "BLOCKED" ? <button className="button" disabled={busy} onClick={() => void action(() => api.resumeOptimization(designId, sid))}>Resume with the frozen model</button> : null}</div> : null}
      {plan ? <article className="physical-agent-card">
        <header><strong>Plan v{plan.version}</strong><code title={plan.checksum}>{plan.checksum.slice(0, 20)}</code></header>
        <button type="button" className="link-button" onClick={() => void loadEvidence()}>Inspect archived evidence</button>
        {evidence ? <pre className="physical-agent-evidence">{JSON.stringify(evidence, null, 2)}</pre> : null}
        {plan.proposal.findings.map((finding, i) => <details key={i}><summary>{finding.title}</summary><p>{finding.observation}</p><p>Hypothesis: {finding.hypothesis}</p>
          <small>Evidence: {finding.evidence_ids.join(", ") || "None"}</small>{finding.missing_evidence.length ? <p>Missing: {finding.missing_evidence.join(", ")}</p> : null}</details>)}
        <p>{plan.proposal.summary}</p>
        {plan.proposal.candidates.map(candidate => <section className="physical-agent-candidate" key={candidate.candidate_id}>
          <label className="physical-agent-check"><input type="checkbox" checked={chosen.includes(candidate.candidate_id)} disabled={!writable || executing || busy}
            onChange={e => setChosen(old => e.target.checked ? [...old, candidate.candidate_id] : old.filter(id => id !== candidate.candidate_id))} />{candidate.candidate_id} · {candidate.kind}</label>
          <p>{candidate.rationale}</p><p className="muted">Risk: {candidate.risk}</p><p className="muted">Validation: {candidate.validation}</p>
          {candidate.core_utilization != null ? <p>CORE_UTILIZATION → {candidate.core_utilization}%</p> : null}
          {candidate.placement ? <pre>{JSON.stringify(candidate.placement, null, 2)}</pre> : null}
          {candidate.rtl_edit ? <details><summary>Review RTL diff · {candidate.rtl_path}</summary>
            {diffError ? <><p role="status">Diff editor unavailable. Exact snippets:</p><pre>{candidate.rtl_edit.original}</pre><pre>{candidate.rtl_edit.replacement}</pre></> :
              <CodeDiff original={candidate.rtl_edit.original} modified={candidate.rtl_edit.replacement} onError={setDiffError} />}</details> : null}
        </section>)}
        <p className="muted">{plan.targets.objective} · Instance area / power / worst slack · {plan.budget.orfs_runs} ORFS max · {plan.budget.wall_seconds / 3600}h max · signoff: false</p>
        {writable && current?.status === "WAITING_APPROVAL" ? <label>Verification evidence (changing this creates a new plan)
          <select aria-label="Plan verification evidence" disabled={busy} value={plan.verification_run_id ?? current.request.verification_run_id ?? ""} onChange={event => void action(() => api.editOptimization(designId, sid,
            { proposal: plan.proposal, targets: plan.targets, budget: plan.budget, verification_run_id: event.target.value || null }, plan.version))}>
            <option value="">Select a frozen verification run (failed parents require RTL repair)</option>
            {verification.data?.items.map(run => <option value={run.run_id} key={run.run_id}>{run.run_id.slice(0,8)} · {run.state} · {run.design_revision_id.slice(0,8)}</option>)}
          </select></label> : null}
        {writable && current?.status === "WAITING_APPROVAL" ? <>
          <button type="button" className="button" onClick={() => { setEditing(!editing); setPlanText(JSON.stringify({ proposal: plan.proposal, targets: plan.targets, budget: plan.budget, verification_run_id: plan.verification_run_id }, null, 2)); }}>Edit plan</button>
          {editing ? <><textarea aria-label="Plan JSON" className="physical-agent-plan-editor" value={planText} onChange={e => setPlanText(e.target.value)} />
            <button type="button" className="button" disabled={busy} onClick={() => void action(() => {
              const body = JSON.parse(planText) as Pick<OptimizationPlan, "proposal" | "targets" | "budget" | "verification_run_id">;
              return api.editOptimization(designId, sid, body, plan.version);
            })}>Save new plan version</button></> : null}
          <label className="physical-agent-check"><input type="checkbox" checked={auto} onChange={e => setAuto(e.target.checked)} />Allow parameter/placement iterations within this budget</label>
          {plan.proposal.candidates.some(item => chosen.includes(item.candidate_id) && item.kind === "rtl") ? <label className="physical-agent-check"><input type="checkbox" checked={allowRtl} onChange={e => setAllowRtl(e.target.checked)} />Approve this exact RTL diff and re-verification</label> : null}
          <button className="button button-primary" disabled={busy || !chosen.length || editing || (!allowRtl && plan.proposal.candidates.some(item => chosen.includes(item.candidate_id) && item.kind === "rtl"))}
            onClick={() => { if (window.confirm("Execute these exact changes within the displayed budget?")) void action(() => api.approveOptimization(designId, sid,
              { expected_version: plan.version, checksum: plan.checksum, candidate_ids: chosen, auto_parameters: auto, allow_rtl: allowRtl })); }}>Approve & execute</button>
        </> : null}
      </article> : null}
      {view?.trials.map(trial => <article key={trial.trial_id} className="physical-agent-card"><strong>{trial.candidate.candidate_id} · {trial.status}</strong>
        {trial.orfs_run_id ? <button className="link-button" onClick={() => void api.orfsRun(trial.orfs_run_id!).then(onOpenRun).catch(setError)}>Open physical run {trial.orfs_run_id.slice(0, 8)}</button> : null}
        {trial.verification_run_id ? <small>Verification: {trial.verification_run_id}</small> : null}
        {trial.result ? <><p>{trial.result.outcome} · targets: {trial.result.targets_met == null ? "unknown" : String(trial.result.targets_met)} · comparable: {String(trial.result.comparable)}</p>
          <pre>{JSON.stringify(trial.result.changes, null, 2)}</pre><small>{trial.result.reasons.join(", ")}</small></> : null}{trial.reason ? <p>{trial.reason}</p> : null}</article>)}
      {state.events.length ? <details><summary>Activity ({state.events.length})</summary>{state.events.map(item => <p key={item.seq}>{item.seq} · {item.kind}</p>)}</details> : null}
    </div>
    <form className="physical-agent-composer" data-assistant-composer onSubmit={event => void send(event)}>
      <textarea aria-label="Ask physical optimization agent" placeholder="Describe a goal, question a hypothesis, or revise the plan…" maxLength={2000} value={question} disabled={executing || busy || !writable}
        onChange={e => setQuestion(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} />
      <div><small>{current?.status === "STOP_AFTER_CURRENT" ? "Stopping after the active tool run completes." : "Messages never execute tools. Review the plan first."}</small>
        <button type="submit" className="button" disabled={busy || executing || !writable || question.trim().length < 3 || (!sid && !baseline)}>{busy ? "Working…" : sid ? "Revise plan" : "Start audit"}</button>
        {current && writable && !["CANCELED", "COMPLETED"].includes(current.status) ? <button type="button" className="button" disabled={busy} onClick={() => void action(() => api.cancelOptimization(designId, sid))}>Stop after current</button> : null}
      </div>
    </form>
  </section>;
}
