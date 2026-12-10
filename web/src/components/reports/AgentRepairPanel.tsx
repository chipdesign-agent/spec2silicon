import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import type { EnterpriseClient, SpaceRefV3 } from "../../api/enterprise";
import type { IdeDesignClient } from "../../api/ideDesigns";
import { ApiError, isRecord } from "../../api/shared";
import type { AgentTraceView, LogicalRunView, PatchEntryView, PatchProposalView, RepairArtifactRef, WorkspaceClient } from "../../api/workspace";
import { useAbortableLoad, type AsyncState } from "../../hooks/useAbortableLoad";
import { useAction } from "../../hooks/useAction";
import { verifyDownload } from "../../lib/reportEvidence";
import { CapabilityNotice } from "../CapabilityNotice";
import CodeDiff from "../CodeDiff";

const PREVIEW_BYTES = 4 * 1024 ** 2;
const message = (error: unknown) => error instanceof Error ? error.message : "Request failed.";

async function textChecksum(text: string, expected: string, signal: AbortSignal) {
  signal.throwIfAborted();
  const bytes = new TextEncoder().encode(text);
  if (bytes.length > PREVIEW_BYTES) throw new Error("Source exceeds the patch preview limit (4 MiB).");
  if (!crypto.subtle) throw new Error("Checksum verification requires HTTPS or localhost.");
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  signal.throwIfAborted();
  const actual = `sha256:${Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
  if (actual !== expected) throw new Error("Patch source checksum mismatch. Content was not displayed.");
  return bytes.length;
}

async function artifactText(api: WorkspaceClient, proposal: PatchProposalView, kind: "patch" | "diff" | "trace",
  ref: RepairArtifactRef, signal: AbortSignal, path?: string) {
  if (ref.run_id !== proposal.run_id || ref.size_bytes > PREVIEW_BYTES) throw new Error("Invalid artifact identity or preview exceeds 4 MiB.");
  const file = await api.patchArtifact(proposal.run_id, proposal.proposal_id, kind, path, signal);
  await verifyDownload(file, ref.checksum, ref.version, ref.size_bytes, signal);
  const text = await file.blob.text();
  signal.throwIfAborted();
  return text;
}

/** 两侧来自固定 Revision 与补丁全文；绝不从截断的 unified diff 重建源码。 */
async function loadDiff(api: WorkspaceClient, ide: IdeDesignClient, proposal: PatchProposalView, path: string, signal: AbortSignal) {
  const file = proposal.files.find((item) => item.path === path);
  if (!file) throw new Error("Patch file is not in the approved metadata.");
  const [raw, original, diff] = await Promise.all([
    artifactText(api, proposal, "patch", proposal.patch_ref, signal),
    ide.file(proposal.design_id, path, proposal.base_revision_id, signal),
    artifactText(api, proposal, "diff", file.diff_ref, signal, path),
  ]);
  const bundle: unknown = JSON.parse(raw);
  if (!isRecord(bundle) || bundle.schema !== 1 || bundle.run_id !== proposal.run_id || !isRecord(bundle.files)
    || Object.keys(bundle.files).length !== proposal.files.length
    || proposal.files.some((item) => !Object.hasOwn(bundle.files as object, item.path)
      || typeof (bundle.files as Record<string, unknown>)[item.path] !== "string")) throw new Error("Invalid patch bundle identity or file set.");
  const base = original.body;
  if (base.schema !== 1 || base.design_id !== proposal.design_id || base.revision_id !== proposal.base_revision_id
    || base.path !== path || base.checksum !== file.base_checksum || typeof base.text !== "string") throw new Error("Patch base does not match the immutable revision.");
  const modified = bundle.files[path] as string;
  const [size] = await Promise.all([textChecksum(base.text, file.base_checksum, signal), textChecksum(modified, file.proposed_checksum, signal)]);
  if (size !== base.size_bytes) throw new Error("Patch base size mismatch.");
  return { original: base.text, modified, diff };
}

function PatchDiff({ api, ide, proposal, path, onVerified, onReadError }: {
  api: WorkspaceClient; ide: IdeDesignClient; proposal: PatchProposalView; path: string;
  onVerified: (path: string, valid: boolean) => void; onReadError: (error: unknown) => void;
}) {
  const loaded = useAbortableLoad((signal) => loadDiff(api, ide, proposal, path, signal), [api, ide, proposal.proposal_id, path]);
  const [editorError, setEditorError] = useState("");
  useEffect(() => {
    onVerified(path, !!loaded.data && !loaded.error && !loaded.loading);
    if (loaded.error) onReadError(loaded.error);
  }, [loaded.data, loaded.error, loaded.loading, path, onVerified, onReadError]);
  return <div className="stack">
    {loaded.loading ? <p role="status">Verifying patch bytes…</p> : null}
    <CapabilityNotice error={loaded.error} capability="Patch diff" />
    {loaded.data && !loaded.error && !loaded.loading ? <>
      <p>Verified base and proposed source checksums. Read-only comparison.</p>
      {!editorError ? <CodeDiff original={loaded.data.original} modified={loaded.data.modified} onError={setEditorError} /> :
        <p role="status">Side-by-side editor unavailable. Verified unified diff is shown below.</p>}
      <details open={!!editorError}><summary>Verified unified diff</summary><pre>{loaded.data.diff}</pre></details>
    </> : null}
  </div>;
}

function PatchTrace({ api, proposal, onReadError }: {
  api: WorkspaceClient; proposal: PatchProposalView; onReadError: (error: unknown) => void;
}) {
  const data = useAbortableLoad((signal) => proposal.trace_ref
    ? artifactText(api, proposal, "trace", proposal.trace_ref, signal) : Promise.resolve(null), [api, proposal.proposal_id]);
  useEffect(() => { if (data.error) onReadError(data.error); }, [data.error, onReadError]);
  return <div className="stack"><CapabilityNotice error={data.error} capability="Proposal trace" />
    {data.loading ? <p role="status">Verifying trace bytes…</p> : null}
    {!data.error && data.data !== null ? <pre>{data.data}</pre> : null}
  </div>;
}

function DebugTrace({ api, id, onReadError }: {
  api: WorkspaceClient; id: string; onReadError: (error: unknown) => void;
}) {
  const data = useAbortableLoad((signal) => api.debugTrace(id, signal), [api, id]);
  useEffect(() => { if (data.error) onReadError(data.error); }, [data.error, onReadError]);
  return <div className="stack"><CapabilityNotice error={data.error} capability="Agent trace" />
    {data.loading ? <p role="status">Loading trace…</p> : null}
    {!data.error && data.data ? <pre>{JSON.stringify(data.data, null, 2)}</pre> : null}
  </div>;
}

type Execute = (work: () => Promise<unknown>) => void;
function PatchReview({ api, ide, entry, root, disabled, canManage, execute, onReadError }: {
  api: WorkspaceClient; ide: IdeDesignClient; entry: PatchEntryView; root: string;
  disabled: boolean; canManage: boolean; execute: Execute; onReadError: (error: unknown) => void;
}) {
  const p = entry.proposal;
  const [path, setPath] = useState<string | null>(null);
  const [reviewVersion, setReviewVersion] = useState(0);
  const [verified, setVerified] = useState<Set<string>>(new Set());
  const [trace, setTrace] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [comment, setComment] = useState("");
  const markVerified = useMemo(() => (path: string, valid: boolean) => setVerified((old) => {
    if (old.has(path) === valid) return old;
    const next = new Set(old);
    if (valid) next.add(path); else next.delete(path);
    return next;
  }), []);
  const decidable = p.state === "proposed";
  return <article className="panel stack" aria-label={`Patch ${p.proposal_id}`}>
    <h3>Patch {p.proposal_id}</h3>
    <p>State: <strong>{p.state}</strong> · Decision version {p.decision_version} · Generation {p.generation} · LLM calls {p.llm_calls}</p>
    <dl><dt>Base Revision</dt><dd><code>{p.base_revision_id}</code></dd>
      <dt>Base input pin</dt><dd><code>{p.base_pin_sha256}</code></dd>
      <dt>Proposal checksum</dt><dd><code>{entry.proposal_checksum}</code></dd>
      <dt>Protected checksum</dt><dd><code>{entry.protected_checksum}</code></dd>
      <dt>Approval deadline (server enforced)</dt><dd>{entry.approval_deadline}</dd></dl>
    <details><summary>Protected inputs ({p.protected_inputs.length})</summary><ul>{p.protected_inputs.map((input) =>
      <li key={input.path}>{input.path} · {input.role} · <code>{input.checksum}</code></li>)}</ul></details>
    <ul className="plain-list">{p.files.map((file) => <li key={file.path}>
      <button type="button" onClick={() => {
        markVerified(file.path, false); setConfirmed(false); setPath(file.path); setReviewVersion((v) => v + 1);
      }}>Review {file.path}</button> · +{file.additions} / −{file.deletions}
      {verified.has(file.path) ? " · Bytes verified" : ""}
    </li>)}</ul>
    {path ? <PatchDiff key={`${path}:${reviewVersion}`} api={api} ide={ide} proposal={p} path={path}
      onVerified={markVerified} onReadError={onReadError} /> : null}
    {p.trace_ref ? <><button type="button" onClick={() => setTrace(!trace)}>{trace ? "Hide proposal trace" : "Show proposal trace"}</button>
      {trace ? <PatchTrace api={api} proposal={p} onReadError={onReadError} /> : null}</> : <p>No proposal trace was published.</p>}
    {canManage && decidable ? <fieldset className="stack" disabled={disabled}>
      <legend>Patch decision</legend>
      <label>Review comment <textarea maxLength={500} value={comment} onChange={(event) => setComment(event.target.value)} /></label>
      <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed the changed RTL and protected input hashes</label>
      <p>Review every changed file before approving. Approval does not run verification or change the parent verdict.</p>
      <div className="row wrap"><button type="button" disabled={!confirmed || verified.size !== p.files.length}
        onClick={() => execute(() => api.decidePatch(p.run_id, p.proposal_id, "approve", p.decision_version, comment))}>Approve patch</button>
      <button type="button" onClick={() => execute(() => api.decidePatch(p.run_id, p.proposal_id, "reject", p.decision_version, comment))}>Reject patch</button></div>
    </fieldset> : null}
    {canManage && p.state === "approved" && !entry.lineage ? <button type="button" disabled={disabled}
      onClick={() => execute(() => api.reverify(p.run_id, p.proposal_id))}>Create verification child run</button> : null}
    {entry.lineage ? <div className="stack"><Link to={`${root}/runs/${entry.lineage.child_run_id}`}>Child Run {entry.lineage.child_run_id}</Link>
      <Link to={`${root}/reports/${entry.lineage.child_run_id}`}>Child report</Link>
      <p>New Revision <code>{entry.lineage.new_revision_id}</code> · New Plan <code>{entry.lineage.plan_version_id}</code></p></div> : null}
    <details><summary>Decision history ({entry.decisions.length})</summary>
      {!entry.decisions.length ? <p>No decisions recorded.</p> : <ul>{entry.decisions.map((decision) => <li key={decision.decision_id}>
        {decision.occurred_at} · {decision.actor} · {decision.action} · {decision.outcome} {decision.reason_code} · {decision.comment}
      </li>)}</ul>}
    </details>
  </article>;
}

export function AgentRepairPanel({ api, client, scope, root, run, stages, metadata, canManage = false, loadingRun, onRefresh }: {
  api: WorkspaceClient; client: EnterpriseClient; scope: SpaceRefV3; root: string; run: LogicalRunView;
  stages: { stage_id: string; kind: string; state: string }[]; metadata: AsyncState<AgentTraceView>;
  canManage?: boolean; loadingRun: boolean; onRefresh: () => void;
}) {
  const ide = useMemo(() => client.ide(scope), [client, scope]);
  const action = useAction();
  const [selectedStage, setSelectedStage] = useState("");
  const [trace, setTrace] = useState(false);
  const [cancelConfirm, setCancelConfirm] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [readError, setReadError] = useState<unknown>(null);
  const onReadError = useMemo(() => (error: unknown) => {
    if (error instanceof ApiError && [401, 403, 404].includes(error.status)) setReadError(error);
  }, []);
  const view = !metadata.error ? metadata.data : null;
  const debug = view?.debug;
  const failed = stages.filter((stage) => stage.kind === "simulation" && stage.state === "FAILED");
  const stage = failed.find((item) => item.stage_id === selectedStage)?.stage_id ?? failed[0]?.stage_id;
  const canceled = !!run.cancel_requested_at || run.state === "CANCELED";
  const busy = action.busy || metadata.loading || loadingRun || !view || !!readError;
  const execute: Execute = (work) => {
    if (busy || canceled || !canManage) return;
    setSubmitted(false);
    void action.perform(work, () => { setSubmitted(true); onRefresh(); }, onRefresh);
  };
  const identityError = view && (view.run_id !== run.run_id
    || (view.parent !== null && view.parent.new_revision_id !== run.design_revision_id)
    || view.entries.some((entry) => entry.proposal.design_id !== run.design_id
      || entry.proposal.base_revision_id !== run.design_revision_id));
  const denied = !!readError || (action.error instanceof ApiError && [401, 403, 404].includes(action.error.status));
  return <section className="panel stack" aria-label="Agent repair">
    <header className="row wrap"><h2>Agent Debug &amp; Patch Review</h2>
      <button type="button" disabled={metadata.loading} onClick={() => { setReadError(null); onRefresh(); }}>Refresh repair</button>
      <Link to={`/settings/model?tenant=${encodeURIComponent(scope.tenant)}`}>AI Models</Link></header>
    <p className="muted">Current repair state, separate from the selected Manifest. Agent output is not simulation evidence. The parent verdict and original inputs remain unchanged.</p>
    <CapabilityNotice error={metadata.error} capability="Agent repair" onRetry={onRefresh} />
    {metadata.loading && !metadata.data ? <p role="status">Loading repair metadata…</p> : null}
    {action.error ? <p role="alert">{message(action.error)}</p> : null}
    <CapabilityNotice error={readError} capability="Repair evidence" />
    {identityError ? <p role="alert">Patch metadata does not match this Run's fixed inputs. Actions are unavailable.</p> : null}
    {submitted ? <p role="status">Request accepted. Refreshing authoritative repair state; no verification verdict is implied.</p> : null}
    {view && !identityError && !denied ? <>
      {view.parent ? <p>Derived from <Link to={`${root}/runs/${view.parent.parent_run_id}`}>Parent Run {view.parent.parent_run_id}</Link>
        {" · "}<Link to={`${root}/reports/${view.parent.parent_run_id}`}>Parent report</Link> · Proposal <code>{view.parent.proposal_id}</code></p> : null}
      {canceled ? <p role="status">Repair canceled. Child runs are independent and must be canceled separately.</p> : null}
      {!canManage ? <p>Your role can review evidence but cannot submit repair actions.</p> : null}
      {debug ? <div className="stack"><h3>Debug execution</h3>
        <p>{debug.status} · Stage {debug.stage_id} · Checkpoint {debug.checkpoint.phase} · Calls {debug.calls}/{debug.call_limit}</p>
        <p>Mode: {debug.model.mode} · Model: {debug.model.model} · Provider: {debug.model.provider_id ?? "none"} · Provider revision: {debug.model.provider_revision ?? "none"}</p>
        <p>Model pin: <code>{debug.model.config_digest}</code> · <Link to={`${root}/reports/${run.run_id}?manifest=${debug.manifest_version}`}>Failure Manifest v{debug.manifest_version}</Link></p>
        {debug.reason ? <p>Reason: {debug.reason}</p> : null}{debug.checkpoint.feedback ? <p>{debug.checkpoint.feedback}</p> : null}
        <button type="button" onClick={() => setTrace(!trace)}>{trace ? "Hide debug trace" : "Show debug trace"}</button>
        {trace ? <DebugTrace key={`${debug.status}:${debug.calls}:${debug.checkpoint.phase}`} api={api} id={run.run_id} onReadError={onReadError} /> : null}
        {canManage && ["QUEUED", "RUNNING"].includes(debug.status) ? <button type="button" disabled={busy || canceled}
          onClick={() => execute(() => api.resumeDebug(run.run_id))}>Resume debug</button> : null}
      </div> : <>
        <p>No Debug execution recorded.</p>
        {canManage && run.state === "FAILED" && run.manifest && stage ? <fieldset className="row wrap" disabled={busy || canceled}>
          <legend>Start evidence-based Debug</legend><label>Failed simulation stage <select value={stage} onChange={(event) => setSelectedStage(event.target.value)}>
            {failed.map((item) => <option key={item.stage_id}>{item.stage_id}</option>)}</select></label>
          <button type="button" onClick={() => execute(() => api.startDebug(run.run_id, stage))}>Start debug</button>
          <p>The server checks the frozen Agent-enabled Plan, original XML and budget before accepting.</p>
        </fieldset> : null}
      </>}
      {!view.entries.length ? <p>No patch proposals recorded.</p> : view.entries.map((entry) => <PatchReview
        key={`${entry.proposal.proposal_id}:${entry.proposal.decision_version}:${entry.proposal_checksum}`}
        api={api} ide={ide} entry={entry} root={root} disabled={busy || canceled} canManage={canManage}
        execute={execute} onReadError={onReadError} />)}
      {canManage && run.state === "FAILED" && !canceled ? <fieldset className="row wrap" disabled={busy}>
        <legend>Stop this repair</legend><label><input type="checkbox" checked={cancelConfirm} onChange={(event) => setCancelConfirm(event.target.checked)} /> Cancel repair and pending approvals for this parent only</label>
        <button type="button" disabled={!cancelConfirm} onClick={() => execute(() => api.cancel(run.run_id))}>Cancel repair</button>
      </fieldset> : null}
    </> : null}
  </section>;
}
