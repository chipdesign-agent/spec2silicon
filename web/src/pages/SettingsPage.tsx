/**
 * 设置中心（阶段 7）：我的连接、模型、执行后端、资源档位、用户令牌与审计入口。
 *
 * 边界：
 * - 会话来自同源 Cookie（v3）：未登录（401）引导统一登录页，未部署（502/503）说明原因，
 *   都不把空表当成"没有配置"；
 * - 个人项只读写会话主体自己的行（owner 由服务端从身份取）；租户项先按会话角色
 *   隐藏入口，服务端仍会再授权，越权由 403 兜底；
 * - 可写性以响应里的 ``writable`` 为准：鉴权关闭时整页只读，写操作由服务端拒绝；
 * - 敏感项只显示末四位提示，表单留空表示沿用旧密文；
 * - 令牌签发与审计明细在 /settings/access，本页只给入口，不重复实现治理面板。
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";

import { ApiError } from "../api/shared";
import { createEnterpriseClient } from "../api/enterprise";
import type {
  ProviderListV3,
  SettingValueV3,
  SettingsListV3,
} from "../api/enterprise";
import { Panel } from "../components/Panel";
import { UserAvatar } from "../components/UserAvatar";
import { sessionSubject } from "../components/ProductSessionContext";
import { ToastHost } from "../components/ToastHost";
import { ProvidersPanel } from "../components/enterprise/ProvidersPanel";
import { ModelConnectionsPanel, SettingsSection } from "../components/enterprise/SettingsPanel";
import { useT } from "../i18n/I18nContext";
import { useEnterpriseAction } from "../hooks/useEnterpriseAction";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { devModeNotice, useEnterpriseAuthMode } from "../hooks/useEnterpriseAuthMode";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { useToasts } from "../hooks/useToasts";
import { errorMessage } from "../lib/errors";
import "./ModelSettings.css";

type ModelTab = "connection" | "defaults" | "providers" | "runtime";

interface AdminBundle {
  subject: string;
  settings: SettingsListV3;
  providers: ProviderListV3;
}

export function SettingsPage() {
  const t = useT();
  const client = useMemo(() => createEnterpriseClient(), []);
  const session = useEnterpriseSession(client);
  useEffect(() => {
    window.addEventListener("focus", session.refresh);
    return () => window.removeEventListener("focus", session.refresh);
  }, [session.refresh]);
  const authMode = useEnterpriseAuthMode();
  const toasts = useToasts();
  const action = useEnterpriseAction(toasts.push);
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<ModelTab>(() => params.get("tab") === "runtime" ? "runtime" : "connection");
  const [runtimeSection, setRuntimeSection] = useState<"backend" | "resources" | "tokens" | "identity">(
    () => params.get("section") === "identity" ? "identity" : "backend",
  );

  // local_token / none 模式常驻开发警示，与 /settings/access 一致。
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
  const subject = session.data?.subject ?? "";
  const canAdmin = tenant !== null && adminTenants.has(tenant);
  const [refreshKey, setRefreshKey] = useState(0);
  const [signingOut, setSigningOut] = useState(false);

  const admin = useAbortableLoad<AdminBundle | null>(
    async (signal) => {
      if (tenant === null || !canAdmin) {
        return null;
      }
      const [settings, providers] = await Promise.all([
        client.adminSettings(tenant, signal),
        client.providers(tenant, signal),
      ]);
      if (settings.tenant !== tenant || settings.scope !== "tenant" || providers.tenant !== tenant) {
        throw new Error("Tenant settings identity mismatch.");
      }
      return { subject, settings, providers };
    },
    [client, tenant, subject, canAdmin],
  );

  // 切租户或撤权后不能把旧列表绑定到新租户写入口。
  const adminReady = canAdmin && !admin.error && admin.data?.subject === subject && admin.data.settings.tenant === tenant && admin.data.providers.tenant === tenant;

  const refreshAll = useCallback(() => {
    setRefreshKey((key) => key + 1);
    admin.refresh();
  }, [admin.refresh]);

  const saveSetting = useCallback(
    async (key: string, next: SettingValueV3) => {
      if (tenant === null || !adminReady || admin.loading) {
        return;
      }
      const ok = await action.run(async () => {
        const record = await client.putSetting(tenant, "tenant", key, next);
        return `Saved ${record.key} (revision ${record.revision})`;
      });
      if (ok) {
        refreshAll();
      }
    },
    [action, client, refreshAll, tenant, adminReady, admin.loading],
  );

  const clearSetting = useCallback(
    async (key: string) => {
      if (tenant === null || !adminReady || admin.loading) {
        return;
      }
      const ok = await action.run(async () => {
        const result = await client.deleteSetting(tenant, "tenant", key);
        return `${key} ${result.detail}`;
      });
      if (ok) {
        refreshAll();
      }
    },
    [action, client, refreshAll, tenant, adminReady, admin.loading],
  );

  const selectTenant = (next: string) => {
    const merged = new URLSearchParams(params);
    merged.set("tenant", next);
    setParams(merged, { replace: true });
  };

  if (signingOut || (session.loading && session.data === null)) {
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
          Sign in to read your personal connection and the tenant defaults you are allowed to
          manage. Nothing is shown before the session is verified.
        </p>
        <button type="button" className="button button-primary" onClick={() => session.login()}>
          Sign in
        </button>
      </Panel>
    );
  }

  const data = session.data;
  if (data === null || session.error) {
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
            Settings need the enterprise service. Sign in and retry after the v3 API is available.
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
  const readOnly = authMode === "none" || (adminReady && admin.data?.settings.writable === false);

  const activeTab = canAdmin || tab === "connection" ? tab : "connection";
  const sections = ["connection", ...(canAdmin ? ["defaults", "providers", "runtime"] as const : [])] as const;
  const labels: Record<ModelTab, string> = {
    connection: "model.connection", defaults: "model.defaults", providers: "model.providers", runtime: "model.runtime",
  };
  const adminSection = (section: "llm" | "backend" | "resources" | "tokens" | "identity") =>
    section === "identity" ? <Navigate to="/settings/identity" replace /> : admin.data && adminReady ? (
      <SettingsSection key={section} data={admin.data.settings} section={section}
        busy={action.pending || admin.loading}
        onSave={saveSetting}
        onClear={clearSetting} />
    ) : null;

  return (
    <>
      <div className="model-settings-workbench">
        {devBanner}
        {readOnly ? <p className="dev-mode-banner" role="note">
          Authentication is disabled: settings and providers are read-only until an administrator mode is enabled.
        </p> : null}
        <header className="model-settings-header">
          <div className="model-settings-title"><h1>{t("model.title")}</h1>
            <div className="user-identity model-session"><UserAvatar name={sessionSubject(data)} />
                          <span className="model-session-name" title={sessionSubject(data)}>{sessionSubject(data)}</span></div>
          </div>
          <div className="model-settings-actions">
            {tenants.length > 1 ? <label className="model-tenant">{t("model.tenant")}
              <select aria-label={t("model.tenant")} value={tenant ?? ""} onChange={(event) => selectTenant(event.target.value)}>
                {tenants.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </label> : null}
            <button type="button" className="button" onClick={refreshAll} disabled={admin.loading}>
              {admin.loading ? t("model.refreshing") : t("common.refresh")}
            </button>
            <details className="model-session-menu">
              <summary>{t("model.session")}</summary>
              <div className="model-session-popover">
                <span>{t("model.authVia")} {data.via}</span>
                <button type="button" className="button" onClick={() => {
                  setSigningOut(true);
                  void session.signOut().catch(() => toasts.push("error", "Sign-out failed")).finally(() => setSigningOut(false));
                }}>{t("model.signOut")}</button>
              </div>
            </details>
          </div>
        </header>
        <nav className="model-section-nav" aria-label="AI model settings">
          {sections.map((section) => <button key={section} type="button"
            aria-current={activeTab === section ? "page" : undefined}
            onClick={() => setTab(section)}>{section === "connection" ? "My AI Connections" : section === "providers" ? "Organization Models" : t(labels[section])}</button>)}
        </nav>
        <div className="model-settings-content" key={`${tenant ?? "none"}:${subject}`}>
          {activeTab === "connection" ? (
            tenant === null ? <p className="muted">No tenant grant. Ask an administrator to add this account.</p> :
              <ModelConnectionsPanel key={refreshKey} client={client} tenant={tenant} subject={subject} />
          ) : !adminReady || admin.data === null ? (
            <section className="model-load-state">
              {admin.error === null ? <p>{t("model.loadingTenant")}</p> :
                <p className="inline-error">{errorMessage(admin.error)}</p>}
              <button type="button" className="button" onClick={admin.refresh} disabled={admin.loading}>{t("model.retry")}</button>
            </section>
          ) : activeTab === "defaults" ? <>
            {adminSection("llm")}
            <details className="model-policy">
              <summary>{t("model.policy")}</summary>
              <p>Debug freezes the initiating account, model connection and revision. A frozen Plan can require an explicitly selected company model.</p>
              <p>{t("model.policyFreeze")}</p>
              <p>{t("model.policyReplay")}</p>
            </details>
          </> : activeTab === "providers" ? (
            <ProvidersPanel client={client} tenant={tenant!}
              data={{ ...admin.data.providers, writable: admin.data.providers.writable && !admin.loading }}
              onChanged={admin.refresh} notify={toasts.push} />
          ) : <>
            <nav className="model-subnav" aria-label="Runtime and access settings">
              {(["backend", "resources", "tokens", "identity"] as const).map((section) =>
                <button key={section} type="button" className="button"
                  aria-current={runtimeSection === section ? "page" : undefined}
                  onClick={() => setRuntimeSection(section)}>
                  {t({ backend: "model.backend", resources: "model.resources", tokens: "model.tokens", identity: "model.identity" }[section])}
                </button>)}
            </nav>
            {adminSection(runtimeSection)}
            <div className="model-related-links">
              <Link className="button" to="/settings/identity">Login / SSO console</Link>
              <Link className="button" to="/settings/workspace/members">Workspace settings</Link>
            </div>
          </>}
          {!canAdmin && activeTab === "connection" && tenant !== null ?
            <p className="model-access-note">{t("model.adminRequired")}</p> : null}
        </div>
      </div>
      <ToastHost toasts={toasts.toasts} onDismiss={toasts.dismiss} />
    </>
  );
}
