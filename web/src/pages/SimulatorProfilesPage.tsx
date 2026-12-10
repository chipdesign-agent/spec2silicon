import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import type { RegistryEntryViewV3 } from "../api/enterprise";
import { bindIdeVerification } from "../api/ideVerification";
import { SettingsTabs } from "../components/SettingsTabs";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { Panel } from "../components/Panel";
import { SimulatorProfileManager } from "../components/enterprise/SimulatorProfileManager";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useProductSession } from "../components/ProductSessionContext";
import { chooseSpace, spaceKey, workspaceSpaces } from "../lib/canvasScope";
import { CapabilityNotice as Notice } from "../components/CapabilityNotice";

export function SimulatorProfilesPage() {
  const { client, session } = useProductSession();
  const [params, setParams] = useSearchParams();
  const spaces = useMemo(() => workspaceSpaces(session.spaces), [session.spaces]);
  const space = chooseSpace(spaces, params.get("space"));
  const api = useMemo(() => space ? client.workspace(space) : null, [client, space]);
  // 验证侧 IDE 契约复用 ide 命名空间已经配好会话/CSRF/401 的传输层，不再写第二套。
  const vf = useMemo(() => space ? bindIdeVerification(client.ide(space).request, space) : null, [client, space]);
  // 与 WorkspaceFlow 同一规则：服务端才是授权真相，本地只提前禁用越权入口。
  const canManage = !!space && session.spaces.some((item) => item.tenant === space.tenant
    && item.project === space.project && item.workspace === space.workspace && item.role !== "viewer");
  const profiles = useAbortableLoad((signal) => api ? api.profiles(signal) : Promise.resolve(null), [api]);
  const tools = useAbortableLoad((signal) => space ? client.registryEntries({ tenant: space.tenant, project: space.project, include_disabled: true, limit: 200 }, signal) : Promise.resolve(null), [client, space]);

  if (session.loading && !session.data) return <Panel title="Simulator Profiles"><p className="muted">Loading the enterprise session…</p></Panel>;
  if (!space) return <div className="stack"><SettingsTabs /><Panel title="Simulator Profiles" hint="Verification Workflow Profiles and Registered Tools are separate capabilities."><p className="muted">No workspace grant is available. Choose a workspace after an administrator grants access.</p></Panel></div>;

  function select(next: string) {
    const merged = new URLSearchParams(params);
    merged.set("space", next);
    setParams(merged, { replace: true });
  }

  return <div className="stack settings-page">
    <SettingsTabs />
    <header className="stack"><h1>Simulator Profiles</h1><p className="muted">Verification Workflow Profiles select a workflow. Registered Tools describe separately registered EDA capabilities. Neither list is renamed or merged into the other.</p></header>
    <Panel title="Workspace" hint="Only workspaces granted to the current session can be inspected.">
      <label><span>Workspace</span><select aria-label="Profile workspace" value={spaceKey(space)} onChange={(event) => select(event.target.value)}>
        {spaces.map((item) => <option key={spaceKey(item)} value={spaceKey(item)}>{spaceKey(item)}</option>)}
      </select></label>
    </Panel>
    <section className="stack" aria-labelledby="workflow-profiles-heading">
      <h2 id="workflow-profiles-heading">Verification Workflow Profiles</h2>
      <CapabilityNotice error={profiles.error} onRetry={profiles.refresh} capability="Verification workflow profiles" />
      {profiles.error && profiles.data ? <p role="status" className="dev-mode-banner">Refresh failed; showing the last verified workflow profiles.</p> : null}
      {profiles.data ? profiles.data.items.length === 0 ? <Panel title="Verification Workflow Profiles"><p className="muted">No workflow profiles are published for this workspace.</p></Panel> : <div className="table-scroll"><table className="table"><thead><tr><th>Workflow</th><th>Version</th><th>Stages</th><th>Edges</th><th>Default resources</th></tr></thead><tbody>
        {profiles.data.items.map((profile) => <tr key={`${profile.workflow_id}@${profile.version}`}><td><code>{profile.workflow_id}</code></td><td>{profile.version}</td><td>{profile.stages.map((stage) => `${stage.stage_id} (${stage.kind})`).join(", ")}</td><td>{profile.edges.length}</td><td>{profiles.data!.default_resources.cpus} CPU · {profiles.data!.default_resources.memory_mib} MiB · {profiles.data!.default_resources.timeout_s}s</td></tr>)}
      </tbody></table></div> : null}
      <p className="muted">Read-only: the deployed API publishes workflow profiles through the verification workflow
        {" "}canvas (per task), not through a workspace-level write endpoint here. Nothing on this page invents a profile.</p>
    </section>
    {vf ? <SimulatorProfileManager vf={vf} canManage={canManage} /> : null}
    <section className="stack" aria-labelledby="registered-tools-heading">
      <h2 id="registered-tools-heading">Registered Tools</h2>
      <Notice error={tools.error} onRetry={tools.refresh} capability="Registered tools" />
      {tools.error && tools.data ? <p role="status" className="dev-mode-banner">Refresh failed; showing the last verified Registry entries.</p> : null}
      {tools.data ? tools.data.items.length === 0 ? <Panel title="Registered Tools"><p className="muted">No registered tool entries were returned for this project scope.</p></Panel> : <div className="table-scroll"><table className="table"><thead><tr><th>Entry</th><th>Stage</th><th>Adapter / parser</th><th>Transport</th><th>Status</th><th>Health (server-reported)</th></tr></thead><tbody>
        {tools.data.items.map((entry) => <RegistryToolRow key={entry.entry_id} entry={entry} />)}
      </tbody></table></div> : null}
      <p className="muted">Health is the latest server-reported record, not an active connection test from this page.</p>
    </section>
  </div>;
}

function RegistryToolRow({ entry }: { entry: RegistryEntryViewV3 }) {
  return <tr><td><strong>{entry.display_name}</strong><div className="muted mono">{entry.entry_id} · revision {entry.current_revision}</div></td><td>{entry.revision.capabilities.map((capability) => capability.stage).join(", ") || "not declared"}</td><td><code>{entry.revision.adapter} / {entry.revision.parser}</code>{entry.revision.adapter_approved ? "" : <div className="muted">not approved for routing</div>}</td><td>{entry.transport}</td><td>{entry.status}</td><td>{entry.health.effective_state}{entry.health.expired ? " · expired" : ""}<div className="muted">source: {entry.health.source || "not published"} · checked {entry.health.checked_at}</div></td></tr>;
}
