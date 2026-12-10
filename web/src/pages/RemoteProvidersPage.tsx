import { useEffect, useMemo, useState, type FormEvent } from "react";
import { bindIdeVerification, type IdeEdaProbe, type IdeEdaSpec, type IdeEdaSummary, type IdeVerificationClient } from "../api/ideVerification";
import { useOperationKey } from "../hooks/useOperationKey";
import { useSearchParams } from "react-router-dom";

import type { RegistryCapabilityBodyV3, RegistryEntryViewV3, RegistryRevisionBodyV3, RegistryStageV3 } from "../api/enterprise";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { Panel } from "../components/Panel";
import { SettingsTabs } from "../components/SettingsTabs";
import { useProductSession } from "../components/ProductSessionContext";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useEnterpriseAuthMode } from "../hooks/useEnterpriseAuthMode";
import { projectRole, roleAtLeast } from "../lib/enterpriseRoles";
import { workspaceSpaces } from "../lib/canvasScope";

interface RevisionDraft {
  adapter: string;
  parser: string;
  endpoint_ref: string;
  secret_ref: string;
  command_name: string;
  note: string;
  stage: RegistryStageV3;
  native_report: string;
  equivalence_class: string;
}

const EMPTY_REVISION: RevisionDraft = {
  adapter: "verilator", parser: "lint-text", endpoint_ref: "", secret_ref: "", command_name: "", note: "",
  stage: "lint", native_report: "lint.txt", equivalence_class: "lint-text",
};

function revisionBody(draft: RevisionDraft): RegistryRevisionBodyV3 {
  const capabilities: RegistryCapabilityBodyV3[] = [{ stage: draft.stage, native_report: draft.native_report.trim(), equivalence_class: draft.equivalence_class.trim() }];
  return {
    adapter: draft.adapter.trim(), parser: draft.parser.trim(), capabilities,
    endpoint_ref: draft.endpoint_ref.trim() || null, secret_ref: draft.secret_ref.trim() || null,
    command_name: draft.command_name.trim() || null, note: draft.note.trim(),
  };
}

function RevisionFields({ value, onChange, disabled, prefix }: { value: RevisionDraft; onChange: (next: RevisionDraft) => void; disabled: boolean; prefix: string }) {
  const set = (key: keyof RevisionDraft, next: string) => onChange({ ...value, [key]: next });
  return <div className="settings-form-grid">
    <label>{prefix} adapter<input required pattern="[a-z][a-z0-9_]{0,63}" value={value.adapter} disabled={disabled} onChange={(event) => set("adapter", event.target.value)} /></label>
    <label>{prefix} parser<input required pattern="[a-z][a-z0-9_\-]{0,63}" value={value.parser} disabled={disabled} onChange={(event) => set("parser", event.target.value)} /></label>
    <label>{prefix} stage<select value={value.stage} disabled={disabled} onChange={(event) => set("stage", event.target.value)}>{["lint", "sim", "formal", "cov", "synth"].map((stage) => <option key={stage}>{stage}</option>)}</select></label>
    <label>{prefix} native report<input required value={value.native_report} disabled={disabled} onChange={(event) => set("native_report", event.target.value)} /></label>
    <label>{prefix} equivalence class<input required pattern="[a-z][a-z0-9_\-]{0,63}" value={value.equivalence_class} disabled={disabled} onChange={(event) => set("equivalence_class", event.target.value)} /></label>
    <label>{prefix} command name<input pattern="[a-z][a-z0-9_]{0,31}" value={value.command_name} disabled={disabled} onChange={(event) => set("command_name", event.target.value)} /></label>
    <label>{prefix} endpoint reference<input maxLength={512} value={value.endpoint_ref} disabled={disabled} onChange={(event) => set("endpoint_ref", event.target.value)} /></label>
    <label>{prefix} secret reference<input maxLength={256} value={value.secret_ref} disabled={disabled} onChange={(event) => set("secret_ref", event.target.value)} /></label>
    <label>{prefix} note<input maxLength={1000} value={value.note} disabled={disabled} onChange={(event) => set("note", event.target.value)} /></label>
  </div>;
}

