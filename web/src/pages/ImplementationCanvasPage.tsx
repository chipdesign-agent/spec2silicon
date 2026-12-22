import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type { ImplementationFlowView } from "../api/implementation";
import type { IdeDesignClient } from "../api/ideDesigns";
import type { IdeEdaDetail, IdeVerificationClient } from "../api/ideVerification";
import type { ImplementationRunSetup } from "../api/orfs";
import { ApiError } from "../api/shared";
import type { WorkspaceClient } from "../api/workspace";
import { DesignShell } from "../components/design/DesignShell";
import { OrfsRunPanel } from "../components/orfs/OrfsRunPanel";
import { useAbortableLoad, type AsyncState } from "../hooks/useAbortableLoad";
import { useI18n, useT, useTf } from "../i18n/I18nContext";
import { rememberDesign, scopeFromPath } from "../lib/workspaceLink";

// Flow DTOs expose stage categories, not commercial product bindings.
const COMMERCIAL_TOOLS: Partial<Record<string, readonly (readonly string[])[]>> = {
  "fpga-vivado": [["Vivado"]],
  "fpga-quartus": [["Quartus", "Quartus Prime"]],
  "asic-synopsys": [["Design Compiler", "dc_shell"], ["Fusion Compiler", "fc_shell"], ["PrimeTime", "pt_shell"]],
  "asic-cadence": [["Genus"], ["Innovus"], ["Tempus"]],
};

const STAGE_LABELS: Partial<Record<string, [string, string]>> = {
  synth: ["Synthesis", "综合"],
  floorplan: ["Floorplan", "布图规划"],
  place: ["Placement", "布局"],
  cts: ["CTS", "时钟树"],
  route: ["Routing", "布线"],
  finish: ["Finish", "收尾"],
};

function toolKey(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]/g, "");
}

function connectedToolNames(providers: readonly IdeEdaDetail[]): Set<string> {
  const names = new Set<string>();
  for (const provider of providers) {
    const probe = provider.connection;
    if (provider.status !== "active" || !provider.source_probe_id
      || probe?.probe_id !== provider.source_probe_id || probe.state !== "passed"
      || !["http", "mcp"].includes(probe.findings?.transport ?? "")
      || !provider.facts.license_available) continue;
    for (const tool of provider.tools) {
      if (tool.license !== "available"
        || !tool.stages.some((stage) => provider.granted_stages.includes(stage))
        || !provider.approved_adapters.some(([adapter, parser]) => adapter === tool.adapter && parser === tool.parser)) continue;
      names.add(toolKey(tool.name));
    }
  }
  return names;
}

function FlowEnvironments({ api }: { api: WorkspaceClient }) {
  const t = useT();
  const tf = useTf();
  const environments = useAbortableLoad((signal) => api.implementationEnvironments(signal), [api]);
  if (environments.error) return <p role="alert">{tf("impl.environments.error", { detail: String(environments.error) })}</p>;
  if (environments.loading) return <p role="status">{t("impl.loading")}</p>;
  if (!environments.data?.environments.length) return <p>{t("impl.environments.empty")}</p>;
  const registered = environments.data.source === "mysql";
  return <>
    <small className="muted" data-testid="env-source">
      {t(registered ? "impl.environments.source.mysql" : "impl.environments.source.builtin")}
    </small>
    <ul className="plain-list physical-flow-list">
      {environments.data.environments.map(env => <li className="physical-flow-row" key={env.environment_id}>
        <span>{env.name}</span>
        <small className="muted">
          {[env.runtime_type, ...env.tools.map(tool => `${tool.name} ${tool.version}`.trim())].filter(Boolean).join(" · ")}
        </small>
      </li>)}
    </ul>
  </>;
}

