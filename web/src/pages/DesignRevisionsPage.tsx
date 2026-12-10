/**
 * Design Revisions：版本表、来源与消息、文件/结构/配置 Diff、恢复预览、恢复到 Draft、显式 Commit。
 *
 * 只展示服务端真实支持的能力：历史按 seq 降序稳定 keyset 分页；
 * 恢复只创建新的 Draft 版本（双草稿 CAS + 显式确认），不会创建 Revision；
 * 旧 identity1 版本没有固定结构，页面按 presence 如实标记 legacy_absent。
 */
import { useState, type FormEvent } from "react";

import type {
  IdeDesignClient,
  IdeFieldDelta,
  IdeRevisionDiff,
  IdeRevisionSummary,
  IdeRestorePreview,
  IdeSourceChange,
} from "../api/ideDesigns";
import { ApiError } from "../api/shared";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { HunkLines, RevisionFileDiff } from "../components/design/RevisionFileDiff";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";

function formatDelta(item: IdeFieldDelta): string {
  const before = item.before_exists ? JSON.stringify(item.before) : "absent";
  const after = item.after_exists ? JSON.stringify(item.after) : "absent";
  return `${item.path}: ${before} → ${after}`;
}

function SourceChangeView({ change, ide, designId, diff, labelOf }: {
  change: IdeSourceChange;
  ide: IdeDesignClient;
  designId: string;
  diff: IdeRevisionDiff;
  /** 从已加载的表格里取 seq；取不到就用 id 本身，不猜一个序号上去。 */
  labelOf: (revisionId: string) => string;
}) {
  return <li>
    <code>{change.path}</code>{" · "}{change.change}
    {change.text_changed ? "" : " · metadata only"}
    {change.omitted_reason ? <span role="alert"> · diff omitted ({change.omitted_reason})</span> : null}
    {change.hunks.length ? <HunkLines hunks={change.hunks} /> : null}
    <RevisionFileDiff ide={ide} designId={designId} change={change}
      baseRevisionId={diff.before.revision_id} compareRevisionId={diff.after.revision_id}
      baseLabel={`Base · ${labelOf(diff.before.revision_id)}`}
      compareLabel={`Compare · ${labelOf(diff.after.revision_id)}`} />
  </li>;
}