const DEFAULT_SPEC: IdeEdaSpec = {
  schema: 1, vendor: "vcs", protocol: "http", adapter_version: "v1", endpoint_id: "", endpoint: "",
  secret_ref: null, timeouts: { connect_s: 5, discover_s: 10, submit_s: 30, query_s: 15,
    cancel_s: 15, collect_s: 60, poll_interval_s: 5 }, notes: "",
};

/** 按作用域和权限重新挂载，旧请求不得将别的项目配置回填到当前表单。 */
function ExecutionProviders({ vf, canManage }: { vf: IdeVerificationClient; canManage: boolean }) {
  const list = useAbortableLoad((signal) => vf.edaProviders(signal), [vf]);
  const [selected, setSelected] = useState<IdeEdaSummary | null>(null);
  const [providerId, setProviderId] = useState("");
  const [spec, setSpec] = useState<IdeEdaSpec>(DEFAULT_SPEC);
  const action = useAction();
  function save(event: FormEvent) {
    event.preventDefault();
    if (!canManage || action.busy || list.error) return;
    void action.perform(() => vf.registerEdaProvider(providerId.trim(), spec), () => list.refresh());
  }
  return <Panel title="Execution Providers" hint="登记 → 真实连接探测 → 管理员批准。未配置工具或许可证不妨碍保存配置。">
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Execution Providers" />
    <CapabilityNotice error={action.error} />
    <button className="button" type="button" disabled={list.loading} onClick={list.refresh}>刷新执行 Provider</button>
    {list.data && !list.error ? <>
      {list.data.truncated ? <p role="status">版本窗口已截断，列表并不完整。</p> : null}
      {!list.data.items.length ? <p>Not Configured：当前项目尚未登记执行 Provider。</p> : <ul className="plain-list">
        {list.data.items.map((item) => <li key={item.provider_version_id}>
          <button className="button" type="button" onClick={() => setSelected(item)}>{item.provider_id} · v{item.version}</button>
          {" "}{item.vendor} · {item.status} · {item.granted_stages.join(", ") || "无已批准能力"}
        </li>)}
      </ul>}
      {selected ? <ExecutionProviderDetail key={selected.provider_version_id} vf={vf} item={selected} canManage={canManage}
        onChanged={list.refresh} onEdit={(value) => { setProviderId(selected.provider_id); setSpec(value); }} /> : null}
      {canManage ? <details><summary>登记 / 修订执行配置</summary><form className="stack" onSubmit={save}>
        <p>先在 Registry 登记 tool，并审批相同协议的远程端点。保存仅新增不可变版本，不授予能力。</p>
        <fieldset disabled={action.busy} className="settings-form-grid">
          <label>Provider id<input required pattern="[a-z][a-z0-9_.\-]{0,63}" value={providerId} onChange={(e) => setProviderId(e.target.value)} /></label>
          <label>工具品牌<select value={spec.vendor} onChange={(e) => setSpec({ ...spec, vendor: e.target.value })}>
            {["vcs", "xcelium", "questa", "arbitrary"].map((vendor) => <option key={vendor}>{vendor}</option>)}</select></label>
          <label>执行协议<select value={spec.protocol} onChange={(e) => setSpec({ ...spec, protocol: e.target.value as IdeEdaSpec["protocol"] })}>
            {["http", "mcp", "rpc"].map((protocol) => <option key={protocol}>{protocol}</option>)}</select></label>
          <label>Adapter 版本<input required maxLength={64} value={spec.adapter_version} onChange={(e) => setSpec({ ...spec, adapter_version: e.target.value })} /></label>
          <label>已批准端点 ID<input required value={spec.endpoint_id} onChange={(e) => setSpec({ ...spec, endpoint_id: e.target.value })} /></label>
          <label>端点 URI<input required type="url" maxLength={255} placeholder="https://eda.example:443/invoke" value={spec.endpoint} onChange={(e) => setSpec({ ...spec, endpoint: e.target.value })} /></label>
          <label>Secret 引用<input maxLength={64} value={spec.secret_ref ?? ""} onChange={(e) => setSpec({ ...spec, secret_ref: e.target.value || null })} /></label>
          {Object.entries(spec.timeouts).map(([key, value]) => <label key={key}>{key} (秒)<input required type="number" min={key === "poll_interval_s" ? 0.5 : 0.1}
            max={key === "connect_s" ? 30 : key === "poll_interval_s" ? 300 : 120} step="any" value={value}
            onChange={(e) => setSpec({ ...spec, timeouts: { ...spec.timeouts, [key]: e.target.valueAsNumber } })} /></label>)}
          <label>配置说明<input maxLength={500} value={spec.notes} onChange={(e) => setSpec({ ...spec, notes: e.target.value })} /></label>
        </fieldset>
        <p className="muted">这里仅填写 Secret 引用，不能填写凭据原文。配置保存不代表探测或仿真成功。</p>
        <button className="button" type="submit" disabled={action.busy}>保存执行配置</button>
      </form></details> : <p>只读：执行配置、连接测试和批准需要 project_admin。</p>}
    </> : null}
  </Panel>;
}

