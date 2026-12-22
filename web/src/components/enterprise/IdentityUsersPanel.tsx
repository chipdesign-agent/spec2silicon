/** 实例用户与会话治理；不代替项目成员权限面板。 */
import { useMemo, useState } from "react";
import { createEnterpriseClient } from "../../api/enterprise";
import type { IdentityUser } from "../../api/identity";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { errorMessage } from "../../lib/errors";
import { SettingsDialog } from "../SettingsDialog";
import { UserAvatar } from "../UserAvatar";

export function IdentityUsersPanel() {
  const client = useMemo(() => createEnterpriseClient(), []);
  const data = useAbortableLoad(() => client.identity.users(), [client]);
  const [more, setMore] = useState<IdentityUser[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [proof, setProof] = useState("");
  const [administrator, setAdministrator] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resetSubject, setResetSubject] = useState<string | null>(null);
  const [resetPassword, setResetPassword] = useState("");
  const [sessions, setSessions] = useState<Awaited<ReturnType<typeof client.identity.sessions>>["items"]>([]);
  const [creating, setCreating] = useState(false);
  const [proving, setProving] = useState(false);
  async function run(action: () => Promise<unknown>, refresh = false) {
    setBusy(true); setError(null);
    try { await action(); if (refresh) { setMore([]); setNext(null); data.refresh(); } }
    catch (cause) { setError(errorMessage(cause)); } finally { setBusy(false); }
  }
  return <section className="identity-workbench"><div className="settings-toolbar">
    <button className="button button-primary" disabled={busy} onClick={() => setCreating(true)}>Create user</button>
    <button className="button" disabled={busy} onClick={() => setProving(true)}>Verify identity</button>
    <button className="button" disabled={busy} onClick={() => { setMore([]); setNext(null); data.refresh(); }}>Refresh</button>
  </div>
    <p>Instance users are separate from project membership. New Local accounts must change their initial password.</p>
    {data.error ? <p role="alert">{errorMessage(data.error)}</p> : null}{error ? <p role="alert">{error}</p> : null}
    {proving ? <SettingsDialog title="Verify identity" close={() => { setProving(false); setProof(""); }} busy={busy}><div className="settings-form">
    <label>Password <input type="password" value={proof} autoComplete="current-password" onChange={(e) => setProof(e.target.value)} /></label>
    <button className="button" disabled={busy || !proof} onClick={() => void run(async () => { await client.reauthenticate(proof); setProof(""); setProving(false); })}>Verify password</button>
    <button className="button" disabled={busy} onClick={() => void run(async () => { const result = await client.reauthenticateSso(); window.location.assign(result.redirect_url); })}>Verify with single sign-on</button>
    {error ? <p role="alert">{error}</p> : null}</div></SettingsDialog> : null}
    {creating ? <SettingsDialog title="Create Local user" close={() => { setCreating(false); setPassword(""); }} busy={busy}><form className="settings-form" onSubmit={(event) => { event.preventDefault(); void run(async () => {
      await client.identity.createUser({ username, password, instance_admin: administrator }); setPassword(""); setUsername(""); setCreating(false);
    }, true); }}>
      <label>Username <input value={username} maxLength={64} required onChange={(e) => setUsername(e.target.value)} /></label>
      <label>Initial password <input type="password" value={password} minLength={12} required autoComplete="new-password" onChange={(e) => setPassword(e.target.value)} /></label>
      <label><input type="checkbox" checked={administrator} onChange={(e) => setAdministrator(e.target.checked)} />Instance administrator</label>
      <button className="button button-primary" disabled={busy}>Create Local user</button>
    {error ? <p role="alert">{error}</p> : null}</form></SettingsDialog> : null}
    <div className="table-scroll"><table className="table settings-table"><thead><tr><th>User</th><th>Enabled</th><th>Instance admin</th><th>Actions</th></tr></thead>
      <tbody>{[...(data.data?.items ?? []), ...more].map((user) => <tr key={user.subject}><td><div className="user-identity"><UserAvatar name={user.username || user.display_name || user.subject} />
          <div className="user-identity-copy"><strong title={user.username || user.display_name || user.subject}>{user.username || user.display_name || user.subject}</strong><code>{user.subject}</code></div>
        </div></td>
        <td>{user.enabled ? "Yes" : "No"}</td><td>{user.is_instance_admin ? "Yes" : "No"}</td>
        <td><button className="button" disabled={busy} onClick={() => { if (window.confirm(`${user.enabled ? "Disable" : "Enable"} this user? Existing sessions may expire.`)) void run(() => client.identity.updateUser(user.subject, { enabled: !user.enabled }), true); }}>{user.enabled ? "Disable" : "Enable"}</button>
          <button className="button" disabled={busy} onClick={() => { if (window.confirm("Change instance administrator access? This does not grant project permissions.")) void run(() => client.identity.updateUser(user.subject, { instance_admin: !user.is_instance_admin }), true); }}>{user.is_instance_admin ? "Remove admin" : "Grant admin"}</button>
          <button className="button" disabled={busy} onClick={() => { if (window.confirm("Revoke all sessions for this user?")) void run(() => client.identity.revokeSessions(user.subject)); }}>Revoke sessions</button>
          <button className="button" disabled={busy} onClick={() => void run(async () => setSessions((await client.identity.sessions(user.subject)).items))}>View sessions</button>
          {user.local_account ? <button className="button" disabled={busy} onClick={() => { setResetSubject(user.subject); setResetPassword(""); }}>Reset password</button> : null}
        </td></tr>)}</tbody></table></div>
    {(next ?? data.data?.next) ? <button className="button" disabled={busy} onClick={() => void run(async () => { const page = await client.identity.users(next ?? data.data!.next!); setMore((current) => [...current, ...page.items]); setNext(page.next ?? ""); })}>Load more users</button> : null}
    {resetSubject ? <SettingsDialog title="Reset Local password" close={() => { setResetSubject(null); setResetPassword(""); }} busy={busy}><form className="settings-form" onSubmit={(event) => { event.preventDefault(); void run(async () => {
      await client.identity.updateUser(resetSubject, { password: resetPassword }); setResetSubject(null); setResetPassword("");
    }, true); }}><label>New initial password <input type="password" minLength={12} maxLength={1024} autoComplete="new-password" value={resetPassword} onChange={(e) => setResetPassword(e.target.value)} required /></label>
      <button className="button" disabled={busy}>Reset password and revoke sessions</button><button className="button" type="button" onClick={() => { setResetSubject(null); setResetPassword(""); }}>Cancel</button></form></SettingsDialog> : null}
    {sessions.length ? <section><h3>Session details</h3><ul>{sessions.map((item) => <li key={item.session_id}>{item.session_id} · {item.method} · {item.revoked ? "Revoked" : Date.parse(item.expires_at) <= Date.now() ? "Expired" : "Active"} · {item.expires_at}</li>)}</ul></section> : null}
  </section>;
}
