/**
 * Design Files：草稿文件树、Monaco 编辑、新建/重命名/删除、入口与编译顺序、Revision 只读浏览。
 *
 * 只展示服务端真实支持的能力：所有写入都带前置条件 —— 已有文件用文件级 ETag，
 * 新建文件与整草稿回写用整草稿 ETag；Revision 文件只读（服务端同样拒绝写入）。
 * 入口文件不能直接删除：必须先把另一个文件设为入口，否则服务端返回 422。
 */
import { useEffect, useRef, useState, type FormEvent } from "react";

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

export function DesignFilesPage({ ide, root, canManage, designId }: {
  ide: IdeDesignClient;
  root: string;
  canManage: boolean;
  designId: string;
}) {
  const [revisionId, setRevisionId] = useState("");
  const [selected, setSelected] = useState("");
  const [text, setText] = useState("");
  const [newPath, setNewPath] = useState("");
  const [newRole, setNewRole] = useState<"source" | "header">("source");
  const [renameTarget, setRenameTarget] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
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
  useEffect(() => {
    setText(file.data?.body.text ?? "");
    setConfirmDelete(false);
    setRenameTarget("");
  }, [file.data]);

  const draftBody: IdeSourceDraft | null = draft.data?.body.draft ?? null;
  const files: readonly IdeSourceFile[] = revisionId ? revision.data?.source.files ?? [] : draftBody?.files ?? [];
  const entryFile = revisionId ? revision.data?.source.entry_file ?? null : draftBody?.entry_file ?? null;
  const compileOrder = revisionId ? revision.data?.source.compile_order ?? [] : draftBody?.compile_order ?? [];
  const readOnly = !canManage || revisionId !== "";
  const current = file.data;
  const dirty = !!current && text !== current.body.text;
  const selectedIndex = files.findIndex((item) => item.path === selected);
  const isEntry = !!selected && selected === entryFile;
  const stale = action.error instanceof ApiError && (action.error.status === 412 || action.error.status === 409);
  // 换文件与切 Revision 都会用服务端正文覆盖编辑框，与离开本页一样是丢弃动作，共用一个确认。
  const guard = useUnsavedGuard(dirty, (target) => `Opening ${target} discards the unsaved text in this file.`);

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
    eyebrow="Design files" title="Files"
    description="Draft files are editable and versioned by the source draft. Revision files are read-only."
    context={<>source draft {draft.data ? `v${draft.data.body.source_version}` : "not loaded"} ·
      {" "}entry file {entryFile ? <code>{entryFile}</code> : "not set"} ·
      {" "}{files.length} file(s){revisionId ? <> · reading revision <code>{revisionId}</code></> : null}</>}
    actions={<button type="button" className="button" onClick={() => reload("")} disabled={draft.loading || file.loading}>Refresh files</button>}>

    <CapabilityNotice error={draft.error} onRetry={draft.refresh} capability="Source draft" />
    <CapabilityNotice error={history.error} onRetry={history.refresh} capability="Revision history" />
    <CapabilityNotice error={revision.error} onRetry={revision.refresh} capability="Revision files" />
    <CapabilityNotice error={file.error} onRetry={file.refresh} capability="File content" />
    <CapabilityNotice error={action.error} capability="File change" />
    {stale ? <p role="alert">The draft changed since it was read. Refresh the files and retry.</p> : null}
    <UnsavedChangesDialog guard={guard} />
    <p role="status">{status}</p>
    {draft.loading && !draft.data ? <p role="status">Loading the source draft…</p> : null}

    <section className="panel stack" aria-labelledby="files-scope">
      <h2 id="files-scope">Browse</h2>
      <label>Source <select value={revisionId} onChange={(event) => {
        const next = event.target.value;
        guard.request(next
          ? `Reading revision ${next} discards the unsaved text in this file.`
          : "Returning to the source draft discards the unsaved text in this file.", () => {
          setRevisionId(next);
          setSelected("");
        });
      }}>
        <option value="">Source draft (editable)</option>
        {(history.data?.items ?? []).map((item) => (
          <option key={item.revision_id} value={item.revision_id}>Revision {item.seq} · read-only</option>
        ))}
      </select></label>
      {revisionId ? <>
        <p role="status">Revision files are fixed. Every write entry stays disabled here.</p>
        <button type="button" className="button" onClick={exportRevision} disabled={action.busy}>Export this revision as ZIP</button>
      </> : null}
      {!canManage ? <p role="status">Your role can read files but cannot change them.</p> : null}
    </section>

    <div className="design-workbench">
      <FileTree files={files} selectedIndex={selectedIndex}
        onSelect={(index) => {
          const path = files[index]?.path ?? "";
          guard.request(`Selecting ${path} reloads the editor and discards the unsaved text.`, () => setSelected(path));
        }}
        onAdd={() => newPathInput.current?.focus()} disabled={file.loading} />
      <div className="design-center stack">
        {current ? <>
          <RtlEditor file={{ path: current.body.path, role: current.body.role, text }}
            onChange={setText} disabled={readOnly || action.busy} />
          <div className="row wrap">
            <button type="button" className="button button-primary" onClick={save}
              disabled={readOnly || !dirty || action.busy}>Save file</button>
            <span className="muted">{dirty ? "Unsaved local edits" : "Saved"}</span>
          </div>
        </> : <p>{selected ? "Loading the file…" : "Select a file to edit it."}</p>}
      </div>
      <section className="panel stack" aria-labelledby="files-inspector">
        <h2 id="files-inspector">File facts</h2>
        {current ? <dl>
          <dt>Path</dt><dd><code>{current.body.path}</code></dd>
          <dt>Role</dt><dd>{current.body.role}</dd>
          <dt>Size</dt><dd>{current.body.size_bytes} bytes</dd>
          <dt>Checksum</dt><dd><code>{current.body.checksum}</code></dd>
          <dt>Source draft</dt><dd>{current.body.source_version === null ? "not part of the current draft" : `v${current.body.source_version}`}</dd>
          <dt>Revision</dt><dd>{current.body.revision_id ?? "none"}</dd>
        </dl> : <p>No file is selected.</p>}
        <h3>Entry and compile order</h3>
        <p>Entry file: <code>{entryFile ?? "none"}</code></p>
        {compileOrder.length ? <ol className="plain-list">
          {compileOrder.map((path, index) => <li key={path}>
            <code>{path}</code>
            <button type="button" className="button button-small" onClick={() => move(path, -1)}
              disabled={readOnly || index === 0 || action.busy}>Move up</button>
            <button type="button" className="button button-small" onClick={() => move(path, 1)}
              disabled={readOnly || index === compileOrder.length - 1 || action.busy}>Move down</button>
            <button type="button" className="button button-small" onClick={() => setEntry(path)}
              disabled={readOnly || path === entryFile || action.busy}>Set as entry</button>
          </li>)}
        </ol> : <p>No source file is in the compile order.</p>}
      </section>
    </div>

    {revisionId ? null : <section className="panel stack" aria-labelledby="files-manage">
      <h2 id="files-manage">Manage draft files</h2>
      <form className="row wrap" onSubmit={createFile}>
        <label>New file path <input ref={newPathInput} value={newPath} maxLength={240} disabled={readOnly || action.busy}
          onChange={(event) => setNewPath(event.target.value)} /></label>
        <label>New file role <select value={newRole} disabled={readOnly || action.busy}
          onChange={(event) => setNewRole(event.target.value === "header" ? "header" : "source")}>
          <option value="source">source</option>
          <option value="header">header</option>
        </select></label>
        <button disabled={readOnly || !newPath.trim() || action.busy}>Create file</button>
      </form>
      <form className="row wrap" onSubmit={rename}>
        <label>Rename to <input value={renameTarget} maxLength={240} disabled={readOnly || !selected || action.busy}
          onChange={(event) => setRenameTarget(event.target.value)} /></label>
        <button disabled={readOnly || !selected || !renameTarget.trim() || action.busy}>Rename file</button>
      </form>
      <label><input type="checkbox" checked={confirmDelete} disabled={readOnly || !selected || action.busy}
        onChange={(event) => setConfirmDelete(event.target.checked)} /> Delete the selected file from the draft</label>
      {isEntry ? <p role="alert">This is the entry file. Set another file as the entry before deleting it.</p> : null}
      <button type="button" className="button" onClick={remove}
        disabled={readOnly || !selected || !confirmDelete || isEntry || action.busy}>Delete file</button>
    </section>}
  </DesignShell>;
}
