/** 只展示可判定的本地 Draft 问题；没有 lint 证据时不伪造检查结果。 */
import type { DesignDraft } from "../../api/workspace";

export interface DraftProblem {
  severity: "error" | "warning";
  message: string;
}

export function validateDraft(draft: DesignDraft): DraftProblem[] {
  const problems: DraftProblem[] = [];
  if (!draft.files.length) problems.push({ severity: "error", message: "The draft has no files." });
  if (!draft.top_module.trim()) problems.push({ severity: "error", message: "Top module is empty." });
  const paths = new Map<string, number>();
  draft.files.forEach((file) => {
    const path = file.path.trim();
    paths.set(path, (paths.get(path) ?? 0) + 1);
    if (!path) problems.push({ severity: "error", message: "A file path is empty." });
    else if (path.startsWith("/") || path.includes("\\") || path.split("/").includes("..")) {
      problems.push({ severity: "error", message: `${file.path}: use a relative path without parent traversal.` });
    }
  });
  for (const [path, count] of paths) {
    if (count > 1) problems.push({ severity: "error", message: `${path}: duplicate file path.` });
  }
  const entry = draft.files.find((file) => file.path === draft.entry_file);
  if (!entry) problems.push({ severity: "error", message: "Entry file is not present in the draft." });
  else if (entry.role !== "source") problems.push({ severity: "error", message: "Entry file must have the source role." });
  if (!draft.design_configuration.verification_package.trim()) {
    problems.push({ severity: "error", message: "Verification package is empty." });
  }
  return problems;
}

export function ProblemsPanel({ draft }: { draft: DesignDraft }) {
  const problems = validateDraft(draft);
  return (
    <section className="problems-panel panel" aria-labelledby="problems-heading">
      <header><h2 id="problems-heading">Problems</h2><span className="badge badge-muted">{problems.length}</span></header>
      {problems.length ? (
        <ul className="problem-list">
          {problems.map((problem, index) => <li key={`${problem.severity}:${index}`} className={`problem-${problem.severity}`}>{problem.message}</li>)}
        </ul>
      ) : <p className="muted">No local draft problems detected.</p>}
      <p className="muted">No lint or elaboration evidence has been published for this draft.</p>
    </section>
  );
}
