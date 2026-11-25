/**
 * 运行列表：服务端分页、状态计数与搜索；旧服务保留已加载页的明确兼容模式。
 * URL 和保存视图只存查询条件，不存令牌或报告内容。
 */
import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { useApi } from "../api/provider";
import type { RunStatus, RunSummary } from "../api/types";
import { CopyButton } from "../components/CopyButton";
import { Panel } from "../components/Panel";
import { RunCompare } from "../components/RunCompare";
import { StatusBadge } from "../components/StatusBadge";
import { useRuns } from "../hooks/useRuns";
import { useCapabilities } from "../hooks/useHealth";
import { useDesigns } from "../hooks/useDesigns";
import { countsLine, failedRun, relativeTime } from "../lib/consoleView";
import { errorMessage } from "../lib/errors";
import { elapsedSeconds, formatDurationSeconds, formatTimestamp } from "../lib/format";
import {
  RUN_STATUS_FILTERS,
  addSavedView,
  parseRunsView,
  readSavedViews,
  removeSavedView,
  sameRunsView,
  selectRuns,
  toRunsViewParams,
  type RunsView,
  type SavedRunsView,
} from "../lib/runsView";

const LIMITS = [20, 50, 100, 200] as const;
const DEFAULT_LIMIT = 50;
const MAX_COMPARE = 2;

/** localStorage 在隐私模式或被策略禁用时会抛错，这里统一降级为“没有保存视图”。 */
function browserStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

function parseLimit(raw: string | null): number {
  const value = Number(raw ?? DEFAULT_LIMIT);
  return LIMITS.includes(value as (typeof LIMITS)[number]) ? value : DEFAULT_LIMIT;
}

function SavedViewsBar({
  savedViews,
  current,
  onApply,
  onRemove,
  onSave,
}: {
  savedViews: SavedRunsView[];
  current: RunsView;
  onApply: (view: RunsView) => void;
  onRemove: (id: string) => void;
  onSave: (name: string) => void;
}) {
  const [name, setName] = useState("");
  const [open, setOpen] = useState(false);
  const active = savedViews.find((item) => sameRunsView(item.view, current));

  return (
    <div className="row saved-views">
      <span className="muted">Saved views</span>
      {savedViews.length === 0 ? <span className="muted">none yet</span> : null}
      {savedViews.map((item) => (
        <span key={item.id} className={`chip${active?.id === item.id ? " chip-active" : ""}`}>
          <button type="button" className="chip-label" onClick={() => onApply(item.view)}>
            {item.name}
          </button>
          <button
            type="button"
            className="chip-remove"
            onClick={() => onRemove(item.id)}
            aria-label={`Remove saved view ${item.name}`}
          >
            ×
          </button>
        </span>
      ))}
      {open ? (
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault();
            onSave(name);
            setName("");
            setOpen(false);
          }}
        >
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="View name"
            aria-label="View name"
            maxLength={40}
          />
          <button type="submit" className="button" disabled={name.trim() === ""}>
            Save
          </button>
          <button type="button" className="link-button" onClick={() => setOpen(false)}>
            Cancel
          </button>
        </form>
      ) : (
        <button type="button" className="link-button" onClick={() => setOpen(true)}>
          Save current view
        </button>
      )}
    </div>
  );
}

function RunRow({
  run,
  selected,
  onToggle,
  title,
}: {
  run: RunSummary;
  selected: boolean;
  onToggle: () => void;
  title?: string;
}) {
  const navigate = useNavigate();
  const open = () => navigate(`/runs/${encodeURIComponent(run.run_id)}`);
  const duration = elapsedSeconds(run.started_at ?? run.submitted_at, run.finished_at);
  return (
    <tr className={selected ? "row-selected" : "clickable-row"} tabIndex={title ? 0 : undefined}
      onClick={(event) => { if (!(event.target as HTMLElement).closest("a,button,input,select")) open(); }}
      onKeyDown={(event) => { if (event.key === "Enter" && event.target === event.currentTarget) open(); }}>
      <td className="cell-select">
        <input
          type="checkbox"
          checked={selected}
          onChange={onToggle}
          aria-label={`Select ${run.run_id}`}
        />
      </td>
      <td className="mono">
        <Link to={`/runs/${encodeURIComponent(run.run_id)}`} title={run.run_id}>{title || run.run_id.slice(0, 12)}</Link>
        {!title ? <span className="row-actions"><CopyButton value={run.run_id} label="Copy id" copiedLabel="Copied" /></span> : null}
      </td>
      {!title ? <td>{run.design}</td> : null}
      <td>
        <StatusBadge status={run.status} />
      </td>
      <td title={formatTimestamp(run.submitted_at)}>{title ? relativeTime(run.submitted_at) : formatTimestamp(run.submitted_at)}</td>
      <td>{duration === null ? "—" : formatDurationSeconds(duration)}</td>
      <td className="muted counts-line">{title ? countsLine(run.counts) : run.counts ?? "—"}</td>
      <td className="run-reason">{failedRun(run) ? run.reason || "Reason not recorded" : "—"}</td>
      <td className="row-actions">
        <Link className="link-button" to={`/runs/new?from=${encodeURIComponent(run.run_id)}`}>
          Clone config
        </Link>
      </td>
    </tr>
  );
}

