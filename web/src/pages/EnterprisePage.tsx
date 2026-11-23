/**
 * 企业控制台（v3）：空间、成员、服务令牌、旧 run 映射与审计。
 *
 * 为什么单独一页：v2 控制台的作用域只有"本 API 实例、全部运行"，无法表达
 * tenant/project/workspace 与角色。v3 的治理动作集中在这里，所有写入仍由
 * 服务端重新授权；前端只按会话里的有效角色禁用明显越权的入口。
 *
 * 会话使用同源 HttpOnly Cookie，未登录（401）时引导整页跳转 OIDC；
 * v3 未部署（502/503）时明确说明，而不是把空表当成"没有数据"。
 */
import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import { ApiError } from "../api/client";
import { createEnterpriseClient } from "../api/enterprise";
import { AuditPanel } from "../components/enterprise/AuditPanel";
import { ProvisioningPanel } from "../components/enterprise/ProvisioningPanel";
import { SpaceGovernance } from "../components/enterprise/SpaceGovernance";
import { Panel } from "../components/Panel";
import { ToastHost } from "../components/ToastHost";
import { devModeNotice, useEnterpriseAuthMode } from "../hooks/useEnterpriseAuthMode";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { useToasts } from "../hooks/useToasts";
import { chooseSpace, spaceKey, workspaceSpaces } from "../lib/canvasScope";
import { errorMessage } from "../lib/errors";

