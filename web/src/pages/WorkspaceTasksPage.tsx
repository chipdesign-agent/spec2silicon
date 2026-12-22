import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import type { DesignSummary, VerificationTaskView, WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { ExecutionNav } from "../components/ExecutionNav";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import "./TasksWorkbench.css";

const PAGE_SIZE = 50;

export function WorkspaceTasksPage({ api, root }: { api: WorkspaceClient; root: string }) {
  const designs = useAbortableLoad((signal) => api.designs(signal), [api]);
  const [searchParams, setSearchParams] = useSearchParams();
  const designId = searchParams.get("design") || undefined;
  const includeArchived = searchParams.get("archived") === "true";
  const [cursor, setCursor] = useState<string | undefined>();
  const [priorItems, setPriorItems] = useState<VerificationTaskView[]>([]);
  const [query, setQuery] = useState("");
  const [newDesign, setNewDesign] = useState("");
  const [choosingDesign, setChoosingDesign] = useState(false);
  const tasks = useAbortableLoad(async (signal) => ({
    page: await api.workspaceTasks({
      design_id: designId,
      include_archived: includeArchived,
      limit: PAGE_SIZE,
      cursor,
    }, signal),
    cursor,
  }), [api, designId, includeArchived, cursor]);
  const designNames = useMemo(() => new Map((designs.data?.items ?? []).map((design) => [
    design.design_id, design.display_name || design.design_key,
  ])), [designs.data]);
  const taskPage = tasks.data?.page;
  const pageMatchesFilters = taskPage?.filters.design_id === (designId ?? null)
    && taskPage.filters.include_archived === includeArchived;
  const pageIsCurrent = pageMatchesFilters && tasks.data?.cursor === cursor;
  const selectedDesignIsListed = !designId || designs.data?.items.some((design) => design.design_id === designId);
  const visibleTasks = pageMatchesFilters
    ? [...priorItems, ...(pageIsCurrent && taskPage ? taskPage.items : [])] : [];
  const filteredTasks = visibleTasks.filter((task) => {
    const term = query.trim().toLowerCase();
    return !term || [task.name, task.task_key, task.status, designNames.get(task.design_id) ?? task.design_id]
      .some((value) => value.toLowerCase().includes(term));
  });

  function updateFilters(nextDesignId: string | undefined, nextArchived: boolean): void {
    const next = new URLSearchParams();
    if (nextDesignId) next.set("design", nextDesignId);
    if (nextArchived) next.set("archived", "true");
    setSearchParams(next, { replace: true });
    setCursor(undefined);
    setPriorItems([]);
  }

  function loadMore(): void {
    const nextCursor = pageIsCurrent ? taskPage?.next_cursor : null;
    if (!nextCursor || !pageIsCurrent) return;
    setPriorItems((current) => [...current, ...(taskPage?.items ?? [])]);
    setCursor(nextCursor);
  }

  function refreshTasks(): void {
    setPriorItems([]);
    if (cursor) setCursor(undefined);
    else tasks.refresh();
  }

  return <section className="tasks-workbench">
    <ExecutionNav root={root} current="tasks" designId={designId} />
    <header className="tasks-toolbar">
      <h1>Tasks</h1>
      <div className="tasks-actions">
        <input type="search" aria-label="Filter loaded tasks" placeholder="Filter loaded tasks" value={query}
          onChange={(event) => setQuery(event.target.value)} />
        {designs.data?.items.length || designId ? <label className="execution-design-select">Design
          <select aria-label="Design" value={designId ?? ""} onChange={(event) =>
            updateFilters(event.target.value || undefined, includeArchived)}>
            <option value="">All designs</option>
            {designId && !selectedDesignIsListed ? <option value={designId}>{designId}</option> : null}
            {(designs.data?.items ?? []).map((design: DesignSummary) => <option key={design.design_id} value={design.design_id}>
              {design.display_name || design.design_key}
            </option>)}
          </select>
        </label> : null}
        <label className="execution-archived-filter">
          <input type="checkbox" checked={includeArchived}
            onChange={(event) => updateFilters(designId, event.target.checked)} />
          Include archived
        </label>
        <button type="button" className="button" disabled={tasks.loading} onClick={refreshTasks}>Refresh</button>
        <button type="button" className="button button-primary" disabled={!designId && !designs.data?.items.length}
          onClick={() => { setNewDesign(designId ?? ""); setChoosingDesign(true); }}>New task</button>
      </div>
    </header>
    {choosingDesign ? <div className="tasks-create-bar">
      <label>Design <select value={newDesign} onChange={(event) => setNewDesign(event.target.value)}>
        <option value="">Select design</option>
        {designId && !selectedDesignIsListed ? <option value={designId}>{designId}</option> : null}
        {(designs.data?.items ?? []).map((design) => <option key={design.design_id} value={design.design_id}>
          {design.display_name || design.design_key}</option>)}
      </select></label>
      {newDesign ? <Link className="button button-primary" to={`${root}/designs/${encodeURIComponent(newDesign)}/tasks?create=1`}>Continue</Link>
        : <button className="button button-primary" disabled>Continue</button>}
      <button type="button" className="button" onClick={() => setChoosingDesign(false)}>Cancel</button>
    </div> : null}

    <CapabilityNotice error={designs.error} onRetry={designs.refresh} capability="Design list" />
    <CapabilityNotice error={tasks.error} onRetry={tasks.refresh} capability="Workspace verification tasks" />
    {designs.loading && !designs.data ? <p role="status">Loading designs…</p> : null}
    {tasks.loading && !tasks.data ? <p role="status">Loading tasks…</p> : null}
    {tasks.loading && tasks.data && cursor ? <p role="status">Loading next task page…</p> : null}
    {!designId && designs.data && !designs.data.items.length ? <section className="tasks-empty">
      <span>No designs available</span>
      <Link className="button button-primary" to={`${root}/designs`}>Open designs</Link>
    </section> : null}

    {pageMatchesFilters && taskPage ? <>
      <div className="tasks-summary">
        <span>{designId ? designNames.get(designId) ?? designId : "All designs"}</span>
        <span className="muted" role="status">{filteredTasks.length} shown · {taskPage.total} total</span>
      </div>
      {filteredTasks.length ? <div className="table-scroll tasks-table-wrap">
        <table className="data-table tasks-table">
          <caption className="sr-only">Verification tasks</caption>
          <thead><tr><th>Task</th><th>Design</th><th>Status</th><th>Plan</th><th>Runs</th><th>Latest run</th><th>Updated</th></tr></thead>
          <tbody>{filteredTasks.map((task) => {
            const designHref = `${root}/designs/${encodeURIComponent(task.design_id)}`;
            const taskHref = `${designHref}/tasks/${encodeURIComponent(task.task_id)}`;
            const runHref = task.latest_run_id
              ? `${root}/runs/${encodeURIComponent(task.latest_run_id)}?${new URLSearchParams({ design: task.design_id })}`
              : null;
            return <tr key={task.task_id}>
              <td><Link to={taskHref}>{task.name}</Link><small><code>{task.task_key}</code></small></td>
              <td><Link to={`${designHref}/overview`}>{designNames.get(task.design_id) ?? task.design_id}</Link></td>
              <td><span className={`task-status task-status-${task.status}`}>{task.status}</span></td>
              <td>{task.latest_plan_version ? `v${task.latest_plan_version}` : "No plan"}</td>
              <td>{task.run_count}</td>
              <td>{runHref ? <Link to={runHref}><code>{task.latest_run_id}</code></Link> : "No run"}
                {task.latest_run_state ? ` · ${task.latest_run_state}` : ""}</td>
              <td>{new Date(task.updated_at).toLocaleString()}</td>
            </tr>;
          })}</tbody>
        </table>
      </div> : <section className="tasks-empty">
        <span>{query ? "No loaded tasks match the filter." : "No verification tasks"}</span>
        {query ? <button className="button" onClick={() => setQuery("")}>Clear filter</button> : null}
      </section>}
      {pageIsCurrent && taskPage.next_cursor ? <div className="row wrap">
        <button className="button" type="button" onClick={loadMore} disabled={tasks.loading}>Load more tasks</button>
      </div> : null}
      {pageIsCurrent && !taskPage.complete && !taskPage.next_cursor ? <p className="muted" role="status">
        More tasks exist, but signed pagination is not configured for this server.
      </p> : null}
    </> : null}
  </section>;
}
