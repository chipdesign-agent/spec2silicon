/** 问题面板：本地结构检查的分组结果；不冒充仿真/综合结论。 */
import { groupIssues } from "../../lib/blockdiagram/lint";
import type { CanvasIssue } from "../../lib/blockdiagram/types";
import type { BlockEditor } from "./useBlockEditor";

function severityClass(severity: CanvasIssue["severity"]): string {
  if (severity === "error") {
    return "badge badge-bad";
  }
  return severity === "warning" ? "badge badge-warn" : "badge badge-info";
}

export function IssuePanel({ editor }: { editor: BlockEditor }): JSX.Element {
  const groups = groupIssues(editor.doc, editor.issues);
  const { errors, warnings, infos } = editor.issueCounts;

  const focus = (issue: CanvasIssue): void => {
    if (issue.net_id !== undefined) {
      editor.setSelection({ blocks: [], net: issue.net_id });
      return;
    }
    if (issue.block_id !== null && editor.doc.blocks[issue.block_id] !== undefined) {
      editor.setSelection({ blocks: [issue.block_id], net: null });
      editor.centerOnBlock(issue.block_id);
    }
  };

  return (
    <div className="blocks-issues">
      <div className="blocks-rail-title-row">
        <p className="blocks-rail-title">Local checks</p>
        <span className="blocks-issue-counts">
          <span className="badge badge-bad">{errors}</span>
          <span className="badge badge-warn">{warnings}</span>
          <span className="badge badge-muted">{infos}</span>
        </span>
      </div>
      <p className="muted blocks-rail-note">
        Structural checks only (names, widths, dangling nets). They are not simulation, synthesis or
        formal results.
      </p>
      {groups.length === 0 ? (
        <p className="muted blocks-rail-empty">No structural issues in this scope.</p>
      ) : (
        <ul className="blocks-issue-list">
          {groups.map((group) => (
            <li key={group.key}>
              <div className="blocks-issue-group">
                <span className={severityClass(group.severity)}>{group.severity}</span>
                <span className="blocks-issue-title">{group.title}</span>
                <span className="muted">{group.issues.length}</span>
              </div>
              <ul className="blocks-issue-items">
                {group.issues.map((issue) => (
                  <li key={issue.id}>
                    <button type="button" className="blocks-issue-row" onClick={() => focus(issue)}>
                      <span className={severityClass(issue.severity)}>{issue.severity === "error" ? "E" : issue.severity === "warning" ? "W" : "I"}</span>
                      <span>{issue.message}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
