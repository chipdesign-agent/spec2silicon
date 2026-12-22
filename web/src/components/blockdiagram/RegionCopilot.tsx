import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from "react";

import type { IdeDesignClient, IdeRevisionView, IdeSourceFileView, RegionAdvice, RegionBinding } from "../../api/ideDesigns";
import { ApiError } from "../../api/shared";
import type { CanvasRegion } from "./BlockCanvas";

const CodeDiff = lazy(() => import("../CodeDiff"));
const blocked: Record<string, string> = {
  source_not_shared: "Share selected RTL excerpts to request a patch.",
  revision_required: "Commit a Revision before requesting an RTL patch.",
  structure_not_committed: "This structure does not match the current Revision. Review the draft and Revision before retrying.",
  no_edit: "The model returned advice only. No RTL proposal was saved.",
  no_source_binding: "No verified RTL location. Bind lines from the current Revision to request a patch.",
  invalid_edit: "The suggested edit exceeded the selected range or did not pass the patch checks. No proposal was saved.",
};

export interface RegionCopilotProps {
  ide: IdeDesignClient;
  designId: string;
  region: CanvasRegion;
  scopeName: string;
  version: number;
  checksum: string;
  revisionId: string | null;
  canManage: boolean;
  dirty: boolean;
  onCreated: (revision: IdeRevisionView) => void;
}

