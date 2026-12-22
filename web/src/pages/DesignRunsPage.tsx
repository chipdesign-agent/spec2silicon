/**
 * UD/runs 与 UD/reports：设计级 Run / Report 入口。
 *
 * 这两页与 All Runs / All Reports 共用同一数据源和同一套表格组件，只是按设计收窄。
 * 收窄落在服务端：`GET /runs` 接受 `design_id`，并且跟 reports 索引一样用签名游标分页，
 * 所以这里的总数是过滤命中的总量，不是「最近 100 条里筛出来的本页」。空表只能说
 * 「服务端在这些条件下没报命中的 Run」，不能说成「这个设计从没跑过」。
 */
import { Link, useSearchParams } from "react-router-dom";
import { useState } from "react";

import type { SpaceRefV3 } from "../api/enterprise";
import type { OrfsRunView } from "../api/orfs";
import type { WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { ReportsList } from "../components/reports/ReportsList";
import { RunTable } from "../components/runs/RunTable";
import { RunValue } from "../components/runs/RunValue";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import "./DesignRunsPage.css";

interface PageProps {
  api: WorkspaceClient;
  root: string;
  designId: string;
}

function DesignRunAction({ root, designId }: { root: string; designId: string }) {
  return <p><Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks`}>
    Open a task to start a run</Link></p>;
}

export function DesignRunsPage({ api, root, designId }: PageProps) {
  const [view, setView] = useState<"verification" | "physical">("verification");
  const implementation = useAbortableLoad(
    (signal) => view === "physical" ? api.orfsRuns(100, signal, designId) : Promise.resolve([]),
    [api, designId, view],
  );

  return <DesignShell root={root} designId={designId} current="runs" eyebrow="Design" title="Runs" compact
    actions={<Link className="button" to={`${root}/runs`}>All Runs</Link>}>
    <div className="design-runs-workbench">
    <div className="run-view-switch" role="group" aria-label="Run type">
      <button type="button" aria-pressed={view === "verification"} onClick={() => setView("verification")}>Verification</button>
      <button type="button" aria-pressed={view === "physical"} onClick={() => setView("physical")}>Physical design</button>
    </div>
    {view === "verification" ? <>
      <RunTable key={designId} api={api} designId={designId}
        designs={[]} root={root} emptyAction={<DesignRunAction root={root} designId={designId} />} />
    </> : null}
    {view === "physical" ? <>
    <CapabilityNotice error={implementation.error} onRetry={implementation.refresh} capability="Physical design run history" />
    <section className="runs-console physical-runs-list" aria-labelledby="implementation-runs-heading">
      <header className="row wrap"><h2 className="sr-only" id="implementation-runs-heading">Synthesis and physical design</h2>
        <button type="button" className="button" onClick={implementation.refresh} disabled={implementation.loading}>Refresh</button>
        <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/implementation`}>Open workspace</Link>
      </header>
      {implementation.loading && !implementation.data ? <p role="status">Loading implementation runs…</p> : null}
      {!implementation.loading && implementation.data?.length === 0 ? <p className="muted">No synthesis or physical design runs are recorded for this design.</p> : null}
      {implementation.data?.length ? <div className="table-scroll"><table className="data-table">
        <thead><tr><th>Run</th><th>Revision</th><th>Flow</th><th>Platform</th><th>State</th><th>Submitted</th></tr></thead>
        <tbody>{implementation.data.map((run: OrfsRunView) => <tr key={run.runId}>
          <td><RunValue mono value={run.runId} to={`${root}/designs/${encodeURIComponent(designId)}/implementation?run=${encodeURIComponent(run.runId)}`} /></td>
          <td><RunValue mono value={run.revisionId} /></td>
          <td>ORFS</td><td><RunValue value={run.platform} /></td>
          <td><span className={`state-badge state-${run.status.toLowerCase()}`}>{run.status}</span></td>
          <td>{run.createdAt ?? "—"}</td>
        </tr>)}</tbody>
      </table></div> : null}
    </section>
    </> : null}
    </div>
  </DesignShell>;
}

export function DesignReportsPage({ api, scope, root, designId }: PageProps & { scope: SpaceRefV3 }) {
  const [params] = useSearchParams();
  const revision = params.get("revision");
  const search = revision && /^[0-9a-f]{32}$/i.test(revision) ? revision : "";
  return <DesignShell root={root} designId={designId} current="reports" eyebrow="Design" title="Reports" compact
    actions={<Link className="button" to={`${root}/reports`}>All Reports</Link>}>
    <ReportsList key={`${designId}:${search}`} api={api} scope={scope} designId={designId} initialSearch={search} hideDesign designs={[]} root={root} />
  </DesignShell>;
}
