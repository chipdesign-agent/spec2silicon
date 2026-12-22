/** 单实例 OIDC 草稿、真实测试与原子激活界面。 */
import { useEffect, useMemo, useState } from "react";
import { createEnterpriseClient, type EnterpriseClient } from "../../api/enterprise";
import type { AuthOperation, IdentityConfig, OidcDraft, OidcVersion } from "../../api/identity";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { errorMessage } from "../../lib/errors";

const emptyDraft: OidcDraft = { issuer: "", client_id: "", scopes: "openid profile email", groups_claim: "groups", token_auth_method: "client_secret_basic", secret_action: "keep", grants: [] };

export function IdentitySettingsPanel({ client: injected }: { client?: EnterpriseClient }) {
  const client = useMemo(() => injected ?? createEnterpriseClient(), [injected]);
  const health = useAbortableLoad((signal) => client.health(signal), [client]);
  const enterprise = health.data?.auth === "oidc" || health.data?.auth === "local";
  const data = useAbortableLoad<IdentityConfig | null>((signal) => enterprise ? client.identity.config(signal) : Promise.resolve(null), [client, enterprise]);
  const [draft, setDraft] = useState<OidcDraft>(emptyDraft);
  const [mapping, setMapping] = useState("[]");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [connection, setConnection] = useState<AuthOperation | null>(null);
  const [login, setLogin] = useState<AuthOperation | null>(null);
  const [operation, setOperation] = useState<string | null>(() => new URLSearchParams(window.location.search).get("operation"));
  const [history, setHistory] = useState<OidcVersion[]>([]);
  const [rollback, setRollback] = useState("");
  const [proof, setProof] = useState("");
  const version = data.data?.draft?.version;

  useEffect(() => {
    if (data.data) {
      const next = data.data.draft?.config ?? data.data.active?.config ?? emptyDraft;
      setDraft({ ...next, secret_action: "keep", client_secret: "" });
      setMapping(JSON.stringify(next.grants, null, 2));
    }
  }, [data.data]);
  useEffect(() => {
    setConnection((current) => current?.version === version ? current : null);
    setLogin((current) => current?.version === version ? current : null);
  }, [version]);
  useEffect(() => {
    if (!operation) return;
    let cancelled = false;
    const controller = new AbortController();
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const result = await client.identity.operation(operation, controller.signal);
        if (cancelled) return;
        setLogin(result);
        if (["passed", "failed"].includes(result.state)) { setOperation(null); return; }
        if (Date.now() - started > 10 * 60 * 1000) { setFailure("Login test expired. Start a new test."); setOperation(null); return; }
        timer = setTimeout(poll, 1500);
      } catch (error) { if (!cancelled) { setFailure(errorMessage(error)); setOperation(null); } }
    };
    void poll();
    return () => { cancelled = true; controller.abort(); clearTimeout(timer); };
  }, [client, operation]);

  async function run(action: () => Promise<unknown>, refresh = false) {
    if (busy) return;
    setBusy(true); setFailure(null); setNotice(null);
    try { await action(); if (refresh) data.refresh(); } catch (error) { setFailure(errorMessage(error)); }
    finally { setBusy(false); }
  }
  const update = <K extends keyof OidcDraft>(key: K, value: OidcDraft[K]) => setDraft((current) => ({ ...current, [key]: value }));
  const fresh = (result: AuthOperation | null) => result?.state === "passed" && result.version === version && !!result.expires_at && Date.parse(result.expires_at) > Date.now();
  const canActivate = !!version && fresh(connection) && fresh(login);

  return <div className="identity-workbench">
    <header className="identity-header"><h1>Login / SSO</h1><button className="button" onClick={data.refresh} disabled={busy || data.loading}>Refresh</button></header>
    {health.loading ? <p role="status">Checking authentication mode…</p> : null}
    {health.error ? <p role="alert">{errorMessage(health.error)}</p> : null}
    {health.data && !enterprise ? <p role="note">Enterprise identity management requires Local or OIDC mode. Developer and anonymous modes cannot manage instance authentication.</p> : null}
    {data.loading && !data.data ? <p role="status">Loading instance authentication…</p> : null}
    {data.error ? <p role="alert">{errorMessage(data.error)}</p> : null}
    {failure ? <p role="alert">{failure}</p> : null}
    {notice ? <p role="status">{notice}</p> : null}
    {data.data ? <>
      <section className="identity-section"><h2>Current authentication</h2>
        <span className="identity-status">{data.data.active ? data.data.policy.needs_retest ? "Needs retest" : "Active" : data.data.policy.activated_versions.length ? "Disabled" : "Unconfigured"}</span>
        <dl className="identity-fields"><dt>Active SSO</dt><dd>{data.data.active ? `${data.data.active.config.issuer} (${data.data.active.version})` : "Disabled"}</dd>
          <dt>Local sign-in</dt><dd>{data.data.policy.local_enabled ? "Enabled" : "Disabled"}</dd>
          <dt>Recovery</dt><dd>{data.data.recovery_configured ? "Deployment recovery configured" : "Not configured — configure outside the application"}</dd>
          <dt>Draft</dt><dd>{version ?? "No draft"}</dd></dl>
        <div className="identity-actions"><button className="button" disabled={busy} onClick={() => void run(() => client.identity.localEnabled(!data.data!.policy.local_enabled, data.data!.policy.policy_revision), true)}>{data.data.policy.local_enabled ? "Disable local sign-in" : "Enable local sign-in"}</button></div>
        <p>Instance administration does not grant project or EDA execution permissions.</p>
      </section>
      <section className="identity-section"><h2>OIDC draft</h2><p>Saving a draft never changes the active provider. Register both callback URLs with your IdP before testing.</p>
        <form onSubmit={(event) => { event.preventDefault(); void run(async () => {
          const grants = JSON.parse(mapping) as OidcDraft["grants"];
          if (!Array.isArray(grants)) throw new Error("Role mapping must be a JSON array.");
          await client.identity.save({ ...draft, grants }, data.data!.policy.policy_revision);
          setNotice("Draft saved. Run connection and real login tests before activation.");
        }, true); }}>
          <dl className="identity-fields"><dt><label htmlFor="oidc-issuer">Issuer</label></dt><dd><input id="oidc-issuer" value={draft.issuer} onChange={(e) => update("issuer", e.target.value)} required /></dd>
            <dt><label htmlFor="oidc-client">Client ID</label></dt><dd><input id="oidc-client" value={draft.client_id} onChange={(e) => update("client_id", e.target.value)} required /></dd>
            <dt>Client secret</dt><dd><select aria-label="Client secret action" value={draft.secret_action} onChange={(e) => update("secret_action", e.target.value as OidcDraft["secret_action"])}><option value="keep">Keep existing</option><option value="replace">Replace</option><option value="clear">Clear</option></select>
              <input aria-label="New client secret" type="password" autoComplete="off" value={draft.client_secret ?? ""} disabled={draft.secret_action !== "replace"} onChange={(e) => update("client_secret", e.target.value)} />
              <span> {data.data.draft?.secret_present ? data.data.draft.secret_hint : "No secret"}</span></dd>
            <dt>Redirect URI</dt><dd><code>{data.data.redirect_uri}</code> <button className="button" type="button" onClick={() => void run(async () => { await navigator.clipboard.writeText(data.data!.redirect_uri); setNotice("Redirect URI copied."); })}>Copy</button></dd>
            <dt>Login test callback</dt><dd><code>{data.data.test_redirect_uri}</code> <button className="button" type="button" onClick={() => void run(() => navigator.clipboard.writeText(data.data!.test_redirect_uri))}>Copy test URI</button></dd></dl>
          <details><summary>Advanced configuration</summary><dl className="identity-fields">
            <dt>Scopes</dt><dd><input aria-label="Scopes" value={draft.scopes} onChange={(e) => update("scopes", e.target.value)} /></dd>
            <dt>Groups claim</dt><dd><input aria-label="Groups claim" value={draft.groups_claim} onChange={(e) => update("groups_claim", e.target.value)} /></dd>
            <dt>Token auth method</dt><dd><select aria-label="Token auth method" value={draft.token_auth_method} onChange={(e) => update("token_auth_method", e.target.value as OidcDraft["token_auth_method"])}>{["client_secret_basic", "client_secret_post", "none"].map((method) => <option key={method}>{method}</option>)}</select></dd>
            <dt>Project role mapping</dt><dd><textarea aria-label="Project role mapping JSON" rows={6} value={mapping} onChange={(e) => setMapping(e.target.value)} /><p>Explicit group grants only. Unmapped groups have no permissions; these grants never create an instance administrator.</p></dd></dl></details>
          <button className="button button-primary" type="submit" disabled={busy}>Save draft</button>
        </form>
      </section>
      <section className="identity-section"><h2>Verification and activation</h2>
        <div className="identity-actions"><button className="button" disabled={busy || !version} onClick={() => void run(async () => setConnection(await client.identity.connectionTest(version!, crypto.randomUUID())))}>Test connection</button>
          <button className="button" disabled={busy || !version} onClick={() => {
            const popup = window.open("about:blank", "cda-oidc-test");
            void run(async () => { try { const result = await client.identity.loginTest(version!); setOperation(result.operation_id); if (popup) popup.location.href = result.launch_url; else throw new Error("Allow popups to run the login test."); } catch (error) { popup?.close(); throw error; } });
          }}>Test real login</button></div>
        <p>Connection: {connection?.state ?? "Not tested"}. Login: {login?.state ?? "Not tested"}. Evidence expires after 30 minutes.</p>
        {connection?.detail ? <p>{connection.detail}</p> : null}{login?.detail ? <p>{login.detail}</p> : null}
        {connection?.discovery ? <dl className="identity-fields"><dt>Authorization endpoint</dt><dd>{connection.discovery.authorization_endpoint}</dd><dt>Token endpoint</dt><dd>{connection.discovery.token_endpoint}</dd><dt>JWKS URI</dt><dd>{connection.discovery.jwks_uri}</dd><dt>Signing algorithms</dt><dd>{connection.discovery.id_token_signing_alg_values_supported.join(", ")}</dd></dl> : null}
        {login?.subject ? <dl className="identity-fields"><dt>Verified issuer</dt><dd>{login.issuer}</dd><dt>Verified subject</dt><dd>{login.subject}</dd><dt>Role preview</dt><dd><pre>{JSON.stringify(login.roles ?? [], null, 2)}</pre><span>No users, sessions or memberships were changed by this test.</span></dd></dl> : null}
        <label>Reauthenticate before sensitive changes <input type="password" autoComplete="current-password" value={proof} onChange={(e) => setProof(e.target.value)} /></label>
        <button className="button" disabled={busy || !proof} onClick={() => void run(async () => { await client.reauthenticate(proof); setProof(""); setNotice("Reauthenticated for five minutes."); })}>Reauthenticate</button>
        <button className="button" disabled={busy || !data.data.active} onClick={() => void run(async () => { const result = await client.reauthenticateSso(); window.location.assign(result.redirect_url); })}>Reauthenticate with SSO</button>
        <div className="identity-actions"><button className="button button-primary" disabled={busy || !canActivate || !data.data.policy.local_enabled} onClick={() => void run(() => client.identity.transition("activate", data.data!.policy.policy_revision, version!), true)}>Activate verified draft</button>
          <button className="button" disabled={busy || !data.data.active} onClick={() => { if (window.confirm("Disable SSO? Existing SSO sessions will expire. A Local administrator must remain available.")) void run(() => client.identity.transition("disable", data.data!.policy.policy_revision), true); }}>Disable SSO</button>
          <button className="button" disabled={busy} onClick={() => void run(async () => setHistory((await client.identity.versions()).items))}>Load history</button>
          <select aria-label="Rollback version" value={rollback} onChange={(e) => setRollback(e.target.value)}><option value="">Select previously activated version</option>{history.filter((v) => data.data!.policy.activated_versions.includes(v.version)).map((v) => <option key={v.version} value={v.version}>{v.config.issuer} · {v.created_at}</option>)}</select>
          <button className="button" disabled={busy || !rollback} onClick={() => { if (window.confirm("Restore this previous provider? Its historical verification may be stale.")) void run(() => client.identity.transition("rollback", data.data!.policy.policy_revision, rollback), true); }}>Rollback</button></div>
      </section>
    </> : null}
  </div>;
}
