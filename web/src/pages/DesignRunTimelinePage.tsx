import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import type { DesignTimelineRunView, WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { RunValue } from "../components/runs/RunValue";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import "../components/runs/RunsConsole.css";
import "./DesignRunTimelinePage.css";

const PAGE_SIZE = 50;
const STATES = ["QUEUED", "PENDING", "RUNNING", "CANCELING", "PASSED", "SUCCEEDED", "FAILED", "BLOCKED", "TIMEOUT", "CANCELED"];

interface PageProps {
  api: WorkspaceClient;
  root: string;
  designId: string;
}

function timeLabel(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleString() : "Not available";
}

function runHref(root: string, run: DesignTimelineRunView): string {
  return run.run_kind === "verification"
    ? `${root}/runs/${encodeURIComponent(run.run_id)}`
    : `${root}/designs/${encodeURIComponent(run.design_id)}/implementation?run=${encodeURIComponent(run.run_id)}`;
}

export function DesignRunTimelinePage({ api, root, designId }: PageProps) {
  const [queryInput, setQueryInput] = useState("");
  const [query, setQuery] = useState("");
  const [state, setState] = useState("");
  const [order, setOrder] = useState<"newest" | "oldest">("newest");
  const [extra, setExtra] = useState<DesignTimelineRunView[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState("");

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(queryInput.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  const listQuery = useMemo(() => ({
    states: state ? [state] : [],
    q: query || undefined,
    order,
    limit: PAGE_SIZE,
  }), [state, query, order]);
  const list = useAbortableLoad((signal) => api.designTimeline(designId, listQuery, signal), [api, designId, listQuery]);
  const rows = useMemo(() => [...(list.data?.items ?? []), ...extra], [list.data, extra]);

  useEffect(() => {
    setExtra([]);
    setNextCursor(list.data?.next_cursor ?? null);
    setMoreError("");
  }, [list.data]);

  async function loadMore(): Promise<void> {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    setMoreError("");
    try {
      const page = await api.designTimeline(designId, { ...listQuery, cursor: nextCursor });
      setExtra((previous) => [...previous, ...page.items]);
      setNextCursor(page.next_cursor);
    } catch (error) {
      setMoreError(error instanceof Error ? error.message : "Could not load more runs.");
    } finally {
      setLoadingMore(false);
    }
  }

  return <DesignShell root={root} designId={designId} current="runs" eyebrow="Design" title="Runs" compact>
    <div className="design-timeline">
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Design run timeline" />
    <section className="timeline-content" aria-label="Design runs">
      <div className="timeline-filters" role="search" aria-label="Run filters">
        <label className="timeline-search"><span className="sr-only">Search runs</span>
          <input type="search" placeholder="Search runs…" value={queryInput} maxLength={128} onChange={(event) => setQueryInput(event.target.value)} /></label>
        <label>State <select value={state} onChange={(event) => setState(event.target.value)}>
          <option value="">All states</option>{STATES.map((item) => <option key={item} value={item}>{item}</option>)}
        </select></label>
        <label>Order <select value={order} onChange={(event) => setOrder(event.target.value as "newest" | "oldest")}>
          <option value="newest">Newest first</option><option value="oldest">Oldest first</option>
        </select></label>
        <button type="button" className="button timeline-refresh" onClick={list.refresh} disabled={list.loading} aria-label="Refresh runs" title="Refresh runs">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.6 9a7 7 0 0 1 12-3L20 12M4 12l2.4 6a7 7 0 0 0 12-3"/></svg>
        </button>
      </div>
      {list.loading && !list.data ? <p role="status">Loading runs…</p> : null}
      {list.data ? <p className="timeline-count" role="status">{rows.length} / {list.data.total} runs</p> : null}
      {list.data && !rows.length ? <section className="empty-state stack">
        <h2>No matching runs</h2>
        <Link className="button" to={`${root}/designs/${encodeURIComponent(designId)}/tasks`}>Open tasks</Link>
      </section> : null}
      {rows.length ? <div className="table-scroll"><table className="data-table timeline-table">
        <caption className="sr-only">Design run timeline</caption>
        <thead><tr><th>Run</th><th>Flow</th><th>Revision</th><th>Runtime / platform</th><th>State</th><th>Submitted</th><th>Finished</th><th>Result</th></tr></thead>
        <tbody>{rows.map((run) => <tr key={`${run.run_kind}:${run.run_id}`}>
          <td><RunValue mono value={run.run_id} to={runHref(root, run)} /><small>{run.run_kind}</small></td>
          <td><RunValue value={run.flow} /></td>
          <td><RunValue mono value={run.design_revision_id} /></td>
          <td><RunValue value={run.runtime_profile ?? run.platform ?? "—"} /></td>
          <td><span className={`state-badge state-${run.state.toLowerCase()}`}>{run.state}</span></td>
          <td><RunValue value={timeLabel(run.created_at)} /></td>
          <td><RunValue value={timeLabel(run.finished_at)} /></td>
          <td>{run.result_available ? <Link to={runHref(root, run)} aria-label={run.run_kind === "verification" ? "View report" : "View report and artifacts"}>View</Link> : <span className="timeline-unavailable">—</span>}</td>
        </tr>)}</tbody>
      </table></div> : null}
      {nextCursor ? <button type="button" className="button align-start" onClick={() => void loadMore()} disabled={loadingMore || list.loading}>
        {loadingMore ? "Loading more runs…" : "Load more runs"}</button> : null}
      {!list.data?.complete && !nextCursor && list.data && rows.length < list.data.total ? <p role="status" className="dev-mode-banner">
        The service did not provide a continuation cursor; additional matching runs are not reachable from this page.
      </p> : null}
      {moreError ? <p role="alert" className="inline-error">Loading more runs failed: {moreError}</p> : null}
    </section>
    </div>
  </DesignShell>;
}
