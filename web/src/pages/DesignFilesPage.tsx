/**
 * Design Files：草稿文件树、Monaco 编辑、新建/重命名/删除、入口与编译顺序、Revision 只读浏览。
 *
 * 只展示服务端真实支持的能力：所有写入都带前置条件 —— 已有文件用文件级 ETag，
 * 新建文件与整草稿回写用整草稿 ETag；Revision 文件只读（服务端同样拒绝写入）。
 * 入口文件不能直接删除：必须先把另一个文件设为入口，否则服务端返回 422。
 */
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type { IdeDesignClient, IdeSourceDraft, IdeSourceFile } from "../api/ideDesigns";
import { ApiError } from "../api/shared";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { FileTree } from "../components/design/FileTree";
import { RtlEditor } from "../components/design/RtlEditor";
import { triggerDownload } from "../lib/download";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useUnsavedGuard } from "../hooks/useUnsavedGuard";
import { UnsavedChangesDialog } from "../components/UnsavedChangesDialog";
import { rtlRevisionHref } from "../lib/rtlIndex";
import "./DesignFilesPage.css";

export function DesignFilesPage({ ide, root, canManage, designId }: {
  ide: IdeDesignClient;
  root: string;
  canManage: boolean;
  designId: string;
}) {
  const [query] = useSearchParams();
  const linkedRevision = query.get("revision") ?? "";
  const linkedFile = query.get("file") ?? "";
  const [revisionId, setRevisionId] = useState(linkedRevision);
  const [selected, setSelected] = useState(linkedRevision ? linkedFile : "");
  const [probeLine, setProbeLine] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [newPath, setNewPath] = useState("");
  const [newRole, setNewRole] = useState<"source" | "header">("source");
  const [renameTarget, setRenameTarget] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(() => typeof window === "undefined" || window.innerWidth > 900);
  const [createOpen, setCreateOpen] = useState(false);
  const [status, setStatus] = useState("");
  const newPathInput = useRef<HTMLInputElement>(null);

  const draft = useAbortableLoad((signal) => ide.sourceDraft(designId, signal), [ide, designId]);
  const history = useAbortableLoad((signal) => ide.revisions(designId, { limit: 20 }, signal), [ide, designId]);
  const revision = useAbortableLoad(
    (signal) => (revisionId ? ide.revision(designId, revisionId, signal) : Promise.resolve(null)),
    [ide, designId, revisionId],
  );
  const file = useAbortableLoad(
    (signal) => (selected ? ide.file(designId, selected, revisionId || undefined, signal) : Promise.resolve(null)),
    [ide, designId, selected, revisionId],
  );
  const action = useAction();

  // 每次重新读回文件都重置编辑框与破坏性确认：不能让旧正文冒充新版本的内容。
  useLayoutEffect(() => {
    setText(file.data?.body.text ?? "");
    setProbeLine(null);
    setConfirmDelete(false);
    setRenameTarget("");
  }, [file.data]);

  const draftBody: IdeSourceDraft | null = draft.data?.body.draft ?? null;
  const revisionData = revision.data?.revision_id === revisionId ? revision.data : null;
  const files: readonly IdeSourceFile[] = revisionId ? revisionData?.source.files ?? [] : draftBody?.files ?? [];
  const entryFile = revisionId ? revisionData?.source.entry_file ?? null : draftBody?.entry_file ?? null;
  const compileOrder = revisionId ? revisionData?.source.compile_order ?? [] : draftBody?.compile_order ?? [];
  const readOnly = !canManage || revisionId !== "";
  const current = file.data?.body.path === selected && (file.data.body.revision_id ?? "") === revisionId ? file.data : null;
  const linkedLine = Number(query.get("line"));
  const linkedColumn = Number(query.get("column"));
  const linkedTarget = !!current && !!linkedRevision && linkedRevision === revisionId && linkedFile === selected
    && Number.isSafeInteger(linkedLine) && linkedLine > 0;
  const locationMatches = linkedTarget && query.get("checksum") === current?.body.checksum;
  const sourceLength = current?.body.text.split("\n").length ?? 0;
  const selectedLine = probeLine === null && locationMatches ? linkedLine : Number(probeLine);
  const canProbe = !!revisionId && Number.isSafeInteger(selectedLine) && selectedLine > 0 && selectedLine <= sourceLength;
  const probeParams = new URLSearchParams({
    source: selected, line: String(selectedLine),
  });
  if (locationMatches && probeLine === null) {
    for (const step of query.getAll("rtlScope").slice(0, 64)) probeParams.append("rtlScope", step);
    const instance = query.get("rtlInstance");
    if (instance) probeParams.set("rtlInstance", instance);
  }
  const probeUrl = rtlRevisionHref(root, designId, revisionId) + "?" + probeParams;
  const dirty = !!current && text !== current.body.text;
  const selectedIndex = files.findIndex((item) => item.path === selected);
  const isEntry = !!selected && selected === entryFile;
  const stale = action.error instanceof ApiError && (action.error.status === 412 || action.error.status === 409);
  // 换文件与切 Revision 都会用服务端正文覆盖编辑框，与离开本页一样是丢弃动作，共用一个确认。
  const guard = useUnsavedGuard(dirty, (target) => `Opening ${target} discards the unsaved text in this file.`);

  useEffect(() => {
    if (!selected && files.length) setSelected(files.find((item) => item.path === entryFile)?.path ?? files[0]!.path);
  }, [draft.data, revision.data, revisionId]);
  useEffect(() => {
    if (createOpen && inspectorOpen) newPathInput.current?.focus();
  }, [createOpen, inspectorOpen]);

  function reload(note: string) {
    setStatus(note);
    draft.refresh();
    file.refresh();
    if (revisionId) revision.refresh();
  }

  function save() {
    if (!current?.etag) {
      setStatus("The file response carried no ETag, so it cannot be saved safely.");
      return;
    }
    void action.perform(
      () => ide.putFile(designId, selected, { schema: 1, text, role: current.body.role }, current.etag as string),
      (saved) => reload(`Saved ${selected}. The source draft is now v${saved.body.source_version}.`),
    );
  }

  function createFile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const etag = draft.data?.etag;
    const path = newPath.trim();
    if (!etag) {
      setStatus("The draft response carried no ETag, so a new file cannot be created safely.");
      return;
    }
    if (!path) return;
    void action.perform(
      () => ide.putFile(designId, path, { schema: 1, text: `// ${path}\n`, role: newRole }, etag),
      (saved) => {
        setNewPath("");
        setSelected(path);
        reload(`Created ${path}. The source draft is now v${saved.body.source_version}.`);
      },
    );
  }

  function rename(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const etag = current?.etag;
    const target = renameTarget.trim();
    if (!etag || !target) return;
    void action.perform(
      () => ide.renameFile(designId, selected, target, etag),
      (saved) => {
        const from = selected;
        setSelected(target);
        reload(`Renamed ${from} to ${target}. The source draft is now v${saved.body.source_version}.`);
      },
    );
  }

  function remove() {
    const etag = current?.etag;
    if (!etag) return;
    void action.perform(
      () => ide.deleteFile(designId, selected, etag),
      (saved) => {
        const removed = selected;
        setSelected("");
        reload(`Deleted ${removed}. The source draft is now v${saved.body.source_version}.`);
      },
    );
  }

  function updateDraft(next: IdeSourceDraft, note: (version: number) => string) {
    const etag = draft.data?.etag;
    if (!etag) {
      setStatus("The draft response carried no ETag, so the draft cannot be changed safely.");
      return;
    }
    void action.perform(() => ide.saveSourceDraft(designId, next, etag), (saved) => reload(note(saved.body.source_version)));
  }

  function setEntry(path: string) {
    if (!draftBody || path === draftBody.entry_file) return;
    updateDraft({ ...draftBody, entry_file: path },
      (version) => `The entry file is now ${path}. The source draft is now v${version}.`);
  }

  function move(path: string, delta: number) {
    if (!draftBody) return;
    const order = [...draftBody.compile_order];
    const index = order.indexOf(path);
    const target = index + delta;
    if (index < 0 || target < 0 || target >= order.length) return;
    const moved = order[index]!;
    order[index] = order[target]!;
    order[target] = moved;
    updateDraft({ ...draftBody, compile_order: order },
      (version) => `Compile order updated. The source draft is now v${version}.`);
  }

  function exportRevision() {
    if (!revisionId) return;
    void action.perform(() => ide.exportRevision(designId, revisionId), (archive) => {
      triggerDownload(archive.blob, archive.filename);
      setStatus(`Exported ${archive.filename}.`);
    });
  }

  return <DesignShell root={root} designId={designId} current="files"
    eyebrow="Design files" title="Files" compact>
    <div className="files-workbench">
      <div className="files-toolbar">
        <label>Source <select aria-label="Source version" value={revisionId} onChange={(event) => {
          const next = event.target.value;
          guard.request(next ? `Reading revision ${next} discards unsaved edits.` : "Returning to the draft discards unsaved edits.", () => {
            setRevisionId(next); setSelected("");
          });
        }}>
          <option value="">{canManage ? "Working draft" : "Working draft · read only"}</option>
          {revisionId && !history.data?.items.some((item) => item.revision_id === revisionId) ?
            <option value={revisionId}>Revision {revisionData?.seq ?? revisionId.slice(0, 10)} · read only</option> : null}
          {(history.data?.items ?? []).map((item) => <option key={item.revision_id} value={item.revision_id}>Revision {item.seq} · read only</option>)}
        </select></label>
        <span className="files-toolbar-meta">{revisionId ? "Read only" : draft.data ? `Source v${draft.data.body.source_version}` : "—"} · {files.length} files</span>
        <div className="files-toolbar-actions">
          {revisionId ? <button type="button" className="button" onClick={exportRevision} disabled={action.busy}>Export ZIP</button> : null}
          <button type="button" className="button" onClick={() => reload("")} disabled={draft.loading || file.loading || dirty}
            title={dirty ? "Save or discard local edits first" : "Refresh files"}>Refresh</button>
          <button type="button" className="button" aria-pressed={inspectorOpen} onClick={() => setInspectorOpen(!inspectorOpen)}>Inspector</button>
        </div>
      </div>
      <CapabilityNotice error={draft.error} onRetry={draft.refresh} capability="Source draft" />
      <CapabilityNotice error={history.error} onRetry={history.refresh} capability="Revision history" />
      <CapabilityNotice error={revision.error} onRetry={revision.refresh} capability="Revision files" />
      <CapabilityNotice error={file.error} onRetry={file.refresh} capability="File content" />
      <CapabilityNotice error={action.error} capability="File change" />
      {stale ? <p role="alert" className="files-notice">The draft changed. Refresh and retry.</p> : null}
      <UnsavedChangesDialog guard={guard} />
      {status ? <p className="files-notice" role="status">{status}</p> : null}
      <div className={`files-workspace ${inspectorOpen ? "" : "is-inspector-closed"}`}>
        <FileTree files={files} selectedIndex={selectedIndex} canAdd={!readOnly && !action.busy && !dirty}
          onSelect={(index) => {
            const path = files[index]?.path ?? "";
            if (path !== selected) guard.request(`Opening ${path} discards unsaved edits.`, () => setSelected(path));
          }}
          onAdd={() => { setInspectorOpen(true); setCreateOpen(true); }} />
        <div className="files-editor">
          {linkedTarget && !locationMatches ? <p role="status">The indexed source location does not match this file checksum.</p> : null}
          {current ? <RtlEditor file={{ path: current.body.path, role: current.body.role, text }}
            onChange={setText} disabled={readOnly || action.busy}
            targetLine={canProbe ? selectedLine : null}
            targetColumn={canProbe && probeLine === null && locationMatches && Number.isSafeInteger(linkedColumn) && linkedColumn > 0 ? linkedColumn : undefined}
            onSelectLine={revisionId ? (line) => setProbeLine(String(line)) : undefined}
            actions={<div className="files-editor-actions">
              {revisionId ? <div className="row wrap">
                <input type="number" min={1} max={sourceLength} aria-label="RTL source line" placeholder="Line"
                  style={{ width: "6em" }} value={probeLine ?? (locationMatches ? String(linkedLine) : "")}
                  onChange={event => setProbeLine(event.target.value)} />
                {canProbe ? <Link className="button small" to={probeUrl}>Locate in RTL</Link> : null}
              </div> : null}
              {dirty ? <button type="button" className="button" onClick={() => setText(current.body.text)} disabled={action.busy}>Discard</button> : null}
              <button type="button" className="button button-primary" onClick={save} disabled={readOnly || !dirty || action.busy}>Save</button>
            </div>} /> : <div className="files-editor-empty" role="status">
              {file.loading && selected ? "Loading file…" : selected ? "File unavailable" : "Select a file"}
            </div>}
        </div>
        {inspectorOpen ? <aside className="files-inspector" aria-label="File inspector">
          <header><h2>Inspector</h2><button type="button" className="button button-small" onClick={() => setInspectorOpen(false)}>Close</button></header>
          <section>
            <h3>File properties</h3>
            {current ? <dl>
              <dt>Role</dt><dd>{current.body.role}</dd>
              <dt>Size</dt><dd>{current.body.size_bytes.toLocaleString()} B</dd>
              <dt>Entry</dt><dd>{isEntry ? "Yes" : "No"}</dd>
              <dt>Version</dt><dd>{current.body.source_version == null ? "Revision" : `v${current.body.source_version}`}</dd>
            </dl> : <p className="files-muted">No selection</p>}
            {current ? <details><summary>Checksum</summary><code className="files-checksum">{current.body.checksum}</code></details> : null}
          </section>
          <section>
            <h3>Compile order</h3>
            {compileOrder.length ? <ol className="files-order">
              {compileOrder.map((path, index) => <li key={path}>
                <code title={path}>{path}</code>
                <div className="files-order-actions">
                  <button type="button" aria-label={`Move ${path} up`} onClick={() => move(path, -1)} disabled={readOnly || dirty || index === 0 || action.busy}>↑</button>
                  <button type="button" aria-label={`Move ${path} down`} onClick={() => move(path, 1)} disabled={readOnly || dirty || index === compileOrder.length - 1 || action.busy}>↓</button>
                  <button type="button" aria-label={`Set ${path} as entry`} onClick={() => setEntry(path)}
                    disabled={readOnly || dirty || path === entryFile || action.busy}>{path === entryFile ? "Entry" : "Set entry"}</button>
                </div>
              </li>)}
            </ol> : <p className="files-muted">No source files</p>}
          </section>
          {!revisionId && canManage ? <section className="files-management">
            <details open={createOpen} onToggle={(event) => setCreateOpen(event.currentTarget.open)}>
              <summary>New file</summary>
              <form onSubmit={createFile}>
                <label>Path <input ref={newPathInput} value={newPath} maxLength={240} disabled={action.busy || dirty}
                  onChange={(event) => setNewPath(event.target.value)} /></label>
                <label>Role <select value={newRole} disabled={action.busy || dirty}
                  onChange={(event) => setNewRole(event.target.value === "header" ? "header" : "source")}>
                  <option value="source">source</option><option value="header">header</option>
                </select></label>
                <button className="button" disabled={!newPath.trim() || action.busy || dirty}>Create file</button>
              </form>
            </details>
            <details><summary>Rename file</summary>
              <form onSubmit={rename}>
                <label>New path <input value={renameTarget} maxLength={240} disabled={!selected || action.busy || dirty}
                  onChange={(event) => setRenameTarget(event.target.value)} /></label>
                <button className="button" disabled={!selected || !renameTarget.trim() || action.busy || dirty}>Rename file</button>
              </form>
            </details>
            <details><summary>Delete file</summary>
              <label><input type="checkbox" checked={confirmDelete} disabled={!selected || action.busy || dirty || isEntry}
                onChange={(event) => setConfirmDelete(event.target.checked)} /> Confirm deletion</label>
              {isEntry ? <p className="files-muted">Change the entry file first.</p> : null}
              <button className="button" type="button" onClick={remove} disabled={!selected || !confirmDelete || isEntry || action.busy || dirty}>Delete file</button>
            </details>
          </section> : null}
        </aside> : null}
      </div>
      <footer className="files-status"><span>{selected || "No file selected"}</span>
        <span>{readOnly ? "Read only" : dirty ? "Unsaved changes" : "Saved"}</span></footer>
    </div>
  </DesignShell>;
}