function FlowCatalog({ api, vf, root, setup, openSetup }: {
  api: WorkspaceClient;
  vf?: IdeVerificationClient;
  root: string;
  setup: AsyncState<ImplementationRunSetup>;
  openSetup?: () => void;
}) {
  const t = useT();
  const tf = useTf();
  const { lang } = useI18n();
  const [showOthers, setShowOthers] = useState(false);
  const [showEnvironments, setShowEnvironments] = useState(false);
  const flows = useAbortableLoad((signal) => api.implementationFlows(signal), [api]);
  const current = setup.error || setup.loading ? null : setup.data;
  const activeFlow = flows.data?.flows.find(flow => flow.flow_id === current?.flow_id && flow.version === current.version);
  const others = (flows.data?.flows ?? []).filter(flow => flow !== activeFlow && flow.flow_id !== current?.flow_id);
  const inspectProviders = showOthers && others.some(flow => COMMERCIAL_TOOLS[flow.flow_id]);
  const providers = useAbortableLoad(async (signal) => {
    if (!inspectProviders || !vf) return null;
    const page = await vf.edaProviders(signal);
    const active = page.items.filter((item) => item.status === "active" && item.source_probe_id
      && item.granted_stages.some((stage) => stage === "synthesis" || stage === "netlist"));
    const results = await Promise.allSettled(active.map((item) =>
      vf.edaProvider(item.provider_id, item.provider_version_id, signal)));
    const verified = results.flatMap((result) => result.status === "fulfilled" ? [result.value.body] : []);
    return {
      names: connectedToolNames(verified),
      incomplete: page.truncated || results.some((result) => result.status === "rejected"),
    };
  }, [vf, inspectProviders]);

  const scope = scopeFromPath(root);
  const settings = scope ? `/settings/providers?${new URLSearchParams({
    project: `${scope.tenant}/${scope.project}`, workspace: scope.workspace,
  })}` : "/settings/providers";
  function availability(flow: ImplementationFlowView): { label: string; detail?: string } {
    const required = COMMERCIAL_TOOLS[flow.flow_id];
    const noLauncher = {
      label: t("physical.workbench.noLauncher"),
      detail: t("physical.workbench.catalogOnly"),
    };
    if (!required) return noLauncher;
    if (vf && providers.loading) return { label: t("physical.workbench.providerLoading") };
    const unknown = { label: t("physical.workbench.providerStatusUnknown"), detail: t("physical.workbench.providerUnknown") };
    if (providers.error) return unknown;
    const missing = required.filter((aliases) => !aliases.some((name) => providers.data?.names.has(toolKey(name))));
    if (missing.length === 0) return { ...noLauncher, detail: t("physical.workbench.connected") };
    if (providers.data?.incomplete) return unknown;
    return {
      label: t("physical.workbench.providerNeeded"),
      detail: tf("physical.workbench.providerRequired", { tools: missing.map(([name]) => name).join(", ") }),
    };
  }

  return (
    <div className="stack physical-flow-catalog">
      <h3>{t("physical.workbench.currentFlow")}</h3>
      {current ? <section className="physical-flow-current">
        <div className="physical-flow-title">
          <strong title={activeFlow?.display_name ?? current.flow_id}>
            {current.form === "orfs" ? "ORFS" : activeFlow?.display_name ?? current.flow_id}
          </strong>
          {current.available && openSetup
            ? <button type="button" className="button small" onClick={openSetup}>{t("physical.workbench.setup")}</button>
            : null}
        </div>
        <small className="muted">
          {[activeFlow?.domain.toUpperCase(), current.version != null ? `v${current.version}` : null,
            t(current.source === "project" ? "physical.workbench.projectDefault" : "physical.workbench.manualSetup"),
          ].filter(Boolean).join(" · ")}
          {!current.available ? ` · ${t("physical.workbench.noLauncher")}` : ""}
        </small>
        {activeFlow?.stages.length ? <ol className="physical-flow-stages" aria-label={t("physical.workbench.stages")}>
          {activeFlow.stages.map(stage => <li key={stage.stage_id} title={stage.description || undefined}>
            {STAGE_LABELS[stage.stage_id]?.[lang === "zh" ? 1 : 0] ?? stage.stage_id}
          </li>)}
        </ol> : null}
      </section> : setup.error ? <div className="physical-flow-notice">
        <p role="alert">{t("physical.workbench.setupLoadError")}</p>
        <button type="button" className="button small" onClick={setup.refresh}>{t("physical.workbench.retrySetup")}</button>
      </div> : <p role="status">{t("impl.loading")}</p>}
      {flows.error ? <p role="alert">{tf("impl.flows.error", { detail: String(flows.error) })}</p> : null}
      {!flows.loading && !flows.error && !flows.data?.flows.length ? <p>{t("impl.noFlows")}</p> : null}
      {!flows.error && others.length > 0 ? <details onToggle={event => setShowOthers(event.currentTarget.open)}>
        <summary>{t("physical.workbench.otherFlows")} <small className="muted">{others.length}</small></summary>
        {showOthers ? <ul className="plain-list physical-flow-list">
          {others.map(flow => {
            const status = availability(flow);
            return <li key={`${flow.flow_id}@${flow.version}`} className="physical-flow-row muted">
              <span>{flow.display_name}</span>
              <small title={status.detail}>{[flow.domain.toUpperCase(), status.label].join(" · ")}</small>
            </li>;
          })}
        </ul> : null}
      </details> : null}
      <details onToggle={event => setShowEnvironments(event.currentTarget.open)}>
        <summary>{t("impl.environments")}</summary>
        {showEnvironments ? <FlowEnvironments api={api} /> : null}
      </details>
      <Link className="physical-flow-settings" to={settings}>{t("nav.edaTools")} <span aria-hidden="true">↗</span></Link>
    </div>
  );
}

export function ImplementationCanvasPage({ designId, api, ide, vf, root, canManage = true, initialRunId, openCopilot }: {
  designId: string;
  api: WorkspaceClient;
  ide: IdeDesignClient;
  vf?: IdeVerificationClient;
  root: string;
  canManage?: boolean;
  initialRunId?: string | null;
  openCopilot?: boolean;
}) {
  const t = useT();
  const design = useAbortableLoad((signal) => ide.design(designId, signal), [ide, designId]);
  const runSetup = useAbortableLoad((signal) => api.implementationRunSetup(signal), [api]);
  useEffect(() => {
    const scope = scopeFromPath(root);
    if (scope && design.data?.body.design_id === designId && !design.error) rememberDesign(scope, designId);
  }, [root, designId, design.data, design.error]);
  const designMissing = design.error instanceof ApiError && design.error.status === 404;
  return (
    <DesignShell root={root} designId={designId} current="implementation" designError={design.error}
      eyebrow={t("impl.eyebrow")} title={design.data?.body.display_name || design.data?.body.design_key || t("physical.workbench.title")}>
      {!designMissing ? <OrfsRunPanel key={`${root}/${designId}`} api={api} ide={ide} designId={designId}
        canManage={canManage && !design.error} initialRunId={initialRunId}
        currentRevisionId={design.data?.body.head_revision_id ?? null}
        workspace={{
          openCopilot,
          title: design.data?.body.display_name || design.data?.body.design_key,
          runSetup,
          flows: (open) => <FlowCatalog api={api} vf={vf} root={root} setup={runSetup} openSetup={open} />,
        }} /> : <details className="physical-missing-catalog">
          <summary>{t("physical.workbench.flows")}</summary>
          <FlowCatalog api={api} vf={vf} root={root} setup={runSetup} />
        </details>}
    </DesignShell>
  );
}
