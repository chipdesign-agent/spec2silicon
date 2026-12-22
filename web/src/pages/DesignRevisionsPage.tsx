/**
 * Design Revisions：版本表、来源与消息、文件/结构/配置 Diff、恢复预览、恢复到 Draft、显式 Commit。
 *
 * 只展示服务端真实支持的能力：历史按 seq 降序稳定 keyset 分页；
 * 恢复只创建新的 Draft 版本（双草稿 CAS + 显式确认），不会创建 Revision；
 * 旧 identity1 版本没有固定结构，页面按 presence 如实标记 legacy_absent。
 */
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";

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
import { triggerDownload } from "../lib/download";
import "./DesignRevisionsPage.css";

/** Parent links define the tree. Restore origin remains a separate reference. */
function revisionTree(items: IdeRevisionSummary[], collapsed: Set<string>) {
  const byId = new Map(items.map((item) => [item.revision_id, item]));
  const children = new Map<string, IdeRevisionSummary[]>();
  const roots: IdeRevisionSummary[] = [];
  for (const item of byId.values()) {
    if (!item.parent_revision_id || !byId.has(item.parent_revision_id)) roots.push(item);
    else children.set(item.parent_revision_id, [...(children.get(item.parent_revision_id) ?? []), item]);
  }
  const rows: { item: IdeRevisionSummary; depth: number; hasChildren: boolean }[] = [];
  const visited = new Set<string>();
  function visit(item: IdeRevisionSummary, depth: number) {
    if (visited.has(item.revision_id)) return;
    visited.add(item.revision_id);
    const next = children.get(item.revision_id) ?? [];
    rows.push({ item, depth, hasChildren: next.length > 0 });
    if (!collapsed.has(item.revision_id)) next.sort((a, b) => b.seq - a.seq).forEach((child) => visit(child, depth + 1));
  }
  roots.sort((a, b) => b.seq - a.seq).forEach((item) => visit(item, 0));
  return rows;
}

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
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const treeRef = useRef<HTMLDivElement>(null);
  const [base, setBase] = useState("");
  const [compare, setCompare] = useState("");
  const [compareOpen, setCompareOpen] = useState(false);
  const [restoreOpen, setRestoreOpen] = useState(false);
  const [commitOpen, setCommitOpen] = useState(false);
  const [preview, setPreview] = useState<{ body: IdeRestorePreview; etag: string | null } | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [acceptLegacyAbsent, setAcceptLegacyAbsent] = useState(false);
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState("");
  const [diff, setDiff] = useState<IdeRevisionDiff | null>(null);

  const history = useAbortableLoad((signal) => ide.revisions(designId, { limit: 20 }, signal), [ide, designId]);
  const [query] = useSearchParams();
  const requested = query.get("revision");
  const linked = requested && /^[0-9a-f]{32}$/.test(requested) ? requested : null;
  const activeId = selected ?? linked ?? history.data?.items[0]?.revision_id ?? null;
  const detail = useAbortableLoad(
    (signal) => (activeId ? ide.revision(designId, activeId, signal) : Promise.resolve(null)),
    [ide, designId, activeId],
  );
  const action = useAction();
  const diffAction = useAction();
  const restoreAction = useAction();
  const key = useOperationKey();

  const first = history.data;
  const items = useMemo(() => first ? [...new Map([...first.items, ...(more?.items ?? [])].map((item) => [item.revision_id, item])).values()] : [], [first, more]);
  const rows = useMemo(() => revisionTree(items, collapsed), [items, collapsed]);
  const selectedRow = items.find((item) => item.revision_id === activeId);
  const selectedDetail = detail.data?.revision_id === activeId ? detail.data : null;
  useEffect(() => {
    const tree = treeRef.current;
    const row = tree?.querySelector<HTMLElement>('[aria-current="true"]');
    if (tree && row && (row.offsetTop < tree.scrollTop || row.offsetTop + row.offsetHeight > tree.scrollTop + tree.clientHeight)) {
      tree.scrollTop = row.offsetTop;
    }
  }, [activeId, rows]);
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
    setSelected(null);
    setCollapsed(new Set());
    setDiff(null);
    setPreview(null);
    setConfirmed(false);
    setAcceptLegacyAbsent(false);
    setCommitOpen(false);
    setRestoreOpen(false);
    setCompareOpen(false);
    history.refresh();
    detail.refresh();
  }

  function selectRevision(id: string) {
    if (restoreAction.busy) return;
    setSelected(id);
    setPreview(null);
    setConfirmed(false);
    setAcceptLegacyAbsent(false);
    setRestoreOpen(false);
  }

  function startCompare() {
    setBase(selectedRow?.parent_revision_id ?? "");
    setCompare(activeId ?? "");
    setDiff(null);
    setCompareOpen(true);
  }

  function exportSelected() {
    if (!activeId) return;
    void action.perform(() => ide.exportRevision(designId, activeId), (file) => {
      triggerDownload(file.blob, file.filename);
      setStatus(`Exported ${file.filename}.`);
    });
  }

  function runDiff(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!base || !compare) return;
    setDiff(null);
    void diffAction.perform(() => ide.revisionDiff(designId, base, compare), setDiff);
  }

  function openPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeId) return;
    setPreview(null);
    setConfirmed(false);
    setAcceptLegacyAbsent(false);
    void restoreAction.perform(() => ide.restorePreview(designId, activeId), (result) => {
      setPreview(result);
      setStatus("");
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
    eyebrow="Design" title="Revisions" compact
    actions={<div className="revision-actions">
      <button type="button" className="button" onClick={() => reload("")} disabled={history.loading}>Refresh</button>
      {canManage ? <button type="button" className="button button-primary" onClick={() => setCommitOpen(!commitOpen)}>
        {commitOpen ? "Cancel" : "Commit draft"}</button> : null}
    </div>}>
    <div className="revision-workbench">
      {unconfigured ? <p role="alert" className="inline-error">Revision history requires the server cursor signing key (CDA_IDE_CURSOR_KEY).</p>
        : <CapabilityNotice error={history.error} onRetry={history.refresh} capability="Revision history" />}
      <CapabilityNotice error={action.error} capability="Revision action" />
      <CapabilityNotice error={detail.error} onRetry={detail.refresh} capability="Revision detail" />
      <CapabilityNotice error={diffAction.error} capability="Revision diff" />
      <CapabilityNotice error={restoreAction.error} capability="Draft restore" />
      {stale ? <p role="alert" className="inline-error">The drafts changed. Refresh before retrying.</p> : null}
      {status ? <p role="status" className="revision-notice">{status}</p> : null}
      {commitOpen ? <section className="revision-panel">
        <h2>Commit current drafts</h2>
        <form className="revision-form" onSubmit={commit}>
          <label>Message <input value={message} maxLength={500} onChange={(event) => setMessage(event.target.value)} /></label>
          <button className="button button-primary" disabled={!canManage || action.busy}>Commit revision</button>
        </form>
      </section> : null}
      {history.loading && !first ? <p role="status">Loading revisions…</p> : null}
      {first ? <div className="revision-workspace">
        <section className="revision-explorer" aria-label="Revision tree">
          <header><h2>History</h2><span>{items.length}{first.count == null ? "" : ` / ${first.count}`}</span></header>
          <div className="revision-tree" ref={treeRef}>
            {!rows.length ? <p className="revision-muted">No revisions</p> : null}
            {rows.map(({ item, depth, hasChildren }) => <div className="revision-tree-row" key={item.revision_id}
              style={{ paddingInlineStart: `${Math.min(depth, 5) * 12 + 4}px` }}>
              {hasChildren ? <button type="button" className="revision-expand" aria-label={`Toggle revision ${item.seq} branch`}
                aria-expanded={!collapsed.has(item.revision_id)} onClick={() => setCollapsed((previous) => {
                  const next = new Set(previous);
                  if (next.has(item.revision_id)) next.delete(item.revision_id); else next.add(item.revision_id);
                  return next;
                })}>{collapsed.has(item.revision_id) ? "▸" : "▾"}</button> : <span className="revision-leaf" aria-hidden="true">·</span>}
              <button type="button" className="revision-tree-select" aria-current={activeId === item.revision_id ? "true" : undefined}
                disabled={restoreAction.busy} onClick={() => selectRevision(item.revision_id)}>
                <strong>r{item.seq}</strong><span>{item.message || "—"}</span>
              </button>
            </div>)}
          </div>
          {nextCursor ? <button type="button" className="button revision-load" onClick={loadMore} disabled={action.busy}>Load earlier revisions</button> : null}
        </section>
        <section className="revision-inspector" aria-labelledby="revision-detail">
          <header><h2 id="revision-detail">{selectedRow ? `Revision r${selectedRow.seq}` : "Revision details"}</h2>
            {activeId ? <div className="revision-actions">
              <button type="button" className="button" onClick={startCompare} disabled={!selectedRow?.parent_revision_id}>Compare parent</button>
              <button type="button" className="button" onClick={() => setCompareOpen(!compareOpen)}>Compare</button>
              <button type="button" className="button" onClick={exportSelected} disabled={action.busy}>Export</button>
              {canManage ? <button type="button" className="button" onClick={() => {
                setRestoreOpen(!restoreOpen); setPreview(null); setConfirmed(false); setAcceptLegacyAbsent(false);
              }}>Restore</button> : null}
            </div> : null}
          </header>
          {detail.loading && !selectedDetail ? <p role="status">Loading revision…</p> : null}
          {selectedDetail ? <>
            <dl className="revision-fields">
              <dt>Message</dt><dd>{selectedDetail.message || "—"}</dd>
              <dt>Created</dt><dd>{new Date(selectedDetail.created_at).toLocaleString()}</dd>
              <dt>Author</dt><dd>{selectedDetail.created_by}</dd>
              <dt>Top module</dt><dd><code>{selectedDetail.source.top_module}</code></dd>
              <dt>Entry file</dt><dd><code>{selectedDetail.source.entry_file || "—"}</code></dd>
              <dt>Parent</dt><dd>{selectedDetail.parent_revision_id ? (() => {
                const parent = items.find((item) => item.revision_id === selectedDetail.parent_revision_id);
                return parent ? <button type="button" className="revision-link" onClick={() => selectRevision(parent.revision_id)}>r{parent.seq}</button>
                  : <code>{selectedDetail.parent_revision_id}</code>;
              })() : "—"}</dd>
              {selectedRow?.restored_from ? <><dt>Restored from</dt><dd><code>{selectedRow.restored_from}</code></dd></> : null}
            </dl>
            <details className="revision-details"><summary>Source files ({selectedDetail.source.files.length})</summary>
              <ul className="revision-files">{selectedDetail.source.files.map((file) => <li key={file.path}>
                <code>{file.path}</code><span>{file.role}</span></li>)}</ul>
            </details>
            <details className="revision-details"><summary>Identity</summary>
              <dl className="revision-fields"><dt>Revision ID</dt><dd><code>{selectedDetail.revision_id}</code></dd>
                <dt>Snapshot hash</dt><dd><code>{selectedDetail.snapshot_hash}</code></dd>
                <dt>Identity schema</dt><dd>{selectedDetail.identity_schema}</dd></dl>
            </details>
          </> : null}
          {restoreOpen && activeId && canManage ? <section className="revision-inline-panel">
            <h3>Restore to drafts</h3>
            <form className="revision-form" onSubmit={openPreview}>
              <span>{selectedRow ? `r${selectedRow.seq}` : activeId}</span>
              <button className="button" disabled={restoreAction.busy}>Preview restore</button>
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
          </section> : null}
        </section>
      </div> : null}
      {compareOpen ? <section className="revision-panel" aria-labelledby="revision-diff">
        <header><h2 id="revision-diff">Compare revisions</h2>
          <button type="button" className="button" onClick={() => setCompareOpen(false)}>Close</button></header>
        <form className="revision-form" onSubmit={runDiff}>
          <label>Base <select value={base} onChange={(event) => { setBase(event.target.value); setDiff(null); }}>
            <option value="">Select revision</option>
            {base && !items.some((item) => item.revision_id === base) ? <option value={base}>{base}</option> : null}
            {items.map((item) => <option key={item.revision_id} value={item.revision_id}>r{item.seq}</option>)}
          </select></label>
          <label>Compare <select value={compare} onChange={(event) => { setCompare(event.target.value); setDiff(null); }}>
            <option value="">Select revision</option>
            {items.map((item) => <option key={item.revision_id} value={item.revision_id}>r{item.seq}</option>)}
          </select></label>
          <button className="button button-primary" disabled={!base || !compare || diffAction.busy}>Compare revisions</button>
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
      </section> : null}
    </div>
  </DesignShell>;
}