function ExecutionProviderDetail({ vf, item, canManage, onChanged, onEdit }: {
  vf: IdeVerificationClient; item: IdeEdaSummary; canManage: boolean;
  onChanged: () => void; onEdit: (spec: IdeEdaSpec) => void;
}) {
  const detail = useAbortableLoad((signal) => vf.edaProvider(item.provider_id, item.provider_version_id, signal), [vf, item.provider_version_id]);
  const action = useAction();
  const keys = useOperationKey();
  const [probe, setProbe] = useState<IdeEdaProbe | null>(null);
  const [pollError, setPollError] = useState<unknown>(null);
  const [pollEpoch, setPollEpoch] = useState(0);
  const current = detail.data?.body;
  const refresh = detail.refresh;
  useEffect(() => { if (current) setProbe(current.connection); }, [current]);
  useEffect(() => {
    if (!probe || probe.state !== "running") return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function poll() {
      try {
        const next = await vf.edaProbe(item.provider_id, probe!.probe_id, controller.signal);
        if (controller.signal.aborted) return;
        setPollError(null);
        if (next.state === "running") timer = setTimeout(() => void poll(), 1000);
        else { setProbe(next); refresh(); onChanged(); }
      } catch (error) {
        if (!controller.signal.aborted) setPollError(error);
      }
    }
    timer = setTimeout(() => void poll(), 1000);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [vf, item.provider_id, probe?.probe_id, probe?.state, pollEpoch, refresh, onChanged]);
  const disabled = !canManage || action.busy || detail.loading || !!detail.error || !current;
  const canProbe = current && !["disabled", "archived"].includes(current.status) && probe?.state !== "running";
  const findings = probe?.findings;
  const approvable = probe?.state === "passed" && findings?.transport === "http" && !findings.failure
    && findings.reachable && findings.protocol_ok && findings.auth_ok && findings.tools.length > 0 && !pollError;
  function test() {
    if (disabled || !canProbe) return;
    void action.perform(() => vf.testEdaConnection(item.provider_id, item.provider_version_id, keys.get(item.provider_version_id)), (result) => {
      keys.clear(); setPollError(null); setProbe(result);
      if (result.state !== "running") { refresh(); onChanged(); }
    });
  }
  function approve() {
    if (disabled || !approvable || !probe || current?.status === "archived") return;
    void action.perform(() => vf.approveEdaProvider(item.provider_id, item.provider_version_id, probe.probe_id), () => { refresh(); onChanged(); });
  }
  function stop(status: "disabled" | "archived") {
    if (disabled || !current) return;
    void action.perform(() => vf.changeEdaStatus(item.provider_id, item.provider_version_id, status, current.status), () => { refresh(); onChanged(); });
  }
  return <section className="stack" aria-label="执行 Provider 详情">
    <CapabilityNotice error={detail.error} onRetry={refresh} capability="Execution Provider detail" />
    <CapabilityNotice error={action.error} />
    <CapabilityNotice error={pollError} onRetry={() => setPollEpoch((value) => value + 1)} capability="Connection test polling" />
    {current ? <>
      <h3>{current.provider_id} v{current.version} · {current.status}</h3>
      <p>{current.spec.endpoint} · Secret: {current.spec.secret_ref ? "已配置引用（不返回原文）" : "Not Configured"}</p>
      <p>已批准阶段：{current.granted_stages.join(", ") || "无"} · 许可：{findings?.license ?? "not_reported"}</p>
      <p>连接探测：{probe?.state ?? "未探测"} · 仿真：未由连接探测执行</p>
      {findings ? <div role="status">
        <p>可达 {String(findings.reachable)} · 协议 {String(findings.protocol_ok)} · 认证 {String(findings.auth_ok)} · 通道 {findings.transport}</p>
        {findings.failure ? <p>Environment Unavailable · {findings.failure}: {findings.detail}</p> : <p>{findings.detail}</p>}
        <ul>{findings.tools.map((tool) => <li key={tool.name}>{tool.name} {tool.version} · {tool.stages.join(", ")} · {tool.native_report} · signoff=false</li>)}</ul>
      </div> : null}
      <div className="row wrap">
        <button className="button" type="button" disabled={disabled || !canProbe} onClick={test}>Test Connection</button>
        <button className="button" type="button" disabled={disabled || !approvable || current.status === "archived"} onClick={approve}>批准探测能力</button>
        <button className="button" type="button" disabled={disabled || ["disabled", "archived"].includes(current.status)} onClick={() => stop("disabled")}>停用执行 Provider</button>
        <button className="button" type="button" disabled={disabled || current.status === "archived"} onClick={() => {
          if (window.confirm("归档此 Provider 版本？历史保留，该版本不能再启用。")) stop("archived");
        }}>归档执行版本</button>
        <button className="button" type="button" disabled={disabled} onClick={() => onEdit(current.spec)}>复制为新配置版本</button>
      </div>
      <button className="button" type="button" onClick={refresh} disabled={detail.loading || action.busy}>刷新探测状态</button>
    </> : null}
  </section>;
}

export function RemoteProvidersPage() {
  const { client, session } = useProductSession();
  const authMode = useEnterpriseAuthMode();
  const [params, setParams] = useSearchParams();
  const projects = useMemo(() => {
    const seen = new Map<string, { tenant: string; project: string }>();
    for (const space of session.spaces) if (space.project) seen.set(`${space.tenant}/${space.project}`, { tenant: space.tenant, project: space.project });
    return [...seen.values()];
  }, [session.spaces]);
  const requested = projects.find((item) => `${item.tenant}/${item.project}` === params.get("project")) ?? projects[0] ?? null;
  const scopeKey = requested ? `${requested.tenant}/${requested.project}` : "";
  const spaces = useMemo(() => workspaceSpaces(session.spaces).filter((item) =>
    `${item.tenant}/${item.project}` === scopeKey), [session.spaces, scopeKey]);
  const space = spaces.find((item) => item.workspace === params.get("workspace")) ?? spaces[0] ?? null;
  const vf = useMemo(() => space ? bindIdeVerification(client.ide(space).request, space) : null, [client, space]);
  const canManage = requested !== null && (authMode === "oidc" || authMode === "local_token") && roleAtLeast(projectRole(session.data?.roles ?? [], requested.tenant, requested.project), "project_admin");
  const entries = useAbortableLoad((signal) => requested ? client.registryEntries({ tenant: requested.tenant, project: requested.project, include_disabled: true, limit: 200 }, signal) : Promise.resolve(null), [client, scopeKey]);
  const action = useAction();
  const [createRevision, setCreateRevision] = useState<RevisionDraft>(EMPTY_REVISION);
  const [appendRevision, setAppendRevision] = useState<RevisionDraft>(EMPTY_REVISION);
  const [createMeta, setCreateMeta] = useState({ entry_id: "", display_name: "", description: "", source_kind: "commercial", ecosystem: "generic", transport: "http", priority: "100" });
  const [appendId, setAppendId] = useState("");

  function selectProject(next: string) {
    const merged = new URLSearchParams(params);
    merged.set("project", next);
    setParams(merged, { replace: true });
    setAppendId("");
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!requested || !canManage) return;
    await action.perform(() => client.createRegistryEntry({
      tenant: requested.tenant, project: requested.project, entry_id: createMeta.entry_id.trim(), display_name: createMeta.display_name.trim(),
      description: createMeta.description.trim(), source_kind: createMeta.source_kind as "commercial", ecosystem: createMeta.ecosystem as "generic",
      transport: createMeta.transport as "http", priority: Number(createMeta.priority), revision: revisionBody(createRevision),
    }), () => entries.refresh());
  }

  async function append(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!requested || !canManage || !appendId) return;
    await action.perform(() => client.addRegistryRevision(appendId, { tenant: requested.tenant, revision: revisionBody(appendRevision) }), () => entries.refresh());
  }

  async function status(entry: RegistryEntryViewV3, next: "enabled" | "disabled" | "tombstoned") {
    if (!requested || !canManage) return;
    await action.perform(() => client.setRegistryStatus(entry.entry_id, { tenant: requested.tenant, status: next }), () => entries.refresh());
  }

  return <div className="stack settings-page">
    <SettingsTabs />
    <header className="stack"><h1>Remote EDA Providers</h1><p className="muted">These are Registry entries, not model providers. Endpoint and secret references are configuration metadata; only the server can resolve and use them.</p></header>
    <Panel title="Registry scope" hint="Entries are read from one authorized project scope, including disabled and tombstoned entries.">
      <label><span>Project</span><select aria-label="Registry project" value={scopeKey} disabled={!projects.length} onChange={(event) => selectProject(event.target.value)}>{projects.map((item) => <option key={`${item.tenant}/${item.project}`} value={`${item.tenant}/${item.project}`}>{item.tenant} / {item.project}</option>)}</select></label>
      <button type="button" className="button" onClick={entries.refresh} disabled={entries.loading}>Refresh registry</button>
      <p className="muted">Registry health is historical. Use Execution Providers below for a new connection test; a probe never counts as simulation PASS.</p>
      <label>Execution workspace<select value={space?.workspace ?? ""} disabled={!spaces.length} onChange={(event) => {
        const next = new URLSearchParams(params); next.set("workspace", event.target.value); setParams(next, { replace: true });
      }}>{spaces.map((item) => <option key={item.workspace} value={item.workspace}>{item.workspace}</option>)}</select></label>
    </Panel>
    {vf && space ? <ExecutionProviders key={`${session.data?.subject}/${scopeKey}/${space.workspace}/${canManage}`} vf={vf} canManage={canManage} />
      : <p className="muted">Execution Providers require an authorized workspace. Registry configuration remains available.</p>}
    <CapabilityNotice error={entries.error} onRetry={entries.refresh} capability="Remote EDA provider registry" />
    {entries.error && entries.data ? <p role="status" className="dev-mode-banner">Refresh failed; showing the last verified Registry entries.</p> : null}
    <CapabilityNotice error={action.error} />
    {entries.data ? entries.data.items.length === 0 ? <Panel title="Remote EDA Providers"><p className="muted">No Registry entries were returned for this project scope.</p></Panel> : <div className="table-scroll"><table className="table registry-table"><thead><tr><th>Provider</th><th>Configuration</th><th>Capabilities</th><th>Status</th><th>Server-reported health</th><th>Management</th></tr></thead><tbody>
      {entries.data.items.map((entry) => <tr key={entry.entry_id}>
        <td><strong>{entry.display_name}</strong><div className="muted mono">{entry.entry_id}</div><div className="muted">{entry.source_kind} · {entry.ecosystem} · {entry.transport}</div><div className="muted">priority {entry.priority}</div></td>
        <td><div>Revision {entry.current_revision}</div><div className="mono">endpoint: {entry.revision.endpoint_ref || "not published"}</div><div>secret reference: {entry.revision.has_secret ? "configured (value never returned)" : "not configured"}</div><div className="mono">command: {entry.revision.command_name || "not published"}</div><div className="muted">{entry.revision.note || "No revision note."}</div></td>
        <td>{entry.revision.capabilities.length ? <ul>{entry.revision.capabilities.map((capability) => <li key={`${capability.stage}:${capability.native_report}`}>{capability.stage} · {capability.native_report} · {capability.equivalence_class}{capability.signoff ? " · signoff" : ""}</li>)}</ul> : "not declared"}{entry.revision.adapter_approved ? "" : <p className="inline-error">Adapter/parser is not approved for routing.</p>}</td>
        <td>{entry.status}</td>
        <td>{entry.health.effective_state}{entry.health.expired ? " · expired" : ""}<div className="muted">reported: {entry.health.state}</div><div className="muted">source: {entry.health.source || "not published"}</div><div className="muted">checked: {entry.health.checked_at}</div><div className="muted">expires: {entry.health.expires_at}</div><div className="muted">{entry.health.detail || "No health detail published."}</div></td>
        <td><div className="row wrap"><button type="button" className="button" disabled={!canManage || action.busy || entry.status === "enabled"} onClick={() => void status(entry, "enabled")}>Enable</button><button type="button" className="button" disabled={!canManage || action.busy || entry.status === "disabled"} onClick={() => void status(entry, "disabled")}>Disable</button><button type="button" className="button" disabled={!canManage || action.busy || entry.status === "tombstoned"} onClick={() => { if (window.confirm(`Tombstone ${entry.entry_id}? This disables routing but preserves history.`)) void status(entry, "tombstoned"); }}>Tombstone</button></div></td>
      </tr>)}</tbody></table></div> : null}
    {!canManage ? <Panel title="Registry management" hint="Management actions require project_admin at the selected scope."><p className="muted">{authMode === "none" ? "Authentication is disabled; Registry writes are unavailable." : authMode === "unknown" ? "Authentication mode could not be verified; Registry writes are unavailable." : "Your current role can read Registry entries but cannot create, revise or change their status."}</p></Panel> : requested ? <>
      <Panel title="Register remote EDA provider" hint="Creates immutable revision 1. References are sent to the server; secret values are never requested or displayed.">
        <form className="stack" onSubmit={(event) => void create(event)}>
          <div className="settings-form-grid">
            <label>Entry id<input required pattern="[a-z][a-z0-9_.\-]{0,63}" value={createMeta.entry_id} onChange={(event) => setCreateMeta({ ...createMeta, entry_id: event.target.value })} /></label>
            <label>Display name<input required maxLength={200} value={createMeta.display_name} onChange={(event) => setCreateMeta({ ...createMeta, display_name: event.target.value })} /></label>
            <label>Source kind<select value={createMeta.source_kind} onChange={(event) => setCreateMeta({ ...createMeta, source_kind: event.target.value })}>{["commercial", "open_source", "internal", "protocol"].map((value) => <option key={value}>{value}</option>)}</select></label>
            <label>Ecosystem<select value={createMeta.ecosystem} onChange={(event) => setCreateMeta({ ...createMeta, ecosystem: event.target.value })}>{["generic", "verilator", "cocotb", "yosys", "sby", "coverage", "openroad"].map((value) => <option key={value}>{value}</option>)}</select></label>
            <label>Transport<select value={createMeta.transport} onChange={(event) => setCreateMeta({ ...createMeta, transport: event.target.value })}>{["http", "rpc", "mcp", "docker", "local_process"].map((value) => <option key={value}>{value}</option>)}</select></label>
            <label>Priority<input type="number" min={0} max={1000} required value={createMeta.priority} onChange={(event) => setCreateMeta({ ...createMeta, priority: event.target.value })} /></label>
            <label>Description<input maxLength={1000} value={createMeta.description} onChange={(event) => setCreateMeta({ ...createMeta, description: event.target.value })} /></label>
          </div>
          <RevisionFields prefix="New" value={createRevision} onChange={setCreateRevision} disabled={action.busy} />
          <button type="submit" className="button button-primary align-start" disabled={action.busy}>Register provider</button>
        </form>
      </Panel>
      <Panel title="Append immutable revision" hint="Existing revisions are never overwritten. The server assigns the next revision number.">
        <form className="stack" onSubmit={(event) => void append(event)}>
          <label>Registry entry<select required value={appendId} onChange={(event) => { setAppendId(event.target.value); const found = entries.data?.items.find((item) => item.entry_id === event.target.value); if (found) setAppendRevision({ ...EMPTY_REVISION, adapter: found.revision.adapter, parser: found.revision.parser, endpoint_ref: found.revision.endpoint_ref ?? "", secret_ref: "", command_name: found.revision.command_name ?? "", note: "", stage: found.revision.capabilities[0]?.stage ?? "lint", native_report: found.revision.capabilities[0]?.native_report ?? "lint.txt", equivalence_class: found.revision.capabilities[0]?.equivalence_class ?? "lint-text" }); }}><option value="">Select entry</option>{entries.data?.items.map((entry) => <option key={entry.entry_id} value={entry.entry_id}>{entry.entry_id} (revision {entry.current_revision})</option>)}</select></label>
          <RevisionFields prefix="Revision" value={appendRevision} onChange={setAppendRevision} disabled={action.busy} />
          <p className="muted">Leave the secret reference empty to publish a revision without one. Stored secret values are never returned for pre-filling.</p>
          <button type="submit" className="button button-primary align-start" disabled={action.busy || !appendId}>Append revision</button>
        </form>
      </Panel>
    </> : null}
  </div>;
}
