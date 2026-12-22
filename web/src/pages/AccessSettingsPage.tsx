/** 个人、工作区与管理员设置共用已验证的产品会话，不建立第二份权限状态。 */
import { useEffect, useState, type ReactNode } from "react";
import { SettingsDialog } from "../components/SettingsDialog";
import { Link, NavLink, useLocation, useSearchParams } from "react-router-dom";
import type { ServiceTokenCreatedV3, SpaceRefV3, SpaceViewV3 } from "../api/enterprise";
import type { AuditRow, SessionRow, SettingsPageResult, TokenRow } from "../api/accessSettings";
import { sessionSubject, useProductSession } from "../components/ProductSessionContext";
import { UserAvatar } from "../components/UserAvatar";
import { CompactSelect } from "../components/CompactSelect";
import { spaceLabel } from "../lib/workspaceDisplay";
import { MemberAccess } from "../components/enterprise/MemberAccess";
import { IdentityUsersPanel } from "../components/enterprise/IdentityUsersPanel";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { useI18n } from "../i18n/I18nContext";
import { projectRole, roleAtLeast, auditTenants } from "../lib/enterpriseRoles";
import { spaceKey } from "../lib/canvasScope";
import { formatTimestamp } from "../lib/format";
import { errorMessage } from "../lib/errors";
import { workspaceHref } from "../lib/workspaceLink";
import "./AccessSettingsPage.css";

function useCopy() {
  const { lang } = useI18n();
  return (en: string, zh: string) => lang === "zh" ? zh : en;
}
const roleLabels: Record<string, string> = { viewer: "Read only", developer: "Run & edit", project_admin: "Project administrator", tenant_admin: "Team administrator" };
function spaceName(space: SpaceViewV3) { return space.workspace_name || space.project_name || space.workspace || space.project || space.tenant_name || space.tenant; }

