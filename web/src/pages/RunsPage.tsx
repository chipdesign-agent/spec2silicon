/**
 * 运行列表：可分享的筛选/排序/密度状态 + 客户端搜索 + 保存视图 + 两两对照。
 *
 * 服务端只提供 ``limit``，因此这里的筛选与搜索只覆盖已加载的这一页；
 * 界面明确写出这一点，不假装做了全量服务端查询。
 */
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { useApi } from "../api/provider";
import type { RunStatus, RunSummary } from "../api/types";
import { CopyButton } from "../components/CopyButton";
import { Panel } from "../components/Panel";
import { RunCompare } from "../components/RunCompare";
import { StatusBadge } from "../components/StatusBadge";
import { useRuns } from "../hooks/useRuns";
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
}: {
  run: RunSummary;
  selected: boolean;
  onToggle: () => void;
}) {
  const duration = elapsedSeconds(run.started_at ?? run.submitted_at, run.finished_at);
  return (
    <tr className={selected ? "row-selected" : undefined}>
      <td className="cell-select">
        <input
          type="checkbox"
          checked={selected}
          onChange={onToggle}
          aria-label={`Select ${run.run_id}`}
        />
      </td>
      <td className="mono">
        <Link to={`/runs/${run.run_id}`}>{run.run_id.slice(0, 12)}</Link>
        <span className="row-actions">
          <CopyButton value={run.run_id} label="Copy id" copiedLabel="Copied" />
        </span>
      </td>
      <td>{run.design}</td>
      <td>
        <StatusBadge status={run.status} />
      </td>
      <td>{formatTimestamp(run.submitted_at)}</td>
      <td>{duration === null ? "—" : formatDurationSeconds(duration)}</td>
      <td className="muted">{run.counts ?? "—"}</td>
      <td>{run.artifact_count}</td>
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
  const view = useMemo(() => parseRunsView(params), [params]);
  const limit = parseLimit(params.get("limit"));
  const runs = useRuns(client, limit);

  const [savedViews, setSavedViews] = useState<SavedRunsView[]>(() => readSavedViews(browserStorage()));
  const [selected, setSelected] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);

  const items = runs.data?.items ?? [];
  const visible = useMemo(() => selectRuns(items, view), [items, view]);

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
            Loaded{" "}
            <select value={limit} onChange={(event) => updateLimit(Number(event.target.value))}>
              {LIMITS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label>
            Status{" "}
            <select
              value={view.status}
              onChange={(event) => update({ status: event.target.value as RunStatus | "ALL" })}
            >
              {RUN_STATUS_FILTERS.map((value) => (
                <option key={value} value={value}>
                  {value}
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
              <option value="longest">longest</option>
              <option value="status">status</option>
            </select>
          </label>
          <label>
            Density{" "}
            <select
              value={view.density}
              onChange={(event) => update({ density: event.target.value as RunsView["density"] })}
            >
              <option value="comfortable">comfortable</option>
              <option value="compact">compact</option>
            </select>
          </label>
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
            {visible.length} of {items.length} loaded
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
        <p className="muted">
          Status, search and sort apply to the {items.length} loaded runs. The service exposes no
          server-side filters yet, so older runs are not searched.
        </p>

        <SavedViewsBar
          savedViews={savedViews}
          current={view}
          onApply={applyView}
          onRemove={(id) => setSavedViews(removeSavedView(browserStorage(), savedViews, id))}
          onSave={(name) => setSavedViews(addSavedView(browserStorage(), savedViews, name, view))}
        />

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
                  <th>Design</th>
                  <th>Status</th>
                  <th>Submitted</th>
                  <th>Duration</th>
                  <th>Counts</th>
                  <th>Artifacts</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((run) => (
                  <RunRow
                    key={run.run_id}
                    run={run}
                    selected={selected.includes(run.run_id)}
                    onToggle={() => toggleSelected(run.run_id)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Panel>

      {comparing && compareIds ? (
        <RunCompare client={client} runIds={compareIds} onClose={() => setComparing(false)} />
      ) : null}
    </div>
  );
}
