import { useEffect, useMemo, useState, type FormEvent } from "react";
import { bindIdeVerification, type IdeEdaProbe, type IdeEdaSpec, type IdeEdaSummary, type IdeVerificationClient } from "../api/ideVerification";
import { useOperationKey } from "../hooks/useOperationKey";
import { useSearchParams } from "react-router-dom";

import type { RegistryCapabilityBodyV3, RegistryEntryViewV3, RegistryRevisionBodyV3, RegistryStageV3 } from "../api/enterprise";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { ProviderBrand } from "../components/ProviderBrand";
import type { WorkspaceClient } from "../api/workspace";
import { useProductSession } from "../components/ProductSessionContext";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useEnterpriseAuthMode } from "../hooks/useEnterpriseAuthMode";
import { projectRole, roleAtLeast } from "../lib/enterpriseRoles";
import { workspaceSpaces } from "../lib/canvasScope";
import "./RemoteProvidersPage.css";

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
  const [editing, setEditing] = useState(false);
  const action = useAction();
  function save(event: FormEvent) {
    event.preventDefault();
    if (!canManage || action.busy || list.error) return;
    void action.perform(() => vf.registerEdaProvider(providerId.trim(), spec), () => {
      setEditing(false);
      list.refresh();
    });
  }
  return <section className="provider-section">
    <div className="provider-section-head">
      <h2>Execution providers</h2>
      <div className="provider-actions">
        <button className="button" type="button" disabled={list.loading} onClick={list.refresh}>Refresh</button>
        {canManage ? <button className="button button-primary" type="button" onClick={() => {
          setProviderId(""); setSpec(DEFAULT_SPEC); setEditing(true);
        }}>New execution provider</button> : null}
      </div>
    </div>
    <CapabilityNotice error={list.error} onRetry={list.refresh} capability="Execution Providers" />
    <CapabilityNotice error={action.error} />
    {list.data && !list.error ? <>
      {list.data.truncated ? <p role="status">版本窗口已截断，列表并不完整。</p> : null}
      {!list.data.items.length ? <p className="muted">当前工作区尚未登记执行 Provider。</p> : <ul className="provider-list">
        {list.data.items.map((item) => <li key={item.provider_version_id}>
          <ProviderBrand name={item.vendor} />
          <button className="button" type="button" onClick={() => setSelected(item)}>{item.provider_id} · v{item.version}</button>
          {" "}{item.vendor} · {item.status} · {item.granted_stages.join(", ") || "无已批准能力"}
        </li>)}
      </ul>}
      {selected ? <ExecutionProviderDetail key={selected.provider_version_id} vf={vf} item={selected} canManage={canManage}
        onChanged={list.refresh} onEdit={(value) => {
          setProviderId(selected.provider_id); setSpec(value); setEditing(true);
        }} /> : null}
      {canManage && editing ? <form className="provider-form" onSubmit={save}>
        <h3>Execution configuration</h3>
        <fieldset disabled={action.busy} className="settings-form-grid">
          <label>Provider id<input required pattern="[a-z][a-z0-9_.\-]{0,63}" value={providerId} onChange={(e) => setProviderId(e.target.value)} /></label>
          <label>工具品牌<select value={spec.vendor} onChange={(e) => setSpec({ ...spec, vendor: e.target.value })}>
            {["vcs", "xcelium", "questa", "arbitrary"].map((vendor) => <option key={vendor}>{vendor}</option>)}</select></label>
          <label>执行协议<select value={spec.protocol} onChange={(e) => setSpec({ ...spec, protocol: e.target.value as IdeEdaSpec["protocol"] })}>
            {["http", "mcp"].map((protocol) => <option key={protocol}>{protocol}</option>)}
            {spec.protocol === "rpc" ? <option value="rpc" disabled>rpc · unsupported</option> : null}</select></label>
          {spec.protocol === "mcp" ? <p className="provider-form-hint">MCP Streamable HTTP · requires the approved ChipDesign EDA tool contract · connection probe does not run simulation</p> : null}
          <label>Adapter 版本<input required maxLength={64} value={spec.adapter_version} onChange={(e) => setSpec({ ...spec, adapter_version: e.target.value })} /></label>
          <label>已批准端点 ID<input required value={spec.endpoint_id} onChange={(e) => setSpec({ ...spec, endpoint_id: e.target.value })} /></label>
          <label>端点 URI<input required type="url" maxLength={255} placeholder={spec.protocol === "mcp" ? "https://eda.example:443/mcp" : "https://eda.example:443/invoke"} value={spec.endpoint} onChange={(e) => setSpec({ ...spec, endpoint: e.target.value })} /></label>
          <label>Secret 引用<input maxLength={64} value={spec.secret_ref ?? ""} onChange={(e) => setSpec({ ...spec, secret_ref: e.target.value || null })} /></label>
          {Object.entries(spec.timeouts).map(([key, value]) => <label key={key}>{key} (秒)<input required type="number" min={key === "poll_interval_s" ? 0.5 : 0.1}
            max={key === "connect_s" ? 30 : key === "poll_interval_s" ? 300 : 120} step="any" value={value}
            onChange={(e) => setSpec({ ...spec, timeouts: { ...spec.timeouts, [key]: e.target.valueAsNumber } })} /></label>)}
          <label>配置说明<input maxLength={500} value={spec.notes} onChange={(e) => setSpec({ ...spec, notes: e.target.value })} /></label>
        </fieldset>
        <div className="provider-actions">
          <button className="button button-primary" type="submit" disabled={action.busy}>保存执行配置</button>
          <button className="button" type="button" onClick={() => setEditing(false)}>Cancel</button>
        </div>
      </form> : !canManage ? <p className="muted">Read only · project admin required for changes.</p> : null}
    </> : null}
  </section>;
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
  const approvable = probe?.state === "passed" && !!findings
    && ["http", "mcp"].includes(findings.transport) && !findings.failure
    && findings.reachable && findings.protocol_ok && findings.auth_ok
    && findings.tools.length > 0 && !pollError;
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
  return <section className="provider-detail" aria-label="执行 Provider 详情">
    <CapabilityNotice error={detail.error} onRetry={refresh} capability="Execution Provider detail" />
    <CapabilityNotice error={action.error} />
    <CapabilityNotice error={pollError} onRetry={() => setPollEpoch((value) => value + 1)} capability="Connection test polling" />
    {current ? <>
      <h3 className="provider-name"><ProviderBrand name={current.spec.vendor} />{current.provider_id} v{current.version} · {current.status}</h3>
      <p>{current.spec.endpoint} · Secret: {current.spec.secret_ref ? "已配置引用（不返回原文）" : "Not Configured"}</p>
      <p>已批准阶段：{current.granted_stages.join(", ") || "无"} · 许可：{findings?.license ?? "not_reported"}</p>
      <p>统一工作流支持：{current.unified_stages?.join(", ") || (current.unified_stages ? "无匹配合同" : "服务端未报告")}</p>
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

function ComputeEnvironments({ api }: { api: WorkspaceClient }) {
  const catalogue = useAbortableLoad(signal => api.computeEnvironments(signal), [api]);
  const leases = useAbortableLoad(signal => api.taskResources(signal), [api]);
  return <section className="provider-section">
    <div className="provider-section-head">
      <h2>Compute environments</h2>
      <button type="button" className="button" disabled={catalogue.loading || leases.loading}
        onClick={() => { catalogue.refresh(); leases.refresh(); }}>Refresh</button>
    </div>
    <CapabilityNotice error={catalogue.error} onRetry={catalogue.refresh} capability="Compute environments" />
    {!catalogue.error && catalogue.data && (catalogue.data.length ? <div className="table-scroll">
      <table className="provider-table"><thead><tr><th>Environment</th><th>Scheduler / queue</th>
        <th>Runtime</th><th>Worker capacity</th><th>Stages / tools</th><th>License request</th><th>Configuration</th></tr></thead>
        <tbody>{catalogue.data.map(item => <tr key={item.environment_id}>
          <td>{item.name}<small>{item.environment_id} · v{item.version}</small>
            {item.status === "active" && item.desktop && item.desktop_url?.startsWith("https://") &&
              <a href={item.desktop_url} target="_blank" rel="noopener noreferrer">{item.desktop} ↗</a>}</td>
          <td>{item.via_ssh ? "SSH → " : ""}{item.scheduler}<small>{item.queue}</small></td>
          <td>{item.runtime}{item.shared_storage && <small>Shared mount required</small>}</td>
          <td>{item.cpus} CPU · {item.memory_mib} MiB<small>{item.wall_minutes} min</small></td>
          <td>{item.stages.join(" · ")}<small>{item.tools.join(", ")}</small></td><td>{item.license_feature ?? "—"}</td>
          <td>{item.status === "active" ? "Configured" : item.status}</td>
        </tr>)}</tbody>
      </table></div> : <p className="muted">No compute environments configured for this workspace.</p>)}
    <div className="provider-section-head">
      <h3>Current workspace allocations</h3>
      {!leases.error && leases.data?.live_worker_sessions !== undefined &&
        <span>Live worker sessions · {leases.data.live_worker_sessions}</span>}
    </div>
    <CapabilityNotice error={leases.error} onRetry={leases.refresh} capability="Worker allocations" />
    {!leases.error && leases.data && (leases.data.hosts.length ? <div className="table-scroll">
      <table className="provider-table"><thead><tr><th>Host</th><th>Leases</th><th>CPU</th><th>RAM · MiB</th></tr></thead>
        <tbody>{leases.data.hosts.map(h => <tr key={h.host_id}><td>{h.host_id}</td>
          <td>{h.workspace_allocated.concurrent}</td><td>{h.workspace_allocated.cpus} / {h.capacity_cpus}</td>
          <td>{h.workspace_allocated.memory_mib} / {h.capacity_memory_mib}</td></tr>)}</tbody></table>
    </div> : <p className="muted">No active leases.</p>)}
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
  const canManage = requested !== null && (authMode === "oidc" || authMode === "local" || authMode === "local_token") && roleAtLeast(projectRole(session.data?.roles ?? [], requested.tenant, requested.project), "project_admin");
  const entries = useAbortableLoad((signal) => requested ? client.registryEntries({ tenant: requested.tenant, project: requested.project, include_disabled: true, limit: 200 }, signal) : Promise.resolve(null), [client, scopeKey]);
  const action = useAction();
  const [createRevision, setCreateRevision] = useState<RevisionDraft>(EMPTY_REVISION);
  const [appendRevision, setAppendRevision] = useState<RevisionDraft>(EMPTY_REVISION);
  const [createMeta, setCreateMeta] = useState({ entry_id: "", display_name: "", description: "", source_kind: "commercial", ecosystem: "generic", transport: "http", priority: "100" });
  const [appendId, setAppendId] = useState("");
  const [view, setView] = useState<"registry" | "execution" | "compute">("registry");
  const workspaceApi = useMemo(() => space ? client.workspace(space) : null, [client, space]);
  const [form, setForm] = useState<"new" | "revision" | null>(null);
  const [selectedEntry, setSelectedEntry] = useState<string | null>(null);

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
    }), () => { setForm(null); entries.refresh(); });
  }

  async function append(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!requested || !canManage || !appendId) return;
    await action.perform(() => client.addRegistryRevision(appendId, { tenant: requested.tenant, revision: revisionBody(appendRevision) }), () => { setForm(null); entries.refresh(); });
  }

  async function status(entry: RegistryEntryViewV3, next: "enabled" | "disabled" | "tombstoned") {
    if (!requested || !canManage) return;
    await action.perform(() => client.setRegistryStatus(entry.entry_id, { tenant: requested.tenant, status: next }), () => entries.refresh());
  }

  function editRevision(entry: RegistryEntryViewV3) {
    setAppendId(entry.entry_id);
    setAppendRevision({ ...EMPTY_REVISION, adapter: entry.revision.adapter, parser: entry.revision.parser,
      endpoint_ref: entry.revision.endpoint_ref ?? "", command_name: entry.revision.command_name ?? "",
      stage: entry.revision.capabilities[0]?.stage ?? "lint",
      native_report: entry.revision.capabilities[0]?.native_report ?? "lint.txt",
      equivalence_class: entry.revision.capabilities[0]?.equivalence_class ?? "lint-text" });
    setForm("revision");
  }
  const selected = entries.data?.items.find((entry) => entry.entry_id === selectedEntry);
  return <div className="provider-workbench">
    <header className="provider-header">
      <h1>Remote EDA Providers</h1>
      <label>Project <select aria-label="Registry project" value={scopeKey} disabled={!projects.length} onChange={(event) => {
        selectProject(event.target.value); setForm(null); setSelectedEntry(null);
      }}>{projects.map((item) => <option key={item.tenant + "/" + item.project} value={item.tenant + "/" + item.project}>{item.tenant} / {item.project}</option>)}</select></label>
    </header>
    <nav className="provider-tabs" aria-label="Provider views">
      <button type="button" aria-current={view === "registry" ? "page" : undefined} onClick={() => setView("registry")}>Registry</button>
      <button type="button" aria-current={view === "execution" ? "page" : undefined} onClick={() => setView("execution")}>Execution</button>
      <button type="button" aria-current={view === "compute" ? "page" : undefined} onClick={() => setView("compute")}>Environments</button>
    </nav>
    <div hidden={view !== "registry"} className="provider-view">
      <section className="provider-section">
        <div className="provider-section-head">
          <h2>Provider registry</h2>
          <div className="provider-actions">
            <button type="button" className="button" onClick={entries.refresh} disabled={entries.loading}>Refresh</button>
            {canManage ? <button type="button" className="button button-primary" onClick={() => { setCreateRevision(EMPTY_REVISION); setForm("new"); }}>Register provider</button> : null}
          </div>
        </div>
        <p className="muted">Health indicates connectivity only; a probe never counts as simulation PASS.</p>
        {!canManage && session.data && requested ? <p className="muted">{authMode === "none"
          ? "Authentication is disabled; Registry writes are unavailable."
          : "You can read Registry entries but cannot create or change them."}</p> : null}
        <CapabilityNotice error={entries.error} onRetry={entries.refresh} capability="Remote EDA provider registry" />
        <CapabilityNotice error={action.error} />
        {entries.error && entries.data ? <p role="status" className="dev-mode-banner">Refresh failed; showing the last verified entries.</p> : null}
        {entries.data ? entries.data.items.length ? <div className="table-scroll"><table className="table provider-table">
          <thead><tr><th>Provider</th><th>Type / transport</th><th>Stages</th><th>Revision</th><th>Status</th><th>Health</th></tr></thead>
          <tbody>{entries.data.items.map((entry) => <tr key={entry.entry_id} className={selectedEntry === entry.entry_id ? "provider-selected" : undefined}>
            <td><button type="button" className="provider-name provider-select" aria-pressed={selectedEntry === entry.entry_id} onClick={() => setSelectedEntry(entry.entry_id)}>
              <ProviderBrand name={entry.revision.adapter} fallback={entry.entry_id} />
              <span><strong>{entry.display_name}</strong><small className="mono">{entry.entry_id}</small></span>
            </button></td>
            <td>{entry.source_kind} · {entry.transport}<small>{entry.ecosystem}</small></td>
            <td>{entry.revision.capabilities.map((capability) => capability.stage).join(", ") || "—"}</td>
            <td>v{entry.current_revision}</td><td>{entry.status}</td>
            <td>{entry.health.effective_state}{entry.health.expired ? " · expired" : ""}</td>
          </tr>)}</tbody>
        </table></div> : <p className="muted">No providers registered for this project.</p> : null}
      </section>
      {selected ? <section className="provider-section">
        <div className="provider-section-head">
          <h2 className="provider-name"><ProviderBrand name={selected.revision.adapter} fallback={selected.entry_id} />{selected.display_name}</h2>
          <div className="provider-actions">
            {canManage ? <>
              <button type="button" className="button" disabled={action.busy} onClick={() => editRevision(selected)}>New revision</button>
              <button type="button" className="button" disabled={action.busy || selected.status === "enabled"} onClick={() => void status(selected, "enabled")}>Enable</button>
              <button type="button" className="button" disabled={action.busy || selected.status === "disabled"} onClick={() => void status(selected, "disabled")}>Disable</button>
              <button type="button" className="button" disabled={action.busy || selected.status === "tombstoned"} onClick={() => {
                if (window.confirm("Tombstone " + selected.entry_id + "? History is preserved.")) void status(selected, "tombstoned");
              }}>Tombstone</button>
            </> : null}
            <button type="button" className="button" onClick={() => setSelectedEntry(null)}>Close</button>
          </div>
        </div>
        <dl className="provider-fields">
          <dt>Endpoint reference</dt><dd className="mono">{selected.revision.endpoint_ref || "—"}</dd>
          <dt>Secret reference</dt><dd>{selected.revision.has_secret ? "Configured" : "—"}</dd>
          <dt>Adapter / parser</dt><dd>{selected.revision.adapter} / {selected.revision.parser}</dd>
          <dt>Command</dt><dd>{selected.revision.command_name || "—"}</dd>
          <dt>Priority</dt><dd>{selected.priority}</dd>
          <dt>Capabilities</dt><dd>{selected.revision.capabilities.map((c) => c.stage + " · " + c.native_report + " · " + c.equivalence_class + (c.signoff ? " · signoff" : "")).join(" / ") || "—"}</dd>
          <dt>Routing</dt><dd>{selected.revision.adapter_approved ? "Approved" : "Adapter/parser not approved"}</dd>
          <dt>Health source</dt><dd>{selected.health.source || "—"} · {selected.health.state}</dd>
          <dt>Checked / expires</dt><dd>{selected.health.checked_at || "—"} / {selected.health.expires_at || "—"}</dd>
          {selected.health.detail ? <><dt>Health detail</dt><dd>{selected.health.detail}</dd></> : null}
          {selected.revision.note ? <><dt>Note</dt><dd>{selected.revision.note}</dd></> : null}
        </dl>
      </section> : null}
      {canManage && requested && form === "new" ? <section className="provider-section">
        <h2>Register provider</h2>
        <form className="provider-form" onSubmit={(event) => void create(event)}>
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
          <div className="provider-actions">
            <button type="submit" className="button button-primary" disabled={action.busy}>Register provider</button>
            <button type="button" className="button" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </form>
      </section> : null}
      {canManage && requested && form === "revision" ? <section className="provider-section">
        <h2>New revision · {appendId}</h2>
        <form className="provider-form" onSubmit={(event) => void append(event)}>
          <RevisionFields prefix="Revision" value={appendRevision} onChange={setAppendRevision} disabled={action.busy} />
          <div className="provider-actions">
            <button type="submit" className="button button-primary" disabled={action.busy || !appendId}>Append revision</button>
            <button type="button" className="button" onClick={() => setForm(null)}>Cancel</button>
          </div>
        </form>
      </section> : null}
      {!canManage ? <p className="muted">Registry is read only. Project administrator access is required for changes.</p> : null}
    </div>
    <div hidden={view === "registry"} className="provider-view">
      <div className="provider-actions">
        <label>Workspace <select aria-label="Execution workspace" value={space?.workspace ?? ""} disabled={!spaces.length} onChange={(event) => {
          const next = new URLSearchParams(params); next.set("workspace", event.target.value); setParams(next, { replace: true });
        }}>{spaces.map((item) => <option key={item.workspace} value={item.workspace}>{item.workspace}</option>)}</select></label>
      </div>
      {view === "compute" && workspaceApi && space &&
        <ComputeEnvironments key={session.data?.subject + "/" + scopeKey + "/" + space.workspace} api={workspaceApi} />}
      <div hidden={view !== "execution"}>
        {vf && space && <ExecutionProviders key={session.data?.subject + "/" + scopeKey + "/" + space.workspace + "/" + canManage} vf={vf} canManage={canManage} />}
      </div>
      {!space && <p className="muted">An authorized workspace is required.</p>}
    </div>
  </div>;
}
