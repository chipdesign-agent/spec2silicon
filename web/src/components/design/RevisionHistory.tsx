import type { RevisionSummary } from "../../api/workspace";

export interface RevisionHistoryProps {
  items: readonly RevisionSummary[]; nextBeforeSeq: number | null; loading: boolean; canManage: boolean;
  dirty: boolean; conflict: boolean; busy: boolean; compareBusy: boolean; cursor: number | null;
  left: string; right: string; diff: unknown; restore: string; confirmed: boolean;
  onLatest: () => void; onOlder: () => void; onLeft: (value: string) => void; onRight: (value: string) => void;
  onCompare: () => void; onRestoreInput: (value: string) => void; onRestoreCommit: (value: string) => void;
  onConfirmed: (value: boolean) => void;
}

export function RevisionHistory(props: RevisionHistoryProps) {
  const headId = props.items[0]?.design_revision_id;
  return <section className="panel stack revision-history" aria-labelledby="revision-history-heading">
    <header className="revision-header"><h2 id="revision-history-heading">Revisions</h2><span>{props.items.length} loaded</span></header>
    {props.loading && !props.items.length ? <p role="status">Loading revisions…</p> : null}
    {!props.items.length && !props.loading ? <p className="muted">No committed revisions yet.</p> : null}
    <ol className="revision-list">
      {props.items.map((item) => <li key={item.design_revision_id} className={`revision-row${item.design_revision_id === headId ? " is-head" : ""}`}>
        <strong className="revision-seq">r{item.seq}</strong>
        <span className="revision-message">{item.message || "Revision committed"}</span>
        {item.design_revision_id === headId ? <span className="revision-head-badge">HEAD</span> : null}
        <span className="revision-top">{item.top_module}</span>
        <code className="revision-short-id" title={item.design_revision_id}>{item.design_revision_id.slice(0, 8)}</code>
        <details className="revision-row-details"><summary>Details</summary><dl>
          <dt>Revision ID</dt><dd><code>{item.design_revision_id}</code></dd>
          <dt>Snapshot</dt><dd><code>{item.snapshot_hash}</code></dd>
          {item.restored_from ? <><dt>Restored from</dt><dd><code>{item.restored_from}</code></dd></> : null}
        </dl></details>
      </li>)}
    </ol>
    <footer className="revision-pagination">
      {props.cursor !== null ? <button type="button" className="button" onClick={props.onLatest}>Latest</button> : null}
      {props.nextBeforeSeq !== null ? <button type="button" className="button" onClick={props.onOlder}>Older</button> : null}
    </footer>
    <details className="revision-operation"><summary>Compare revisions</summary>
      <div className="revision-tools">
        <label>Base <input value={props.left} onChange={(event) => props.onLeft(event.target.value)} /></label>
        <label>Compare to <input value={props.right} onChange={(event) => props.onRight(event.target.value)} /></label>
        <button type="button" className="button" disabled={!props.left || !props.right || props.compareBusy} onClick={props.onCompare}>Compare</button>
      </div>
      {props.diff !== null ? <pre aria-label="Revision input diff">{JSON.stringify(props.diff, null, 2)}</pre> : null}
    </details>
    <details className="revision-operation"><summary>Restore revision</summary>
      <fieldset className="revision-restore" disabled={!props.canManage || props.busy}>
        <label>Source revision ID <input value={props.restore} onChange={(event) => props.onRestoreInput(event.target.value)} /></label>
        <label><input type="checkbox" checked={props.confirmed} onChange={(event) => props.onConfirmed(event.target.checked)} /> Replace draft and create a new revision</label>
        <button type="button" className="button" disabled={!props.restore || !props.confirmed || props.dirty || props.conflict || props.busy} onClick={() => props.onRestoreCommit(props.restore)}>Restore</button>
      </fieldset>
    </details>
  </section>;
}