/** 依赖改变立即隐藏旧页；过期请求不会把旧空间数据填入新页面。 */
function usePages<T>(key: string, loader: (cursor: string, signal: AbortSignal) => Promise<SettingsPageResult<T>>) {
  const [state, setState] = useState<{ key: string; data: SettingsPageResult<T> | null; error: unknown; loading: boolean }>({ key, data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  const [cursor, setCursor] = useState({ key, value: "" });
  const currentCursor = cursor.key === key ? cursor.value : "";
  useEffect(() => {
    const controller = new AbortController();
    setState(old => ({ key, data: old.key === key && currentCursor ? old.data : null, error: null, loading: true }));
    loader(currentCursor, controller.signal).then(data => {
      if (!controller.signal.aborted) setState(old => ({ key, data: { ...data, items: currentCursor && old.key === key ? [...(old.data?.items ?? []), ...data.items] : data.items }, error: null, loading: false }));
    }).catch(error => { if (!controller.signal.aborted) setState(old => ({ ...old, key, error, loading: false })); });
    return () => controller.abort();
  // loader 的闭包由身份、过滤条件与 scope key 唯一确定。
  }, [key, currentCursor, tick]);
  const visible = state.key === key ? state : { key, data: null, error: null, loading: true };
  return { ...visible, refresh: () => { setCursor({ key, value: "" }); setTick(x => x + 1); }, more: () => setCursor({ key, value: visible.data?.next_cursor ?? "" }) };
}

function PageStatus<T>({ page, empty }: { page: ReturnType<typeof usePages<T>>; empty: string }) {
  return <>
    {page.error ? <CapabilityNotice error={page.error} capability="Settings" onRetry={page.refresh} /> : null}
    {page.loading && !page.data ? <p role="status">Loading…</p> : null}
    {!page.loading && !page.error && page.data?.items.length === 0 ? <p className="settings-empty">{empty}</p> : null}
    {page.data && !page.data.complete ? <p role="note">Only the first page is available. Pagination requires a server cursor signing key.</p> : null}
    {page.data ? <div className="settings-page-footer"><span>{page.data.items.length} of {page.data.total}</span>
      {page.data.has_more ? <button className="button" disabled={page.loading} onClick={page.more}>Load more</button> : null}</div> : null}
  </>;
}

export function AccessSettingsPage({ embedded = false }: { embedded?: boolean }) {
  const { client, session, scope } = useProductSession();
  const tr = useCopy();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const [tokenPending, setTokenPending] = useState(false);
  const data = session.data;
  const entries = session.spaces.filter((s): s is SpaceViewV3 & SpaceRefV3 => !!s.project && !!s.workspace);
  const requested = params.get("space") || (scope ? spaceKey(scope) : "");
  const selected = entries.find(s => spaceKey(s) === requested) ?? entries[0] ?? null;
  const current: SpaceRefV3 | null = selected ? { tenant: selected.tenant, project: selected.project, workspace: selected.workspace } : null;
  const section = location.pathname.split("/").at(-1) || "members";
  const tenants = data ? auditTenants(data.roles) : [];
  const historyAllowed = entries.some(s => roleAtLeast(projectRole(data?.roles ?? [], s.tenant, s.project), "project_admin") && roleAtLeast(s.role, "developer"));
  const groups = [
    { label: tr("Personal", "个人"), items: [["account/security", tr("Security", "安全")], ["account/access", tr("My access", "我的访问权限")]] },
    { label: tr("Workspace", "工作区"), items: [["workspace/members", tr("Members", "成员")], ["workspace/tokens", tr("Service tokens", "服务令牌")]] },
    { label: tr("Administration", "管理"), items: [
      ...(data?.instance_admin ? [["admin/users", tr("Users", "用户")]] : []),
      ...(data?.instance_admin || tenants.length ? [["admin/audit", tr("Audit log", "审计日志")]] : []),
      ...(historyAllowed ? [["admin/history", tr("History import", "历史导入")]] : []),
    ] },
  ];
  if (session.needsLogin) return <section className="panel"><h1>{tr("Settings", "设置")}</h1><p>Sign in to manage your account and workspace.</p><button className="button" onClick={() => session.login()}>Sign in</button></section>;
  if (!data) return <section className="panel"><h1>{tr("Settings", "设置")}</h1>{session.error ? <CapabilityNotice capability="Account" error={session.error} onRetry={session.refresh} /> : <p>Loading account…</p>}</section>;
  const isWorkspace = location.pathname.includes("/workspace/");
  return <div className={embedded ? "settings-access-content" : "settings-layout"}>
    {embedded ? null : <aside className="settings-navigation"><h1>{tr("Settings", "设置")}</h1><nav aria-label="Settings">
      {groups.filter(group => group.items.length).map(group => <section key={group.label}><h2>{group.label}</h2>
        {group.items.map(([path, label]) => <NavLink key={path} to={`/settings/${path}${params.toString() ? "?" + params : ""}`}>{label}</NavLink>)}</section>)}
      <Link className="settings-back" to="/projects">← {tr("Back to projects", "返回项目")}</Link>
    </nav></aside>}
    <section className="settings-body">
      {session.error ? <CapabilityNotice capability="Account refresh" error={session.error} onRetry={session.refresh} /> : null}
      {isWorkspace && section !== "members" ? <div className="settings-context"><span>{tr("Workspace", "工作区")}</span>
        <CompactSelect label="Workspace" value={selected ? spaceKey(selected) : ""} disabled={tokenPending}
          onChange={space => setParams({ space })} options={entries.map(s => {
            const label = spaceLabel(s);
            return { value: spaceKey(s), label: label.primary, detail: label.secondary !== label.primary ? label.secondary : undefined };
          })} />
      </div> : null}
      <div key={`${data.subject}:${section}:${current ? spaceKey(current) : "personal"}`}>
        {section === "security" ? <SecuritySettings /> : null}
        {section === "access" ? <MyAccess /> : null}
        {section === "members" ? <><SettingsHeading title={tr("Members", "成员")} hint={tr("Manage who can read and work in this workspace.", "管理谁可以查看和使用工作区。")}/>
          <MemberAccess client={client} session={data} current={current} notify={() => undefined} onChanged={session.refresh} /></> : null}
        {section === "tokens" ? current && selected ? <TokenSettings space={current} view={selected} pending={setTokenPending} /> : <NoWorkspace /> : null}
        {section === "users" ? data.instance_admin ? <AdminUsers /> : <p>Instance administrator access is required.</p> : null}
        {section === "audit" ? <AuditSettings /> : null}
        {section === "history" ? historyAllowed ? <HistorySettings /> : <p>History import requires project administration and a direct workspace write grant.</p> : null}
      </div>
    </section>
  </div>;
}
function SettingsHeading({ title, hint, children }: { title: string; hint: string; children?: ReactNode }) {
  return <header className="settings-heading"><div><h1>{title}</h1><p>{hint}</p></div>{children}</header>;
}
function NoWorkspace() { return <div className="settings-empty"><p>No workspace is available.</p><Link to="/projects">Create a project or ask your project administrator for access.</Link></div>; }

function TokenSettings({ space, view, pending }: { space: SpaceRefV3; view: SpaceViewV3; pending: (value: boolean) => void }) {
  const { client, session } = useProductSession();
  const tr = useCopy();
  const canManage = !!session.data && roleAtLeast(view.role, "developer") &&
    (view.owner === session.data.subject || roleAtLeast(projectRole(session.data.roles, space.tenant, space.project), "project_admin"));
  const page = usePages<TokenRow>(`${spaceKey(space)}:${canManage}`, (cursor, signal) => canManage ? client.access.tokens(space, cursor, signal) : Promise.resolve({ items: [], total: 0, count: 0, next_cursor: null, has_more: false, complete: true }));
  const [creating, setCreating] = useState(false);
  const [issued, setIssued] = useState<ServiceTokenCreatedV3 | null>(null);
  const [copied, setCopied] = useState(false);
  const [name, setName] = useState("");
  const [role, setRole] = useState<"viewer" | "developer">("developer");
  const [days, setDays] = useState("90");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [revoking, setRevoking] = useState<TokenRow | null>(null);
  const [detail, setDetail] = useState<TokenRow | null>(null);
  useEffect(() => { pending(!!issued || busy); return () => pending(false); }, [issued, busy, pending]);
  useEffect(() => {
    if ((!issued || copied) && !busy) return;
    const before = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    const navigate = (e: MouseEvent) => { if ((e.target as Element)?.closest("a[href]") && !window.confirm(busy ? "A token request is in progress. Leaving may discard the new token value. Leave?" : "The token is shown once. Leave and discard this value?")) { e.preventDefault(); e.stopPropagation(); } };
    window.addEventListener("beforeunload", before); document.addEventListener("click", navigate, true);
    return () => { window.removeEventListener("beforeunload", before); document.removeEventListener("click", navigate, true); };
  }, [issued, busy, copied]);
  async function issue() {
    if (busy || !name.trim()) return;
    setBusy(true); setError("");
    try { setIssued(await client.access.issue(space, { name: name.trim(), role, ttl_s: Number(days) * 86400 })); setCopied(false); page.refresh(); }
    catch (cause) { setError(errorMessage(cause)); } finally { setBusy(false); }
  }
  async function revoke() {
    if (!revoking || busy) return;
    setBusy(true); setError("");
    try { await client.revokeServiceToken(revoking.token_id); setRevoking(null); page.refresh(); }
    catch (cause) { setError(errorMessage(cause)); } finally { setBusy(false); }
  }
  const close = () => { if (busy) return; if (issued && !copied && !window.confirm("You have not copied this token. Discard it?")) return; setIssued(null); setCreating(false); setName(""); setError(""); };
  return <>
    <SettingsHeading title={tr("Service tokens", "服务令牌")} hint={tr("Connect CI and automation to this workspace. Tokens cannot manage members.", "为工作区接入 CI 与自动化。令牌不能管理成员。") }>
      {canManage ? <button className="button button-primary" onClick={() => setCreating(true)}>{tr("Create service token", "创建服务令牌")}</button> : null}
    </SettingsHeading>
    {!canManage ? <p>Ask the workspace owner or a project administrator to manage service tokens.</p> : null}
    {error && !creating && !revoking ? <p role="alert" className="inline-error">{error}</p> : null}
    <div className="settings-toolbar"><button className="button" disabled={page.loading} onClick={page.refresh}>{tr("Refresh", "刷新")}</button></div>
    {page.data && !page.error ? <div className="table-scroll"><table className="table settings-table"><thead><tr><th>Name</th><th>Permissions</th><th>Status</th><th>Created / Expires</th><th>Last used</th><th>Created by</th><th>Actions</th></tr></thead><tbody>
      {page.data.items.map(row => <tr key={row.token_id}><td><button className="link-button" onClick={() => setDetail(row)}>{row.name}</button></td><td>{roleLabels[row.role] || row.role}</td><td><span className={`settings-status ${row.status}`}>{row.status}</span></td><td>{formatTimestamp(row.created_at)}<small>{formatTimestamp(row.expires_at)}</small></td><td>{row.last_used_at ? formatTimestamp(row.last_used_at) : "Never"}</td><td>{row.issued_by}</td><td>{canManage && !["expired", "revoked"].includes(row.status) ? <button className="link-button danger" onClick={() => { setError(""); setRevoking(row); }}>Revoke</button> : "—"}</td></tr>)}
    </tbody></table></div> : null}
    {canManage ? <PageStatus page={page} empty="No service tokens yet. Create a token to connect your automation." /> : null}
    {creating ? <SettingsDialog title={issued ? "Copy your token" : "Create service token"} close={close} busy={busy}>
      {issued ? <div className="settings-form"><p>This value is shown only once. Store it securely before closing.</p><code className="settings-secret">{issued.token}</code>
        <button className="button button-primary" onClick={() => { void navigator.clipboard.writeText(issued.token).then(() => setCopied(true)).catch(() => setError("Copy failed. Select the token and copy it manually.")); }}>{copied ? "Copied" : "Copy token"}</button>
        <label><input type="checkbox" checked={copied} onChange={e => setCopied(e.target.checked)} />I have stored this token securely.</label>
        <p>Expires {formatTimestamp(issued.expires_at)}</p><button className="button" onClick={close}>Done</button></div> : <form className="settings-form" onSubmit={e => { e.preventDefault(); void issue(); }}>
        <label>Name<input autoComplete="off" required maxLength={200} value={name} onChange={e => setName(e.target.value)} placeholder="Production CI" /></label>
        <fieldset><legend>Permissions</legend>{(["viewer", "developer"] as const).map(item => <label className="settings-choice" key={item}><input type="radio" name="token-role" checked={role === item} onChange={() => setRole(item)} /><span>{roleLabels[item]}<small>{item === "viewer" ? "Read designs, runs and artifacts." : "Read, edit and run verification in this workspace."}</small></span></label>)}</fieldset>
        <label>Expiration<select value={days} onChange={e => setDays(e.target.value)}>{[7, 30, 90].map(d => <option key={d} value={d}>{d} days</option>)}</select></label><p className="muted">Tokens with the same name share a service identity and token quota. Revoking may have a recovery cooldown.</p>
        <footer><button type="button" className="button" onClick={close}>Cancel</button><button className="button button-primary" disabled={busy || !name.trim()}>{busy ? "Creating…" : "Create token"}</button></footer>
      </form>}{error ? <p role="alert" className="inline-error">{error}</p> : null}
    </SettingsDialog> : null}
    {revoking ? <SettingsDialog title="Revoke service token" close={() => setRevoking(null)} busy={busy}><p>Automation using {revoking.name} will lose access. This cannot be undone.</p>{error ? <p role="alert">{error}</p> : null}<footer><button className="button" disabled={busy} onClick={() => setRevoking(null)}>Cancel</button><button className="button button-danger" disabled={busy} onClick={() => void revoke()}>Revoke token</button></footer></SettingsDialog> : null}
    {detail ? <SettingsDialog drawer title={detail.name} close={() => setDetail(null)}><dl className="kv"><dt>Service identity</dt><dd>{detail.subject}</dd><dt>Token ID</dt><dd>{detail.token_id}</dd><dt>Workspace</dt><dd>{detail.scope_key}</dd></dl><p>The secret cannot be recovered. Create a new token if you have lost it.</p></SettingsDialog> : null}
  </>;
}

function SecuritySettings() {
  const { client, session } = useProductSession();
  const tr = useCopy();
  const page = usePages<SessionRow>(session.data!.subject, (cursor, signal) => client.access.sessions(cursor, signal));
  const [target, setTarget] = useState<SessionRow | "others" | null>(null);
  const [password, setPassword] = useState(false);
  const [current, setCurrent] = useState(""); const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  async function remove() {
    if (!target || busy) return;
    setBusy(true); setError("");
    try { if (target === "others") await client.access.revokeOthers(); else await client.access.revokeSession(target.session_id); setTarget(null); page.refresh(); }
    catch (cause) { setError(errorMessage(cause)); } finally { setBusy(false); }
  }
  const method = session.data!.auth_method || session.data!.via;
  return <><SettingsHeading title={tr("Security", "安全")} hint={tr("Manage your sign-in and sessions on this platform.", "管理本平台的登录方式和会话。")}/>
    <section className="settings-card"><h2>{tr("Sign-in", "登录方式")}</h2><div className="settings-summary"><div className="user-identity"><UserAvatar name={sessionSubject(session.data!)} size="large" />
      <div className="user-identity-copy"><strong title={sessionSubject(session.data!)}>{sessionSubject(session.data!)}</strong><small>{method === "oidc" ? "Single sign-on" : method}</small></div></div>
      {method === "local" ? <button className="button" onClick={() => setPassword(true)}>Change password</button> : <p className="muted">{method === "oidc" ? "Your password is managed by your identity provider." : "Password changes are not available for this sign-in method."}</p>}</div></section>
    <section className="settings-card"><div className="settings-summary"><h2>{tr("Active sessions", "活动会话")}</h2><button className="button" onClick={page.refresh} disabled={page.loading}>Refresh</button><button className="button" disabled={!page.data || page.loading} onClick={() => setTarget("others")}>Sign out other sessions</button></div>
      <p className="muted">This only signs out ChipDesign sessions, not your identity provider.</p>
      {page.data && !page.error ? page.data.items.map(row => <div key={row.session_id} className="settings-session"><div><strong>{row.user_agent || "Unknown browser"}</strong>{row.current ? <span className="settings-status active">Current session</span> : null}<small>{row.method} · {row.status}</small><p>Started {formatTimestamp(row.created_at)} · Last active {formatTimestamp(row.last_seen_at)}</p><small>Expires {formatTimestamp(row.expires_at)}</small></div>
        {row.status === "active" ? <button className="button" onClick={() => { if (row.current) void session.signOut(); else setTarget(row); }}>Sign out</button> : null}</div>) : null}
      <PageStatus page={page} empty="No device sessions are available." /></section>
    {target ? <SettingsDialog title="Sign out sessions" close={() => setTarget(null)} busy={busy}><p>{target === "others" ? "Other ChipDesign sessions will be signed out. Your current session will remain active." : "This session will lose access to ChipDesign."}</p>{error ? <p role="alert">{error}</p> : null}<footer><button className="button" disabled={busy} onClick={() => setTarget(null)}>Cancel</button><button className="button button-danger" disabled={busy} onClick={() => void remove()}>Confirm sign out</button></footer></SettingsDialog> : null}
    {password ? <SettingsDialog title="Change password" close={() => { setPassword(false); setCurrent(""); setNext(""); }} busy={busy}><form className="settings-form" onSubmit={e => { e.preventDefault(); if (busy) return; setBusy(true); setError(""); void client.changePassword(current, next).then(() => { setCurrent(""); setNext(""); setPassword(false); session.refresh(); }).catch(cause => setError(errorMessage(cause))).finally(() => setBusy(false)); }}><label>Current password<input type="password" autoComplete="current-password" required value={current} onChange={e => setCurrent(e.target.value)} /></label><label>New password<input type="password" autoComplete="new-password" minLength={12} maxLength={1024} required value={next} onChange={e => setNext(e.target.value)} /></label><p>You will need to sign in again after changing your password.</p>{error ? <p role="alert">{error}</p> : null}<button className="button button-primary" disabled={busy}>Save password</button></form></SettingsDialog> : null}
  </>;
}

function MyAccess() {
  const { session } = useProductSession(); const tr = useCopy(); const data = session.data!;
  return <><SettingsHeading title={tr("My access", "我的访问权限")} hint={tr("Your permissions are assigned by workspace owners and administrators.", "您的权限由工作区所有者和管理员分配。")}/>
    <section className="settings-card"><div className="user-identity"><UserAvatar name={sessionSubject(data)} size="large" />
      <div className="user-identity-copy"><h2 title={sessionSubject(data)}>{sessionSubject(data)}</h2><p>{data.instance_admin ? "Instance administrator · project permissions are separate." : "Member"}</p></div></div><details><summary>Account details</summary><dl className="kv"><dt>Account ID</dt><dd>{data.subject}</dd><dt>Issuer</dt><dd>{data.issuer || "—"}</dd><dt>Authentication</dt><dd>{data.auth_method || data.via}</dd></dl></details></section>
    <div className="settings-access-list">{data.spaces.map((s, i) => <section className="settings-card" key={`${s.tenant}/${s.project}/${s.workspace}/${i}`}><div className="settings-summary"><h2>{spaceName(s)}</h2><span className="settings-status">{roleLabels[s.role] || s.role}</span></div><p>{s.workspace ? s.visibility === "private" ? "Private · ordinary access is owner-only." : "Project members can read. Editing requires a direct workspace grant." : "Project and team roles do not unlock other people's private workspaces."}</p>
      {s.workspace && s.project ? <Link to={workspaceHref({ tenant: s.tenant, project: s.project, workspace: s.workspace })}>Open workspace</Link> : null}<details><summary>Permission details</summary><code>{s.tenant}/{s.project || "—"}/{s.workspace || "—"}</code><p>Owner: {s.owner || "—"}</p>{data.roles.filter(r => r.tenant === s.tenant && (!r.project || r.project === s.project) && (!r.workspace || r.workspace === s.workspace)).map((r, index) => <p key={index}>{roleLabels[r.role] || r.role} · {r.level}</p>)}</details></section>)}</div>
    {!data.spaces.length ? <NoWorkspace /> : null}</>;
}

function AuditSettings() {
  const { client, session } = useProductSession(); const tr = useCopy(); const data = session.data!;
  const tenants = auditTenants(data.roles);
  const [domain, setDomain] = useState(tenants.length ? "workspace" : "authentication");
  const [tenant, setTenant] = useState(tenants[0] || "");
  const [draft, setDraft] = useState<Record<string, string>>({ q: "", subject: "", outcome: "", action: "", since: "", until: "" });
  const [filters, setFilters] = useState<Record<string, string>>({}); const [detail, setDetail] = useState<AuditRow | null>(null);
  const allowed = domain === "authentication" ? data.instance_admin : tenants.includes(tenant);
  const key = JSON.stringify([data.subject, domain, tenant, filters]);
  const page = usePages<AuditRow>(key, (cursor, signal) => allowed ? client.access.audit(domain, { ...filters, ...(domain === "workspace" ? { tenant } : {}) }, cursor, signal) : Promise.resolve({ items: [], total: 0, count: 0, next_cursor: null, has_more: false, complete: true }));
  return <><SettingsHeading title={tr("Audit log", "审计日志")} hint={tr("Review authorization decisions and identity events separately.", "分别查看授权裁决与身份事件。")}/>
    <nav className="settings-tabs" aria-label="Audit source">{tenants.length ? <button className="button" aria-pressed={domain === "workspace"} onClick={() => { setDomain("workspace"); setFilters({}); setDetail(null); }}>Workspace</button> : null}{data.instance_admin ? <button className="button" aria-pressed={domain === "authentication"} onClick={() => { setDomain("authentication"); setFilters({}); setDetail(null); }}>Authentication</button> : null}</nav>
    {!allowed ? <p>You do not have access to this audit source.</p> : <><form className="settings-filters" onSubmit={e => { e.preventDefault(); setFilters(Object.fromEntries(Object.entries(draft).filter(([, v]) => v).map(([k, v]) => [k, k === "since" || k === "until" ? new Date(v).toISOString() : v]))); }}>
      {domain === "workspace" && tenants.length > 1 ? <label>Team<select value={tenant} onChange={e => { setTenant(e.target.value); setDetail(null); }}>{tenants.map(t => <option key={t}>{t}</option>)}</select></label> : null}
      <label>Search<input type="search" placeholder="Actor, event or target" value={draft.q} onChange={e => setDraft({ ...draft, q: e.target.value })} /></label>
      <label>Result<select value={draft.outcome} onChange={e => setDraft({ ...draft, outcome: e.target.value })}><option value="">All</option><option value="allowed">Allowed</option><option value="denied">Denied</option></select></label>
      <label>Actor<input value={draft.subject} onChange={e => setDraft({ ...draft, subject: e.target.value })} placeholder="Exact account ID" /></label>
      <label>Event<input value={draft.action} onChange={e => setDraft({ ...draft, action: e.target.value })} /></label>
      <label>From<input type="datetime-local" value={draft.since} onChange={e => setDraft({ ...draft, since: e.target.value })} /></label><label>To<input type="datetime-local" value={draft.until} onChange={e => setDraft({ ...draft, until: e.target.value })} /></label><button className="button button-primary">Apply filters</button><button type="button" className="button" onClick={page.refresh}>Refresh</button>
    </form><p className="settings-note">Allowed means permission was granted, not that execution succeeded. Identity events have a separate source.</p>
      {page.data && !page.error ? <div className="table-scroll"><table className="table settings-table"><thead><tr><th>Time</th><th>Actor</th><th>Event</th><th>Target</th><th>Result</th><th>Details</th></tr></thead><tbody>{page.data.items.map(row => <tr key={row.id}><td>{formatTimestamp(row.created_at)}</td><td>{row.subject}</td><td>{row.action}<small>{row.semantics === "authorization_decision" ? "Authorization decision" : row.semantics === "change_record" ? "Recorded change" : "Identity event"}</small></td><td>{row.target_id || "—"}</td><td>{row.outcome}</td><td><button className="link-button" onClick={() => setDetail(row)}>View</button></td></tr>)}</tbody></table></div> : null}<PageStatus page={page} empty="No events match these filters." /></>}
    {detail ? <SettingsDialog drawer title="Audit event" close={() => setDetail(null)}><dl className="kv"><dt>Source</dt><dd>{detail.source}</dd><dt>Meaning</dt><dd>{detail.semantics}</dd><dt>Reason</dt><dd>{detail.reason || "—"}</dd><dt>Request</dt><dd>{detail.request_id || "—"}</dd></dl></SettingsDialog> : null}</>;
}

function HistorySettings() {
  const { client, session } = useProductSession(); const tr = useCopy();
  const entries = session.spaces.filter((s): s is SpaceViewV3 & SpaceRefV3 => !!s.project && !!s.workspace && roleAtLeast(s.role, "developer") && roleAtLeast(projectRole(session.data!.roles, s.tenant, s.project), "project_admin"));
  const [selected, setSelected] = useState(entries[0] ? spaceKey(entries[0]) : ""); const space = entries.find(s => spaceKey(s) === selected);
  const [run, setRun] = useState(""); const [note, setNote] = useState(""); const [verified, setVerified] = useState(false);
  const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [done, setDone] = useState(false);
  const [mappings, setMappings] = useState<(Awaited<ReturnType<typeof client.legacyRuns>> & { scopeKey: string }) | null>(null);
  useEffect(() => { const c = new AbortController(); setMappings(null); setError(""); if (space) void client.legacyRuns(space, c.signal).then(rows => { if (!c.signal.aborted) setMappings({ ...rows, scopeKey: selected }); }).catch(cause => { if (!c.signal.aborted) setError(errorMessage(cause)); }); return () => c.abort(); }, [client, selected, done]);
  async function check(importing: boolean) {
    if (!space || busy) return;
    setBusy(true); setError("");
    const body = { tenant: space.tenant, project: space.project, workspace: space.workspace, legacy_run_id: run.trim(), note };
    try { if (importing) { await client.mapLegacyRun(body); setDone(true); setVerified(false); } else { await client.access.validateHistory(body); setVerified(true); } }
    catch (cause) { setVerified(false); setError(errorMessage(cause)); } finally { setBusy(false); }
  }
  return <><SettingsHeading title={tr("History import", "历史导入")} hint={tr("Associate approved legacy runs as read-only history. No files are moved.", "将已批准的旧运行关联为只读历史，不移动文件。")}/>
    <form className="settings-form settings-card" onSubmit={e => { e.preventDefault(); void check(false); }}>
      <label>Destination workspace<select value={selected} disabled={busy} onChange={e => { setSelected(e.target.value); setVerified(false); setDone(false); }}>{entries.map(s => <option key={spaceKey(s)} value={spaceKey(s)}>{spaceName(s)}</option>)}</select></label>
      <label>Legacy run ID<input required maxLength={128} value={run} disabled={busy} onChange={e => { setRun(e.target.value); setVerified(false); setDone(false); }} /></label><label>Reason<input maxLength={200} value={note} onChange={e => setNote(e.target.value)} /></label>
      <p>Only verified source fingerprints and deployment-approved ownership can be imported. Ask your deployment administrator if approval is missing.</p><button className="button" disabled={busy || !run.trim()}>Verify source</button>
      {verified ? <div className="settings-note"><p>Source verified for this destination. Import creates a read-only association and rechecks the source.</p><button type="button" className="button button-primary" disabled={busy} onClick={() => { if (window.confirm("Associate this run as read-only history in the selected workspace?")) void check(true); }}>Confirm import</button></div> : null}
      {done ? <p role="status">Associated as read-only history.</p> : null}{error ? <p role="alert" className="inline-error">{error}</p> : null}
    </form><h2>Imported history</h2>{mappings?.scopeKey === selected && mappings.items.length ? <ul className="settings-history-list">{mappings.items.map(row => <li key={row.legacy_run_id}><Link to={`${workspaceHref(space!)}/runs/${encodeURIComponent(row.legacy_run_id)}`}>{row.legacy_run_id}</Link><small>{formatTimestamp(row.mapped_at)} · {row.note}</small></li>)}</ul> : error ? <p>Imported history could not be loaded.</p> : mappings?.scopeKey === selected ? <p>No history associated with this workspace.</p> : <p role="status">Loading imported history…</p>}</>;
}

function AdminUsers() {
  const [tab, setTab] = useState("users");
  return <><SettingsHeading title="Users" hint="Manage instance accounts. Project membership and private workspace access remain separate."/><nav className="settings-tabs" aria-label="Identity administration"><button className="button" aria-pressed={tab === "users"} onClick={() => setTab("users")}>Users</button><button className="button" aria-pressed={tab === "tokens"} onClick={() => setTab("tokens")}>Service tokens</button></nav>{tab === "users" ? <IdentityUsersPanel /> : <AdminTokens />}</>;
}
function AdminTokens() {
  const { client } = useProductSession();
  const [items, setItems] = useState<Awaited<ReturnType<typeof client.identity.tokens>>["items"]>([]);
  const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  const [next, setNext] = useState<string | null>(null);
  async function load(cursor = "") { setBusy(true); setError(""); try { const result = await client.identity.tokens(cursor); setItems(old => cursor ? [...old, ...result.items] : result.items); setNext(result.next); } catch (cause) { setError(errorMessage(cause)); } finally { setBusy(false); } }
  useEffect(() => { void load(); }, []);
  return <section className="settings-card"><h2>Instance service tokens</h2><p>Disabling a credential is reversible; revocation is not. This does not grant access to its workspace.</p><button className="button" disabled={busy} onClick={() => void load()}>Refresh</button>{error ? <p role="alert">{error}</p> : null}
    <div className="table-scroll"><table className="table settings-table"><thead><tr><th>Service</th><th>Workspace</th><th>Created by</th><th>Status</th><th>Actions</th></tr></thead><tbody>{items.map(row => <tr key={row.token_id}><td>{row.subject}</td><td>{row.scope_key}</td><td>{row.issued_by}</td><td>{row.revoked_at ? "Revoked" : Date.parse(row.expires_at) <= Date.now() ? "Expired" : row.enabled ? "Active" : "Disabled"}</td><td><button className="button" disabled={busy || !!row.revoked_at || Date.parse(row.expires_at) <= Date.now()} onClick={() => { if (!window.confirm(`${row.enabled ? "Disable" : "Enable"} this service credential?`)) return; setBusy(true); void client.identity.tokenEnabled(row.token_id, !row.enabled).then(() => load()).catch(cause => { setError(errorMessage(cause)); setBusy(false); }); }}>{row.enabled ? "Disable" : "Enable"}</button></td></tr>)}</tbody></table></div>{next ? <button className="button" disabled={busy} onClick={() => void load(next)}>Load more</button> : null}{!items.length && !busy && !error ? <p>No service credentials.</p> : null}
  </section>;
}
