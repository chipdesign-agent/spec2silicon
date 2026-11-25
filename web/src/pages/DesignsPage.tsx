/**
 * 设计目录：只读展示服务端注册的设计规格，并提供「用该设计新建运行」入口。
 *
 * 注册表由服务端维护；控制台不提供编辑，也不缓存可修改副本。
 */
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { useApi } from "../api/provider";
import type { CapabilitiesView, DesignConfiguration, DesignView, RunSummary, VerificationPackage } from "../api/types";
import { Panel } from "../components/Panel";
import { DesignCard, DIFFICULTY_LABELS } from "../components/DesignCard";
import { StatusBadge } from "../components/StatusBadge";
import { useRuns } from "../hooks/useRuns";
import { countsLine, designName } from "../lib/consoleView";
import { SceneMatrix } from "../components/SceneMatrix";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useDesigns } from "../hooks/useDesigns";
import { useCapabilities } from "../hooks/useHealth";
import { errorMessage } from "../lib/errors";

function DesignDetails({ design: legacy, capabilities }: { design: DesignView; capabilities: CapabilitiesView | null }) {
  const { client } = useApi();
  const [verificationPackage, setPackage] = useState<VerificationPackage>("legacy");
  const packages = [...new Set<VerificationPackage>(["legacy", ...(capabilities?.profiles.filter((profile) => profile.design === legacy.design).map((profile) => profile.verification_package) ?? [])])];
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
        <span className="badge badge-info">{resolved?.verification_package ?? (resolved ? "legacy" : "Not recorded")}</span>
        {packages.length > 1 ? <label className="field"><span>Registered verification package</span>
          <select value={verificationPackage} onChange={(event) => setPackage(event.target.value as VerificationPackage)}>
            {packages.map((pkg) => <option key={pkg} value={pkg}>{pkg}</option>)}
          </select>
        </label> : null}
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
        ))}</ul> : <p className="muted">Capability declarations are unavailable.</p>}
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
      {design.assets?.length ? <section><h3>Registered assets</h3><ul className="plain-list">
        {design.assets.map((asset, index) => <li key={index}>{asset.label} · {asset.kind}</li>)}
      </ul></section> : null}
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
  const runs = useRuns(client, 200);
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [sort, setSort] = useState("name");
  const [view, setView] = useState("cards");
  const [active, setActive] = useState<DesignView | null>(null);
  const drawer = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!active) return;
    const previous = document.activeElement as HTMLElement | null;
    drawer.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setActive(null);
      if (event.key !== "Tab") return;
      const nodes = [...(drawer.current?.querySelectorAll<HTMLElement>("button,a[href],input,select,summary,[tabindex='0']") ?? [])]
        .filter((node) => !node.matches(":disabled") && node.getClientRects().length > 0);
      const first = nodes[0], last = nodes[nodes.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", keydown);
    return () => { document.removeEventListener("keydown", keydown); previous?.focus(); };
  }, [active]);
  const latest = (design: DesignView): RunSummary | null | undefined =>
    runs.data ? runs.data.items?.find((item) => item.design === design.design) ?? null : undefined;
  const items = (designs.data?.items ?? []).filter((design) =>
    (!difficulty || design.difficulty === difficulty) && `${designName(design)} ${design.design} ${design.summary ?? ""}`.toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => sort === "difficulty"
      ? Object.keys(DIFFICULTY_LABELS).indexOf(a.difficulty ?? "") - Object.keys(DIFFICULTY_LABELS).indexOf(b.difficulty ?? "") || designName(a).localeCompare(designName(b))
      : designName(a).localeCompare(designName(b)));
  const newRun = (design: DesignView) => navigate(`/runs/new?design=${encodeURIComponent(design.design)}`);

  return (
    <Panel
      title="Registered designs"
      hint="Registered specifications and recent execution records. Registration is not verification."
      actions={
        <button type="button" className="button" onClick={designs.refresh} disabled={designs.loading}>
          {designs.loading ? "Loading…" : "Refresh"}
        </button>
      }
    >
      <div className="row toolbar">
        <label className="grow">Search <input aria-label="Search designs" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <label>Difficulty <select value={difficulty} onChange={(event) => setDifficulty(event.target.value)}>
          <option value="">All</option>{Object.entries(DIFFICULTY_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <label>Sort <select value={sort} onChange={(event) => setSort(event.target.value)}><option value="name">Name</option><option value="difficulty">Difficulty</option></select></label>
        <label>View <select value={view} onChange={(event) => setView(event.target.value)}><option value="cards">Cards</option><option value="table">Table</option></select></label>
      </div>
      {capabilities.error ? <p className="inline-error">{errorMessage(capabilities.error)}</p> : null}
      {runs.error ? <p className="inline-error">Recent runs unavailable: {errorMessage(runs.error)}</p> : null}
      {designs.error ? <p className="inline-error">{errorMessage(designs.error)}</p> : null}
      {designs.loading && !designs.data ? <p className="muted">Loading registered designs…</p> : null}
      {designs.data && !items.length ? <p className="muted">No registered designs match these filters.</p> : null}
      {view === "cards" ? <div className="design-grid">
        {items.map((design) => <DesignCard key={design.design} design={design} latest={latest(design)}
          onNewRun={() => newRun(design)} onDetails={() => setActive(design)} />)}
      </div> : <div className="table-scroll"><table className="table"><thead><tr>
        <th>Design</th><th>Difficulty</th><th>Recent run</th><th>Summary</th><th>Actions</th>
      </tr></thead><tbody>{items.map((design) => <tr key={design.design}>
        <td>{designName(design)}<p className="muted">{design.summary || design.design}</p></td>
        <td>{design.difficulty ? DIFFICULTY_LABELS[design.difficulty] : "Not recorded"}</td>
        <td>{latest(design) ? <StatusBadge status={latest(design)!.status} />
          : latest(design) === null ? "No recent run recorded" : "Not loaded"}</td>
        <td>{countsLine(latest(design)?.counts ?? null)}</td>
        <td><button type="button" className="button" onClick={() => newRun(design)}>New run</button>{" "}
          <button type="button" className="button" onClick={() => setActive(design)}>Details</button></td>
      </tr>)}</tbody></table></div>}
      <p className="muted">Recent status uses the latest 200 submissions; missing execution records are not a pass.</p>
      {active ? <div className="drawer-backdrop" onClick={(event) => { if (event.target === event.currentTarget) setActive(null); }}>
        <div className="console-drawer" ref={drawer} role="dialog" aria-modal="true" aria-label={`${designName(active)} registration`}>
          <header className="row"><h2>{designName(active)}</h2><button type="button" className="button" onClick={() => setActive(null)}>Close details</button></header>
          <DesignDetails key={active.design} design={active} capabilities={declared} />
        </div>
      </div> : null}
    </Panel>
  );
}
