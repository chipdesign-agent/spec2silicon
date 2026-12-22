/** Design 关联 Runs 只读取当前工作区真实 Run 列表，不伪造跨工作区聚合。 */
import { Link } from "react-router-dom";

import type { LogicalRunView, WorkspaceClient } from "../../api/workspace";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { errorMessage } from "../../lib/errors";

/** 面板只是速览；完整的过滤与翻页在 Runs 页。 */
const PANEL_LIMIT = 20;

export function DesignRunsPanel({ api, root, designId }: { api: WorkspaceClient; root: string; designId: string }) {
  // 收窄落在服务端：面板不再把整个工作区的 Run 拉到浏览器再筛。
  const runs = useAbortableLoad((signal) => api.runs({ design_id: designId, limit: PANEL_LIMIT }, signal), [api, designId]);
  const page = runs.data;
  const items = page?.items ?? [];
  return (
    <section className="panel stack" aria-labelledby="design-runs-heading">
      <header className="row wrap">
        <h2 id="design-runs-heading">Design runs</h2>
        <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/runs`}>All runs for this design</Link>
        <button type="button" className="button" onClick={runs.refresh} disabled={runs.loading}>Refresh runs</button>
      </header>
      {runs.error ? <p role="alert" className="inline-error">{errorMessage(runs.error)}</p> : null}
      {runs.loading && !runs.data ? <p role="status">Loading runs…</p> : null}
      {!runs.error && page && !items.length ? <p className="muted">The service reports no run for this design.</p> : null}
      {page && items.length < page.total ? (
        <p className="muted">{`Showing the ${items.length} most recent of ${page.total} runs for this design.`}</p>
      ) : null}
      {items.length ? (
        <div className="table-scroll">
          <table className="data-table">
            <thead><tr><th>Run</th><th>Revision</th><th>Workflow</th><th>State</th></tr></thead>
            <tbody>{items.map((run: LogicalRunView) => <tr key={run.run_id}>
              <td><Link to={`${root}/runs/${run.run_id}`}>{run.run_id}</Link></td>
              <td><code>{run.design_revision_id}</code></td>
              <td>{run.workflow_id}@{run.workflow_version}</td>
              <td><span className={`state-badge state-${run.state.toLowerCase()}`}>{run.state}</span></td>
            </tr>)}</tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
