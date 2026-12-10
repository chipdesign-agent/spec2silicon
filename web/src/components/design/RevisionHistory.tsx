/** Revision 历史、输入 Diff 与显式恢复；恢复动作由父组件按 CAS 与幂等键执行。 */
import type { RevisionSummary } from "../../api/workspace";

export interface RevisionHistoryProps {
  items: readonly RevisionSummary[];
  nextBeforeSeq: number | null;
  loading: boolean;
  canManage: boolean;
  dirty: boolean;
  conflict: boolean;
  busy: boolean;
  compareBusy: boolean;
  cursor: number | null;
  left: string;
  right: string;
  diff: unknown;
  restore: string;
  confirmed: boolean;
  onLatest: () => void;
  onOlder: () => void;
  onLeft: (value: string) => void;
  onRight: (value: string) => void;
  onCompare: () => void;
  onRestoreInput: (value: string) => void;
  onRestoreCommit: (value: string) => void;
  onConfirmed: (value: boolean) => void;
}

export function RevisionHistory(props: RevisionHistoryProps) {
  return (
    <section className="panel stack revision-history" aria-labelledby="revision-history-heading">
      <h2 id="revision-history-heading">Revision history</h2>
      {props.loading && !props.items.length ? <p role="status">Loading revisions…</p> : null}
      {!props.items.length && !props.loading ? <p className="muted">No committed revisions yet.</p> : null}
      <ol className="revision-list">
        {props.items.map((item) => (
          <li key={item.design_revision_id}>
            <div className="row wrap">
              <strong>Revision {item.seq}</strong>
              <code>{item.design_revision_id}</code>
              {item.restored_from ? <span className="badge badge-muted">restored from {item.restored_from}</span> : null}
            </div>
            <p>{item.message || "No message"}</p>
            <code>{item.snapshot_hash}</code>
          </li>
        ))}
      </ol>
      <div className="row wrap">
        {props.cursor !== null ? <button type="button" className="button" onClick={props.onLatest}>Latest revisions</button> : null}
        {props.nextBeforeSeq !== null ? <button type="button" className="button" onClick={props.onOlder}>Older revisions</button> : null}
      </div>
      <div className="revision-tools">
        <label>Base revision ID <input value={props.left} onChange={(event) => props.onLeft(event.target.value)} /></label>
        <label>Compare revision ID <input value={props.right} onChange={(event) => props.onRight(event.target.value)} /></label>
        <button type="button" className="button" disabled={!props.left || !props.right || props.compareBusy} onClick={props.onCompare}>Compare revision inputs</button>
      </div>
      {props.diff !== null ? <pre aria-label="Revision input diff">{JSON.stringify(props.diff, null, 2)}</pre> : null}
      <fieldset className="stack" disabled={!props.canManage || props.busy}>
        <legend>Restore as a new revision</legend>
        <label>Restore revision ID <input value={props.restore} onChange={(event) => props.onRestoreInput(event.target.value)} /></label>
        <label><input type="checkbox" checked={props.confirmed} onChange={(event) => props.onConfirmed(event.target.checked)} /> Replace the server draft and create a new revision</label>
        <button type="button" className="button button-danger" disabled={!props.restore || !props.confirmed || props.dirty || props.conflict || props.busy} onClick={() => props.onRestoreCommit(props.restore)}>Restore and commit</button>
      </fieldset>
    </section>
  );
}
