/** Projects 从当前身份可见的 space grants 聚合，不声称服务端返回了全量项目。 */
import { useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import type { SpaceViewV3 } from "../api/enterprise";
import { useProductSession } from "../components/ProductSessionContext";
import { useT, useTf } from "../i18n/I18nContext";
import { errorMessage } from "../lib/errors";
import { workspaceHref } from "../lib/workspaceLink";

interface ProjectGroup {
  tenant: string;
  tenantName: string;
  project: string;
  projectName: string;
  role: string;
  workspaces: SpaceViewV3[];
}

export function ProjectsPage() {
  const { client, session } = useProductSession();
  const t = useT();
  const tf = useTf();
  const [creating, setCreating] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<string | null>(null);
  const groups = useMemo(() => {
    const projects = new Map<string, ProjectGroup>();
    for (const space of session.spaces) {
      if (!space.project) continue;
      const key = `${space.tenant}/${space.project}`;
      const existing = projects.get(key);
      if (existing) {
        if (space.workspace && !existing.workspaces.some((item) => item.workspace === space.workspace)) {
          existing.workspaces.push(space);
        }
      } else {
        projects.set(key, {
          tenant: space.tenant,
          tenantName: space.tenant_name,
          project: space.project,
          projectName: space.project_name ?? space.project,
          role: space.role,
          workspaces: space.workspace ? [space] : [],
        });
      }
    }
    return Array.from(projects.values());
  }, [session.spaces]);
  const canCreate = session.spaces.some((space) => space.project === null && space.role !== "viewer");

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (creating) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const tenant = String(data.get("tenant") ?? "").trim();
    const project = String(data.get("project") ?? "").trim();
    const displayName = String(data.get("display_name") ?? "").trim();
    if (!tenant || !project) return;
    setCreating(true);
    setError(null);
    setCreated(null);
    try {
      await client.createProject({ tenant, project, display_name: displayName || undefined });
      setCreated(tf("projects.create.success", { name: project }));
      form.reset();
      setShowCreate(false);
      session.refresh();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="stack">
      <header className="page-heading">
        <div>
          <p className="eyebrow">{t("projects.eyebrow")}</p>
          <h1>{t("projects.title")}</h1>
          <p className="muted">{t("projects.subtitle")}</p>
        </div>
        {canCreate ? (
          <button type="button" className="button button-primary" onClick={() => setShowCreate(!showCreate)}>
            {showCreate ? t("common.cancel") : t("projects.newProject")}
          </button>
        ) : null}
      </header>
      {session.error ? <p role="alert" className="inline-error">{errorMessage(session.error)}</p> : null}
      {created ? <p role="status" className="inline-success">{created}</p> : null}
      {session.loading && !session.data ? <p role="status">{t("projects.loading")}</p> : null}

      {showCreate && canCreate ? (
        <form className="panel stack project-create" onSubmit={(event) => void createProject(event)}>
          <div>
            <h2>{t("projects.create.title")}</h2>
            <p className="muted">{t("projects.create.subtitle")}</p>
          </div>
          <div className="form-grid">
            <label>{t("projects.create.tenant")}<input name="tenant" required maxLength={64} placeholder={t("projects.create.tenantPlaceholder")} /></label>
            <label>{t("projects.create.projectKey")}<input name="project" required maxLength={64} placeholder={t("projects.create.projectKeyPlaceholder")} /></label>
            <label>{t("projects.create.displayName")}<input name="display_name" maxLength={128} placeholder={t("projects.create.displayNamePlaceholder")} /></label>
          </div>
          {error ? <p role="alert" className="inline-error">{error}</p> : null}
          <button type="submit" className="button button-primary" disabled={creating}>
            {creating ? t("projects.create.creating") : t("projects.create.submit")}
          </button>
        </form>
      ) : null}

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

      <div className="project-grid">
        {groups.map((group) => (
          <article key={`${group.tenant}/${group.project}`} className="panel project-card">
            <header>
              <p className="eyebrow">{group.tenantName}</p>
              <h2>{group.projectName}</h2>
              <p className="muted mono">{group.tenant}/{group.project}</p>
              <Link className="button button-primary" to={`/projects/${encodeURIComponent(group.tenant)}/${encodeURIComponent(group.project)}`}>
                {t("projects.card.openProject")}
              </Link>
            </header>
            <div className="stack">
              <p className="muted">{tf("projects.card.workspaces", { count: group.workspaces.length })} · {group.role}</p>
              {group.workspaces.map((space) => {
                const scope = { tenant: space.tenant, project: space.project!, workspace: space.workspace! };
                return (
                  <Link key={space.workspace} className="workspace-card" to={workspaceHref(scope)} aria-label={`${space.workspace_name}, ${space.role}`}>
                    <span><strong>{space.workspace_name}</strong><small>{space.role}</small></span>
                    <span aria-hidden="true">→</span>
                  </Link>
                );
              })}
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}
