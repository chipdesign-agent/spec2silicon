/** RTL 编辑器：浏览器使用本地 Monaco，测试或加载失败时保留纯文本编辑与相同 CAS 语义。 */
import { lazy, Suspense, useState, type ReactNode } from "react";

import type { DraftFile } from "../../api/workspace";

const CodeEditor = lazy(() => import("../CodeEditor"));
const CAN_RUN_MONACO = import.meta.env.MODE !== "test";

export interface RtlEditorProps {
  file: DraftFile;
  onChange: (text: string) => void;
  disabled?: boolean;
  actions?: ReactNode;
  targetLine?: number | null;
  targetColumn?: number;
  onSelectLine?: (line: number) => void;
}

export function RtlEditor({ file, onChange, disabled = false, actions, targetLine = null, targetColumn, onSelectLine }: RtlEditorProps) {
  const [failed, setFailed] = useState(false);
  const useMonaco = CAN_RUN_MONACO && !failed;
  return (
    <section className="rtl-editor panel" aria-labelledby="rtl-editor-heading">
      <header className="editor-header">
        <div>
          <h2 id="rtl-editor-heading">{file.path}</h2>
          <p className="muted">{file.role} · {file.text.split("\n").length} lines</p>
        </div>
        {actions}
      </header>
      {useMonaco ? (
        <div className="monaco-host" role="group" aria-label="RTL source editor">
          <Suspense fallback={<textarea aria-label="RTL source" value={file.text} readOnly />}>
            <CodeEditor
              text={file.text}
              readOnly={disabled}
              onChange={onChange}
              targetLine={targetLine}
              targetColumn={targetColumn}
              markLines={[]}
              occurrences={[]}
              onSelectLine={onSelectLine ?? (() => undefined)}
              onError={() => setFailed(true)}
            />
          </Suspense>
        </div>
      ) : (
        <label className="editor-textarea-label">
          <span>RTL source</span>
          <textarea
            value={file.text}
            onChange={(event) => onChange(event.target.value)}
            disabled={disabled}
            spellCheck={false}
            rows={22}
          />
        </label>
      )}
    </section>
  );
}
