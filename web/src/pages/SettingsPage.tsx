/**
 * 设置中心（阶段 7）：我的连接、模型、执行后端、资源档位、用户令牌与审计入口。
 *
 * 边界：
 * - 会话来自同源 Cookie（v3）：未登录（401）引导 OIDC，未部署（502/503）说明原因，
 *   都不把空表当成"没有配置"；
 * - 个人项只读写会话主体自己的行（owner 由服务端从身份取）；租户项先按会话角色
 *   隐藏入口，服务端仍会再授权，越权由 403 兜底；
 * - 可写性以响应里的 ``writable`` 为准：鉴权关闭时整页只读，写操作由服务端拒绝；
 * - 敏感项只显示末四位提示，表单留空表示沿用旧密文；
 * - 令牌签发与审计明细在 /enterprise，本页只给入口，不重复实现治理面板；
 * - 页面底部保留 v2 部署信息与 Bearer Token 面板：v2/v3 并存期间两套配置各自可见。
 */
import { useCallback, useMemo, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/client";
import { createEnterpriseClient } from "../api/enterprise";
import type {
  ProviderListV3,
  SettingScopeV3,
  SettingValueV3,
  SettingsListV3,
} from "../api/enterprise";
import { apiBaseLabel, useApi } from "../api/provider";
import { BUILD_COMMIT, BUILD_TIME } from "../buildInfo";
import { Panel } from "../components/Panel";
import { ToastHost } from "../components/ToastHost";
import { ProvidersPanel } from "../components/enterprise/ProvidersPanel";
import { SettingsSection } from "../components/enterprise/SettingsPanel";
import { useEnterpriseAction } from "../hooks/useEnterpriseAction";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { devModeNotice, useEnterpriseAuthMode } from "../hooks/useEnterpriseAuthMode";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { useToasts } from "../hooks/useToasts";
import { errorMessage } from "../lib/errors";

interface AdminBundle {
  settings: SettingsListV3;
  providers: ProviderListV3;
}

export function SettingsPage() {
  const client = useMemo(() => createEnterpriseClient(), []);
  const session = useEnterpriseSession(client);
  const authMode = useEnterpriseAuthMode();
  const toasts = useToasts();
  const action = useEnterpriseAction(toasts.push);
  const { baseUrl, token, setToken, signOut } = useApi();
  const [params, setParams] = useSearchParams();
  const [value, setValue] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  // 非 OIDC 模式（local_token / none）常驻开发警示，与 /enterprise 一致。
  const devNotice = devModeNotice(authMode);
  const devBanner =
    devNotice === null ? null : (
      <p className="dev-mode-banner" role="note">
        {devNotice}
      </p>
    );

  const tenants = useMemo(() => {
    const seen = new Set<string>();
    for (const role of session.data?.roles ?? []) {
      seen.add(role.tenant);
    }
    return [...seen].sort();
  }, [session.data]);

  const adminTenants = useMemo(() => {
    const seen = new Set<string>();
    for (const role of session.data?.roles ?? []) {
      if (role.role === "tenant_admin") {
        seen.add(role.tenant);
      }
    }
    return seen;
  }, [session.data]);

  // 深链接 ?tenant= 只接受会话里出现过的租户，非法值回落到第一个可见租户。
  const requested = params.get("tenant");
  const tenant: string | null =
    requested !== null && tenants.includes(requested)
      ? requested
      : (tenants[0] ?? null);
  const canAdmin = tenant !== null && adminTenants.has(tenant);

  const personal = useAbortableLoad<SettingsListV3 | null>(
    (signal) =>
      tenant === null ? Promise.resolve(null) : client.personalSettings(tenant, signal),
    [client, tenant],
  );

  const admin = useAbortableLoad<AdminBundle | null>(
    async (signal) => {
      if (tenant === null || !canAdmin) {
        return null;
      }
      const [settings, providers] = await Promise.all([
        client.adminSettings(tenant, signal),
        client.providers(tenant, signal),
      ]);
      return { settings, providers };
    },
    [client, tenant, canAdmin],
  );

  const refreshAll = useCallback(() => {
    personal.refresh();
    admin.refresh();
  }, [admin.refresh, personal.refresh]);

  const saveSetting = useCallback(
    async (scope: SettingScopeV3, key: string, next: SettingValueV3) => {
      if (tenant === null) {
        return;
      }
      const ok = await action.run(async () => {
        const record = await client.putSetting(tenant, scope, key, next);
        return `Saved ${record.key} (revision ${record.revision})`;
      });
      if (ok) {
        refreshAll();
      }
    },
    [action, client, refreshAll, tenant],
  );

  const clearSetting = useCallback(
    async (scope: SettingScopeV3, key: string) => {
      if (tenant === null) {
        return;
      }
      const ok = await action.run(async () => {
        const result = await client.deleteSetting(tenant, scope, key);
        return `${key} ${result.detail}`;
      });
      if (ok) {
        refreshAll();
      }
    },
    [action, client, refreshAll, tenant],
  );

  const selectTenant = (next: string) => {
    const merged = new URLSearchParams(params);
    merged.set("tenant", next);
    setParams(merged, { replace: true });
  };

  // v2 Bearer Token 面板保留：v2 控制页与 /v2 调用不经过 v3 会话。
  const onSubmitToken = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const next = value.trim();
    if (!next) {
      setMessage("Enter a token value first.");
      return;
    }
    setToken(next);
    setValue("");
    setMessage("Token stored in sessionStorage for this tab.");
  };

  if (session.loading && session.data === null) {
    return (
      <Panel title="Settings" hint="Personal connection and tenant defaults come from the v3 API.">
        {devBanner}
        <p className="muted">Loading the enterprise session…</p>
      </Panel>
    );
  }

  if (session.needsLogin) {
    return (
      <Panel
        title="Settings"
        hint="Settings are served by the enterprise (v3) API and need a verified session."
      >
        {devBanner}
        <p className="muted">
          Sign in with your enterprise account to read your personal connection and the tenant
          defaults you are allowed to manage. Nothing is shown before the session is verified.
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

  const data = session.data;
  if (data === null) {
    const failure = session.error;
    const notDeployed =
      failure instanceof ApiError && (failure.status === 502 || failure.status === 503);
    return (
      <Panel
        title="Settings"
        hint={
          notDeployed
            ? "The enterprise (v3) API is not deployed on this instance."
            : "The enterprise session could not be read."
        }
      >
        {devBanner}
        {notDeployed ? (
          <p className="muted">
            Settings need the enterprise service; the v2 deployment panels below are not shown
            either until the session can be verified.
          </p>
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

  // 任一已加载的列表声明只读，就说明鉴权关闭：整页一条横幅，不需要每个分区重复。
  const readOnly =
    personal.data?.writable === false || admin.data?.settings.writable === false;

  return (
    <>
      <div className="stack">
        {devBanner}
        {readOnly ? (
          <p className="dev-mode-banner" role="note">
            Authentication is disabled: settings and providers are read-only until an
            administrator mode is enabled. Saves are rejected by the server.
          </p>
        ) : null}

        <Panel
          title="Settings"
          hint="Personal connection plus tenant defaults; every write is authorized and audited by the server."
          actions={
            <div className="row">
              {tenants.length > 1 ? (
                <label>
                  <span>Tenant </span>
                  <select
                    value={tenant ?? ""}
                    onChange={(event) => selectTenant(event.target.value)}
                  >
                    {tenants.map((item) => (
                      <option key={item} value={item}>
                        {item}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              <button
                type="button"
                className="button"
                onClick={refreshAll}
                disabled={personal.loading || admin.loading}
              >
                {personal.loading || admin.loading ? "Refreshing…" : "Refresh"}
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
            <dt>Authenticated via</dt>
            <dd>{data.via}</dd>
            <dt>Tenant</dt>
            <dd className="mono">{tenant ?? "—"}</dd>
            <dt>Tenant administrator</dt>
            <dd>{canAdmin ? "yes" : "no"}</dd>
          </dl>
          <p className="muted">
            Personal rows are keyed by your session subject; tenant rows need the tenant
            administrator role. The server re-checks both on every request.
          </p>
        </Panel>

        {tenant === null ? (
          <Panel
            title="Personal connection"
            hint="Personal settings act on the signed-in subject inside one tenant."
          >
            <p className="muted">
              This account has no tenant grant yet. Ask a tenant administrator to add you before
              configuring a personal model connection.
            </p>
          </Panel>
        ) : (
          <>
            {personal.data === null ? (
              <Panel
                title="My connection"
                hint="Only your own row: the owner always comes from the session."
              >
                {personal.error === null ? (
                  <p className="muted">Loading personal settings…</p>
                ) : (
                  <p className="inline-error">{errorMessage(personal.error)}</p>
                )}
                <button
                  type="button"
                  className="button"
                  onClick={personal.refresh}
                  disabled={personal.loading}
                >
                  Retry
                </button>
              </Panel>
            ) : (
              <SettingsSection
                data={personal.data}
                section="connection"
                busy={action.pending}
                onSave={(key, next) => saveSetting("personal", key, next)}
                onClear={(key) => clearSetting("personal", key)}
              />
            )}

            {canAdmin ? (
              admin.data === null ? (
                <Panel
                  title="Tenant settings"
                  hint="Model, backend, resource and token defaults for the whole tenant."
                >
                  {admin.error === null ? (
                    <p className="muted">Loading tenant settings…</p>
                  ) : (
                    <p className="inline-error">{errorMessage(admin.error)}</p>
                  )}
                  <button
                    type="button"
                    className="button"
                    onClick={admin.refresh}
                    disabled={admin.loading}
                  >
                    Retry
                  </button>
                </Panel>
              ) : (
                <>
                  <SettingsSection
                    data={admin.data.settings}
                    section="llm"
                    busy={action.pending}
                    onSave={(key, next) => saveSetting("tenant", key, next)}
                    onClear={(key) => clearSetting("tenant", key)}
                  />

                  <ProvidersPanel
                    client={client}
                    tenant={tenant}
                    data={admin.data.providers}
                    onChanged={admin.refresh}
                    notify={toasts.push}
                  />

                  <SettingsSection
                    data={admin.data.settings}
                    section="backend"
                    busy={action.pending}
                    onSave={(key, next) => saveSetting("tenant", key, next)}
                    onClear={(key) => clearSetting("tenant", key)}
                  />

                  <SettingsSection
                    data={admin.data.settings}
                    section="resources"
                    busy={action.pending}
                    onSave={(key, next) => saveSetting("tenant", key, next)}
                    onClear={(key) => clearSetting("tenant", key)}
                  />

                  <SettingsSection
                    data={admin.data.settings}
                    section="tokens"
                    busy={action.pending}
                    onSave={(key, next) => saveSetting("tenant", key, next)}
                    onClear={(key) => clearSetting("tenant", key)}
                  />

                  <Panel
                    title="Audit"
                    hint="Read-only ledger of settings and provider changes; entries are written by the server."
                  >
                    <p className="muted">
                      Open the <Link to="/enterprise">enterprise console</Link> for the tenant
                      audit trail and for issuing, listing or revoking workspace service tokens.
                      That page also shows the recovery window this page only configures.
                    </p>
                  </Panel>
                </>
              )
            ) : (
              <Panel
                title="Tenant settings"
                hint="Model, backend, resource and token defaults change the whole tenant."
              >
                <p className="muted">
                  Tenant administrator role required. You can still manage your personal
                  connection above; everything else is read-only for your account.
                </p>
              </Panel>
            )}
          </>
        )}

        <Panel
          title="API"
          hint="Resolved at runtime from /config.json; empty means same origin."
        >
          <dl className="kv">
            <dt>Base URL</dt>
            <dd className="mono">{apiBaseLabel(baseUrl)}</dd>
            <dt>Token</dt>
            <dd>{token ? "stored in this tab" : "not set"}</dd>
          </dl>
          <p className="muted">
            The page calls <code>/v2</code> on this origin and the deployment proxies it to the
            console API, so no CORS configuration is needed. If <code>CDA_API_BASE_URL</code>
            points the page at another origin, that origin has to list this page in{" "}
            <code>CHIPDESIGN_V2_CORS_ORIGINS</code>.
          </p>
        </Panel>

        <Panel title="Token" hint="Bearer token for every /v2 route except health.">
          <form className="token-form" onSubmit={onSubmitToken}>
            <label>
              New token
              <input
                type="password"
                autoComplete="off"
                spellCheck={false}
                value={value}
                onChange={(event) => setValue(event.target.value)}
              />
            </label>
            <button type="submit" className="button">
              Save
            </button>
            <button type="button" className="button" onClick={signOut} disabled={!token}>
              Clear
            </button>
          </form>
          {message ? <p className="muted">{message}</p> : null}
          <p className="muted">
            The token is never written to localStorage and never bundled into the build output.
            It authenticates v2 calls only; the panels above use the v3 session cookie.
          </p>
        </Panel>

        <Panel title="About" hint="Build provenance of the running bundle.">
          <dl className="kv">
            <dt>Build commit</dt>
            <dd className="mono">{BUILD_COMMIT}</dd>
            <dt>Build time</dt>
            <dd className="mono">{BUILD_TIME}</dd>
            <dt>API base URL</dt>
            <dd className="mono">{apiBaseLabel(baseUrl)}</dd>
          </dl>
          <p className="muted">
            Built by Vite; the commit and timestamp are injected at build time and can be
            overridden with <code>CDA_BUILD_COMMIT</code> / <code>CDA_BUILD_TIME</code>.
          </p>
        </Panel>
      </div>
      <ToastHost toasts={toasts.toasts} onDismiss={toasts.dismiss} />
    </>
  );
}
