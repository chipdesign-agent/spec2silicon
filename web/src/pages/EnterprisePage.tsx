/**
 * 企业控制台（v3）：空间、成员、服务令牌、旧 run 映射与审计。
 *
 * 为什么单独一页：v2 控制台的作用域只有"本 API 实例、全部运行"，无法表达
 * tenant/project/workspace 与角色。v3 的治理动作集中在这里，所有写入仍由
 * 服务端重新授权；前端只按会话里的有效角色禁用明显越权的入口。
 *
 * 会话使用同源 HttpOnly Cookie，未登录（401）时引导统一登录页；
 * v3 未部署（502/503）时明确说明，而不是把空表当成"没有数据"。
 */
import { useContext, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { ApiError } from "../api/shared";
import { createEnterpriseClient } from "../api/enterprise";
import { MemberAccess } from "../components/enterprise/MemberAccess";
import { IdentityUsersPanel } from "../components/enterprise/IdentityUsersPanel";
import { ProductSessionContext } from "../components/ProductSessionContext";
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
import { useI18n } from "../i18n/I18nContext";
import "./AccessWorkbench.css";

type AccessSection = "users" | "workspace" | "tokens" | "legacy" | "provision" | "audit" | "session";

export function EnterprisePage() {
  const { t, lang } = useI18n();
  const [section, setSection] = useState<AccessSection>("workspace");
  const [tokenPending, setTokenPending] = useState(false);
  const client = useMemo(() => createEnterpriseClient(), []);
  const session = useEnterpriseSession(client);
  const authMode = useEnterpriseAuthMode();
  const toasts = useToasts();
  const [params, setParams] = useSearchParams();

  // local_token / none 模式常驻开发警示；登录方式由统一登录页按 health 决定。
  const devNotice = devModeNotice(authMode);
  const devBanner =
    devNotice === null ? null : (
      <p className="dev-mode-banner" role="note">
        {lang === "zh" ? (authMode === "none" ? "开发模式 · 身份认证已关闭，所有请求使用同一账号。" : "开发模式 · 浏览器使用本地账号，CLI 与 CI 可使用本地令牌。仅限可信设备。") : devNotice}
      </p>
    );

  const spaces = useMemo(() => workspaceSpaces(session.spaces), [session.spaces]);
  const product = useContext(ProductSessionContext);
  const space = chooseSpace(spaces, params.get("space") ?? (product?.scope ? spaceKey(product.scope) : null));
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
        title="Access Control"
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
        title="Access Control"
        hint="Governance is served by the enterprise (v3) API."
      >
        {devBanner}
        <p className="muted">
          Sign in to read your spaces, roles and audit history. Nothing is shown before the
          session is verified.
        </p>
        <button type="button" className="button button-primary" onClick={() => session.login()}>
          Sign in
        </button>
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
        title="Access Control"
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
              audit cannot be shown. No legacy fallback was used.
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

  const sections = ["workspace", "users", "tokens", "audit", "session", "provision", "legacy"] as const;
  const sectionLabels = {
    workspace: "access.members", users: "access.users", tokens: "access.tokens", legacy: "access.legacy",
    provision: "access.provision", audit: "access.audit", session: "access.session",
  } as const;

  return (
    <>
      <div className="access-workbench">
        {devBanner}
        <header className="access-header">
          <h1>{t("access.title")}</h1>
          <div className="access-header-actions">
            {spaces.length > 0 && (section === "tokens" || section === "legacy") ? <label className="access-space-picker">
              <span>{t("access.workspace")}</span>
              <select aria-label="Workspace" value={space ? spaceKey(space) : ""}
                disabled={tokenPending} onChange={(event) => selectSpace(event.target.value)}>
                {spaces.map((item) => <option key={spaceKey(item)} value={spaceKey(item)}>{spaceKey(item)}</option>)}
              </select>
            </label> : null}
            {section === "session" ? <button type="button" className="button" onClick={session.refresh} disabled={session.loading}>
              {session.loading ? t("model.refreshing") : t("common.refresh")}
            </button> : null}
          </div>
        </header>
        {session.error ? <p className="inline-error">Refresh failed: {errorMessage(session.error)}</p> : null}
        <nav className="access-section-nav" aria-label="Access administration">
          {sections.filter(item => item !== "users" || data.instance_admin).map((item) => <button type="button" key={item}
            aria-current={section === item ? "page" : undefined} onClick={() => setSection(item)}>
            {t(sectionLabels[item])}{item === "tokens" && tokenPending ? " •" : ""}
          </button>)}
        </nav>
        {tokenPending && section !== "tokens" ? <button type="button" className="button access-token-notice"
          onClick={() => setSection("tokens")}>{t("access.tokenReady")}</button> : null}
        <div className="access-content">
          {section === "workspace" && <MemberAccess client={client} session={data} current={space}
            onChanged={() => { session.refresh(); product?.session.refresh(); }} notify={toasts.push} />}
          {section === "users" && data.instance_admin && <IdentityUsersPanel />}
          {space === null ? (["tokens", "legacy"].includes(section) ?
            <p className="muted">No workspace grant. Create a workspace or request access.</p> : null) : (
            <SpaceGovernance key={spaceKey(space)} client={client} roles={data.roles} subject={data.subject}
              space={space} view={selected} onChanged={session.refresh} notify={toasts.push}
              section={section === "tokens" || section === "legacy" ? section : "hidden"}
              onTokenPendingChange={setTokenPending} />
          )}
          {section === "provision" ? <ProvisioningPanel client={client} roles={data.roles}
            onCreated={session.refresh} onSelect={(next) => { selectSpace(spaceKey(next)); setSection("workspace"); }}
            notify={toasts.push} /> : null}
          {section === "audit" ? <AuditPanel client={client} roles={data.roles} /> : null}
          {section === "session" ? <>
            <Panel title={t("access.session")} actions={<button type="button" className="button"
              onClick={() => { void session.signOut(); }}>{t("model.signOut")}</button>}>
              <dl className="kv access-session-kv">
                <dt>Subject</dt><dd className="mono">{data.subject}</dd>
                <dt>Kind</dt><dd>{data.kind}</dd>
                <dt>Display name</dt><dd>{data.display_name ?? "—"}</dd>
                <dt>Issuer</dt><dd className="mono">{data.issuer || "—"}</dd>
                <dt>Authenticated via</dt><dd>{data.via}</dd>
                <dt>Expires</dt><dd>{data.expires_at ?? "—"}</dd>
                <dt>Role bindings</dt><dd>{data.roles.length}</dd>
              </dl>
            </Panel>
            <Panel title="Space grants">
              {data.spaces.length === 0 ? <p className="muted">No space grants.</p> :
                <div className="table-scroll"><table className="table table-compact">
                  <thead><tr><th>Tenant</th><th>Project</th><th>Workspace</th><th>Role</th><th>Visibility</th></tr></thead>
                  <tbody>{data.spaces.map((item) => <tr key={`${item.tenant}/${item.project ?? "*"}/${item.workspace ?? "*"}/${item.role}`}>
                    <td>{item.tenant}</td><td>{item.project ?? "—"}</td><td>{item.workspace ?? "—"}</td>
                    <td>{item.role}</td><td>{item.visibility ?? "—"}</td>
                  </tr>)}</tbody>
                </table></div>}
            </Panel>
          </> : null}
        </div>
      </div>
      <ToastHost toasts={toasts.toasts} onDismiss={toasts.dismiss} />
    </>
  );
}
