/**
 * ZIP 导入：预检 → 用户确认 → 应用。
 *
 * 预检只解析归档并登记会话，不写草稿；应用时 If-Match 绑定「刚读到的源码草稿」，
 * 因此每次应用前都重新读一次草稿，拿到 version/checksum/ETag 后再提交。
 */
import { useState } from "react";

import type { IdeDesignClient, IdeImportApply, IdeImportPreview } from "../../api/ideDesigns";
import { ApiError } from "../../api/shared";
import { CapabilityNotice } from "../CapabilityNotice";
import { useAction } from "../../hooks/useAction";
import { useOperationKey } from "../../hooks/useOperationKey";

export function ZipImportPanel({ ide, designId, disabled, onApplied }: {
  ide: IdeDesignClient;
  designId: string;
  disabled: boolean;
  onApplied: (applied: IdeImportApply) => void;
}) {
  const action = useAction();
  const key = useOperationKey();
  const [preview, setPreview] = useState<IdeImportPreview | null>(null);
  const [entryFile, setEntryFile] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [status, setStatus] = useState("");

  function inspect(file: File) {
    setPreview(null);
    setOverwrite(false);
    setStatus("");
    void action.perform(() => ide.importPreview(designId, file), (result) => {
      setPreview(result.body);
      setEntryFile(result.body.entry_suggestion ?? "");
      setStatus(`Previewed ${result.body.files.length} file(s) from ${file.name}. Nothing was written yet.`);
    });
  }

  function apply() {
    if (!preview) return;
    const signature = JSON.stringify([designId, preview.import_id, entryFile, overwrite]);
    void action.perform(async () => {
      // 前置条件必须与 If-Match 同源：重新读草稿，不复用预览时的旧版本。
      const draft = await ide.sourceDraft(designId);
      if (!draft.etag) throw new Error("The source draft response carried no ETag; the import cannot be applied safely.");
      const applied = await ide.importApply(designId, preview.import_id, {
        schema: 1,
        source: { version: draft.body.source_version, checksum: draft.body.checksum },
        entry_file: entryFile === "" ? null : entryFile,
        overwrite,
      }, draft.etag, key.get(signature));
      return applied.body;
    }, (applied) => {
      key.clear();
      setPreview(null);
      setStatus(`Applied ${applied.applied.length} file(s). Source draft is now v${applied.source_version}.`);
      onApplied(applied);
    });
  }

  const conflict = preview !== null && preview.conflicts.length > 0;
  const stale = action.error instanceof ApiError && (action.error.status === 412 || action.error.status === 409);
  return <section className="panel stack" aria-label="Import a ZIP archive">
    <h3>Import a ZIP archive</h3>
    <p>The archive is only parsed during preview. Files are written to the source draft after you confirm.</p>
    <label>ZIP archive <input type="file" accept=".zip,application/zip" disabled={disabled || action.busy}
      onChange={(event) => {
        const selected = event.currentTarget.files?.[0];
        event.currentTarget.value = "";
        if (selected) inspect(selected);
      }} /></label>
    <CapabilityNotice error={action.error} capability="ZIP import" />
    {stale ? <p role="alert">The source draft or the import session changed since it was read. Preview the archive again and retry.</p> : null}
    {preview ? <>
      <dl>
        <dt>Archive checksum</dt><dd><code>{preview.zip_checksum}</code></dd>
        <dt>Archive size</dt><dd>{preview.zip_size} bytes</dd>
        <dt>Total unpacked</dt><dd>{preview.total_bytes} bytes</dd>
        <dt>Suggested entry file</dt><dd>{preview.entry_suggestion ?? "none"}</dd>
      </dl>
      <ul className="plain-list">{preview.files.map((file) => <li key={file.path}>
        <code>{file.path}</code> · {file.role} · {file.size_bytes} bytes · <code>{file.checksum}</code>
      </li>)}</ul>
      {preview.warnings.map((warning) => <p key={warning} role="status">{warning}</p>)}
      {conflict ? <>
        <p role="alert">These paths already exist in the source draft: {preview.conflicts.join(", ")}</p>
        <label><input type="checkbox" checked={overwrite} disabled={disabled || action.busy}
          onChange={(event) => setOverwrite(event.target.checked)} /> Overwrite the conflicting files</label>
      </> : null}
      <label>Entry file <input value={entryFile} disabled={disabled || action.busy}
        onChange={(event) => setEntryFile(event.target.value)} /></label>
      <button type="button" disabled={disabled || action.busy || (conflict && !overwrite)} onClick={apply}>
        Apply import to the source draft
      </button>
    </> : null}
    <p role="status">{status}</p>
  </section>;
}
