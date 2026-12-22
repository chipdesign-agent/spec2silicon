/**
 * Projects 从当前身份可见的 space grants 聚合，不声称服务端返回了全量项目。
 *
 * 产品口径（本轮按用户要求收口）：**一个项目就是一个工作区**。
 * - 创建项目时同名建出它唯一的工作区，卡片直接进入该工作区，不再让用户先理解
 *   「项目下有 N 个工作区」；
 * - 后端仍是 tenant → project → workspace 三层（run_id 与产物命名空间依赖第三层），
 *   这里只是不再把第三层暴露成选择项；
 * - 历史遗留的多工作区项目如实列出并标注，不隐藏、不假装它们是新规范。
 *
 * 真实报错处理：服务端把字段级原因放在 422 的 `context.errors`，而界面过去只显示
 * `INVALID_REQUEST: 请求校验失败`。现在提交前按后端同一套标识规则拦一道，提交后
 * 把字段级原因摊出来（用户原话：「创建新项目显示检验项目失败」就是这么来的）。
 */
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import type { SpaceViewV3 } from "../api/enterprise";
import { CreateProjectSpace } from "../components/enterprise/CreateProjectSpace";
import { useProductSession } from "../components/ProductSessionContext";
import { RunValue } from "../components/runs/RunValue";
import { useT, useTf } from "../i18n/I18nContext";
import { errorMessage } from "../lib/errors";
import { projectWorkspaceId, primaryWorkspace } from "../lib/projectCreate";
import { workspaceHref } from "../lib/workspaceLink";
import type { ResourceProject } from '../api/enterprise';
import "./ProjectsPage.css";