export function RegionCopilot({ ide, designId, region, scopeName, version, checksum, revisionId, canManage, dirty,
  onCreated }: RegionCopilotProps) {
  const [question, setQuestion] = useState("");
  const [share, setShare] = useState(false);
  const [manual, setManual] = useState(false);
  const [files, setFiles] = useState<IdeRevisionView["source"]["files"]>([]);
  const [path, setPath] = useState("");
  const [file, setFile] = useState<IdeSourceFileView | null>(null);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [advice, setAdvice] = useState<RegionAdvice | null>(null);
  const [error, setError] = useState("");
  const [bindingError, setBindingError] = useState("");
  const [busy, setBusy] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [diffFailed, setDiffFailed] = useState(import.meta.env.MODE === "test");
  const work = useRef<AbortController | null>(null);
  const closing = useRef(false);
  useEffect(() => {
    closing.current = false;
    return () => { closing.current = true; work.current?.abort(); };
  }, []);

  useEffect(() => {
    if (!manual || !share || !revisionId) return;
    const ctrl = new AbortController();
    setBindingError("");
    void ide.revision(designId, revisionId, ctrl.signal).then(value => {
      if (!ctrl.signal.aborted) {
        const sources = value.source.files.filter(f => f.role === "source" && /\.(sv|v)$/i.test(f.path) && f.size_bytes <= 32000);
        setFiles(sources);
        if (!sources.length) setBindingError("No supported RTL source file in this Revision.");
      }
    }).catch(cause => { if (!ctrl.signal.aborted) setBindingError(String(cause)); });
    return () => ctrl.abort();
  }, [manual, share, revisionId, designId, ide]);

  useEffect(() => {
    setFile(null);
    if (!manual || !share || !path || !revisionId) return;
    const ctrl = new AbortController();
    setBindingError("");
    void ide.file(designId, path, revisionId, ctrl.signal).then(({ body }) => {
      if (!ctrl.signal.aborted && body.revision_id === revisionId && body.path === path) setFile(body);
    }).catch(cause => { if (!ctrl.signal.aborted) setBindingError(String(cause)); });
    return () => ctrl.abort();
  }, [manual, share, path, revisionId, designId, ide]);

  function invalidate(): void {
    work.current?.abort();
    setBusy(false);
    setAdvice(null);
    setError("");
  }

  const lines = file ? file.text.split(/\r\n|\r|\n/) : [];
  if (lines.at(-1) === "") lines.pop();
  const firstLine = Number(first), lastLine = Number(last);
  const binding: RegionBinding | null = manual && share && file && file.path === path && Number.isInteger(firstLine)
    && Number.isInteger(lastLine) && firstLine >= 1 && lastLine >= firstLine && lastLine <= lines.length
    ? { path, checksum: file.checksum, first_line: firstLine, last_line: lastLine } : null;
  const overLimit = region.blocks.length > 64 || region.nets.length > 128;
  const canAsk = canManage && !dirty && !overLimit && (region.blocks.length + region.nets.length > 0)
    && question.trim().length >= 3 && !busy && !committing && (!manual || !share || binding !== null);

  async function ask(intent: "analyze" | "change"): Promise<void> {
    if (!canAsk || (intent === "change" && (!revisionId || !share))) return;
    const ctrl = new AbortController();
    work.current?.abort();
    work.current = ctrl;
    setBusy(true);
    setAdvice(null);
    setError("");
    try {
      const { body } = await ide.regionAdvice(designId, {
        scope_id: region.scope, block_ids: region.blocks, net_ids: region.nets,
        structure_version: version, structure_checksum: checksum, base_revision_id: revisionId,
        question: question.trim(), intent, share_source: share, binding,
      }, ctrl.signal);
      if (!ctrl.signal.aborted && !closing.current && body.revision_id === revisionId) setAdvice(body);
    } catch (cause) {
      if (!ctrl.signal.aborted && !closing.current) setError(String(cause));
    } finally {
      if (!ctrl.signal.aborted && !closing.current) setBusy(false);
    }
  }

  const proposal = advice?.proposal;
  async function confirm(): Promise<void> {
    if (!proposal || !canManage || dirty || committing || proposal.base_revision_id !== revisionId) return;
    setCommitting(true);
    setError("");
    try {
      const { body } = await ide.confirmRegion(designId, proposal.proposal_id, proposal.preview_checksum, proposal.proposal_id);
      onCreated(body.revision);
    } catch (cause) {
      if (!closing.current) {
        if (cause instanceof ApiError && [403, 404, 409, 412].includes(cause.status)) setAdvice(null);
        setError(String(cause));
      }
    } finally {
      if (!closing.current) setCommitting(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    void ask(submitter?.value === "change" ? "change" : "analyze");
  }

  return <div className="stack rtl-region-copilot">
    <strong>{scopeName} · {region.blocks.length} blocks · {region.nets.length} selected wires</strong>
    <small>Structure draft v{version} · {revisionId ? `Base Revision ${revisionId}` : "No committed Revision"}</small>
    {dirty ? <p role="status">Save the structure draft before sending this selection.</p> : null}
    {!canManage ? <p role="status">Your role cannot request or confirm RTL changes.</p> : null}
    {overLimit ? <p role="alert">Select at most 64 blocks and 128 wires.</p> : null}
    <form className="stack" data-assistant-composer onSubmit={submit}>
      <label className="stack">Question about this selection
        <textarea rows={3} value={question} maxLength={2000} disabled={committing} onChange={e => {
          invalidate(); setQuestion(e.target.value);
        }} />
      </label>
      <small>Only selected topology and connecting boundary endpoints are sent by default. Reports are never sent.</small>
      <label><input type="checkbox" checked={share} disabled={!revisionId || committing} onChange={e => {
        invalidate(); setShare(e.target.checked);
      }} /> Share selected RTL excerpts from the base Revision</label>
      {share && revisionId ? <div className="stack">
        <label><input type="checkbox" checked={manual} disabled={committing} onChange={e => {
          invalidate(); setManual(e.target.checked);
        }} /> Bind exact RTL lines manually</label>
        {manual ? <>
          <label>Revision source <select value={path} disabled={committing} onChange={e => {
            invalidate(); setFile(null); setPath(e.target.value); setFirst(""); setLast("");
          }}><option value="">Select source…</option>{files.map(item => <option key={item.path}>{item.path}</option>)}</select></label>
          {bindingError ? <p role="alert">{bindingError}</p> : null}
          {file ? <>
            <div className="row wrap">
              <label>First line <input type="number" min={1} max={lines.length} value={first} disabled={committing}
                onChange={e => { invalidate(); setFirst(e.target.value); }} /></label>
              <label>Last line <input type="number" min={1} max={lines.length} value={last} disabled={committing}
                onChange={e => { invalidate(); setLast(e.target.value); }} /></label>
            </div>
            <pre aria-label="Frozen RTL source" style={{ maxHeight: 180, overflow: "auto" }}>{lines.map((line, i) =>
              `${i + 1}  ${line.replace(/[\r\n]+$/, "")}`).join("\n")}</pre>
            {binding ? <small>Only lines {binding.first_line}–{binding.last_line} are shared. This is a user binding, not an inferred mapping.</small> : null}
          </> : null}
        </> : null}
      </div> : null}
      <div className="row wrap">
        <button className="button" type="submit" value="analyze" disabled={!canAsk}>Analyze selection</button>
        <button className="button button-primary" type="submit" value="change" disabled={!canAsk || !revisionId || !share}>Ask for RTL changes</button>
      </div>
    </form>
    {busy ? <p role="status">Reviewing selection…</p> : null}
    {error ? <p role="alert">{error}</p> : null}
    {advice ? <div className="stack">
      {advice.model_state !== "available" ? <p role="status">{advice.model_state === "unavailable"
        ? "AI unavailable. Only saved diagram facts are shown." : "AI returned invalid output. Only saved diagram facts are shown."}</p> : null}
      {advice.summary ? <strong>{advice.summary}</strong> : null}
      {advice.items.map((item, index) => <article key={index}>
        <strong>{item.title}</strong><p>{item.detail}</p><small>{item.evidence.join(" · ")}</small>
      </article>)}
      <details><summary>Saved diagram facts ({advice.facts.length})</summary>
        <ul>{advice.facts.map(fact => <li key={fact.id}><code>{fact.id}</code> · {fact.detail}</li>)}</ul>
      </details>
      {advice.targets.length ? <details><summary>Authorized RTL excerpts ({advice.targets.length})</summary>
        <ul>{advice.targets.map(target => <li key={`${target.path}:${target.first_line}`}>
          {target.path}:{target.first_line}–{target.last_line} · {target.origin}</li>)}</ul>
      </details> : null}
      {advice.change_blocked ? <p role="status">{blocked[advice.change_blocked] ?? "No RTL proposal was saved."}</p> : null}
      <small>{[advice.provenance, advice.mode, "Suggestions only; no tool results"].filter(Boolean).join(" · ")}</small>
    </div> : null}
    {proposal ? <section aria-label="RTL change preview" className="stack">
      <strong>Unverified · {proposal.target.path}:{proposal.target.first_line}–{proposal.target.last_line}</strong>
      <small>{proposal.target.origin} binding · Expires {new Date(proposal.expires_at).toLocaleString()}</small>
      {diffFailed ? <pre style={{ overflow: "auto" }}>{proposal.diff}</pre> : <Suspense fallback={<pre>{proposal.diff}</pre>}>
        <CodeDiff original={proposal.before} modified={proposal.after} onError={() => setDiffFailed(true)} />
      </Suspense>}
      <p>Confirmation creates a new design Revision. No drafts change, and verification is not started.</p>
      <button type="button" className="button button-primary" disabled={!canManage || committing || dirty}
        onClick={() => void confirm()}>{committing ? "Creating Revision…" : "Confirm & create revision"}</button>
    </section> : null}
  </div>;
}
