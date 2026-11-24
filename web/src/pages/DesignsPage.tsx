/**
 * 设计目录：只读展示服务端注册的设计规格，并提供「用该设计新建运行」入口。
 *
 * 注册表由服务端维护；控制台不提供编辑，也不缓存可修改副本。
 */
import { useState } from "react";
import { Link } from "react-router-dom";

import { useApi } from "../api/provider";
import type { CapabilitiesView, DesignConfiguration, DesignView, VerificationPackage } from "../api/types";
import { Panel } from "../components/Panel";
import { SceneMatrix } from "../components/SceneMatrix";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useDesigns } from "../hooks/useDesigns";
import { useCapabilities } from "../hooks/useHealth";
import { errorMessage } from "../lib/errors";

function DesignCard({ design: legacy, capabilities }: { design: DesignView; capabilities: CapabilitiesView | null }) {
  const { client } = useApi();
  const [verificationPackage, setPackage] = useState<VerificationPackage>("legacy");
  const configuration = useAbortableLoad<DesignConfiguration | null>(
    (signal) => verificationPackage === "enhanced-v1"
      ? client.designConfiguration(legacy.design, verificationPackage, undefined, signal)
      : Promise.resolve(null),
    [client, legacy.design, verificationPackage],
  );
  const profiles = capabilities?.profiles.filter((profile) => profile.design === legacy.design && profile.verification_package === verificationPackage) ?? [];
  const enhanced = verificationPackage === "enhanced-v1" && !configuration.error && !configuration.loading
    ? configuration.data : null;
  const resolved = verificationPackage === "legacy" ? legacy : enhanced?.profile;
  const design = resolved ?? legacy;
  return (
    <article className="design-catalogue-card">
      <header className="row">
        <strong className="mono">{design.design}</strong>
        <span className="badge badge-info">{design.level}</span>
        <span className="muted mono">top {design.top}</span>
        <span className="badge badge-info">{resolved?.verification_package ?? (resolved ? "legacy" : "unknown")}</span>
        <label className="field"><span>Registered verification package</span>
          <select value={verificationPackage} onChange={(event) => setPackage(event.target.value as VerificationPackage)}>
            <option value="legacy">legacy</option><option value="enhanced-v1" disabled={capabilities?.features.verification_packages !== true}>enhanced-v1</option>
          </select>
        </label>
        <Link className="button" to={`/runs/new?design=${encodeURIComponent(legacy.design)}&verification_package=${verificationPackage}`}>
          New run
        </Link>
      </header>

      {verificationPackage === "enhanced-v1" && configuration.error ?
        <p className="inline-error">{errorMessage(configuration.error)}</p> : null}
      {verificationPackage === "enhanced-v1" && configuration.loading ?
        <p className="muted">Loading enhanced registration; this is not execution or an installed-tool probe.</p> : null}
      <details><summary>Declared versions and parameter configurations</summary>
        {profiles.length ? <ul className="plain-list">{profiles.map((profile, index) => (
          <li key={index}>Specification v{profile.specification_version} · {JSON.stringify(profile.parameters)} · not_run
            <ul>{profile.formal_tasks.map((task) => <li key={task.name}>{task.name}: {task.mode}, depth {task.depth}</li>)}</ul>
          </li>
        ))}</ul> : <p className="muted">unknown — capability declarations are unavailable.</p>}
        <p className="muted">Registered scopes only. No simulation, quality, proof or installed-tool result is implied.</p>
      </details>
      {resolved ? <>
      <dl className="kv kv-inline">
        <dt>Ports</dt>
        <dd>{design.ports.length}</dd>
        <dt>Parameters</dt>
        <dd>{design.parameters.length}</dd>
        <dt>Visible tests</dt>
        <dd>{design.visible_tests}</dd>
        <dt>Hidden tests</dt>
        <dd>{design.hidden_tests}</dd>
        <dt>Formal tasks</dt>
        <dd>{design.formal_tasks.length}</dd>
      </dl>

      <details>
        <summary>
          Interface and clocks ({design.ports.length} ports, {design.clocks.length} clock domain
          {design.clocks.length === 1 ? "" : "s"})
        </summary>
        <table className="table table-tight">
          <thead>
            <tr>
              <th>Port</th>
              <th>Direction</th>
              <th>Width</th>
            </tr>
          </thead>
          <tbody>
            {design.ports.map((port) => (
              <tr key={port.name}>
                <td className="mono">{port.name}</td>
                <td>{port.direction}</td>
                <td>{port.width}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <dl className="kv">
          {design.clocks.map((clock) => (
            <div key={clock.name} className="kv-row">
              <dt>{clock.name} clock</dt>
              <dd className="mono">
                {clock.clock} · {clock.edge} · reset {clock.reset} (active{" "}
                {clock.reset_active ? "high" : "low"}, {clock.reset_timing})
              </dd>
            </div>
          ))}
        </dl>
      </details>

      <details>
        <summary>Formal tasks ({design.formal_tasks.length})</summary>
        {design.formal_tasks.length === 0 ? (
          <p className="muted">This design registers no formal tasks.</p>
        ) : (
          <ul className="plain-list">
            {design.formal_tasks.map((task) => (
              <li key={task.name}>
                <span className="mono">{task.name}</span>{" "}
                <span className="muted">
                  {task.mode} depth {task.depth}
                </span>
              </li>
            ))}
          </ul>
        )}
      </details>

      <details>
        <summary>Registration</summary>
        <dl className="kv">
          <dt>Verification package</dt>
          <dd className="mono">{design.verification_package}</dd>
          <dt>Visible tests</dt>
          <dd>{design.visible_tests}</dd>
          <dt>Hidden suite</dt>
          <dd>{design.hidden_suite_present ? "registered (private)" : "not registered"}</dd>
          <dt>Scene matrix</dt>
          <dd>{design.scene_matrix_present ? "registered" : "not registered"}</dd>
        </dl>
        <p className="muted">
          Server-side asset paths and configuration fingerprints are not exposed through this API.
        </p>
      </details>
      {enhanced ? <details open>
        <summary>Enhanced scene matrix and parameter scope</summary>
        <p className="muted">Current parameters: {JSON.stringify(enhanced.specification.parameters)}; non-default configurations use independent parameterized suites.</p>
        <ul className="plain-list">{design.visible_suites.map((suite, index) =>
          <li key={`${suite.visibility}-${index}`}>{suite.visibility === "hidden" ? `Private additional suite ${index + 1}` : suite.module}
            : {suite.expected_tests} registered tests (not_run)</li>)}</ul>
        <SceneMatrix matrix={enhanced.scene_matrix} mode="registered" />
      </details> : null}
      </> : null}
    </article>
  );
}

export function DesignsPage() {
  const { client } = useApi();
  const designs = useDesigns(client);
  const capabilities = useCapabilities(client);
  const declared = capabilities.loading || capabilities.error ? null : capabilities.data;

  return (
    <Panel
      title="Registered designs"
      hint="Read straight from /v2/designs. The console cannot edit the registry."
      actions={
        <button type="button" className="button" onClick={designs.refresh} disabled={designs.loading}>
          {designs.loading ? "Loading…" : "Refresh"}
        </button>
      }
    >
      {capabilities.error ? <p className="inline-error">{errorMessage(capabilities.error)}</p> :
        <p className="muted">API revision {declared?.api_revision ?? "unknown"}; declarations do not probe tools.</p>}
      {designs.error ? <p className="inline-error">{errorMessage(designs.error)}</p> : null}
      {designs.loading && !designs.data ? <p className="muted">Loading registered designs…</p> : null}
      {designs.data ? (
        <div className="design-catalogue">
          {designs.data.items.map((design) => (
            <DesignCard key={design.design} design={design} capabilities={declared} />
          ))}
        </div>
      ) : null}
    </Panel>
  );
}