function ProjectResources() {
  const {client, session} = useProductSession();
  const [rows, setRows] = useState<ResourceProject[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState<ResourceProject['state']>('active');
  async function refresh(row?: ResourceProject, target?: ResourceProject['state']) {
    if (busy) return;
    if (row && target !== 'active' && !window.confirm(
      `${target === 'trash' ? 'Move to recycle bin' : 'Archive'}: ${row.tenant_id}/${row.project_id}? All workspaces will become unavailable until restored. Files and history will be retained.`
    )) return;
    setBusy(true);
    setError('');
    try {
      if (row && target) {
        await client.changeProject(row, target);
        setRows([]);
        session.refresh();
      }
      setRows(await client.resourceProjects());
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }
  const visible = rows.filter(row => row.state === filter);
  return <details className="panel" onToggle={event => { if (event.currentTarget.open) void refresh(); }}>
    <summary>Resource management &amp; recycle bin</summary>
    <div className="stack" aria-busy={busy}>
      <div className="actions">
        {(['active', 'archived', 'trash'] as const).map(key => <button type="button" key={key}
          className={filter === key ? 'button button-primary' : 'button'} aria-pressed={filter === key}
          onClick={() => setFilter(key)}>{{active:'Active', archived:'Archived', trash:'Recycle bin'}[key]} ({rows.filter(r => r.state === key).length})</button>)}
        <button type="button" className="button" disabled={busy} onClick={() => void refresh()}>Refresh</button>
      </div>
      {error && <p className="inline-error" role="alert">{error}</p>}
      {!busy && !error && !visible.length && <p>No managed projects in this view.</p>}
      {visible.map(row => <div key={`${row.tenant_id}/${row.project_id}`} className="page-heading">
        <div><strong>{row.display_name}</strong> · {row.tenant_id}/{row.project_id}
          <p>{row.pending_jobs} unfinished jobs · {row.leases} active leases</p></div>
        <div className="actions">
          {row.state !== 'active' && <button className="button" disabled={busy} onClick={() => void refresh(row, 'active')}>Restore</button>}
          {row.state === 'active' && <button className="button" disabled={busy || !!row.pending_jobs || !!row.leases} onClick={() => void refresh(row, 'archived')}>Archive</button>}
          {row.state !== 'trash' && <button className="button" disabled={busy || !!row.pending_jobs || !!row.leases} onClick={() => void refresh(row, 'trash')}>Move to recycle bin</button>}
        </div>
      </div>)}
    </div>
  </details>;
}

interface ProjectGroup {
  tenant: string;
  tenantName: string;
  project: string;
  projectName: string;
  role: string;
  /** 该项目下用户可访问的工作区；按 1:1 口径主入口取同名的那个。 */
  workspaces: (SpaceViewV3 & { workspace: string })[];
}

/** 卡片主入口：优先同名工作区（1:1 规范），否则退回第一个可访问工作区。 */
function entryWorkspace(group: ProjectGroup): (SpaceViewV3 & { workspace: string }) | null {
  return primaryWorkspace(group.workspaces, group.project);
}

export function ProjectsPage() {
  const { client, session } = useProductSession();
  const t = useT();
  const tf = useTf();
  const [creating, setCreating] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const groups = useMemo(() => {
    const projects = new Map<string, ProjectGroup>();
    for (const space of session.spaces) {
      if (!space.project) continue;
      const key = `${space.tenant}/${space.project}`;
      const withWorkspace = space as SpaceViewV3 & { workspace: string | null };
      const existing = projects.get(key);
      if (existing) {
        if (withWorkspace.workspace && !existing.workspaces.some((item) => item.workspace === withWorkspace.workspace)) {
          existing.workspaces.push(withWorkspace as SpaceViewV3 & { workspace: string });
        }
      } else {
        projects.set(key, {
          tenant: space.tenant,
          tenantName: space.tenant_name,
          project: space.project,
          projectName: space.project_name ?? space.project,
          role: space.role,
          workspaces: withWorkspace.workspace
            ? [withWorkspace as SpaceViewV3 & { workspace: string }]
            : [],
        });
      }
    }
    return Array.from(projects.values());
  }, [session.spaces]);

  /**
   * 只能在**已有授权且达到 project_admin 的团队**里建项目：
   * 团队本身没有创建入口（POST /api/v3/projects 对不存在/不可见的团队返回 404
   * 「作用域不存在或不可见」），所以这里绝不给一个自由文本框让人赌团队名。
   */
  const creatableTenants = useMemo(() => {
    const seen = new Map<string, { tenant: string; name: string }>();
    for (const space of session.spaces) {
      if (space.project !== null) continue;
      if (space.role !== "tenant_admin") continue;
      if (!seen.has(space.tenant)) seen.set(space.tenant, { tenant: space.tenant, name: space.tenant_name || space.tenant });
    }
    return [...seen.values()];
  }, [session.spaces]);
  const canCreate = creatableTenants.length > 0;

  /** 遗留项目还没有工作区时，就地补建它唯一的工作区（仍按 1:1 口径）。 */
  async function ensureWorkspace(group: ProjectGroup) {
    if (creating) return;
    setCreating(true);
    setError(null);
    try {
      await client.createWorkspace({
        tenant: group.tenant,
        project: group.project,
        workspace: projectWorkspaceId(group.project),
        display_name: group.projectName,
      });
      session.refresh();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="stack projects-page">
      <header className="page-heading">
        <div>
          <h1>{t("projects.title")}</h1>
        </div>
        {canCreate ? (
          <button type="button" className="button button-primary" onClick={() => setShowCreate(!showCreate)}>
            {showCreate ? t("common.cancel") : t("projects.newProject")}
          </button>
        ) : null}
      </header>
      {session.error ? <p role="alert" className="inline-error">{errorMessage(session.error)}</p> : null}
      {error ? <p role="alert" className="inline-error">{error}</p> : null}
      {session.loading && !session.data ? <p role="status">{t("projects.loading")}</p> : null}
      {!session.loading && !session.error ? <p className="projects-count" role="status">{groups.length === 1 ? t("projects.countOne") : tf("projects.count", { count: groups.length })}</p> : null}

      {session.data?.roles.some(r => r.role === 'tenant_admin' || r.role === 'project_admin') && <ProjectResources />}
      {showCreate && canCreate ? <CreateProjectSpace close={() => setShowCreate(false)} /> : null}

      {!session.loading && !session.error && groups.length === 0 ? (
        <section className="panel empty-state stack">
          <h2>{t("projects.empty.title")}</h2>
          <p className="muted">{t("projects.empty.subtitle")}</p>
          {canCreate ? (
            <button type="button" className="button button-primary" onClick={() => setShowCreate(true)}>{t("projects.empty.createFirst")}</button>
          ) : (
            <p className="muted">{t("projects.empty.contactAdmin")}</p>
          )}
        </section>
      ) : null}

      {groups.length ? <div className="projects-registry-wrap"><table className="data-table projects-registry">
        <thead><tr><th>{t("projects.column.project")}</th><th>{t("projects.column.workspace")}</th><th>{t("projects.column.role")}</th><th><span className="sr-only">{t("projects.column.actions")}</span></th></tr></thead>
        <tbody>{groups.map((group) => {
          const entry = entryWorkspace(group);
          const extra = entry ? group.workspaces.filter((space) => space.workspace !== entry.workspace) : [];
          const entryHref = entry ? workspaceHref({ tenant: group.tenant, project: group.project, workspace: entry.workspace }) : null;
          return <tr key={`${group.tenant}/${group.project}`}>
            <td><strong className="projects-name"><RunValue value={group.projectName} /></strong><span className="projects-key mono"><RunValue mono value={`${group.tenant}/${group.project}`} /></span></td>
            <td>{entry ? <><span className="projects-workspace-name"><RunValue value={entry.workspace_name ?? entry.workspace} /></span>
              {entry.workspace_name && entry.workspace_name !== entry.workspace ? <span className="projects-workspace-id"><RunValue mono value={entry.workspace} /></span> : null}
              {extra.length ? <details className="projects-extra-workspaces"><summary>{tf("projects.card.legacy", { count: extra.length })}</summary><div>{extra.map((space) => <Link key={space.workspace} to={workspaceHref({ tenant: group.tenant, project: group.project, workspace: space.workspace })}>
                <span>{space.workspace_name ?? space.workspace}</span><code>{space.workspace}</code><span className="muted">{space.role}</span></Link>)}</div></details> : null}</>
              : <span className="muted">{t("projects.card.noWorkspace")}</span>}</td>
            <td><span className="projects-role">{entry?.role ?? group.role}</span></td>
            <td className="projects-action-cell">{entryHref ? <Link className="button button-primary" to={entryHref}>{t("projects.card.openProject")}</Link> :
              <button type="button" className="button button-primary" disabled={creating} onClick={() => void ensureWorkspace(group)}>{t("projects.card.createWorkspace")}</button>}</td>
          </tr>;
        })}</tbody>
      </table></div> : null}
    </div>
  );
}
