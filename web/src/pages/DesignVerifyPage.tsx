/**
 * UD/tasks/:taskId/verify：提交前的固定输入预检。
 *
 * 这一页只做一件事：把「一次运行会用到的全部输入」摊开给人看，并且**不产生任何副作用**。
 * 服务端预检端点没有创建 Run 的代码路径，回执里 `created_run` 恒为 false，
 * 这里也照原样显示出来——它比一句「预检通过」更有用，因为它可以反驳伪造。
 *
 * 三条诚实性约束：
 * 1. 阶段能不能跑，只报服务端探测结果（ready / not_ready / not_installed /
 *    license_unavailable / unsupported / unknown）；「没探测」绝不显示成「能跑」。
 * 2. 资源差异逐字段列出 requested / approved 与裁剪来源，不静默按小配置跑。
 * 3. 红线 4：`protected_changed` 非空时页面直接判红，并说明只能新建 Plan 版本。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError } from "../api/shared";
import type { IdeDesignClient, IdeRevisionSummary, IdeRevisionView } from "../api/ideDesigns";
import type {
  IdeEdaDetail,
  IdeEdaSummary,
  IdePlanFullInput,
  IdeProfileVersion,
  IdeSimulatorProfileDetail,
  IdeVerificationClient,
  IdeVerificationPreview,
  IdeVerificationPreviewRequest,
  IdeWorkflowVersionSummary,
} from "../api/ideVerification";
import type { VerificationPlanVersion, WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { DesignShell } from "../components/design/DesignShell";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useAction } from "../hooks/useAction";
import { useOperationKey } from "../hooks/useOperationKey";
import {
  buildPinDraft,
  describeRevision,
  mapDraftAssets,
  providersFromPreview,
  resourceRows,
} from "../lib/verification/preflight";

interface Props {
  vf: IdeVerificationClient;
  api: WorkspaceClient;
  ide: IdeDesignClient;
  root: string;
  designId: string;
  taskId: string;
  canManage: boolean;
}

function describe(cause: unknown): string {
  if (cause instanceof ApiError) {
    return `${cause.code || "REQUEST_FAILED"} (${cause.status}) ${cause.message}`;
  }
  return cause instanceof Error ? cause.message : "Request failed.";
}

function short(value: string | null | undefined, width = 14): string {
  if (!value) return "—";
  return value.length > width ? `${value.slice(0, width)}…` : value;
}

export function DesignVerifyPage({ vf, api, ide, root, designId, taskId, canManage }: Props) {
  const params = useParams();
  const safeTaskId = params.taskId ?? taskId;
  const taskHref = `${root}/designs/${encodeURIComponent(designId)}/tasks/${encodeURIComponent(safeTaskId)}`;
  const binding = useAbortableLoad((signal) => vf.binding(safeTaskId, signal), [vf, safeTaskId]);
  const revisions = useAbortableLoad((signal) => ide.revisions(designId, { limit: 20 }, signal), [ide, designId]);
  const plans = useAbortableLoad((signal) => api.plans(safeTaskId, signal), [api, safeTaskId]);
  const workflowVersions = useAbortableLoad((signal) => vf.workflowVersions(safeTaskId, { limit: 20 }, signal), [vf, safeTaskId]);
  const edaProviders = useAbortableLoad((signal) => vf.edaProviders(signal), [vf]);
  const action = useAction();
  const keys = useOperationKey();

  const [revisionId, setRevisionId] = useState("");
  const [planVersionId, setPlanVersionId] = useState("");
  const [preview, setPreview] = useState<IdeVerificationPreview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [pinResult, setPinResult] = useState<{ created: boolean; binding: IdePlanFullInput } | null>(null);
  const [pinNotes, setPinNotes] = useState("");
  const [expectedTests, setExpectedTests] = useState(1);
  const [repeats, setRepeats] = useState(1);
  const [seed, setSeed] = useState("");
  const [agentEnabled, setAgentEnabled] = useState(false);
  const [simulationTarget, setSimulationTarget] = useState<"local" | "provider">("local");
  const [providerVersionId, setProviderVersionId] = useState("");
  const selection = `${designId}:${safeTaskId}:${planVersionId}:${revisionId}`;
  const currentSelection = useRef(selection);
  currentSelection.current = selection;

  function clearReview() {
    setPreview(null);
    setPreviewError("");
    setPinResult(null);
    setSimulationTarget("local");
    setProviderVersionId("");
  }

  // 选择器优先跟随 task binding：binding 才是运行真正读取的指针，
  // 页面自己另选一套会把「预检的对象」和「会跑的对象」分开。
  useEffect(() => {
    const body = binding.data?.body;
    if (!body) {
      return;
    }
    setRevisionId((current) => current || body.revision_id || "");
    setPlanVersionId((current) => current || body.plan_version_id || "");
  }, [binding.data]);

  const revisionDetail = useAbortableLoad(async (signal): Promise<IdeRevisionView | null> => {
    if (!/^[0-9a-f]{32}$/.test(revisionId)) {
      return null;
    }
    return ide.revision(designId, revisionId, signal);
  }, [ide, designId, revisionId]);

  const profileId = binding.data?.body.simulator_profile_id ?? "";
  const profileDetail = useAbortableLoad(async (signal): Promise<IdeSimulatorProfileDetail | null> => {
    if (!profileId) {
      return null;
    }
    return vf.profile(profileId, signal).then((resource) => resource.body);
  }, [vf, profileId]);

  const pinned = useAbortableLoad(async (signal): Promise<IdePlanFullInput | null> => {
    if (!planVersionId) {
      return null;
    }
    try {
      return await vf.fullInput(safeTaskId, planVersionId, signal);
    } catch (cause) {
      // 旧 Plan 没有登记 schema 2 输入：这是「尚无记录」，不是请求失败。
      if (cause instanceof ApiError && cause.status === 404) {
        return null;
      }
      throw cause;
    }
  }, [vf, safeTaskId, planVersionId]);

  const plan: VerificationPlanVersion | null = useMemo(
    () => (plans.data?.items ?? []).find((item) => item.plan_version_id === planVersionId) ?? null,
    [plans.data, planVersionId],
  );

  const draftAssets = useMemo(() => {
    const raw = (revisionDetail.data?.source.assets ?? []) as readonly unknown[];
    return mapDraftAssets(raw, { entryFile: null, expectedTests, notes: pinNotes });
  }, [revisionDetail.data, expectedTests, pinNotes]);

  const delivery = useMemo(() => providersFromPreview(preview), [preview]);
  const unsupportedProviderStages = delivery.providers.filter((entry) => entry.backend === "provider"
    && entry.stage !== "simulation").map((entry) => entry.stage);
  const simulationPreview = delivery.providers.find((entry) => entry.stage === "simulation");
  const boundWorkflow: IdeWorkflowVersionSummary | null = useMemo(
    () => (workflowVersions.data?.items ?? []).find((item) => item.workflow_version_id === binding.data?.body.workflow_version_id) ?? null,
    [workflowVersions.data, binding.data],
  );
  const profileVersion: IdeProfileVersion | null = profileDetail.data?.default_version_view ?? null;

  const activeSimulationProviders = useMemo(
    () => (edaProviders.data?.items ?? []).filter((item) => item.status === "active"
      && item.granted_stages.includes("simulation")
      && (item.unified_stages === undefined || item.unified_stages.includes("simulation"))),
    [edaProviders.data],
  );
  const selectedProvider: IdeEdaSummary | null = useMemo(
    () => activeSimulationProviders.find((item) => item.provider_version_id === providerVersionId) ?? null,
    [activeSimulationProviders, providerVersionId],
  );
  const providerDetail = useAbortableLoad(async (signal): Promise<IdeEdaDetail | null> => {
    if (!selectedProvider) return null;
    return (await vf.edaProvider(selectedProvider.provider_id, selectedProvider.provider_version_id, signal)).body;
  }, [vf, selectedProvider?.provider_version_id]);
  const currentProviderDetail = providerDetail.data?.provider_version_id === providerVersionId
    ? providerDetail.data : null;
  const cocotbTool = currentProviderDetail
    ? currentProviderDetail.tools.find((tool) => tool.adapter === "cocotb"
      && tool.parser === "results-xml" && tool.native_report === "results.xml"
      && tool.stages.includes("simulation")
      && currentProviderDetail.approved_adapters.some(([adapter, parser]) => adapter === "cocotb" && parser === "results-xml")) ?? null
    : null;
  const remoteProviderIssue = useMemo(() => {
    if (simulationTarget !== "provider") return null;
    if (!delivery.hasSimulation) return "Run preflight first; it must provide an approved simulation recipe.";
    if (!providerVersionId) {
      if (edaProviders.loading) return "Loading active simulation providers…";
      if (edaProviders.error) return "The provider catalogue could not be read.";
      return "Select an active EDA provider version.";
    }
    if (!selectedProvider) return "This provider version is not active or does not grant simulation.";
    if (providerDetail.loading) return "Loading the selected provider's approved tool contract…";
    if (providerDetail.error) return "The selected provider details could not be read.";
    if (!currentProviderDetail) return "The selected provider version is unavailable.";
    if (currentProviderDetail.status !== "active" || !currentProviderDetail.facts.probe_passed) {
      return "The selected provider must be active and have a passed connection probe.";
    }
    if (!currentProviderDetail.granted_stages.includes("simulation")
        || (currentProviderDetail.unified_stages && !currentProviderDetail.unified_stages.includes("simulation"))) {
      return "The selected provider version does not grant simulation.";
    }
    if (!cocotbTool) return "This provider has no approved Cocotb results.xml collection contract.";
    if (cocotbTool.license === "unavailable") return "The approved simulation tool reports its license unavailable.";
    return null;
  }, [simulationTarget, delivery.hasSimulation, providerVersionId, edaProviders.loading, edaProviders.error,
    selectedProvider, providerDetail.loading, providerDetail.error, currentProviderDetail, cocotbTool]);
  const remoteProviderReady = simulationTarget === "provider" && remoteProviderIssue === null
    && !!selectedProvider && !!currentProviderDetail && !!cocotbTool;
  const localSimulationIssue = simulationTarget === "local" && simulationPreview?.backend === "provider"
    ? "Preflight selected a remote simulation backend. Choose a compatible active Provider version below, or update the task profile before pinning local execution."
    : null;
  const unsupportedProviderIssue = unsupportedProviderStages.length
    ? `Remote delivery is not available for ${unsupportedProviderStages.join(", ")}; this Run currently supports a remote Provider only for default Cocotb simulation.`
    : null;
  const pinProviders = useMemo(() => {
    const simulation = simulationPreview;
    if (!simulation) return delivery.providers;
    if (simulationTarget === "provider") {
      if (!remoteProviderReady || !selectedProvider) return delivery.providers;
      const selected = { ...simulation, backend: "provider" as const, provider_id: selectedProvider.provider_id,
        provider_version_id: selectedProvider.provider_version_id, recipe: "default" };
      return delivery.providers.map((entry) => entry.stage === "simulation" ? selected : entry);
    }
    if (simulation.backend === "provider") return delivery.providers;
    const selected = { ...simulation, backend: "local" as const, provider_id: null, provider_version_id: null };
    return delivery.providers.map((entry) => entry.stage === "simulation" ? selected : entry);
  }, [delivery.providers, simulationPreview, simulationTarget, remoteProviderReady, selectedProvider]);

  const pinDraft = useMemo(() => buildPinDraft({
    revisionId,
    workflowVersionId: binding.data?.body.workflow_version_id ?? null,
    profileVersionId: profileVersion?.profile_version_id ?? null,
    topModule: revisionDetail.data?.source.top_module ?? plan?.top_module ?? null,
    resources: plan?.resources ?? { cpus: 2, memory_mib: 2048, timeout_s: 600 },
    acceptClamp: plan?.accept_clamp ?? false,
    seed: seed.trim() === "" ? null : Number(seed),
    repeats,
    providers: pinProviders,
    assets: draftAssets.assets,
    notes: pinNotes,
    agentEnabled,
    maxGenerations: 2,
    maxIterations: 4,
    llmCallsBudget: 12,
  }), [binding.data, pinProviders, draftAssets.assets, plan, profileVersion, pinNotes, repeats,
    revisionDetail.data, revisionId, seed, agentEnabled]);

  // Provider errors are already shown next to the affected execution target.
  const pinMissing = pinDraft.missing;

  function runPreview() {
    setPreviewError("");
    const body: IdeVerificationPreviewRequest = {
      schema: 1,
      task_id: safeTaskId,
      plan_version_id: planVersionId,
      design_revision_id: revisionId,
    };
    void action.perform(
      () => vf.verificationPreview(designId, body),
      (resource) => {
        if (currentSelection.current !== selection) return;
        setPreview(resource.body);
        setExpectedTests((current) => current === 1 ? resource.body.expected_tests ?? current : current);
        setPinResult(null);
      },
      (cause) => { if (currentSelection.current === selection) setPreviewError(describe(cause)); },
    );
  }

  const redline = preview?.assets?.protected_changed ?? [];
  // 异步加载保留的旧数据不得被当作新选择的固定输入。
  const currentPin = !pinned.loading && !pinned.error
    && pinned.data?.task_id === safeTaskId && pinned.data.plan_version_id === planVersionId
    ? pinned.data : null;
  const pinnedRemoteIssue = currentPin?.pin.providers.find((entry) => entry.backend === "provider"
    && (entry.provider_version_id == null || entry.stage !== "simulation" || entry.recipe !== "default")) ?? null;
  const canPin = canManage && !!pinDraft.pin && !!preview && !redline.length
    && (simulationTarget === "local" || remoteProviderReady)
    && !localSimulationIssue && !unsupportedProviderIssue
    && !pinned.loading && !pinned.error && !currentPin && !action.busy
    && !revisionDetail.loading && !revisionDetail.error && revisionDetail.data?.revision_id === revisionId;
  const runHref = canManage && currentPin?.pin.revision_id === revisionId && !pinnedRemoteIssue && !redline.length && !action.busy
    ? `${root}/designs/${encodeURIComponent(designId)}/verify?${new URLSearchParams({
      task: safeTaskId, plan: planVersionId, revision: revisionId,
    })}` : null;

  function registerPin() {
    if (!canPin || !pinDraft.pin) return;
    const pin = pinDraft.pin;
    const signature = JSON.stringify({ task: safeTaskId, plan: planVersionId, pin });
    void action.perform(
      () => vf.pinFullInput(safeTaskId, planVersionId, pin, keys.get(signature)),
      (resource) => {
        if (currentSelection.current !== selection) return;
        setPinResult({ created: resource.body.created, binding: resource.body.binding });
        pinned.refresh();
      },
      (cause) => { if (currentSelection.current === selection) setPreviewError(describe(cause)); },
    );
  }

  return <DesignShell root={root} designId={designId} current="tasks" eyebrow="Design task"
    title="Verify preflight"
    description="Select the revision and plan, review readiness, then pin inputs before running."
    context={<>task <code>{safeTaskId}</code> · binding v{binding.data?.body.binding_version ?? 0} · preflight is side-effect free</>}
    actions={<>
      <Link className="button" to={taskHref}>← Task</Link>
      <Link className="button" to={`${taskHref}/workflow`}>Workflow canvas</Link>
      {runHref ? <Link className="button button-primary" to={runHref}>Continue to Run</Link> : null}
      <button type="button" className="button button-primary" disabled={!planVersionId || !/^[0-9a-f]{32}$/.test(revisionId) || action.busy}
        onClick={runPreview}>{preview ? "Re-run preflight" : "Run preflight"}</button>
    </>}>
    <CapabilityNotice error={binding.error} onRetry={binding.refresh} capability="Task binding" />
    <CapabilityNotice error={revisions.error} onRetry={revisions.refresh} capability="Design revisions" />
    <CapabilityNotice error={plans.error} onRetry={plans.refresh} capability="Plan versions" />
    <CapabilityNotice error={pinned.error} onRetry={pinned.refresh} capability="Pinned plan input" />
    <CapabilityNotice error={action.error} capability="Preflight operations" />

    <div className="verify-layout">
      <section className="panel stack" aria-labelledby="verify-inputs-heading">
        <h2 id="verify-inputs-heading">Inputs under review</h2>
        <label><span>Design revision</span>
          <select value={revisionId} disabled={action.busy} onChange={(event) => { setRevisionId(event.target.value); clearReview(); }}>
            <option value="">Choose a revision</option>
            {(revisions.data?.items ?? []).map((item: IdeRevisionSummary) => <option key={item.revision_id} value={item.revision_id}>
              seq {item.seq} · {item.top_module} · {item.file_count} files · {short(item.revision_id)}
            </option>)}
          </select></label>
        <label><span>Plan version</span>
          <select value={planVersionId} disabled={action.busy} onChange={(event) => { setPlanVersionId(event.target.value); clearReview(); }}>
            <option value="">Choose a plan version</option>
            {(plans.data?.items ?? []).map((item) => <option key={item.plan_version_id} value={item.plan_version_id}>
              v{item.version} · {item.profile}@{item.profile_version} · {short(item.plan_version_id)}
            </option>)}
          </select></label>
        {!canManage ? <p className="muted">Your role can read the preflight but cannot pin inputs.</p> : null}

        <h3>Bound pointers</h3>
        <dl className="kv-grid">
          <dt>Revision</dt><dd><code>{describeRevision(binding.data?.body.revision_id ?? "")}</code></dd>
          <dt>Plan version</dt><dd>{binding.data?.body.plan_version_id ? <code>{short(binding.data.body.plan_version_id, 20)}</code> : "not bound"}</dd>
          <dt>Workflow</dt><dd>{boundWorkflow ? <>v{boundWorkflow.version} · {boundWorkflow.node_count} nodes · DAG <code>{short(boundWorkflow.dag_checksum)}</code></>
            : binding.data?.body.workflow_version_id ? <code>{short(binding.data.body.workflow_version_id, 20)}</code> : "not bound (legacy plan path)"}</dd>
          <dt>Simulator profile</dt><dd>{profileDetail.data ? <>{profileDetail.data.display_name} · default v{profileDetail.data.default_version} · {profileDetail.data.availability}</>
            : profileId ? "loading…" : "not bound"}</dd>
          <dt>Plan resources</dt><dd>{plan ? `${plan.resources.cpus} vCPU · ${plan.resources.memory_mib} MiB · ${plan.resources.timeout_s}s` : "—"}</dd>
        </dl>
        {revisionDetail.error ? <CapabilityNotice error={revisionDetail.error} onRetry={revisionDetail.refresh} capability="Revision file list" /> : null}
        {profileDetail.error ? <CapabilityNotice error={profileDetail.error} onRetry={profileDetail.refresh} capability="Simulator profile" /> : null}
        {previewError ? <p role="alert" className="inline-error">{previewError}</p> : null}
      </section>

      <section className="stack verify-report" aria-labelledby="verify-report-heading">
        <h2 id="verify-report-heading">Preflight report</h2>
        {!preview && !previewError ? <p className="muted" role="status">
          {action.busy ? "Checking inputs…" : "Preflight not run"}
        </p> : null}
        {preview ? <article className="panel stack">
          <header className="row wrap verify-report-head">
            <strong>State:</strong><span className={`badge badge-${preview.state}`}>{preview.state}</span>
            <span className={`verify-created-run${preview.created_run ? " verify-created-run-bad" : ""}`}>
              created_run: {String(preview.created_run)}
            </span>
          </header>
          <dl className="kv-grid">
            <dt>Plan</dt><dd>v{preview.plan_version} · checksum <code>{short(preview.plan_checksum, 20)}</code></dd>
            <dt>Revision</dt><dd><code>{describeRevision(preview.revision_id)}</code></dd>
            <dt>Input digest</dt><dd><code>{preview.input_digest ? short(preview.input_digest, 20) : "not fixed by this plan"}</code></dd>
            <dt>Protected digest</dt><dd><code>{preview.protected_digest ? short(preview.protected_digest, 20) : "—"}</code></dd>
            <dt>Expected tests</dt><dd>{preview.expected_tests ?? "not declared"}</dd>
          </dl>
          {redline.length ? <p role="alert" className="verify-redline">
            Red line 4: {redline.length} protected file(s) changed since this plan was written
            ({redline.join(", ")}). Fixing the RTL cannot be done by editing the test package — a new plan version is required.
          </p> : null}
          {preview.blockers.length ? <ul className="plain-list verify-blockers" role="alert">
            {preview.blockers.map((item, index) => <li key={`${item.code}-${index}`}>
              <code>{item.code}</code>{item.stage ? ` · ${item.stage}` : ""}{item.field ? ` · ${item.field}` : ""} · {item.message}</li>)}
          </ul> : <p className="verify-ok">No blocker was reported.</p>}
          {preview.warnings.length ? <details className="verify-warnings" open>
            <summary>{preview.warnings.length} warning(s)</summary>
            <ul className="plain-list">{preview.warnings.map((item, index) => <li key={`${item.code}-${index}`}>
              <code>{item.code}</code>{item.stage ? ` · ${item.stage}` : ""} · {item.message}</li>)}</ul>
          </details> : null}
        </article> : null}

        {preview ? <article className="panel stack">
          <h3>Tool and licence availability</h3>
          {preview.stages.length ? <table className="verify-table">
            <thead><tr><th>Stage</th><th>State</th><th>Delivery</th><th>Recipe</th><th>Nodes</th><th>Detail</th></tr></thead>
            <tbody>{preview.stages.map((stage) => <tr key={stage.stage}>
              <td>{stage.stage}</td>
              <td><span className={`badge badge-${stage.state}`}>{stage.state}</span></td>
              <td>{stage.backend === "provider" ? `provider ${stage.provider_id ?? "?"}` : "local"}</td>
              <td><code>{stage.recipe || "—"}</code></td>
              <td>{stage.nodes.length ? stage.nodes.join(", ") : "plan-level"}</td>
              <td><code>{stage.code}</code> {stage.message}</td>
            </tr>)}</tbody>
          </table> : <p className="muted">The preflight returned no stage judgement at all; treat every stage as unknown.</p>}
        </article> : null}

        {preview?.resources ? <article className="panel stack">
          <h3>Resource delta</h3>
          <table className="verify-table">
            <thead><tr><th>Field</th><th>Requested</th><th>Approved</th><th>Limit source</th></tr></thead>
            <tbody>{resourceRows(preview.resources.requested, preview.resources.approved, preview.resources.clamped).map((row) => (
              <tr key={row.field}>
                <td>{row.field}</td>
                <td>{row.requested ?? "—"}</td>
                <td className={row.requested !== null && row.approved !== null && row.requested !== row.approved ? "verify-clamped" : ""}>
                  {row.approved ?? "—"}</td>
                <td className="muted">{row.source ?? (row.requested === row.approved ? "no clamp" : "—")}</td>
              </tr>))}</tbody>
          </table>
          <p className="muted">accept_clamp={String(preview.resources.accepted)} · limits{" "}
            <code>{preview.resources.limits.cpus.max}</code> vCPU /{" "}
            <code>{preview.resources.limits.memory_mib.max}</code> MiB /{" "}
            <code>{preview.resources.limits.timeout_s.max}</code>s (source: {preview.resources.limits.cpus.source}).</p>
        </article> : null}

        {preview?.assets ? <article className="panel stack">
          <h3>Verification package</h3>
          <p className={preview.assets.state === "drifted" ? "verify-redline" : "muted"} role={preview.assets.state === "drifted" ? "alert" : undefined}>
            Asset state: <strong>{preview.assets.state}</strong> · {preview.assets.file_count} file(s) ·{" "}
            {preview.assets.expected_tests} expected test(s) · protected digest <code>{short(preview.assets.protected_digest, 20)}</code>
          </p>
          {preview.assets.missing.length ? <p className="inline-error">Missing: {preview.assets.missing.join(", ")}</p> : null}
          {preview.assets.changed.length ? <p className="verify-finding-warning">Changed (non-protected): {preview.assets.changed.join(", ")}</p> : null}
          {preview.assets.protected_changed.length ? <p className="inline-error">Protected changed: {preview.assets.protected_changed.join(", ")}</p> : null}
        </article> : null}

        {preview?.workflow ? <article className="panel stack">
          <h3>Workflow projection</h3>
          {"workflow_version_id" in preview.workflow ? <dl className="kv-grid">
            <dt>Version</dt><dd>v{preview.workflow.version} · <code>{short(preview.workflow.checksum, 20)}</code></dd>
            <dt>Compiler</dt><dd>{preview.workflow.compiler_version}</dd>
            <dt>Stages</dt><dd>{preview.workflow.stages.join(", ") || "none"}</dd>
            <dt>Executed</dt><dd>{preview.workflow.execution_stages.join(", ") || "none"}</dd>
            <dt>Nodes</dt><dd>{preview.workflow.nodes.length} node(s) mapped onto {preview.workflow.nodes.filter((node) => node.stage).length} stage(s)</dd>
          </dl> : <p className="dev-mode-banner">Legacy plan: the preflight reports{" "}
            <code>{preview.workflow.legacy_workflow_profile}@{preview.workflow.legacy_workflow_version ?? "?"}</code>{" "}
            and no workflow graph was stored with this plan. Nothing was reconstructed here.</p>}
        </article> : null}

        {preview?.profile ? <article className="panel stack">
          <h3>Simulator profile in effect</h3>
          <dl className="kv-grid">
            <dt>Profile</dt><dd>{preview.profile.profile_name} · v{preview.profile.version}</dd>
            <dt>Simulator</dt><dd>{preview.profile.simulator} ({preview.profile.hdl_standard}) · catalogue <code>{preview.profile.catalogue_profile_id}</code></dd>
            <dt>Trace / coverage</dt><dd>{preview.profile.trace_format} · {preview.profile.coverage ? "coverage on" : "coverage off"}</dd>
            <dt>Approved stages</dt><dd>{preview.profile.approved_stages.join(", ") || "none"}</dd>
            <dt>Availability</dt><dd><span className={`badge badge-${preview.profile.availability}`}>{preview.profile.availability}</span>
              {" "}{preview.profile.local_runnable ? "locally runnable" : "not runnable on this host"}</dd>
          </dl>
        </article> : null}
      </section>

      <section className="panel stack" aria-labelledby="verify-pin-heading">
        <h2 id="verify-pin-heading">Pinned full input (schema 2)</h2>
        {currentPin && pinned.data ? <div className="stack">
          <p className="verify-ok">Registered: binding <code>{short(pinned.data.plan_binding_id, 20)}</code> ·
            {" "}checksum <code>{short(pinned.data.checksum, 20)}</code> · by {pinned.data.created_by} ·{" "}
            {new Date(pinned.data.created_at).toLocaleString()}</p>
          <dl className="kv-grid">
            <dt>Revision</dt><dd><code>{short(pinned.data.pin.revision_id, 20)}</code></dd>
            <dt>Workflow</dt><dd>{pinned.data.pin.workflow_version_id ? <code>{short(pinned.data.pin.workflow_version_id, 20)}</code> : "none"}</dd>
            <dt>Profile version</dt><dd>{pinned.data.pin.simulator_profile_version_id ? <code>{short(pinned.data.pin.simulator_profile_version_id, 20)}</code> : "none"}</dd>
            <dt>Top module</dt><dd>{pinned.data.pin.top_module ?? "—"}</dd>
            <dt>Resources</dt><dd>{pinned.data.pin.resources.cpus} vCPU · {pinned.data.pin.resources.memory_mib} MiB · {pinned.data.pin.resources.timeout_s}s
              {" "}{pinned.data.pin.accept_clamp ? "(clamp accepted)" : "(no clamp)"}</dd>
            <dt>Seed / repeats</dt><dd>{pinned.data.pin.seed ?? "none"} · ×{pinned.data.pin.repeats}</dd>
            <dt>Delivery backends</dt><dd>{pinned.data.pin.providers.length
              ? <div className="verify-pinned-providers">{pinned.data.pin.providers.map((entry) => <span key={`${entry.stage}-${entry.backend}`}>
                {entry.stage} · {entry.backend} · <code>{entry.recipe}</code>
                {entry.provider_id ? <> · {entry.provider_id}</> : null}
                {entry.provider_version_id ? <> · version <code title={entry.provider_version_id}>{short(entry.provider_version_id, 12)}</code></>
                  : entry.backend === "provider" ? <strong className="verify-finding-warning"> · exact version missing</strong> : null}
              </span>)}</div>
              : "none"}</dd>
            <dt>Assets</dt><dd>{pinned.data.pin.assets.files.length} file(s) · {pinned.data.pin.assets.expected_tests} expected test(s) ·{" "}
              protected digest <code>{short(pinned.data.checksum, 12)}</code></dd>
            <dt>Agent repair</dt><dd>{pinned.data.pin.agent.enabled
              ? `on · ${pinned.data.pin.agent.max_generations} generation(s), ${pinned.data.pin.agent.llm_calls_budget} LLM call(s)`
              : "off"}</dd>
            <dt>Notes</dt><dd>{pinned.data.pin.notes || "—"}</dd>
          </dl>
        </div> : null}
        {planVersionId && !currentPin && !pinned.error ? <p className="muted">
          {pinned.loading ? "Reading the pinned input…" : "No schema-2 input is registered for this plan version yet. Register the full input before submitting a task-bound Run."}
        </p> : null}
        {currentPin && currentPin.pin.revision_id !== revisionId ? <p role="alert">This Plan pins a different Revision. Select that Revision or create a new Plan.</p> : null}
        {pinnedRemoteIssue ? <p role="alert" className="verify-finding-warning">
          This saved remote execution pin cannot run with the current backend contract. Remote execution requires a fixed Provider version and the default simulation recipe; create a new Plan version to change it.
        </p> : null}
        {runHref ? <p className="muted">Continue to the Run form to confirm submission. The server revalidates the immutable inputs and execution environment.</p> : null}

        {canManage && planVersionId ? <form className="stack" onSubmit={(event) => { event.preventDefault(); registerPin(); }}>
          <h3>{pinned.data ? "Pin a different plan version first" : "Pin the reviewed inputs"}</h3>
          {!currentPin ? <section className="verify-execution-target" aria-labelledby="simulation-target-heading">
            <h4 id="simulation-target-heading">Simulation execution</h4>
            <div className="row wrap">
              <label className="verify-target-choice"><input type="radio" name="simulation-target" value="local"
                checked={simulationTarget === "local"} disabled={action.busy}
                onChange={() => { setSimulationTarget("local"); setPinResult(null); }} /> Local runner</label>
              <label className="verify-target-choice"><input type="radio" name="simulation-target" value="provider"
                checked={simulationTarget === "provider"} disabled={action.busy || !delivery.hasSimulation}
                onChange={() => { setSimulationTarget("provider"); setPinResult(null); }} /> Remote EDA provider</label>
            </div>
            {simulationTarget === "provider" ? <div className="stack">
              <CapabilityNotice error={edaProviders.error} onRetry={edaProviders.refresh} capability="Active EDA providers" />
              <CapabilityNotice error={providerDetail.error} onRetry={providerDetail.refresh} capability="Provider execution contract" />
              <label><span>Approved simulation provider version</span>
                <select value={providerVersionId} disabled={action.busy || edaProviders.loading || !activeSimulationProviders.length}
                  onChange={(event) => { setProviderVersionId(event.target.value); setPinResult(null); }}>
                  <option value="">Choose a provider version</option>
                  {activeSimulationProviders.map((item) => <option key={item.provider_version_id} value={item.provider_version_id}>
                    {item.vendor} · {item.provider_id} v{item.version} · {item.protocol}
                  </option>)}
                </select>
              </label>
              {currentProviderDetail && selectedProvider ? <dl className="kv-grid">
                <dt>Provider version</dt><dd>{selectedProvider.provider_id} v{selectedProvider.version} · <code title={selectedProvider.provider_version_id}>{short(selectedProvider.provider_version_id, 16)}</code></dd>
                <dt>Approved tool</dt><dd>{cocotbTool ? <>{cocotbTool.name} {cocotbTool.version} · Cocotb results.xml · licence {cocotbTool.license}</> : "No compatible approved tool"}</dd>
                <dt>Probe</dt><dd>{currentProviderDetail.facts.probe_passed ? "passed · connection only" : "not passed"}</dd>
              </dl> : null}
              {remoteProviderIssue ? <p className="verify-finding-warning" role="status">{remoteProviderIssue}</p>
                : <p className="verify-ok" role="status">Ready to pin this immutable Provider version for the simulation stage.</p>}
              <p className="muted">The connection probe does not run a simulation. A Run passes only after the remote results.xml is collected, checked and published.</p>
            </div> : localSimulationIssue
              ? <p className="verify-finding-warning" role="status">{localSimulationIssue}</p>
              : <p className="muted">Uses the local runner selected by the approved preflight recipe.</p>}
            {unsupportedProviderIssue ? <p className="verify-finding-warning" role="status">{unsupportedProviderIssue}</p> : null}
          </section> : null}
          <label><span>Expected tests</span>
            <input type="number" min={1} max={512} value={expectedTests}
              onChange={(event) => setExpectedTests(Math.trunc(Number(event.target.value) || 0))} /></label>
          <label><span>Repeats</span>
            <input type="number" min={1} max={10} value={repeats}
              onChange={(event) => setRepeats(Math.trunc(Number(event.target.value) || 0))} /></label>
          <label><span>Seed</span>
            <input type="number" min={0} value={seed} onChange={(event) => setSeed(event.target.value)}
              placeholder="blank means no fixed seed" /></label>
          <label><input type="checkbox" checked={agentEnabled} onChange={(event) => setAgentEnabled(event.target.checked)} />
            {" "}Allow agent repair</label>
          <label><span>Notes</span>
            <input maxLength={500} value={pinNotes} onChange={(event) => setPinNotes(event.target.value)}
              placeholder="Why these inputs were pinned" /></label>

          <p className="muted">Assets read from the revision: {draftAssets.assets
            ? `${draftAssets.assets.files.length} accepted${draftAssets.skipped ? `, ${draftAssets.skipped} record(s) unrecognised and skipped` : ""}`
            : `none usable${draftAssets.skipped ? ` (${draftAssets.skipped} unrecognised)` : ""}`}</p>
          {draftAssets.error ? <p className="verify-finding-warning">{draftAssets.error}</p> : null}
          <p className="muted">Delivery backends for this pin: {pinProviders.length
            ? pinProviders.map((entry) => `${entry.stage}:${entry.backend}/${entry.recipe}${entry.provider_id ? `@${entry.provider_id}` : ""}`).join(", ")
            : "run a preflight first — the recipe names come from the server, never from this page"}.</p>
          {delivery.dropped.length ? <ul className="plain-list muted">{delivery.dropped.map((entry, index) => (
            <li key={`${entry.stage}-${index}`}>{entry.stage}: {entry.reason}</li>))}</ul> : null}

          {pinMissing.length ? <ul className="plain-list verify-finding-warning" role="status">
            {pinMissing.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul> : null}
          <div><button type="submit" className="button button-primary" disabled={!canPin}>
            {pinResult ? "Pin again (replay)" : "Pin full input"}
          </button></div>
          <p className="muted">Idempotency: retries of the exact task, plan and full input keep the same key.
            {" "}Changing any input uses a new key; an existing Plan pin remains immutable.</p>
          {pinResult ? <p role="status" className="verify-ok">
            {pinResult.created
              ? `Pinned ${short(pinResult.binding.plan_binding_id, 20)} · checksum ${short(pinResult.binding.checksum, 20)}.`
              : `Replayed the existing pin ${short(pinResult.binding.plan_binding_id, 20)} — created=false, nothing was written twice.`}
          </p> : null}
        </form> : null}
      </section>
    </div>
  </DesignShell>;
}
