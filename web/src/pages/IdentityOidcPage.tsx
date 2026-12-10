/**
 * OIDC 身份提供方管理页：配置投影、连接测试。
 *
 * 边界：
 * - 读写走设置中心 `identity.oidc_*` 键；本模块只补连接测试；
 * - 连接测试只做 discovery + JWKS 可达性校验，不执行真实登录，不伪造认证成功；
 * - 敏感项只显示末四位，client_secret 永远不出现明文；
 * - 鉴权关闭时整页只读，写操作由服务端 403 兜底。
 */
import { useMemo, useState, type FormEvent } from "react";

import { createEnterpriseClient } from "../api/enterprise";
import type { OidcConfigViewV3, OidcConnectionTestResultV3 } from "../api/enterprise";
import { BUILD_COMMIT, BUILD_TIME } from "../buildInfo";
import { ToastHost } from "../components/ToastHost";
import { SettingsTabs } from "../components/SettingsTabs";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useOperationKey } from "../hooks/useOperationKey";
import { devModeNotice, useEnterpriseAuthMode } from "../hooks/useEnterpriseAuthMode";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { useToasts } from "../hooks/useToasts";
import { errorMessage } from "../lib/errors";

export function IdentityOidcPage() {
  const client = useMemo(() => createEnterpriseClient(), []);
  const session = useEnterpriseSession(client);
  const authMode = useEnterpriseAuthMode();
  const toasts = useToasts();
  const opKey = useOperationKey();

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

  const [selectedTenant, setSelectedTenant] = useState<string | null>(null);
  const tenant = selectedTenant ?? tenants[0] ?? null;
  const canAdmin = tenant !== null && adminTenants.has(tenant);

  const config = useAbortableLoad<OidcConfigViewV3 | null>(
    async (signal) => {
      if (tenant === null || !canAdmin) return null;
      return client.oidcConfig(tenant, signal);
    },
    [client, tenant, canAdmin],
  );

  const [testResult, setTestResult] = useState<OidcConnectionTestResultV3 | null>(null);
  const [testing, setTesting] = useState(false);

  const devNotice = devModeNotice(authMode);

  async function handleTest(event: FormEvent) {
    event.preventDefault();
    if (tenant === null || !canAdmin || testing) return;
    setTesting(true);
    setTestResult(null);
    try {
      const key = opKey.get("oidc-test");
      const result = await client.testOidcConnection(tenant, key);
      setTestResult(result);
      opKey.clear();
    } catch (error) {
      toasts.push("error", `连接测试失败：${errorMessage(error)}`);
    } finally {
      setTesting(false);
    }
  }

  return <div className="stack page">
    <ToastHost toasts={toasts.toasts} onDismiss={toasts.dismiss} />
    <header className="page-heading">
      <div>
        <p className="eyebrow">Settings</p>
        <h1>Login / SSO</h1>
        <p className="muted">Configure your OIDC identity provider and test connection reachability. Sensitive values show only the last four characters.</p>
      </div>
    </header>
    {devNotice ? <p className="dev-mode-banner" role="note">{devNotice}</p> : null}
    <SettingsTabs />
    {tenants.length > 1 ? <label>Tenant <select value={tenant ?? ""} onChange={(e) => setSelectedTenant(e.target.value)}>
      {tenants.map((t) => <option key={t} value={t}>{t}</option>)}
    </select></label> : null}
    {!canAdmin ? <p role="alert">You need tenant admin privileges to view and test OIDC configuration.</p> : null}
    {config.loading ? <p>Loading OIDC configuration…</p> : null}
    {config.error ? <p role="alert">Failed to load: {errorMessage(config.error)}</p> : null}
    {config.data ? <section className="panel stack">
      <h2>Current Configuration</h2>
      <dl>
        <dt>Status</dt>
        <dd>{config.data.configured ? "Configured" : "Not configured"}</dd>
        <dt>Source</dt>
        <dd>{config.data.source}</dd>
        {config.data.issuer ? <><dt>Issuer</dt><dd><code>{config.data.issuer}</code></dd></> : null}
        {config.data.client_id ? <><dt>Client ID</dt><dd><code>{config.data.client_id}</code></dd></> : null}
        {config.data.client_secret_hint ? <><dt>Client Secret</dt><dd><code>…{config.data.client_secret_hint}</code></dd></> : null}
        {config.data.redirect_uri ? <><dt>Redirect URI</dt><dd><code>{config.data.redirect_uri}</code></dd></> : null}
        {config.data.scopes ? <><dt>Scopes</dt><dd><code>{config.data.scopes}</code></dd></> : null}
        {config.data.groups_claim ? <><dt>Groups Claim</dt><dd><code>{config.data.groups_claim}</code></dd></> : null}
        {config.data.token_auth_method ? <><dt>Token Auth Method</dt><dd><code>{config.data.token_auth_method}</code></dd></> : null}
      </dl>
      <p className="muted">Configuration is managed via the Settings Center (<code>identity.oidc_*</code> keys). Use the test button below to verify connectivity.</p>
      <form onSubmit={handleTest}>
        <button type="submit" disabled={testing || !config.data.configured}>
          {testing ? "Testing…" : "Test Connection"}
        </button>
      </form>
      {testResult ? <section className="panel stack">
        <h3>Connection Test Result</h3>
        <dl>
          <dt>State</dt>
          <dd>{testResult.state}</dd>
          <dt>Elapsed</dt>
          <dd>{testResult.elapsed_ms} ms</dd>
          {testResult.issuer ? <><dt>Issuer</dt><dd><code>{testResult.issuer}</code></dd></> : null}
          {testResult.authorization_endpoint ? <><dt>Authorization Endpoint</dt><dd><code>{testResult.authorization_endpoint}</code></dd></> : null}
          {testResult.token_endpoint ? <><dt>Token Endpoint</dt><dd><code>{testResult.token_endpoint}</code></dd></> : null}
          {testResult.jwks_uri ? <><dt>JWKS URI</dt><dd><code>{testResult.jwks_uri}</code></dd></> : null}
          {testResult.detail ? <><dt>Detail</dt><dd>{testResult.detail}</dd></> : null}
        </dl>
      </section> : null}
    </section> : null}
    <p className="muted">Build: {BUILD_COMMIT} · {BUILD_TIME}</p>
  </div>;
}
