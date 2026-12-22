import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { bindIdeVerification } from "../api/ideVerification";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { SimulatorProfileManager } from "../components/enterprise/SimulatorProfileManager";
import { useProductSession } from "../components/ProductSessionContext";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { chooseSpace, spaceKey, workspaceSpaces } from "../lib/canvasScope";
import "./SimulatorSettings.css";

export function SimulatorProfilesPage() {
  const { client, session } = useProductSession();
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<"simulators" | "workflows">("simulators");
  const spaces = useMemo(() => workspaceSpaces(session.spaces), [session.spaces]);
  const space = chooseSpace(spaces, params.get("space"));
  const api = useMemo(() => space ? client.workspace(space) : null, [client, space]);
  const vf = useMemo(() => space ? bindIdeVerification(client.ide(space).request, space) : null, [client, space]);
  const workflows = useAbortableLoad((signal) => api ? api.profiles(signal) : Promise.resolve(null), [api]);
  const canManage = !!space && session.spaces.some((item) => item.tenant === space.tenant
    && item.project === space.project && item.workspace === space.workspace && item.role !== "viewer");

  function select(next: string) {
    const merged = new URLSearchParams(params);
    merged.set("space", next);
    setParams(merged, { replace: true });
  }

  return <div className="simulator-settings">
    <header className="simulator-settings-header">
      <h1>Simulator profiles</h1>
      {space ? <label>Workspace <select aria-label="Profile workspace" value={spaceKey(space)}
        onChange={(event) => select(event.target.value)}>
        {spaces.map((item) => <option key={spaceKey(item)} value={spaceKey(item)}>{spaceKey(item)}</option>)}
      </select></label> : null}
      <Link className="button" to="/settings/providers">EDA tools</Link>
    </header>
    {session.loading && !session.data ? <p role="status">Loading workspaces…</p>
      : !space ? <p>No workspace is available for this session.</p> : <>
        <nav className="profile-tabs" aria-label="Verification settings">
          <button type="button" aria-current={tab === "simulators" ? "page" : undefined}
            onClick={() => setTab("simulators")}>Simulator</button>
          <button type="button" aria-current={tab === "workflows" ? "page" : undefined}
            onClick={() => setTab("workflows")}>Workflows</button>
        </nav>
        {vf ? <div key={spaceKey(space)} hidden={tab !== "simulators"}>
          <SimulatorProfileManager vf={vf} canManage={canManage} compact />
        </div> : null}
        <section hidden={tab !== "workflows"} className="simulator-workflows">
          <div className="profile-toolbar"><h2>Verification workflows</h2>
            <button type="button" className="button" disabled={workflows.loading} onClick={workflows.refresh}>Refresh</button>
          </div>
          <CapabilityNotice error={workflows.error} onRetry={workflows.refresh} capability="Verification workflows" />
          {workflows.data?.items.length ? <div className="table-scroll"><table className="table">
            <thead><tr><th>Workflow</th><th>Version</th><th>Stages</th><th>Edges</th><th>Resources</th></tr></thead>
            <tbody>{workflows.data.items.map((profile) => <tr key={`${profile.workflow_id}@${profile.version}`}>
              <td><code>{profile.workflow_id}</code></td><td>{profile.version}</td>
              <td>{profile.stages.map((stage) => stage.stage_id).join(", ")}</td><td>{profile.edges.length}</td>
              <td>{workflows.data!.default_resources.cpus} CPU · {workflows.data!.default_resources.memory_mib} MiB</td>
            </tr>)}</tbody>
          </table></div> : workflows.data ? <p>No published workflows.</p> : null}
        </section>
      </>}
  </div>;
}
