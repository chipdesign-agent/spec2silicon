/**
 * 空间供给面板（v3）：创建项目与工作区。
 *
 * 表单始终只提交用户显式输入的 ID；是否放行由服务端授权决定。
 * 前端按团队层/项目层有效角色禁用明显越权的提交，并在按钮下方说明门槛，
 * 避免出现"点了必然 403"的无效按钮。
 */
import { useMemo, useState, type FormEvent } from "react";

import type { EnterpriseClient, RoleViewV3, SpaceRefV3, VisibilityV3 } from "../../api/enterprise";
import { useEnterpriseAction, type NotifyFn } from "../../hooks/useEnterpriseAction";
import { projectRole, roleAtLeast, tenantRole, visibleTenants } from "../../lib/enterpriseRoles";
import { Panel } from "../Panel";
import { useT } from "../../i18n/I18nContext";

interface ProvisioningPanelProps {
  client: EnterpriseClient;
  roles: readonly RoleViewV3[];
  onCreated: () => void;
  onSelect: (space: SpaceRefV3) => void;
  notify: NotifyFn;
}

export function ProvisioningPanel({
  client,
  roles,
  onCreated,
  onSelect,
  notify,
}: ProvisioningPanelProps) {
  const t = useT();
  const [mode, setMode] = useState<"project" | "workspace">("project");
  const projectAction = useEnterpriseAction(notify);
  const workspaceAction = useEnterpriseAction(notify);

  const tenants = useMemo(() => visibleTenants(roles), [roles]);

  const [projectTenant, setProjectTenant] = useState("");
  const [projectId, setProjectId] = useState("");
  const [projectName, setProjectName] = useState("");

  const [wsTenant, setWsTenant] = useState("");
  const [wsProject, setWsProject] = useState("");
  const [wsId, setWsId] = useState("");
  const [wsOwner, setWsOwner] = useState("");
  const [wsVisibility, setWsVisibility] = useState<VisibilityV3>("private");

  // 服务端 _scope_id 会把 ID 统一转小写；前端提前归一，避免建完后 URL 里的空间键匹配不上。
  const normalizeId = (value: string) => value.trim().toLowerCase();
  const projectTenantId = normalizeId(projectTenant);
  const projectIdValue = normalizeId(projectId);
  const wsTenantId = normalizeId(wsTenant);
  const wsProjectId = normalizeId(wsProject);
  const wsIdValue = normalizeId(wsId);
  const canCreateProject = roleAtLeast(tenantRole(roles, projectTenantId), "tenant_admin");
  const canCreateWorkspace = roleAtLeast(
    projectRole(roles, wsTenantId, wsProjectId),
    "developer",
  );

  const onCreateProject = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const ok = await projectAction.run(async () => {
      const result = await client.createProject({
        tenant: projectTenantId,
        project: projectIdValue,
        display_name: projectName.trim(),
      });
      return `Project ${result.detail}: ${projectTenantId}/${projectIdValue}`;
    });
    if (ok) {
      setProjectId("");
      setProjectName("");
      onCreated();
    }
  };

  const onCreateWorkspace = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const workspaceId = wsIdValue;
    const ok = await workspaceAction.run(async () => {
      const result = await client.createWorkspace({
        tenant: wsTenantId,
        project: wsProjectId,
        workspace: workspaceId,
        owner: wsOwner.trim() === "" ? undefined : wsOwner.trim(),
        visibility: wsVisibility,
      });
      return `Workspace ${result.detail}: ${wsTenantId}/${wsProjectId}/${workspaceId}`;
    });
    if (ok) {
      setWsId("");
      setWsOwner("");
      onCreated();
      onSelect({ tenant: wsTenantId, project: wsProjectId, workspace: workspaceId });
    }
  };

  return (
    <Panel
      title={t("access.provision")}
    >
      <datalist id="enterprise-visible-tenants">
        {tenants.map((item) => (
          <option key={item} value={item} />
        ))}
      </datalist>

      <div className="access-section-nav" role="group" aria-label="Provisioning type">
        <button type="button" aria-pressed={mode === "project"} onClick={() => setMode("project")}>{t("access.newProject")}</button>
        <button type="button" aria-pressed={mode === "workspace"} onClick={() => setMode("workspace")}>{t("access.newWorkspace")}</button>
      </div>
      {mode === "project" ? <>
      <form className="token-form" onSubmit={(event) => void onCreateProject(event)}>
        <label>
          Tenant
          <input
            value={projectTenant}
            onChange={(event) => setProjectTenant(event.target.value)}
            placeholder="acme"
            list="enterprise-visible-tenants"
            spellCheck={false}
          />
        </label>
        <label>
          Project
          <input
            value={projectId}
            onChange={(event) => setProjectId(event.target.value)}
            placeholder="fifo"
            spellCheck={false}
          />
        </label>
        <label>
          Display name
          <input
            value={projectName}
            onChange={(event) => setProjectName(event.target.value)}
            placeholder="FIFO designs"
            maxLength={200}
          />
        </label>
        <button
          type="submit"
          className="button"
          disabled={!canCreateProject || projectIdValue === "" || projectAction.pending}
        >
          {projectAction.pending ? "Creating…" : "Create project"}
        </button>
      </form>
      {!canCreateProject ? (
        <p className="muted">Creating projects requires tenant_admin on the typed tenant.</p>
      ) : null}
      {projectAction.error ? <p className="inline-error">{projectAction.error}</p> : null}
      </> : <>
      <form className="token-form" onSubmit={(event) => void onCreateWorkspace(event)}>
        <label>
          Tenant
          <input
            value={wsTenant}
            onChange={(event) => setWsTenant(event.target.value)}
            placeholder="acme"
            list="enterprise-visible-tenants"
            spellCheck={false}
          />
        </label>
        <label>
          Project
          <input
            value={wsProject}
            onChange={(event) => setWsProject(event.target.value)}
            placeholder="fifo"
            spellCheck={false}
          />
        </label>
        <label>
          Workspace
          <input
            value={wsId}
            onChange={(event) => setWsId(event.target.value)}
            placeholder="alice-sandbox"
            spellCheck={false}
          />
        </label>
        <label>
          Owner (optional)
          <input
            value={wsOwner}
            onChange={(event) => setWsOwner(event.target.value)}
            placeholder="user:alice (default: you)"
            spellCheck={false}
          />
        </label>
        <label>
          Visibility
          <select
            value={wsVisibility}
            onChange={(event) => setWsVisibility(event.target.value as VisibilityV3)}
          >
            <option value="private">private</option>
            <option value="shared">shared</option>
          </select>
        </label>
        <button
          type="submit"
          className="button"
          disabled={!canCreateWorkspace || wsIdValue === "" || workspaceAction.pending}
        >
          {workspaceAction.pending ? "Creating…" : "Create workspace"}
        </button>
      </form>
      {!canCreateWorkspace ? (
        <p className="muted">
          Creating workspaces requires developer on the typed project. Assigning an owner other than
          yourself additionally requires project_admin.
        </p>
      ) : null}
      {workspaceAction.error ? <p className="inline-error">{workspaceAction.error}</p> : null}
      </>}
      <details className="access-help"><summary>Identifier rules</summary>
        <p>IDs are 1–24 lowercase letters, digits, underscores or dashes.</p>
      </details>
    </Panel>
  );
}
