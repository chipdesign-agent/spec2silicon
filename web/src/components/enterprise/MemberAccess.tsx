import { useEffect, useRef, useState } from "react";
import type { EnterpriseClient, MembershipTarget, MembershipViewV3, RoleV3, SessionV3, SpaceRefV3, SpaceViewV3 } from "../../api/enterprise";
import type { IdentityUser } from "../../api/identity";
import { ApiError } from "../../api/shared";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useEnterpriseAction, type NotifyFn } from "../../hooks/useEnterpriseAction";
import { useI18n } from "../../i18n/I18nContext";
import { projectRole, roleAtLeast, tenantRole } from "../../lib/enterpriseRoles";
import { errorMessage } from "../../lib/errors";
import { spaceKey } from "../../lib/canvasScope";
import { UserAvatar } from "../UserAvatar";
import { CompactSelect } from "../CompactSelect";

type Props = {
  client: EnterpriseClient;
  session: SessionV3;
  current: SpaceRefV3 | null;
  notify: NotifyFn;
  onChanged: () => void;
};

type Destination = {
  target: MembershipTarget;
  view: SpaceViewV3;
  label: string;
  path: string;
  roles: RoleV3[];
};

function useCopy() {
  const { lang } = useI18n();
  return (en: string, zh: string) => lang === "zh" ? zh : en;
}

function roleName(role: RoleV3, tr: ReturnType<typeof useCopy>) {
  return {
    viewer: tr("Viewer", "查看者"), developer: tr("Modifier", "修改者"), auditor: tr("Auditor", "审计员"),
    project_admin: tr("Project administrator", "项目管理员"),
    tenant_admin: tr("Team administrator", "团队管理员"),
  }[role];
}

function capabilities(role: RoleV3, target: MembershipTarget, tr: ReturnType<typeof useCopy>) {
  if (role === "auditor") return tr("Review issues and decide without editing RTL.", "创建和审批工单，不能修改 RTL。");
  if (target.workspace) return role === "viewer"
    ? tr("Read designs and download reports and artifacts.", "查看设计、报告并下载产物。")
    : tr("Read and edit designs, commit revisions and run verification.", "查看和编辑设计、提交版本并运行验证。");
  switch (role) {
    case "viewer": return tr("Read shared designs, runs and artifacts.", "查看共享的设计、运行和产物。");
    case "developer": return tr("View shared work and create workspaces.", "查看共享内容并创建设计空间。");
    case "project_admin": return tr("Manage projects, project members and shared assets.", "管理项目、项目成员和共享资产。");
    case "tenant_admin": return tr("Manage all projects, team access, quotas, settings and audit.", "管理全部项目、团队成员、配额和设置，查看审计日志。");
  }
}

function destinations(session: SessionV3, tr: ReturnType<typeof useCopy>) {
  const found = new Map<string, Destination>();
  const canAct = session.kind === "user" && !session.restricted;
  for (const view of session.spaces) {
    const { tenant, project, workspace } = view;
    const team = view.tenant_name || tenant;
    const projectName = view.project_name || project;
    if (workspace && project) {
      const path = spaceKey({ tenant, project, workspace });
      found.set(path, { target: { tenant, project, workspace }, path, view,
        label: tr("Workspace", "设计空间") + " · " + ([projectName, view.workspace_name || workspace]
          .filter((name, index, all) => index === 0 || name !== all[0]).join(" / ")),
        roles: canAct && view.owner === session.subject ? ["viewer", "auditor", "developer"] : [] });
    }
    if (canAct && project && roleAtLeast(projectRole(session.roles, tenant, project), "project_admin")) {
      const path = tenant + "/" + project;
      if (!found.has(path) || view.project_name) found.set(path, {
        target: { tenant, project, workspace: null }, path, view,
        label: tr("Project", "项目") + " · " + team + " / " + projectName,
        roles: ["viewer", "developer", "project_admin"] });
    }
    if (canAct && tenantRole(session.roles, tenant) === "tenant_admin" && (!found.has(tenant) || view.tenant_name)) {
      found.set(tenant, { target: { tenant, project: null, workspace: null }, path: tenant, view,
        label: tr("Team", "团队") + " · " + team, roles: ["viewer", "developer", "project_admin", "tenant_admin"] });
    }
  }
  return [...found.values()].sort((a,b) => b.path.split("/").length - a.path.split("/").length);
}

