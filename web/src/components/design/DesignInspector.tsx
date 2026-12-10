/** Design 与当前文件属性；所有编辑仍写回同一个 DesignDraft。 */
import type { DesignDetail, DesignDraft, DraftFile } from "../../api/workspace";

interface DesignInspectorProps {
  design: DesignDetail;
  draft: DesignDraft;
  file?: DraftFile;
  onChange: (patch: Partial<DesignDraft>) => void;
  onFileChange: (patch: Partial<DraftFile>) => void;
  onRemoveFile: () => void;
  disabled?: boolean;
}

export function DesignInspector({ design, draft, file, onChange, onFileChange, onRemoveFile, disabled = false }: DesignInspectorProps) {
  return (
    <aside className="design-inspector panel stack" aria-labelledby="design-inspector-heading">
      <h2 id="design-inspector-heading">Inspector</h2>
      <fieldset disabled={disabled} className="stack inspector-fields">
        <legend>Design</legend>
        <label>Design key <input value={design.design_key} readOnly /></label>
        <label>Draft top module <input value={draft.top_module} onChange={(event) => onChange({ top_module: event.target.value })} /></label>
        <label>Verification package <input value={draft.design_configuration.verification_package} onChange={(event) => onChange({
          design_configuration: { ...draft.design_configuration, verification_package: event.target.value },
        })} /></label>
        <label>Entry file <select value={draft.entry_file} onChange={(event) => onChange({ entry_file: event.target.value })}>
          {draft.files.filter((item) => item.role === "source").map((item) => <option key={item.path} value={item.path}>{item.path}</option>)}
        </select></label>
        <div>
          <h3>Parameters</h3>
          <pre>{JSON.stringify(draft.parameters, null, 2)}</pre>
        </div>
      </fieldset>
      {file ? (
        <fieldset disabled={disabled} className="stack inspector-fields">
          <legend>Selected file</legend>
          <label>File path <input value={file.path} onChange={(event) => onFileChange({ path: event.target.value })} /></label>
          <label>File role <select value={file.role} onChange={(event) => onFileChange({ role: event.target.value === "header" ? "header" : "source" })}>
            <option value="source">Source</option><option value="header">Header</option>
          </select></label>
          <button type="button" className="button button-danger" disabled={draft.files.length < 2} onClick={onRemoveFile}>Remove file</button>
        </fieldset>
      ) : <p className="muted">Select a file to edit its properties.</p>}
    </aside>
  );
}
