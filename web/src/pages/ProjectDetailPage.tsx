/**
 * Project Detail：Project 产品属性、真实计数、可访问工作区、Recent Designs、
 * Needs Attention、Recent Results 与 Project 级活动流。
 *
 * 只展示服务端真实支持的能力：metadata 由 IDE v1 Project 契约读写（If-Match），
 * 成员与授权仍在 Access 设置页；计数与最近列表都来自实时投影，不前端推算。
 */
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import type { SpaceViewV3 } from "../api/enterprise";
import type { IdeDesignView } from "../api/ideDesigns";
import type { IdeProjectStatus } from "../api/ideProjects";
import { ApiError } from "../api/shared";
import type { LogicalRunView, WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { useProductSession } from "../components/ProductSessionContext";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { projectRole, roleAtLeast } from "../lib/enterpriseRoles";
import { workspaceHref } from "../lib/workspaceLink";

type Overview = Awaited<ReturnType<WorkspaceClient["overview"]>>;

interface Rollup {
  space: SpaceViewV3 & { workspace: string };
  scope: { tenant: string; project: string; workspace: string };
  overview: PromiseSettledResult<Overview>;
  designs: PromiseSettledResult<{ items: IdeDesignView[] }>;
}

function message(cause: unknown): string {
  if (cause instanceof ApiError) return `${cause.code || "REQUEST_FAILED"} (${cause.status})`;
  return cause instanceof Error ? cause.message : "Request failed.";
}

function byNewest<T>(items: T[], createdAt: (item: T) => string): T[] {
  return [...items].sort((left, right) => new Date(createdAt(right)).getTime() - new Date(createdAt(left)).getTime());
}

export function ProjectDetailPage() {
  const { tenant = "", project = "" } = useParams();
  const { client, session } = useProductSession();
  const ref = useMemo(() => ({ tenant, project }), [tenant, project]);
  const ide = useMemo(() => client.ideProject(ref), [client, ref]);
  // 与服务端 Action.EDIT_PROJECT 的 PROJECT_ADMIN 门槛一致；越权仍由服务端 403 兜底。
  const canEdit = roleAtLeast(projectRole(session.data?.roles ?? [], tenant, project), "project_admin");
  const workspaces = useMemo(() => session.spaces.filter(
    (space): space is SpaceViewV3 & { workspace: string } =>
      space.tenant === tenant && space.project === project && space.workspace !== null,
  ), [session.spaces, tenant, project]);
  const workspaceKey = workspaces.map((space) => space.workspace).join("\n");

  const loaded = useAbortableLoad(async (signal) => {
    const [view, activities] = await Promise.all([ide.project(signal), ide.activities(50, signal)]);
    return { view, activities };
  }, [ide]);
  // 每个可访问工作区各取一次权威 overview 与设计首页；单个失败不能伪装成“没有数据”。
  const rollup = useAbortableLoad(async (signal): Promise<Rollup[] | null> => {
    if (session.loading) return null;
    return Promise.all(workspaces.map(async (space) => {
      const scope = { tenant, project, workspace: space.workspace };
      const [overview, designs] = await Promise.allSettled([
        client.workspace(scope).overview(signal),
        client.ide(scope).listDesigns({ limit: 5, sort: "created_at:desc" }, signal),
      ]);
      return { space, scope, overview, designs };
    }));
  }, [client, tenant, project, workspaceKey, session.loading]);

  const [description, setDescription] = useState("");
  const [status, setStatus] = useState<IdeProjectStatus>("active");
  const [notice, setNotice] = useState("");
  const action = useAction();

  useEffect(() => {
    if (!loaded.data) return;
    setDescription(loaded.data.view.body.metadata.description);
    setStatus(loaded.data.view.body.metadata.status);
  }, [loaded.data]);

  function reload(note: string) {
    setNotice(note);
    loaded.refresh();
    rollup.refresh();
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const etag = loaded.data?.view.etag;
    if (!etag) {
      setNotice("The project response carried no ETag, so its metadata cannot be changed safely.");
      return;
    }
    const body = { schema: 1 as const, description, status };
    void action.perform(() => ide.patchProject(body, etag), (saved) => {
      reload(`Saved project metadata v${saved.body.metadata_version}.`);
    });
  }

  const view = loaded.data?.view.body ?? null;
  const activities = loaded.data?.activities.items ?? [];
  const rollups = rollup.data ?? [];
  const failed = rollups.flatMap((entry) => [
    entry.overview.status === "rejected" ? { workspace: entry.scope.workspace, what: "workspace overview", cause: entry.overview.reason } : null,
    entry.designs.status === "rejected" ? { workspace: entry.scope.workspace, what: "design list", cause: entry.designs.reason } : null,
  ]).filter((item): item is { workspace: string; what: string; cause: unknown } => item !== null);
  const recentDesigns = byNewest(rollups.flatMap((entry) => entry.designs.status === "fulfilled"
    ? entry.designs.value.items.map((item) => ({ item, scope: entry.scope })) : []), (entry) => entry.item.created_at).slice(0, 5);
  const runsOf = (key: "in_progress" | "recent_failures" | "recent_results") => byNewest(rollups.flatMap((entry) =>
    entry.overview.status === "fulfilled" ? entry.overview.value[key].map((run) => ({ run, scope: entry.scope })) : []),
  (entry) => entry.run.created_at).slice(0, 5);
  const attention = runsOf("in_progress");
  const failures = runsOf("recent_failures");
  const results = runsOf("recent_results");
  const stale = action.error instanceof ApiError && (action.error.status === 412 || action.error.status === 409);

  function runList(items: { run: LogicalRunView; scope: Rollup["scope"] }[], empty: string) {
    if (!items.length) return <p>{empty}</p>;
    return <ul className="plain-list">{items.map(({ run, scope }) => <li key={run.run_id}>
      <Link to={`${workspaceHref(scope)}/runs/${encodeURIComponent(run.run_id)}`}>{run.run_id}</Link>
      {" · "}{run.state}{" · "}{run.workflow_id}@{run.workflow_version}{" · "}{new Date(run.created_at).toLocaleString()}
    </li>)}</ul>;
  }

  return <section className="stack">
    <nav aria-label="Project breadcrumb" className="row wrap"><Link to="/projects">← Projects</Link></nav>
    <CapabilityNotice error={loaded.error} onRetry={loaded.refresh} capability="Project metadata" />
    {loaded.loading && !view ? <p role="status">Loading project…</p> : null}
    {view ? <>
      <header className="page-heading"><div>
        <p className="eyebrow">{tenant}</p>
        <h1>{view.display_name || project}</h1>
        <p className="muted">{view.metadata.description || "No description."}</p>
      </div>
      <button type="button" className="button" onClick={() => reload("")} disabled={loaded.loading}>Refresh project</button>
      </header>
      <CapabilityNotice error={action.error} capability="Project update" />
      {stale ? <p role="alert">This project changed since it was read. Reload and retry.</p> : null}
      <p role="status">{notice}</p>

      <section className="panel stack" aria-labelledby="project-attributes">
        <h2 id="project-attributes">Project attributes</h2>
        <dl>
          <dt>Project key</dt><dd><code>{view.project_id}</code></dd>
          <dt>Tenant</dt><dd><code>{view.tenant_id}</code></dd>
          <dt>Status</dt><dd>{view.metadata.status}</dd>
          <dt>Owner</dt><dd>{view.owner_subject ?? "none"}</dd>
          <dt>Metadata version</dt><dd>{view.metadata_version}</dd>
          <dt>Designs in this project</dt><dd>{view.design_count}</dd>
          <dt>Workspaces in this project</dt><dd>{view.workspace_count}</dd>
          <dt>Created</dt><dd>{new Date(view.created_at).toLocaleString()}</dd>
          <dt>Last metadata update</dt><dd>{view.updated_at ? `${new Date(view.updated_at).toLocaleString()} · ${view.updated_by ?? "unknown"}` : "never"}</dd>
        </dl>
      </section>

      <section className="panel stack" aria-labelledby="project-edit">
        <h2 id="project-edit">Edit project metadata</h2>
        {!canEdit ? <p role="status">Your role can read this project but cannot change its metadata.</p> : null}
        <form className="stack" onSubmit={save}>
          <label>Description <textarea value={description} maxLength={2000} rows={4}
            disabled={!canEdit || action.busy} onChange={(event) => setDescription(event.target.value)} /></label>
          <label>Status <select value={status} disabled={!canEdit || action.busy}
            onChange={(event) => setStatus(event.target.value as IdeProjectStatus)}>
            <option value="active">Active</option>
            <option value="archived">Archived</option>
          </select></label>
          <button disabled={!canEdit || action.busy}>Save project metadata</button>
        </form>
      </section>

      <section className="panel stack" aria-labelledby="project-workspaces">
        <h2 id="project-workspaces">Workspaces you can access</h2>
        {workspaces.length ? <ul className="plain-list">{workspaces.map((space) => <li key={space.workspace}>
          <Link to={workspaceHref({ tenant, project, workspace: space.workspace })}>{space.workspace_name ?? space.workspace}</Link>
          {" · "}<code>{space.workspace}</code>{" · "}{space.role}{space.visibility ? ` · ${space.visibility}` : ""}
        </li>)}</ul> : <p>No accessible workspace in this project.</p>}
        <p className="muted">Members and role grants are managed in <Link to="/settings/access">Access settings</Link>.</p>
      </section>

      <CapabilityNotice error={rollup.error} onRetry={rollup.refresh} capability="Workspace rollup" />
      {rollup.loading && !rollup.data ? <p role="status">Loading workspaces…</p> : null}
      {failed.map((item) => <p key={`${item.workspace}:${item.what}`} role="alert" className="inline-error">
        Could not load the {item.what} of {item.workspace}: {message(item.cause)}
      </p>)}

      <section className="panel stack" aria-labelledby="project-designs">
        <h2 id="project-designs">Recent designs</h2>
        {recentDesigns.length ? <ul className="plain-list">{recentDesigns.map(({ item, scope }) => <li key={item.design_id}>
          <Link to={`${workspaceHref(scope)}/designs/${encodeURIComponent(item.design_id)}/overview`}>
            {item.display_name || item.design_key}
          </Link>
          {" · "}<code>{item.design_key}</code>{" · top "}<code>{item.top_module}</code>
          {" · "}{item.head_seq ? `Revision ${item.head_seq}` : "No committed revision"}{" · "}{scope.workspace}
        </li>)}</ul> : <p>No design has been created in the workspaces you can access.</p>}
      </section>

      <section className="panel stack" aria-labelledby="project-attention">
        <h2 id="project-attention">Needs attention</h2>
        <h3>In progress</h3>
        {runList(attention, "No run is currently in progress.")}
        <h3>Recent failures</h3>
        {runList(failures, "No recent failure was reported by the workspace overview.")}
      </section>

      <section className="panel stack" aria-labelledby="project-results">
        <h2 id="project-results">Recent results</h2>
        {runList(results, "No published result yet.")}
      </section>

      <section className="panel stack" aria-labelledby="project-activity">
        <h2 id="project-activity">Activity</h2>
        <p className="muted">Project-level audit entries only; the raw audit context is not rendered here.</p>
        {activities.length ? <ul className="plain-list">{activities.map((item) => <li key={item.audit_id}>
          {new Date(item.created_at).toLocaleString()}{" · "}{item.subject}{" · "}{item.action}
          {" · "}{item.target_type} <code>{item.target_id}</code>{" · "}{item.outcome}
        </li>)}</ul> : <p>No project-level activity has been recorded yet.</p>}
      </section>
    </> : null}
  </section>;
}