export function MemberAccess(props: Props) {
  const tr = useCopy();
  const choices = destinations(props.session, tr);
  const initial = props.current ? spaceKey(props.current) : "";
  const [selection, select] = useState({ initial, path: initial });
  const selected = choices.find(d => d.path === (initial === selection.initial ? selection.path : initial)) ?? choices[0];
  if (!selected) return <p className="muted">{tr("No available workspaces or projects.", "暂无可访问的设计空间或项目。")}</p>;
  return <section className="member-access">
    <header className="member-context">
      <span className="member-context-label">{tr("Managing", "管理对象")}</span>
      <CompactSelect label={tr("Managing", "管理对象")} value={selected.path}
        onChange={path => select({ initial, path })} options={choices.map(d => ({ value: d.path, label: d.label,
          detail: choices.some(other => other.path !== d.path && other.label === d.label) ? d.path : undefined }))} />
    </header>
    <Directory key={JSON.stringify([props.session.subject,selected.path,selected.roles,selected.view.visibility])}
      {...props} destination={selected} />
  </section>;
}

type Operation = { kind: "add" } | { kind: "edit" | "remove"; row: MembershipViewV3 } | { kind: "visibility" };
type DirectoryProps = Props & { destination: Destination };

function Directory(props: DirectoryProps) {
  const { client, session, destination } = props;
  const { view, roles, target, path } = destination;
  const { tenant, project, workspace } = target;
  const tr = useCopy();
  const list = useAbortableLoad(signal => workspace && project
    ? client.members({ tenant, project, workspace }, signal)
    : client.managedMembers(tenant, project, signal), [client, path]);
  const [query, search] = useState("");
  const [operation, open] = useState<Operation | null>(null);
  const rows = list.data?.items ?? [];
  const canManage = roles.length > 0;
  const shared = view.visibility === "shared";
  const source = (row: MembershipViewV3) => row.source === "manual"
    ? tr("Direct", "直接添加") : row.source === "idp_group" ? tr("Single sign-on", "单点登录") : tr("Managed", "系统管理");
  const names = new Map(rows.map(row => [row.subject,row.account_name]));
  const name = (id: string) => id === session.subject && session.display_name
    ? session.display_name : names.get(id) || id.replace(/^(user|service):/, "");
  const visible = rows.filter(row => [name(row.subject), row.subject, row.role, roleName(row.role,tr), source(row)]
    .some(value => value.toLowerCase().includes(query.trim().toLowerCase())));
  const busy = list.loading || !!list.error || !list.data;
  return <>
    {workspace && <div className="member-summary">
      <span>{tr("Owner", "所有者")} <strong>{view.owner ? name(view.owner) : "—"}</strong></span>
      <span>{tr("Your role", "我的角色")} <strong>{roleName(view.role,tr)}</strong></span>
      <span>{shared ? tr("Shared with project", "项目内共享") : tr("Private · owner only", "私有 · 仅所有者可访问")}</span>
      {canManage && <button className="link-button" onClick={() => open({kind:"visibility"})}>
        {shared ? tr("Make private", "设为私有") : tr("Publish to project", "共享到项目")}</button>}
    </div>}
    <div className="member-tools">
      <h2>{tr("Direct members", "直接成员")} {list.data && <small>{rows.length}</small>}</h2>
      <input type="search" value={query} placeholder={tr("Search members or roles", "搜索成员或角色")}
        aria-label={tr("Search members", "搜索成员")} onChange={event => search(event.target.value)} />
      <button className="button" disabled={list.loading} onClick={list.refresh}>{tr("Refresh","刷新")}</button>
      {canManage && <button className="button button-primary" disabled={busy} onClick={() => open({kind:"add"})}>
        <span aria-hidden="true">＋ </span>{tr("Add member", "添加成员")}</button>}
    </div>
    {list.error ? <p role="alert" className="inline-error">{errorMessage(list.error)}</p>
      : !list.data ? <p className="muted">{tr("Loading members…","正在加载成员…")}</p>
      : !visible.length ? <p className="member-empty">{rows.length ? tr("No matching members.", "未找到匹配成员。") : tr("No direct members.", "暂无直接成员。")}</p>
      : <div className="table-scroll"><table className="table table-compact member-table">
        <thead><tr><th>{tr("Member","成员")}</th><th>{tr("Role","角色")}</th><th>{tr("Added via","来源")}</th><th>{tr("Actions","操作")}</th></tr></thead>
        <tbody>{visible.map(row => {
          const owner = workspace && view.owner === row.subject;
          const me = row.subject === session.subject;
          const managed = row.source !== "manual";
          const edit = canManage && !managed && !owner && roles.includes(row.role);
          const leave = me && !owner && !managed && session.kind === "user" && !session.restricted;
          return <tr key={row.subject}>
            <td><div className="member-person"><UserAvatar name={name(row.subject)} />
              <div><strong title={name(row.subject)}>{name(row.subject)}</strong>
                {me && <small>{tr("You","本人")}</small>}{owner && <small>{tr("Owner","所有者")}</small>}
                {row.subject.startsWith("service:") && <small>{tr("Service","服务账号")}</small>}
                <details><summary>{tr("Account ID","账号 ID")}</summary><code>{row.subject}</code></details>
              </div></div></td>
            <td title={capabilities(row.role,target,tr)}>{roleName(row.role,tr)}</td><td>{source(row)}</td>
            <td>{edit && <button className="link-button" disabled={busy} onClick={() => open({ kind:"edit",row })}>{tr("Change role","修改角色")}</button>}
            {(edit || leave) && <button className="link-button" disabled={busy} onClick={() => open({kind:"remove",row})}>
              {me ? tr("Leave","退出") : tr("Remove","移除")}</button>}
            {!edit && !leave && <span className="muted">{managed ? tr("Managed externally","由外部管理") : "—"}</span>}</td>
          </tr>;
        })}</tbody></table></div>}
    {operation && <MemberDialog {...props} operation={operation} rows={rows} close={() => open(null)}
      changed={() => { open(null); search(""); list.refresh(); props.onChanged(); }}/>}
  </>;
}