export function DesignRevisionsPage({ ide, root, canManage, designId }: {
  ide: IdeDesignClient;
  root: string;
  canManage: boolean;
  designId: string;
}) {
  const [more, setMore] = useState<{ items: IdeRevisionSummary[]; cursor: string | null } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [base, setBase] = useState("");
  const [compare, setCompare] = useState("");
  const [restoreTarget, setRestoreTarget] = useState("");
  const [preview, setPreview] = useState<{ body: IdeRestorePreview; etag: string | null } | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [acceptLegacyAbsent, setAcceptLegacyAbsent] = useState(false);
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState("");
  const [diff, setDiff] = useState<IdeRevisionDiff | null>(null);

  const history = useAbortableLoad((signal) => ide.revisions(designId, { limit: 20 }, signal), [ide, designId]);
  const detail = useAbortableLoad(
    (signal) => (selected ? ide.revision(designId, selected, signal) : Promise.resolve(null)),
    [ide, designId, selected],
  );
  const action = useAction();
  const diffAction = useAction();
  const restoreAction = useAction();
  const key = useOperationKey();

  const first = history.data;
  const items = first ? [...first.items, ...(more?.items ?? [])] : [];
  const nextCursor = more ? more.cursor : first?.next_cursor ?? null;

  function loadMore() {
    if (!nextCursor) return;
    void action.perform(() => ide.revisions(designId, { limit: 20, cursor: nextCursor }), (page) => {
      setMore({ items: [...(more?.items ?? []), ...page.items], cursor: page.next_cursor });
    });
  }

  function reload(note: string) {
    key.clear();
    setStatus(note);
    setMore(null);
    setDiff(null);
    setPreview(null);
    setConfirmed(false);
    setAcceptLegacyAbsent(false);
    history.refresh();
    detail.refresh();
  }

  function runDiff(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!base || !compare) return;
    setDiff(null);
    void diffAction.perform(() => ide.revisionDiff(designId, base, compare), setDiff);
  }

  function openPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!restoreTarget) return;
    setPreview(null);
    setConfirmed(false);
    setAcceptLegacyAbsent(false);
    void restoreAction.perform(() => ide.restorePreview(designId, restoreTarget), (result) => {
      setPreview(result);
      setStatus(`Previewed revision ${restoreTarget}. Nothing was written yet.`);
    });
  }

  function applyRestore() {
    if (!preview || !preview.etag) {
      setStatus("The restore preview carried no ETag, so the drafts cannot be replaced safely.");
      return;
    }
    const body = {
      schema: 1 as const,
      source: { version: preview.body.current.source.source_version, checksum: preview.body.current.source.checksum },
      structure: {
        version: preview.body.current.structure.structure_version,
        checksum: preview.body.current.structure.checksum,
      },
      confirmation: confirmed,
      accept_legacy_absent: acceptLegacyAbsent,
    };
    void restoreAction.perform(
      () => ide.restore(designId, preview.body.revision_id, body, preview.etag as string, key.get(JSON.stringify(body))),
      (result) => {
        reload(`Restored the drafts from revision ${result.body.restored_from}. Commit to create a new revision.`);
      },
    );
  }

  function commit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void action.perform(async () => {
      const [source, structure] = await Promise.all([ide.sourceDraft(designId), ide.structureDraft(designId)]);
      const body = {
        schema: 1 as const,
        source: { version: source.body.source_version, checksum: source.body.checksum },
        structure: { version: structure.body.structure_version, checksum: structure.body.checksum },
        message,
      };
      return { body, result: await ide.commit(designId, body, key.get(JSON.stringify(body))) };
    }, ({ result }) => {
      setMessage("");
      reload(result.body.created
        ? `Committed revision ${result.body.revision.seq}.`
        : `Revision ${result.body.revision.seq} already existed for this content; nothing new was created.`);
    });
  }

  const unconfigured = history.error instanceof ApiError && history.error.code === "CONFIGURATION_ERROR";
  const stale = [action.error, restoreAction.error].some(
    (error) => error instanceof ApiError && (error.status === 412 || error.status === 409));

  return <DesignShell root={root} designId={designId} current="revisions"
    eyebrow="Design revisions" title="Revisions"
    description="Immutable history. Restoring only replaces the drafts; a new revision needs an explicit commit."
    actions={<button type="button" className="button" onClick={() => reload("")} disabled={history.loading}>Refresh history</button>}>

    {unconfigured ? <p role="alert" className="inline-error">
      The server has no cursor signing key (CDA_IDE_CURSOR_KEY), so the revision history is refused instead of paging unsigned.
    </p> : <CapabilityNotice error={history.error || action.error} onRetry={history.refresh} capability="Revision history" />}
    <CapabilityNotice error={detail.error} onRetry={detail.refresh} capability="Revision detail" />
    <CapabilityNotice error={diffAction.error} capability="Revision diff" />
    <CapabilityNotice error={restoreAction.error} capability="Draft restore" />
    {stale ? <p role="alert">The drafts changed since they were read. Reload and retry.</p> : null}
    <p role="status">{status}</p>
    {history.loading && !first ? <p role="status">Loading revisions…</p> : null}

    {first ? <>
      <p role="status">{items.length} of {first.count ?? "unknown"} revision(s) loaded.</p>
      {!items.length ? <p>No revision has been committed yet.</p> : <table>
        <thead><tr>
          <th>Seq</th><th>Revision</th><th>Message</th><th>Source</th><th>Created</th><th>Files</th><th>Identity</th><th>Inspect</th>
        </tr></thead>
        <tbody>{items.map((item) => <tr key={item.revision_id}>
          <td>{item.seq}</td>
          <td><code>{item.revision_id}</code></td>
          <td>{item.message || "none"}</td>
          <td>{item.restored_from ? `restored from ${item.restored_from}` : "commit"}</td>
          <td>{item.created_by} · {new Date(item.created_at).toLocaleString()}</td>
          <td>{item.file_count} · {item.total_bytes} bytes</td>
          <td>{item.manifest_identity_required ? "identity2 fixed" : "legacy identity"}</td>
          <td><button type="button" className="button" onClick={() => setSelected(item.revision_id)}>Inspect</button></td>
        </tr>)}</tbody>
      </table>}
      {nextCursor ? <button type="button" className="button" onClick={loadMore} disabled={action.busy}>Load more revisions</button> : null}
    </> : null}

    <section className="panel stack" aria-labelledby="revision-detail">
      <h2 id="revision-detail">Selected revision</h2>
      {!selected ? <p>Choose a revision in the table to inspect its fixed source and structure.</p> : null}
      {detail.loading && selected ? <p role="status">Loading revision…</p> : null}
      {detail.data ? <dl>
        <dt>Sequence</dt><dd>{detail.data.seq}</dd>
        <dt>Revision ID</dt><dd><code>{detail.data.revision_id}</code></dd>
        <dt>Identity schema</dt><dd>{detail.data.identity_schema}</dd>
        <dt>Snapshot hash</dt><dd><code>{detail.data.snapshot_hash}</code></dd>
        <dt>Parent revision</dt><dd>{detail.data.parent_revision_id ?? "none"}</dd>
        <dt>Message</dt><dd>{detail.data.message || "none"}</dd>
        <dt>Top module</dt><dd><code>{detail.data.source.top_module}</code></dd>
        <dt>Entry file</dt><dd>{detail.data.source.entry_file ?? "none"}</dd>
        <dt>Compile order</dt><dd>{detail.data.source.compile_order.join(" → ") || "none"}</dd>
        <dt>Files</dt><dd>{detail.data.source.files.map((file) => file.path).join(", ") || "none"}</dd>
      </dl> : null}
    </section>

    <section className="panel stack" aria-labelledby="revision-diff">
      <h2 id="revision-diff">Compare two revisions</h2>
      <form className="row wrap" onSubmit={runDiff}>
        <label>Base <select value={base} onChange={(event) => setBase(event.target.value)}>
          <option value="">Choose a revision</option>
          {items.map((item) => <option key={item.revision_id} value={item.revision_id}>Revision {item.seq}</option>)}
        </select></label>
        <label>Compare <select value={compare} onChange={(event) => setCompare(event.target.value)}>
          <option value="">Choose a revision</option>
          {items.map((item) => <option key={item.revision_id} value={item.revision_id}>Revision {item.seq}</option>)}
        </select></label>
        <button disabled={!base || !compare || diffAction.busy}>Compare revisions</button>
      </form>
      {diff ? <>
        <p role="status">{diff.identical ? "These two revisions are identical." : "These two revisions differ."}</p>
        <h3>Files</h3>
        {diff.files.length ? <ul className="plain-list">{diff.files.map((change) =>
          <SourceChangeView key={change.path} change={change} ide={ide} designId={designId} diff={diff}
            labelOf={(revisionId) => {
              const row = items.find((item) => item.revision_id === revisionId);
              return row ? `Revision ${row.seq}` : revisionId;
            }} />)}</ul> : <p>No file changed.</p>}
        <h3>Structure</h3>
        <p>{diff.structure.before_presence} → {diff.structure.after_presence}
          {" · "}{diff.structure.semantic_changed ? "semantic changed" : "semantic unchanged"}
          {" · "}{diff.structure.document_changed ? "document changed" : "document unchanged"}</p>
        {diff.structure.blocks.length || diff.structure.nets.length ? <ul className="plain-list">
          {diff.structure.blocks.map((item) => <li key={`block:${item.id}`}>block <code>{item.id}</code> · {item.change}
            <ul>{item.fields.map((field) => <li key={field.path}>{formatDelta(field)}</li>)}</ul></li>)}
          {diff.structure.nets.map((item) => <li key={`net:${item.id}`}>net <code>{item.id}</code> · {item.change}
            <ul>{item.fields.map((field) => <li key={field.path}>{formatDelta(field)}</li>)}</ul></li>)}
        </ul> : <p>No block or net changed.</p>}
        <h3>Configuration</h3>
        {diff.configuration.length ? <ul className="plain-list">
          {diff.configuration.map((item) => <li key={item.path}>{formatDelta(item)}</li>)}
        </ul> : <p>No configuration field changed.</p>}
        <p className="muted">Diff checksum <code>{diff.checksum}</code></p>
      </> : null}
    </section>

    <section className="panel stack" aria-labelledby="revision-restore">
      <h2 id="revision-restore">Restore the drafts from a revision</h2>
      {!canManage ? <p role="status">Your role can read revisions but cannot change the drafts.</p> : null}
      <p className="muted">Restoring creates new source and structure draft versions. It never creates a revision.</p>
      <form className="row wrap" onSubmit={openPreview}>
        <label>Revision <select value={restoreTarget} onChange={(event) => setRestoreTarget(event.target.value)}
          disabled={!canManage}>
          <option value="">Choose a revision</option>
          {items.map((item) => <option key={item.revision_id} value={item.revision_id}>Revision {item.seq}</option>)}
        </select></label>
        <button disabled={!canManage || !restoreTarget || restoreAction.busy}>Preview restore</button>
      </form>
      {preview ? <>
        <p>Target revision <code>{preview.body.revision_id}</code> will replace the current drafts:</p>
        <ul className="plain-list">
          <li>Source draft v{preview.body.current.source.source_version} → {preview.body.target_source.files.length} file(s)</li>
          <li>Structure draft v{preview.body.current.structure.structure_version} → target structure</li>
        </ul>
        <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
          Replace the current source and structure drafts</label>
        {preview.body.requires_legacy_absent_confirmation ? <label>
          <input type="checkbox" checked={acceptLegacyAbsent}
            onChange={(event) => setAcceptLegacyAbsent(event.target.checked)} />
          This revision has no fixed structure; clear the current structure instead of keeping it
        </label> : null}
        <button type="button" className="button button-primary" onClick={applyRestore}
          disabled={!canManage || !confirmed || restoreAction.busy
            || (preview.body.requires_legacy_absent_confirmation && !acceptLegacyAbsent)}>
          Restore the drafts
        </button>
      </> : null}
    </section>

    <section className="panel stack" aria-labelledby="revision-commit">
      <h2 id="revision-commit">Commit the current drafts</h2>
      <form className="stack" onSubmit={commit}>
        <label>Revision message <input value={message} maxLength={500} disabled={!canManage || action.busy}
          onChange={(event) => setMessage(event.target.value)} /></label>
        <button disabled={!canManage || action.busy}>Commit the current drafts as a revision</button>
      </form>
    </section>
  </DesignShell>;
}
