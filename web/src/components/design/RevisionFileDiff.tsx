/**
 * Revision 文件并排对比。
 *
 * 服务端 `GET D/revisions/{base}/diff/{compare}` 只给预算内的 unified hunks 与文件元数据，
 * 不含全文（`app/design/asset_diff.py` 的 `MAX_FILE_DIFF_BYTES` / `MAX_TOTAL_DIFF_BYTES`），
 * 所以并排视图必须另外读两侧的正文：`GET D/files/{path}?revision_id=`。
 * 两侧都是真实读取，任一侧失败都显示为失败，不能渲染成「没有差异」。
 * added / removed 只有一侧存在，缺失侧不请求、不假装读到了空文件。
 */
import { lazy, Suspense, useState } from "react";

import type { IdeDesignClient, IdeSourceChange } from "../../api/ideDesigns";
import { CapabilityNotice } from "../CapabilityNotice";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";

const CodeDiff = lazy(() => import("../CodeDiff"));
const CAN_RUN_MONACO = import.meta.env.MODE !== "test";

function lineClass(line: string): string {
  if (line.startsWith("@@")) return "diff-hunk";
  if (line.startsWith("+")) return "diff-add";
  if (line.startsWith("-")) return "diff-remove";
  return "";
}

/** 服务端 hunks 的着色：只按行前缀分类，不改写内容，也不补齐被预算截断的部分。 */
export function HunkLines({ hunks }: { hunks: readonly string[] }) {
  // 只在显示层去掉每个 hunk 末尾换行产生的空行，正文一个字符都不动。
  const lines = hunks.flatMap((hunk) => hunk.replace(/\n+$/, "").split("\n"));
  return <pre className="canvas-diff">{lines.map((line, index) => <span
    key={`${index}:${line}`} className={`canvas-diff-line ${lineClass(line)}`}>{line}</span>)}</pre>;
}

export interface RevisionFileDiffProps {
  ide: IdeDesignClient;
  designId: string;
  change: IdeSourceChange;
  /** 只能来自 diff 响应里的 before/after revision，避免与页面上选择的值漂移。 */
  baseRevisionId: string;
  compareRevisionId: string;
  baseLabel: string;
  compareLabel: string;
}

export function RevisionFileDiff({ ide, designId, change, baseRevisionId, compareRevisionId,
  baseLabel, compareLabel }: RevisionFileDiffProps) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  const missing = change.change === "added" ? "base" : change.change === "removed" ? "compare" : null;
  const useMonaco = CAN_RUN_MONACO && !failed;
  const sides = useAbortableLoad((signal) => (open ? Promise.all([
    missing === "base" ? Promise.resolve(null) : ide.file(designId, change.path, baseRevisionId, signal),
    missing === "compare" ? Promise.resolve(null) : ide.file(designId, change.path, compareRevisionId, signal),
  ]) : Promise.resolve(null)), [ide, designId, change.path, change.change, baseRevisionId, compareRevisionId, open]);
  const [original, modified] = sides.data ?? [];

  if (change.omitted_reason === "binary") {
    return <p className="muted revision-file-diff-note">The server refused to treat <code>{change.path}</code> as
      text, so no textual comparison is offered. Export the revision to inspect the bytes.</p>;
  }

  return <div className="revision-file-diff">
    <button type="button" className="button" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
      {open ? "Hide side-by-side comparison" : "Compare side by side"}
    </button>
    {open ? <div className="stack">
      <p className="muted">Reading the stored text of <code>{change.path}</code> at both revisions. The server diff
        above only carries budgeted hunks{change.omitted_reason ? `, which were cut short (${change.omitted_reason})` : ""}.</p>
      {sides.error ? <CapabilityNotice error={sides.error} onRetry={sides.refresh} capability="Revision file content" /> : null}
      {sides.loading && !sides.data ? <p role="status">Reading both file versions…</p> : null}
      {sides.data && !sides.error ? <>
        {!change.text_changed ? <p role="status">Only file metadata changed; the stored text is the same on both sides.</p> : null}
        {useMonaco ? <div className="monaco-diff-host">
          <Suspense fallback={<p role="status">Loading the diff editor…</p>}>
            <CodeDiff original={original?.body.text ?? ""} modified={modified?.body.text ?? ""}
              onError={() => setFailed(true)} />
          </Suspense>
        </div> : <div className="revision-file-sides">
          <p role="status">The Monaco diff editor is unavailable here, so both stored versions are shown as text.</p>
          <div className="revision-file-side">
            <h4>{baseLabel}</h4>
            {missing === "base" ? <p>This revision has no such file.</p> : <pre>{original?.body.text ?? ""}</pre>}
          </div>
          <div className="revision-file-side">
            <h4>{compareLabel}</h4>
            {missing === "compare" ? <p>This revision has no such file.</p> : <pre>{modified?.body.text ?? ""}</pre>}
          </div>
        </div>}
        <p className="muted">Checksums {original?.body.checksum ?? "absent"} → {modified?.body.checksum ?? "absent"}</p>
      </> : null}
    </div> : null}
  </div>;
}
