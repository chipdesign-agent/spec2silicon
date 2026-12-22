import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import type { SpaceRefV3 } from "../../api/enterprise";
import type { DesignSummary, ReportItem, WorkspaceClient } from "../../api/workspace";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { CapabilityNotice } from "../CapabilityNotice";
import { RunValue } from "../runs/RunValue";
import { ReportComparison } from "./ReportComparison";
import "./ReportsList.css";

export interface ReportsListProps {
  api: WorkspaceClient;
  scope: SpaceRefV3;
  designs: readonly DesignSummary[];
  root: string;
  /** 固定按设计收窄（设计级 Reports 页）；不传就是整个工作区。 */
  designId?: string;
  initialSearch?: string;
  /** Hide the redundant design column inside the design workspace. */
  hideDesign?: boolean;
}

/** 单页大小；服务端上限 `MAX_PAGE_LIMIT` 为 100，默认页大小 50。 */
const PAGE_LIMIT = 50;
/** 服务端接受的状态过滤值，与 `app/api/v3/unified_reports.py` 的 `_STATE` 一致。 */
const RUN_STATES = ["QUEUED", "RUNNING", "CANCELING", "PASSED", "FAILED", "BLOCKED", "TIMEOUT", "CANCELED"];

export function ReportsList({ api, scope, designs, root, designId, hideDesign = false, initialSearch = "" }: ReportsListProps) {
  const [query, setQuery] = useState(initialSearch);
  const [debouncedQuery, setDebouncedQuery] = useState(initialSearch);
  const [state, setState] = useState("");
  const [oldest, setOldest] = useState(false);
  const [extra, setExtra] = useState<ReportItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<unknown>(null);

  // 搜索串每敲一键都发一次请求没有意义：静默 300ms 后才是服务端查询条件。
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(query), 300);
    return () => clearTimeout(timer);
  }, [query]);

  const filters = useMemo(() => ({
    q: debouncedQuery || null,
    states: state ? [state] : [],
    design_id: designId ?? null,
    order: (oldest ? "oldest" : "newest") as "newest" | "oldest",
    limit: PAGE_LIMIT,
  }), [debouncedQuery, state, oldest, designId]);

  const list = useAbortableLoad((signal) => api.reports(filters, signal), [api, filters]);

  // 条件一变，服务端游标的绑定就换了：上一轮续页出来的行必须作废。
  useEffect(() => {
    setExtra([]);
    setNextCursor(list.data?.next_cursor ?? null);
    setMoreError(null);
  }, [list.data]);

  const items = useMemo(() => [...(list.data?.items ?? []), ...extra], [list.data, extra]);
  const total = list.data?.total ?? 0;
  const designNames = useMemo(() => new Map(designs.map((design) => [design.design_id, design])), [designs]);

  const loadMore = async () => {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = await api.reports({ ...filters, cursor: nextCursor });
      setExtra((previous) => [...previous, ...page.items]);
      setNextCursor(page.next_cursor);
    } catch (error) {
      setMoreError(error);
    } finally {
      setLoadingMore(false);
    }
  };

  return <div className={`reports-workbench${hideDesign ? " reports-design-scope" : ""}`}>
    <div className="reports-filters" role="search" aria-label="Report filters">
      <label className="reports-search"><span className="sr-only">Search reports</span><input type="search" placeholder="Search reports…" maxLength={128} value={query} onChange={(e) => setQuery(e.target.value)} /></label>
      <label><span className="sr-only">Report run state</span><select value={state} onChange={(e) => setState(e.target.value)}><option value="">All states</option>
        {RUN_STATES.map((value) => <option key={value}>{value}</option>)}</select></label>
      <label><span className="sr-only">Sort reports</span><select value={oldest ? "oldest" : "newest"} onChange={(e) => setOldest(e.target.value === "oldest")}>
        <option value="newest">Newest first</option><option value="oldest">Oldest first</option></select></label>
      <button type="button" className="button reports-refresh" onClick={list.refresh} disabled={list.loading} aria-label="Refresh reports" title="Refresh reports">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.6 9a7 7 0 0 1 12-3L20 12M4 12l2.4 6a7 7 0 0 0 12-3"/></svg>
      </button></div>
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Published reports" />
    {list.error && list.data ? <p role="status" className="muted">Showing the last loaded page. Refresh failed.</p> : null}
    {list.loading && !list.data ? <p role="status">Loading reports…</p> : null}
    {list.data ? <>
      <p className="reports-count" role="status">{`${items.length} / ${total} reports`}</p>
      {!items.length ? <section className="reports-empty"><h2>{total ? "No matching reports" : "No published reports"}</h2></section> :
        <div className="table-scroll"><table className="data-table report-table">
          <caption className="sr-only">Published reports</caption>
          <thead><tr><th>Run</th>{hideDesign ? null : <th>Design</th>}<th>Revision</th><th>Workflow / Plan</th><th>State</th><th>Manifest</th><th>Submitted</th></tr></thead>
          <tbody>{items.map((report) => {
            const design = designNames.get(report.design_id);
            const submitted = new Date(report.created_at);
            const query = new URLSearchParams({ manifest: String(report.manifest_version) });
            if (designId) query.set("design", designId);
            const href = `${root}/reports/${report.run_id}?${query}`;
            return <tr key={report.run_id}>
              <td><RunValue mono value={report.run_id} to={href} /></td>
              {hideDesign ? null : <td><RunValue value={design?.display_name ?? report.design_id}
                to={design ? `${root}/designs/${design.design_id}/canvas` : undefined} />
                {design ? <small><RunValue mono value={design.design_key} /></small> : null}</td>}
              <td><RunValue mono value={report.design_revision_id} /></td>
              <td><RunValue value={`${report.workflow_id}@${report.workflow_version}`} />{report.verification_plan_version ? <small>Plan v{report.verification_plan_version}</small> : null}</td>
              <td><span className={`state-badge state-${report.state.toLowerCase()}`}>{report.state}</span></td>
              <td><Link to={href}>{`Manifest v${report.manifest_version}`}</Link></td>
              <td><RunValue value={Number.isFinite(submitted.getTime()) ? submitted.toLocaleString() : "—"} /></td>
            </tr>;
          })}</tbody>
        </table></div>}
      {items.length > 1 ? <ReportComparison api={api} scope={scope} reports={items} root={root} /> : null}
      {nextCursor ? <button type="button" className="button align-start" onClick={loadMore} disabled={loadingMore}>
        {loadingMore ? "Loading more reports…" : "Load more reports"}</button> : null}
      {moreError ? <p role="alert" className="inline-error">Loading more reports failed. The rows already shown are unchanged.</p> : null}
    </> : null}
  </div>;
}
