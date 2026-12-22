/** 创建项目与默认工作区使用同一后端事务；重试保留幂等键。 */
import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useProductSession } from "../ProductSessionContext";
import { SettingsDialog } from "../SettingsDialog";
import "../../pages/AccessSettingsPage.css";
import { useI18n } from "../../i18n/I18nContext";
import { validationIssues, isValidScopeId } from "../../lib/projectCreate";
import { errorMessage } from "../../lib/errors";
import { workspaceHref } from "../../lib/workspaceLink";
import type { VisibilityV3 } from "../../api/enterprise";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";

export function CreateProjectSpace({ close }: { close: () => void }) {
  const { client, session } = useProductSession(); const navigate = useNavigate(); const { lang } = useI18n();
  const tr = (en: string, zh: string) => lang === "zh" ? zh : en;
  const teams = [...new Map(session.spaces.filter(s => s.project === null && s.role === "tenant_admin").map(s => [s.tenant, s])).values()];
  const [tenant, setTenant] = useState(teams[0]?.tenant || ""); const [name, setName] = useState("");
  const [visibility, setVisibility] = useState<VisibilityV3>("private"); const [advanced, setAdvanced] = useState(false); const [id, setId] = useState("");
  const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const [flowId, setFlowId] = useState("");
  const [members, setMembers] = useState<{username:string;role:string}[]>([]);
  const [restricted,setRestricted] = useState(false);
  const flows = useAbortableLoad((signal) => client.access.configurableFlows(signal), [client]);
  const request = useRef({ digest: "", key: "" });
  async function submit() {
    if (busy || !name.trim() || !tenant || (advanced && id && !isValidScopeId(id))) return;
    const body = {
      tenant, display_name: name.trim(), visibility,
      ...(visibility==="shared" && members.length ? {members} : {}),
      ...(restricted ? {restrict_exports:true} : {}),
      ...(advanced && id ? { project: id } : {}),
      ...(flowId ? { implementation_flow_id: flowId } : {}),
    };
    const digest = JSON.stringify(body);
    if (request.current.digest !== digest) request.current = { digest, key: crypto.randomUUID() };
    setBusy(true); setError("");
    try { const scope = await client.access.createSpace(body, request.current.key); session.refresh(); close(); navigate(workspaceHref(scope)); }
    catch (cause) { const fields = validationIssues(cause); setError(fields.length ? fields.map(f => `${f.field}: ${f.message}`).join(" · ") : errorMessage(cause)); }
    finally { setBusy(false); }
  }
  return <SettingsDialog title={tr("Create project space", "创建项目空间")} close={close} busy={busy}>
    <form className="settings-form" onSubmit={e => { e.preventDefault(); void submit(); }}>
      <p>{tr("A project and its default workspace are created together. You will own the workspace.", "项目与默认工作区同时创建，您将成为工作区所有者。")}</p>
      {teams.length > 1 ? <label>{tr("Team", "团队")}<select value={tenant} disabled={busy} onChange={e => setTenant(e.target.value)}>{teams.map(t => <option key={t.tenant} value={t.tenant}>{t.tenant_name || t.tenant}</option>)}</select></label> : null}
      <label>{tr("Name", "名称")}<input required maxLength={200} autoComplete="off" value={name} disabled={busy} placeholder="New design project" onChange={e => setName(e.target.value)} /></label>
      <label>{tr("Default implementation flow", "默认实现流程")}
        <select value={flowId} disabled={busy || flows.loading} onChange={e => setFlowId(e.target.value)}>
          <option value="">{tr("Configure later", "稍后配置")}</option>
          {flows.data?.flows.map(flow => <option key={flow.flow_id} value={flow.flow_id}>{flow.display_name}</option>)}
        </select>
      </label>
      {flows.error ? <button type="button" className="button" disabled={busy} onClick={flows.refresh}>
        {tr("Retry loading implementation flows", "重试加载实现流程")}
      </button> : null}
      <fieldset><legend>{tr("Visibility", "可见性")}</legend>{(["private", "shared"] as const).map(value => <label className="settings-choice" key={value}><input type="radio" name="visibility" checked={visibility === value} disabled={busy} onChange={() => setVisibility(value)} /><span>{value === "private" ? tr("Private", "私有") : tr("Shared with project", "项目内共享")}<small>{value === "private" ? tr("Only you have ordinary access.", "仅本人可正常访问。") : tr("Project members can read. Editing requires a direct grant.", "项目成员可读取，写入需要直接授权。")}</small></span></label>)}</fieldset>
      <details onToggle={e => setAdvanced(e.currentTarget.open)}><summary>{tr("Advanced identifier", "高级标识")}</summary><label>Project ID<input maxLength={24} disabled={busy} value={id} onChange={e => setId(e.target.value)} placeholder="Automatically generated" /></label><small>1–24 lowercase letters, digits, underscores or dashes; starts with a letter or digit.</small></details>
      {visibility==="shared" && <fieldset disabled={busy}><legend>{tr("Workspace members","工作区成员")}</legend>
        {members.map((m,i)=><div key={i} style={{display:"flex",gap:6}}>
          <input required aria-label={tr("Username","用户名")} placeholder={tr("Username","用户名")} value={m.username}
            onChange={e=>setMembers(members.map((v,j)=>j===i?{...v,username:e.target.value}:v))}/>
          <select aria-label={tr("Role","角色")} value={m.role} onChange={e=>setMembers(members.map((v,j)=>j===i?{...v,role:e.target.value}:v))}>
            <option value="viewer">{tr("Viewer","查看者")}</option><option value="auditor">{tr("Auditor","审计员")}</option>
            <option value="developer">{tr("Modifier","修改者")}</option></select>
          <button type="button" onClick={()=>setMembers(members.filter((_,j)=>j!==i))}>{tr("Remove","移除")}</button>
        </div>)}
        <button type="button" disabled={members.length>=32} onClick={()=>setMembers([...members,{username:"",role:"viewer"}])}>{tr("+ Add member","+ 添加成员")}</button>
      </fieldset>}
      <label><input type="checkbox" checked={restricted} onChange={e=>setRestricted(e.target.checked)}/>
        {tr("Limit artifact downloads to editors (includes layout preview)","仅编辑者可下载产物（含版图预览）")}</label>
      {error ? <p role="alert" className="inline-error">{error}</p> : null}
      {!teams.length ? <p>Team administrator access is required to create a project.</p> : null}
      <footer><button type="button" className="button" disabled={busy} onClick={close}>{tr("Cancel", "取消")}</button><button className="button button-primary" disabled={busy || !tenant || !name.trim() || !!(advanced && id && !isValidScopeId(id))}>{busy ? tr("Creating…", "正在创建…") : tr("Create project", "创建项目")}</button></footer>
    </form>
  </SettingsDialog>;
}