type DialogProps = DirectoryProps & {
  operation: Operation; rows: MembershipViewV3[]; close: () => void; changed: () => void;
};

function MemberDialog({ destination, client, session, notify, operation, rows, close, changed }: DialogProps) {
  const { target, roles, view, label, path } = destination;
  const tr = useCopy();
  const { kind } = operation;
  const prior = "row" in operation ? operation.row : null;
  const [step, go] = useState(kind === "add" ? 1 : kind === "edit" ? 2 : 3);
  const [input, setInput] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const [account, setAccount] = useState({ subject: prior?.subject ?? "", username: prior?.account_name || prior?.subject.replace(/^(user|service):/,"") || "" });
  const [role, choose] = useState<RoleV3 | null>(null);
  const [looking, setLooking] = useState(false);
  const [problem, setProblem] = useState("");
  const action = useEnterpriseAction(notify);
  const dialog = useRef<HTMLDialogElement>(null);
  const busy = looking || action.pending;
  const shared = view.visibility === "shared";
  const isGrant = kind === "add" || kind === "edit";
  const title = kind === "remove" ? tr("Remove member","移除成员")
    : kind === "visibility" ? (shared ? tr("Make private","设为私有") : tr("Publish to project","共享到项目"))
    : kind === "edit" ? tr("Change role","修改角色") : tr("Add member","添加成员");
  useEffect(() => {
    const el = dialog.current!;
    const opener = document.activeElement;
    if (el.showModal) el.showModal(); else el.setAttribute("open", "");
    return () => { el.close?.(); if (opener instanceof HTMLElement) opener.focus(); };
  }, []);
  useEffect(() => { dialog.current?.querySelector<HTMLElement>("input, h3")?.focus(); }, [step]);
  const [directory, setDirectory] = useState<IdentityUser[]>([]);
  const [cursor, setCursor] = useState<string | null>("");
  async function browse() {
    if (looking || cursor === null) return;
    setLooking(true); setProblem("");
    try {
      const page = await client.identity.users(cursor);
      setDirectory(old => [...old, ...page.items.filter(user => user.enabled && user.subject !== session.subject
        && !rows.some(row => row.subject === user.subject))]);
      setCursor(page.next);
    } catch (error) { setProblem(errorMessage(error)); }
    finally { setLooking(false); }
  }
  async function lookup() {
    if (busy || !input.trim()) return;
    setLooking(true);
    setProblem("");
    try {
      const value = input.trim();
      if (advanced && !/^(user|service):[A-Za-z0-9][A-Za-z0-9._:@-]{0,119}$/.test(value)) {
        setProblem(tr("Use a complete user: or service: ID.", "请输入完整的 user: 或 service: 账号 ID。"));
        return;
      }
      const match = advanced ? { subject: value, username: value } : await client.resolveMember({ ...target, username:value });
      if (rows.some(row => row.subject === match.subject)) {
        setProblem(tr("Already a member. Change the role in the member list.", "该成员已加入，可在成员列表修改角色。"));
      } else if (match.subject === session.subject || (target.workspace && match.subject === view.owner)) {
        setProblem(tr("You cannot add this account here.", "不能在此添加本人或空间所有者。"));
      } else {
        setAccount(match); go(2);
      }
    } catch (error) {
      setProblem(error instanceof ApiError && error.status === 404
        ? tr("No available account found. Check the exact username.", "未找到可用账号，请核对完整用户名。") : errorMessage(error));
    } finally { setLooking(false); }
  }
  async function submit() {
    if (busy || step !== 3 || (isGrant && (!role || !roles.includes(role) || role === prior?.role))) return;
    const ok = await action.run(async () => {
      if (kind === "visibility" && target.project && target.workspace) {
        await client.setVisibility({ tenant: target.tenant, project: target.project, workspace: target.workspace,
          visibility: shared ? "private" : "shared" });
        return tr("Visibility updated", "已更新可见性") + " · " + label;
      }
      const body = { ...target, subject: account.subject };
      if (kind === "remove" && prior) {
        await client.revokeMembership({ ...body, expected_role: prior.role });
        return tr("Member removed", "已移除成员") + " · " + account.username + " · " + label;
      }
      if (!role) throw new Error(tr("Choose a role", "请选择角色"));
      await client.grantMembership({ ...body, role, expected_role: prior?.role ?? "absent" });
      return tr("Access granted", "已完成授权") + " · " + account.username + " · " + roleName(role,tr) + " · " + label;
    });
    if (ok) changed();
  }
  const steps = [tr("Member","添加成员"), tr("Choose role","选择角色"), tr("Review","确认权限")];
  return <dialog ref={dialog} className="member-dialog" aria-label={title} onCancel={event => {
    event.preventDefault(); if (!action.pending) close();
  }}>
    <header><h2>{title}</h2>
      <button className="link-button" aria-label={tr("Close","关闭")} disabled={action.pending} onClick={close}>×</button></header>
    {isGrant && <ol>{steps.map((text,i) => <li key={text} aria-current={step === i+1 ? "step" : undefined}>
      <span>{step > i+1 ? "✓" : i+1}</span> {i === 0 && prior ? tr("Member","成员") : text}</li>)}</ol>}
    <div className="member-body">
      <div className="member-location"><strong>{label}</strong><code>{path}</code></div>
      {step === 1 && <>
        <label>{advanced ? tr("Account ID","账号 ID") : tr("Username","用户名")}
          <input value={input} disabled={looking} maxLength={advanced ? 128 : 64} autoComplete="off" spellCheck={false}
            placeholder={advanced ? "user:… / service:…" : tr("Enter the exact username", "输入完整用户名")}
            onKeyDown={e => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); void lookup(); } }}
            onChange={e => { setInput(e.target.value); setProblem(""); }} />
        </label>
        <button className="link-button" disabled={looking} onClick={() => { setAdvanced(!advanced); setInput(""); setProblem(""); }}>
          {advanced ? tr("Use username","使用用户名") : tr("Advanced · use account ID","高级选项 · 使用账号 ID")}</button>
        {session.instance_admin && !advanced && <>
          {directory.length > 0 && <div className="member-accounts">
            {directory.filter(user => [user.username, user.display_name].some(value =>
              value?.toLowerCase().includes(input.trim().toLowerCase()))).map(user =>
              <button key={user.subject} disabled={looking} className="button" onClick={() => {
                setAccount({subject:user.subject, username:user.username || user.display_name || user.subject});
                setProblem(""); go(2);
              }}>{user.username || user.display_name}<small>{user.username ? user.display_name : user.subject}</small></button>)}
          </div>}
          {cursor !== null ? <button className="link-button" disabled={looking} onClick={() => void browse()}>
            {cursor ? tr("Load more accounts","加载更多账号") : tr("Browse available accounts","从已有账号选择")}</button>
            : !directory.length && <small>{tr("No additional accounts available.","没有其他可添加的账号。")}</small>}
        </>}
        {problem && <p role="alert" className="inline-error">{problem}</p>}
      </>}
      {step > 1 && kind !== "visibility" && <div className="member-review">
        <strong>{account.username}</strong>{account.username !== account.subject &&
          <details><summary>{tr("Account ID","账号 ID")}</summary><code>{account.subject}</code></details>}
        {prior && <span>{tr("Current role","当前角色")} · {roleName(prior.role,tr)}</span>}
      </div>}
      {step === 2 && <fieldset><legend>{tr("Choose a role", "选择角色")}</legend>
        {roles.map(item => {
          const self = account.subject === session.subject;
          const locked = item === prior?.role || (self && prior && roleAtLeast(item,prior.role));
          return <label key={item} className="member-option">
            <input type="radio" name="member-role" disabled={!!locked} checked={role === item}
              onChange={() => choose(item)} aria-label={roleName(item,tr)} />
            <span><strong>{roleName(item,tr)}</strong><small>{capabilities(item,target,tr)}</small></span>
          </label>;
        })}</fieldset>}
      {step === 3 && <div className="member-impact">
        {kind === "visibility" ? <p>{shared ? tr("Only the owner will have ordinary access. Existing assignments are retained.","设为私有后，仅所有者可正常访问。现有成员记录会保留。")
          : tr("Project members will be able to read designs, logs and artifacts. Direct developers can write.","项目成员将能读取设计、日志和产物。直接授权的开发者可以写入。")}</p>
        : kind === "remove" ? <p>{tr("Remove this direct role? Other access may still apply.","确认移除此处的直接权限？其他授权仍可能生效。")}</p>
        : role && <>
          <h3 tabIndex={-1}>{roleName(role,tr)}</h3><p>{capabilities(role,target,tr)}</p>
          {!target.project && <p className="member-warning">{tr("Applies to every project in this team.", "此次授权覆盖团队内所有项目。")}</p>}
          {!target.workspace && <p>{tr("Private workspaces stay private. Editing shared designs requires a direct developer role.", "私有空间仍受保护。编辑共享设计还需要该空间的直接开发权限。")}</p>}
          {target.workspace && !shared && <p className="member-warning">{tr("This workspace is private. Access takes effect only after sharing with the project.", "当前空间为私有。授权会被保存，共享到项目后成员才能访问。")}</p>}
          {advanced && <p className="member-warning">{tr("Manual ID · account not verified. Check the ID before granting access.", "手动输入的账号 ID 未经目录核实，请核对后再授权。")}</p>}
        </>}
        {action.error && <p role="alert" className="inline-error">{action.error}</p>}
      </div>}
    </div>
    <footer>
      <button className="button" disabled={action.pending} onClick={close}>{tr("Cancel","取消")}</button>
      {isGrant && step > (prior ? 2 : 1) && <button className="button" disabled={busy}
        onClick={() => { action.reset(); if (step === 2) choose(null); go(step-1); }}>{tr("Back","上一步")}</button>}
      {step === 1 ? <button className="button button-primary" onClick={() => void lookup()} disabled={!input.trim() || busy}>
        {looking ? tr("Checking…","查找中…") : tr("Next","下一步")}</button>
      : step === 2 ? <button className="button button-primary" disabled={!role} onClick={() => go(3)}>{tr("Review permissions","确认权限")}</button>
      : <button className="button button-primary" disabled={busy} onClick={() => void submit()}>
        {busy ? tr("Saving…","正在保存…") : isGrant ? tr("Confirm access","确认授权") : kind === "remove" ? tr("Confirm removal","确认移除") : tr("Confirm change","确认更改")}</button>}
    </footer>
  </dialog>;
}
