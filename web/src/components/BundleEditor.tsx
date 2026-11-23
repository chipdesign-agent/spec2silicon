import { useEffect, useState } from "react";

import type { BundleSource } from "../api/types";
import { MAX_BUNDLE_BYTES, MAX_BUNDLE_FILES, MAX_SOURCE_BYTES, utf8ByteLength, validateBundle } from "../lib/options";
import CodeEditor from "./CodeEditor";

export interface BundleEditorProps {
  files: BundleSource[];
  entryFile: string;
  includeDirs: string[];
  onChange: (patch: { files?: BundleSource[]; entryFile?: string; includeDirs?: string[] }) => void;
  lockedLayout?: boolean;
  requestedFile?: string | null;
  requestedLine?: number | null;
  onSelectFile?: (path: string) => void;
  disabled?: boolean;
}

export function BundleEditor({ files, entryFile, includeDirs, onChange, lockedLayout = false,
  requestedFile, requestedLine, onSelectFile, disabled = false }: BundleEditorProps) {
  const [selected, setSelected] = useState(0);
  // 文本编辑不会重新选择旧定位文件；仅定位或文件布局变化时同步标签。
  const filePaths = files.map((item) => item.path).join("\0");
  useEffect(() => {
    const requested = filePaths.split("\0").indexOf(requestedFile ?? "");
    if (requested >= 0) setSelected(requested);
  }, [requestedFile, filePaths]);
  const [editorError, setEditorError] = useState<string | null>(null);
  const index = Math.min(selected, Math.max(files.length - 1, 0));
  const file = files[index];
  const total = files.reduce((sum, item) => sum + utf8ByteLength(item.text), 0);
  const errors = validateBundle(files, entryFile, includeDirs);
  const updateFile = (patch: Partial<BundleSource>) => {
    onChange({ files: files.map((item, current) => current === index ? { ...item, ...patch } : item) });
  };
  const move = (offset: number) => {
    const destination = index + offset;
    if (destination < 0 || destination >= files.length) return;
    const next = [...files];
    [next[index], next[destination]] = [next[destination]!, next[index]!];
    onChange({ files: next });
    setSelected(destination);
  };
  const add = () => {
    let counter = files.length + 1;
    while (files.some((item) => item.path.toLowerCase() === `source_${counter}.sv`)) counter++;
    onChange({ files: [...files, { path: `source_${counter}.sv`, role: "source", text: "" }] });
    setSelected(files.length);
  };
  const plainEditor = import.meta.env.MODE === "test" || editorError !== null;

  return (
    <fieldset className="stack" disabled={disabled}>
      <p className="muted">Files compile in list order; place SystemVerilog packages before their users. Submit relative POSIX paths and text only, not host paths, scripts or archives.</p>
      <div className="row" role="tablist" aria-label="Bundle files">
        {files.map((item, current) => (
          <button key={current} type="button" role="tab" aria-selected={current === index}
            onClick={() => { setSelected(current); onSelectFile?.(item.path); }} className="link-button">
            {current + 1}. {item.path || "unnamed"} ({item.role})
          </button>
        ))}
        {!lockedLayout ? <button type="button" onClick={add} disabled={files.length >= MAX_BUNDLE_FILES}>Add file</button> : null}
      </div>
      {!lockedLayout ? (
        <div className="form-grid">
          <label className="field"><span>Entry source</span>
            <select value={entryFile} onChange={(event) => onChange({ entryFile: event.target.value })}>
              {!files.some((item) => item.role === "source" && item.path === entryFile) ? <option value={entryFile}>{entryFile || "Select a source"}</option> : null}
              {files.filter((item) => item.role === "source").map((item, current) => <option key={current} value={item.path}>{item.path}</option>)}
            </select>
          </label>
          <label className="field"><span>Include directories (one per line; root is .)</span>
            <textarea rows={3} value={includeDirs.join("\n")} onChange={(event) => onChange({ includeDirs: event.target.value.split("\n") })} />
          </label>
        </div>
      ) : <p className="muted">Entry: {entryFile}; include: {includeDirs.join(", ")}. Resume editing retains specification, parameters and package.</p>}
      {file ? (
        <>
          <div className="form-grid">
            <label className="field"><span>Logical path</span><input value={file.path} disabled={lockedLayout}
              onChange={(event) => {
                const path = event.target.value;
                onChange({ files: files.map((item, current) => current === index ? { ...item, path } : item),
                  ...(entryFile === file.path ? { entryFile: path } : {}) });
              }} /></label>
            <label className="field"><span>File role</span><select value={file.role} disabled={lockedLayout}
              onChange={(event) => updateFile({ role: event.target.value as BundleSource["role"] })}>
              <option value="source">source (.sv/.v)</option><option value="header">header (.svh/.vh)</option>
            </select></label>
          </div>
          {!lockedLayout ? <div className="row">
            <button type="button" onClick={() => move(-1)} disabled={index === 0}>Compile earlier</button>
            <button type="button" onClick={() => move(1)} disabled={index === files.length - 1}>Compile later</button>
            <button type="button" onClick={() => { onChange({ files: files.filter((_, current) => current !== index) }); setSelected(Math.max(0, index - 1)); }}>Remove draft file</button>
          </div> : null}
          {editorError ? <p className="muted">Editor unavailable; using plain text: {editorError}</p> : null}
          {plainEditor ? <label className="field"><span>{file.path} content</span><textarea rows={16} className="mono" spellCheck={false}
            readOnly={disabled || lockedLayout && file.role === "header"} value={file.text} onChange={(event) => updateFile({ text: event.target.value })} /></label> :
            <CodeEditor key={index} text={file.text} readOnly={disabled || lockedLayout && file.role === "header"}
              onChange={(text) => updateFile({ text })} targetLine={file.path === requestedFile ? requestedLine ?? null : null} markLines={[]} occurrences={[]}
              onSelectLine={() => undefined} onError={setEditorError} />}
          {file.path === requestedFile && requestedLine != null ? <p className="muted">Linked file line {requestedLine}; edits create a new candidate, not new evidence at this position.</p> : null}
          <p className={utf8ByteLength(file.text) > MAX_SOURCE_BYTES ? "inline-error" : "muted"}>{file.path}: {utf8ByteLength(file.text)} / {MAX_SOURCE_BYTES} UTF-8 bytes (1 MiB)</p>
        </>
      ) : <p className="muted">The bundle has no files.</p>}
      <p className={total > MAX_BUNDLE_BYTES ? "inline-error" : "muted"}>{files.length} / {MAX_BUNDLE_FILES} files; {total} / {MAX_BUNDLE_BYTES} UTF-8 bytes (8 MiB)</p>
      {errors.length ? <ul className="inline-error">{errors.map((error, current) => <li key={current}>{error}</li>)}</ul> : null}
    </fieldset>
  );
}