export function RunsPage() {
  const { client } = useApi();
  const [params, setParams] = useSearchParams();
  // parseRunsView 每次返回新对象；按 params 缓存，selectRuns 的 useMemo 才真正生效。
  const parsedView = useMemo(() => parseRunsView(params), [params]);
  const limit = parseLimit(params.get("limit"));
  const capabilities = useCapabilities(client);
  const serverQueries = capabilities.data?.features?.run_queries === true;
  // 旧保存视图的本地排序在服务端模式下明确回退，与实际请求保持一致。
  const view = useMemo(() => serverQueries && !["newest", "oldest"].includes(parsedView.sort)
    ? { ...parsedView, sort: "newest" as const } : parsedView, [parsedView, serverQueries]);
  const designs = useDesigns(client);
  const rawOffset = Number(params.get("offset") ?? 0);
  const offset = Number.isSafeInteger(rawOffset) && rawOffset >= 0 ? rawOffset : 0;
  const runs = useRuns(client, limit, serverQueries ? {
    offset, q: view.query, status: view.status === "ALL" ? undefined : view.status,
    sort: view.sort === "oldest" ? "oldest" : "newest",
  } : undefined);

  const [savedViews, setSavedViews] = useState<SavedRunsView[]>(() => readSavedViews(browserStorage()));
  const [selected, setSelected] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);

  const items = runs.data?.items ?? [];
  const visible = useMemo(() => serverQueries ? items : selectRuns(items, view), [items, view, serverQueries]);

  // 保存视图里不含 limit；切换视图时保留已加载条数，避免表格内容莫名变少。
  const applyView = (next: RunsView) => {
    const merged = toRunsViewParams(next);
    if (limit !== DEFAULT_LIMIT) {
      merged.set("limit", String(limit));
    }
    setParams(merged, { replace: true });
  };

  const update = (patch: Partial<RunsView>) => {
    applyView({ ...view, ...patch });
  };

  const updateLimit = (next: number) => {
    const merged = new URLSearchParams(params);
    merged.delete("offset");
    if (next === DEFAULT_LIMIT) {
      merged.delete("limit");
    } else {
      merged.set("limit", String(next));
    }
    setParams(merged, { replace: true });
  };

  const toggleSelected = (runId: string) => {
    setComparing(false);
    setSelected((prev) =>
      prev.includes(runId)
        ? prev.filter((item) => item !== runId)
        : prev.length >= MAX_COMPARE
          ? prev
          : [...prev, runId],
    );
  };

  // 只有正好选中两个才可对照；解构后显式判空，避免下标访问的 undefined 混进元组类型。
  const [firstId, secondId] = selected;
  const compareIds: readonly [string, string] | null =
    firstId !== undefined && secondId !== undefined ? [firstId, secondId] : null;

  return (
    <div className="stack">
      <Panel
        title="Runs"
        hint="Newest first. Counts come from the run record, not from a re-parse."
        actions={
          <button type="button" className="button" onClick={runs.refresh} disabled={runs.loading}>
            {runs.loading ? "Loading…" : "Refresh"}
          </button>
        }
      >
        <div className="row toolbar">
          <label>
            Status{" "}
            <select
              value={view.status}
              onChange={(event) => update({ status: event.target.value as RunStatus | "ALL" })}
            >
              {RUN_STATUS_FILTERS.map((value) => (
                <option key={value} value={value}>
                  {value}{serverQueries && runs.data?.status_counts ? ` (${value === "ALL" ? Object.values(runs.data.status_counts).reduce((sum, n) => sum + n, 0) : runs.data.status_counts[value] ?? 0})` : ""}
                </option>
              ))}
            </select>
          </label>
          <label>
            Sort{" "}
            <select
              value={view.sort}
              onChange={(event) => update({ sort: event.target.value as RunsView["sort"] })}
            >
              <option value="newest">newest</option>
              <option value="oldest">oldest</option>
              {!serverQueries ? <><option value="longest">longest</option><option value="status">status</option></> : null}
            </select>
          </label>
          {!serverQueries ? <label>Density{" "}<select value={view.density}
            onChange={(event) => update({ density: event.target.value as RunsView["density"] })}>
            <option value="comfortable">comfortable</option><option value="compact">compact</option>
          </select></label> : null}
          <label className="grow">
            Search{" "}
            <input
              value={view.query}
              onChange={(event) => update({ query: event.target.value })}
              placeholder="run id or design"
              aria-label="Search runs"
            />
          </label>
          <span className="muted">
            {serverQueries ? `${visible.length} of ${runs.data?.total ?? 0} matching runs` : `${visible.length} of ${items.length} loaded`}
          </span>
          <button
            type="button"
            className="button"
            onClick={() => setComparing(true)}
            disabled={!compareIds}
            title={
              compareIds
                ? "Compare the two selected runs"
                : `Select exactly ${MAX_COMPARE} runs to compare`
            }
          >
            Compare ({selected.length}/{MAX_COMPARE})
          </button>
          {selected.length > 0 ? (
            <button type="button" className="link-button" onClick={() => setSelected([])}>
              Clear selection
            </button>
          ) : null}
        </div>
        {!serverQueries ? <p className="muted">
          Status, search and sort apply to the {items.length} loaded runs. The service exposes no
          server-side filters yet, so older runs are not searched.
        </p> : null}
        <details className="view-menu" open={!serverQueries}><summary>View</summary>
          <div className="row">
            <label>{serverQueries ? "Page size" : "Loaded"} <select value={limit} onChange={(event) => updateLimit(Number(event.target.value))}>
              {LIMITS.map((value) => <option key={value} value={value}>{value}</option>)}
            </select></label>
            {serverQueries ? <label>Density <select value={view.density} onChange={(event) => update({ density: event.target.value as RunsView["density"] })}>
              <option value="comfortable">comfortable</option><option value="compact">compact</option>
            </select></label> : null}
          </div>
        <SavedViewsBar
          savedViews={savedViews}
          current={view}
          onApply={applyView}
          onRemove={(id) => setSavedViews(removeSavedView(browserStorage(), savedViews, id))}
          onSave={(name) => setSavedViews(addSavedView(browserStorage(), savedViews, name, view))}
        /></details>

        {runs.error ? <p className="inline-error">{errorMessage(runs.error)}</p> : null}
        {!runs.error && items.length === 0 ? (
          <p className="muted">
            No runs recorded yet. Submit one from <Link to="/runs/new">New run</Link>.
          </p>
        ) : null}
        {!runs.error && items.length > 0 && visible.length === 0 ? (
          <p className="muted">
            No loaded run matches this view. Widen the filters, or load more runs first.
          </p>
        ) : null}

        {visible.length > 0 ? (
          <div className="table-scroll">
            <table className={`table${view.density === "compact" ? " table-compact" : ""}`}>
              <thead>
                <tr>
                  <th className="cell-select">
                    <span className="sr-only">Select</span>
                  </th>
                  <th>Run</th>
                  {!serverQueries ? <th>Design</th> : null}
                  <th>Status</th>
                  <th>Submitted</th>
                  <th>Duration</th>
                  <th>Counts</th>
                  <th>Reason</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((run, index) => (
                  <RunRow
                    key={run.run_id}
                    run={run}
                    title={serverQueries ? `${designs.data?.items?.find((item) => item.design === run.design)?.display_name || run.design} · ${offset + index + 1}` : undefined}
                    selected={selected.includes(run.run_id)}
                    onToggle={() => toggleSelected(run.run_id)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {serverQueries ? <nav className="row" aria-label="Runs pagination">
          <button type="button" className="button" disabled={offset === 0 || runs.loading} onClick={() => {
            const next = new URLSearchParams(params); next.set("offset", String(Math.max(0, offset - limit))); setParams(next);
          }}>Previous page</button>
          <span className="muted">Page {Math.floor(offset / limit) + 1}</span>
          <button type="button" className="button" disabled={!runs.data?.has_more || runs.loading} onClick={() => {
            const next = new URLSearchParams(params); next.set("offset", String(offset + limit)); setParams(next);
          }}>Next page</button>
        </nav> : null}
      </Panel>

      {comparing && compareIds ? (
        <RunCompare client={client} runIds={compareIds} onClose={() => setComparing(false)} />
      ) : null}
    </div>
  );
}