export function EnterprisePage() {
  const client = useMemo(() => createEnterpriseClient(), []);
  const session = useEnterpriseSession(client);
  const authMode = useEnterpriseAuthMode();
  const toasts = useToasts();
  const [params, setParams] = useSearchParams();

  // 非 OIDC 模式（local_token / none）常驻开发警示，刷新与错误页也在。
  const devNotice = devModeNotice(authMode);
  const devBanner =
    devNotice === null ? null : (
      <p className="dev-mode-banner" role="note">
        {devNotice}
      </p>
    );

  const spaces = useMemo(() => workspaceSpaces(session.spaces), [session.spaces]);
  const space = chooseSpace(spaces, params.get("space"));
  const selected = useMemo(() => {
    if (space === null) {
      return null;
    }
    const key = spaceKey(space);
    return session.spaces.find((item) => {
      if (item.project === null || item.workspace === null) {
        return false;
      }
      return spaceKey({ tenant: item.tenant, project: item.project, workspace: item.workspace }) === key;
    }) ?? null;
  }, [session.spaces, space]);

  const selectSpace = (next: string) => {
    const merged = new URLSearchParams(params);
    merged.set("space", next);
    setParams(merged, { replace: true });
  };

  if (session.loading && session.data === null) {
    return (
      <Panel
        title="Enterprise console"
        hint="Spaces, roles and audit come from the v3 API."
      >
        {devBanner}
        <p className="muted">Loading the enterprise session…</p>
      </Panel>
    );
  }

  if (session.needsLogin) {
    return (
      <Panel
        title="Enterprise console"
        hint="Governance is served by the enterprise (v3) API."
      >
        {devBanner}
        <p className="muted">
          Sign in with your enterprise account to read your spaces and roles. Nothing is shown
          before the session is verified.
        </p>
        {devNotice === null ? (
          <button type="button" className="button" onClick={() => session.login()}>
            Sign in with SSO
          </button>
        ) : (
          <p className="muted">
            SSO is not used in this mode. Protected API calls need an Authorization header
            (CLI or CI); the browser console stays read-only until a session cookie exists.
          </p>
        )}
      </Panel>
    );
  }

  // 刷新失败时 useAbortableLoad 仍保留上一份会话：只有完全没有数据才接管整页，
  // 否则在会话面板里显示错误，避免一次瞬时失败把可用控制台换成错误页。
  const data = session.data;
  if (data === null) {
    const failure = session.error;
    const notDeployed =
      failure instanceof ApiError && (failure.status === 502 || failure.status === 503);
    return (
      <Panel
        title="Enterprise console"
        hint={
          notDeployed
            ? "The enterprise (v3) API is not deployed on this instance."
            : "The enterprise session could not be read."
        }
      >
        {devBanner}
        {notDeployed ? (
          <>
            <p className="muted">
              The enterprise service is not available on this instance, so spaces, members and
              audit cannot be shown. The v2 control pages keep working.
            </p>
            <details className="canvas-fold">
              <summary>Technical detail</summary>
              <p className="muted mono">
                /api/v3 answered {failure.status} ({failure.code}): {failure.message}
              </p>
            </details>
          </>
        ) : failure === null ? (
          <p className="muted">No session payload was returned.</p>
        ) : (
          <p className="inline-error">{errorMessage(failure)}</p>
        )}
        <button type="button" className="button" onClick={session.refresh}>
          Retry
        </button>
      </Panel>
    );
  }

  return (
    <>
      <div className="stack">
        {devBanner}
        <Panel
          title="Enterprise session"
          hint="Verified from the same-origin session cookie; the console never stores the session token."
          actions={
            <div className="row">
              <button
                type="button"
                className="button"
                onClick={session.refresh}
                disabled={session.loading}
              >
                {session.loading ? "Refreshing…" : "Refresh"}
              </button>
              <button
                type="button"
                className="button"
                onClick={() => {
                  void session.signOut();
                }}
              >
                Sign out
              </button>
            </div>
          }
        >
          <dl className="kv">
            <dt>Subject</dt>
            <dd className="mono">{data.subject}</dd>
            <dt>Kind</dt>
            <dd>{data.kind}</dd>
            <dt>Display name</dt>
            <dd>{data.display_name ?? "—"}</dd>
            <dt>Issuer</dt>
            <dd className="mono">{data.issuer || "—"}</dd>
            <dt>Authenticated via</dt>
            <dd>{data.via}</dd>
            <dt>Expires</dt>
            <dd>{data.expires_at ?? "—"}</dd>
            <dt>Role bindings</dt>
            <dd>{data.roles.length}</dd>
          </dl>
          {data.via === "service_token" ? (
            <p className="muted">
              This session authenticates with a service token rather than an interactive SSO
              session. Actions are authorized against this service principal's own grants; the
              token value itself is never shown here.
            </p>
          ) : null}
          {session.error ? (
            <p className="inline-error">
              Refresh failed, showing the last verified session: {errorMessage(session.error)}
            </p>
          ) : null}
        </Panel>

        <Panel
          title="Spaces"
          hint="Every grant you hold; the effective role is the highest binding covering that scope."
        >
          {data.spaces.length === 0 ? (
            <p className="muted">
              No space grants yet. A project admin has to add you to a workspace, or create one
              below if you are a developer on a project.
            </p>
          ) : (
            <div className="table-scroll">
              <table className="table table-compact">
                <thead>
                  <tr>
                    <th>Tenant</th>
                    <th>Project</th>
                    <th>Workspace</th>
                    <th>Role</th>
                    <th>Visibility</th>
                  </tr>
                </thead>
                <tbody>
                  {data.spaces.map((item) => (
                    <tr
                      key={`${item.tenant}/${item.project ?? "*"}/${item.workspace ?? "*"}/${item.role}`}
                    >
                      <td className="mono">{item.tenant}</td>
                      <td className="mono">{item.project ?? "—"}</td>
                      <td className="mono">{item.workspace ?? "—"}</td>
                      <td>
                        <span className="badge badge-info">{item.role}</span>
                      </td>
                      <td className="muted">{item.visibility ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {spaces.length === 0 ? null : spaces.length === 1 && space !== null ? (
            <p className="muted mono">{spaceKey(space)}</p>
          ) : (
            <div className="row">
              <label>
                <span>Workspace </span>
                <select
                  value={space === null ? "" : spaceKey(space)}
                  onChange={(event) => selectSpace(event.target.value)}
                >
                  {spaces.map((item) => {
                    const key = spaceKey(item);
                    return (
                      <option key={key} value={key}>
                        {key}
                      </option>
                    );
                  })}
                </select>
              </label>
            </div>
          )}
        </Panel>

        {space === null ? (
          <Panel
            title="Workspace governance"
            hint="Members, tokens and legacy mappings act on one project workspace."
          >
            <p className="muted">
              This account has no workspace-scoped grant. Governance panels appear once a project
              administrator adds you to a workspace.
            </p>
          </Panel>
        ) : (
          <SpaceGovernance
            key={spaceKey(space)}
            client={client}
            roles={data.roles}
            subject={data.subject}
            space={space}
            view={selected}
            onChanged={session.refresh}
            notify={toasts.push}
          />
        )}

        <ProvisioningPanel
          client={client}
          roles={data.roles}
          onCreated={session.refresh}
          onSelect={(next) => selectSpace(spaceKey(next))}
          notify={toasts.push}
        />

        <AuditPanel client={client} roles={data.roles} />
      </div>
      <ToastHost toasts={toasts.toasts} onDismiss={toasts.dismiss} />
    </>
  );
}
