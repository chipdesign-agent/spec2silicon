/**
 * 本地检查面板：只列"图上可判定"的问题（重复名、方向、位宽、未驱动）。
 *
 * 这不是 lint 工具，也不是仿真结论：它只读用户画的 modules/ports/nets，
 * 不调用任何 EDA 工具，任何"通过"都不代表设计正确。
 */
import type { DesignIssue } from "../../lib/rtlDesign";

interface LocalChecksProps {
  issues: DesignIssue[];
  onSelectModule: (moduleId: string) => void;
}

const TONE: Record<DesignIssue["severity"], string> = {
  error: "bad",
  warning: "warn",
  info: "info",
};

export function LocalChecks({ issues, onSelectModule }: LocalChecksProps) {
  const counts = {
    error: issues.filter((issue) => issue.severity === "error").length,
    warning: issues.filter((issue) => issue.severity === "warning").length,
  };
  return (
    <section className="designer-checks" aria-label="Local diagram checks">
      <div className="row designer-checks-head">
        <p className="designer-section-title">Local checks</p>
        <span className="badge badge-bad">{counts.error} errors</span>
        <span className="badge badge-warn">{counts.warning} warnings</span>
      </div>
      <p className="muted designer-note">
        Drawing rules only (duplicate names, directions, widths, undriven pins). No EDA tool runs
        here, and a clean list is not a simulation result.
      </p>
      {issues.length === 0 ? (
        <p className="muted">No drawing issues found.</p>
      ) : (
        <ul className="plain-list designer-issues">
          {issues.map((issue) => (
            <li key={issue.id}>
              <span className={`badge badge-${TONE[issue.severity]}`}>{issue.severity}</span>{" "}
              {issue.module_id === null ? (
                <span>{issue.message}</span>
              ) : (
                <button
                  type="button"
                  className="link-button"
                  onClick={() => {
                    if (issue.module_id !== null) {
                      onSelectModule(issue.module_id);
                    }
                  }}
                >
                  {issue.message}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
