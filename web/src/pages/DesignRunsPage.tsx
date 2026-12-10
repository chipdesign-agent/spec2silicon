/**
 * UD/runs 与 UD/reports：设计级 Run / Report 入口。
 *
 * 这两页与 All Runs / All Reports 共用同一数据源和同一套表格组件，只是按设计收窄。
 * 收窄发生在浏览器：workspace 的 `GET /runs` 目前只有 `limit`（上限 100），没有
 * design 过滤参数，所以这里必须说明「只覆盖了最近 100 条里的本设计 Run」，
 * 不能把筛完的空表说成「这个设计没有 Run」。服务端过滤属 P6 的 All Runs 查询范围。
 */
import { Link } from "react-router-dom";

import type { WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { ReportsList } from "../components/reports/ReportsList";
import { RunTable } from "../components/runs/RunTable";
import { useAbortableLoad } from "../hooks/useAbortableLoad";

interface PageProps {
  api: WorkspaceClient;
  root: string;
  designId: string;
}

function WindowNote({ root, loaded, shown }: { root: string; loaded: number; shown: number }) {
  return <p className="muted" role="status">
    Filtered {shown} of {loaded} loaded runs. The workspace run list has no server-side design filter yet and
    {" "}loads at most the 100 most recent runs, so older runs of this design may be missing here —{" "}
    <Link to={`${root}/runs`}>All Runs</Link> uses the same query without the design filter.
  </p>;
}

export function DesignRunsPage({ api, root, designId }: PageProps) {
  const list = useAbortableLoad((signal) => Promise.all([
    api.design(designId, signal), api.runs(signal), api.designs(signal),
  ]), [api, designId]);
  const [design, runs, designs] = list.data ?? [];
  const scoped = (runs ?? []).filter((run) => run.design_id === designId);

  return <DesignShell root={root} designId={designId} current="runs" eyebrow="Design" title="Runs"
    description="Every run of this design, newest first inside the loaded window."
    context={design ? <>design <code>{design.design_key}</code> · head revision{" "}
      {design.head_revision_id ? <code>{design.head_revision_id}</code> : "none committed"}</> : undefined}
    actions={<>
      <Link className="button" to={`${root}/runs`}>All Runs</Link>
      <button type="button" className="button" onClick={list.refresh} disabled={list.loading}>Refresh runs</button>
    </>}>
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Unified runs" />
    {list.loading && !list.data ? <p role="status">Loading runs…</p> : null}
    {list.error && list.data ? <p role="status" className="muted">
      Showing the last loaded data. Refresh failed: {list.error instanceof Error ? list.error.message : "request failed"}.
    </p> : null}
    {!list.error && list.data && runs && designs ? <>
      <WindowNote root={root} loaded={runs.length} shown={scoped.length} />
      {scoped.length ? <RunTable runs={scoped} designs={designs.items} root={root} />
        : <section className="panel empty-state stack"><h2>No run inside the loaded window</h2>
          <p className="muted">This design has no run among the {runs.length} most recent workspace runs.
            {" "}Runs older than that window are not loaded, so this is not proof that the design was never run.</p>
          <p><Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks`}>
            Open a task to start a run</Link></p></section>}
    </> : null}
  </DesignShell>;
}

export function DesignReportsPage({ api, root, designId }: PageProps) {
  const list = useAbortableLoad((signal) => Promise.all([
    api.design(designId, signal), api.runs(signal), api.overview(signal), api.designs(signal),
  ]), [api, designId]);
  const [design, runs, overview, designs] = list.data ?? [];
  const scoped = (runs ?? []).filter((run) => run.design_id === designId);

  return <DesignShell root={root} designId={designId} current="reports" eyebrow="Design" title="Reports"
    description="Published manifests and the evidence behind them. No verdict is inferred from run state."
    context={design ? <>design <code>{design.design_key}</code> · top module <code>{design.top_module}</code></> : undefined}
    actions={<>
      <Link className="button" to={`${root}/reports`}>All Reports</Link>
      <button type="button" className="button" onClick={list.refresh} disabled={list.loading}>Refresh reports</button>
    </>}>
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Published reports" />
    {list.loading && !list.data ? <p role="status">Loading reports…</p> : null}
    {list.error && list.data ? <p role="status" className="muted">Showing the last loaded data. Refresh failed.</p> : null}
    {!list.error && list.data && runs && overview && designs ? <>
      <WindowNote root={root} loaded={runs.length} shown={scoped.length} />
      <ReportsList key={designId} api={api} runs={scoped} recentResults={overview.recent_results.filter((run) => run.design_id === designId)}
        designs={designs.items} root={root} />
    </> : null}
  </DesignShell>;
}
