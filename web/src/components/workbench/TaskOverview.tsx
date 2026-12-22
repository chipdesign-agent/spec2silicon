import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ACTIVE_RUNS, type WorkspaceClient, type LogicalRunView, type WorkflowProfile, type TaskRuntimeSample } from "../../api/workspace";
import type { OrfsRunView } from "../../api/orfs";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useT } from "../../i18n/I18nContext";
import { describeError } from "./describeError";
import "./TaskOverview.css";

type Task = { kind: "verification"; run: LogicalRunView } | { kind: "physical"; run: OrfsRunView };
const stateLabels = new Map(Object.entries({
  PASSED: "completed", succeeded: "completed", QUEUED: "queued", pending: "queued",
  RUNNING: "running", running: "running", FAILED: "failed", failed: "failed",
  CANCELING: "canceling", CANCELED: "canceled", TIMEOUT: "timeout", BLOCKED: "blocked",
  WAITING: "waiting", READY: "ready", SKIPPED_DEPENDENCY: "skipped",
}));

function verificationTarget(root: string, run: LogicalRunView, stage?: string) {
  const query = new URLSearchParams({ design: run.design_id });
  const published = !ACTIVE_RUNS.has(run.state) && run.manifest;
  if (published) query.set("manifest", String(published.version));
  if (stage) query.set("stage", stage);
  return {
    to: `${root}/${published ? "reports" : "runs"}/${encodeURIComponent(run.run_id)}?${query}`,
    label: published ? "tasks.report" : "tasks.runDetails",
  };
}

function taskTarget(root: string, task: Task) {
  if (task.kind === "verification") return verificationTarget(root, task.run);
  return {
    to: `${root}/designs/${encodeURIComponent(task.run.designId)}/implementation?run=${encodeURIComponent(task.run.runId)}`,
    label: task.run.status === "succeeded" ? "tasks.layout" : "tasks.implementation",
  };
}

function stageDestination(root: string, run: LogicalRunView, kind: string): string {
  const base = `${root}/designs/${encodeURIComponent(run.design_id)}`;
  if (["openroad", "demo_backend", "floorplan", "placement", "cts", "routing", "sta", "drc", "lvs", "ppa", "bitstream"].includes(kind)) {
    return `${base}/implementation`;
  }
  if (["simulation", "formal", "coverage", "mutation"].includes(kind)) {
    return run.verification_task_id
      ? `${base}/tasks/${encodeURIComponent(run.verification_task_id)}/verify` : `${base}/verify`;
  }
  return `${base}/canvas`;
}

export function stageAvailable(stageId: string, workflow: WorkflowProfile, states: Map<string, string>): boolean {
  return workflow.edges.filter((edge) => edge.downstream_id === stageId && edge.required)
    .every((edge) => states.get(edge.upstream_id) === "PASSED");
}

/** Layer the declared dependency graph, retaining separate branches. */
export function stageLayers(workflow: WorkflowProfile): string[][] {
  const known = new Set(workflow.stages.map((stage) => stage.stage_id));
  const depth = new Map<string, number>();
  const visit = (id: string, visiting: Set<string>): number => {
    const saved = depth.get(id);
    if (saved !== undefined) return saved;
    if (visiting.has(id)) return 0;
    const next = new Set(visiting).add(id);
    const parents = workflow.edges.filter((edge) => edge.downstream_id === id && known.has(edge.upstream_id));
    const value = parents.length ? 1 + Math.max(...parents.map((edge) => visit(edge.upstream_id, next))) : 0;
    depth.set(id, value);
    return value;
  };
  const layers: string[][] = [];
  for (const stage of workflow.stages) {
    const index = visit(stage.stage_id, new Set());
    (layers[index] ??= []).push(stage.stage_id);
  }
  return layers;
}

function VerificationStages({ api, run, root, onClose }: {
  api: WorkspaceClient; run: LogicalRunView; root: string; onClose: () => void;
}) {
  const t = useT();
  const detail = useAbortableLoad((signal) => api.run(run.run_id, signal), [api, run.run_id]);
  const refresh = detail.refresh;
  useEffect(() => {
    const timer = window.setInterval(refresh, 30_000);
    return () => window.clearInterval(timer);
  }, [refresh]);
  if (detail.error) return <p role="alert">{describeError(detail.error)}</p>;
  if (!detail.data) return <p role="status">{t("common.loading")}</p>;
  const { stages, workflow } = detail.data;
  const current = detail.data.run ?? run;
  const states = new Map(stages.map((stage) => [stage.stage_id, stage.state]));
  const passed = stages.filter((stage) => stage.state === "PASSED").length;
  return <div className="task-stages">
    <p className="task-subtle">{workflow.workflow_id}@{workflow.version} · {run.spec.runtime_profile} · {passed}/{stages.length} {t("tasks.stagesDone")}</p>
    <div className="task-graph" aria-label={t("tasks.workflow")}>
      {stageLayers(workflow).map((layer, index) => <div className="task-graph-layer" key={index}>
        {index > 0 ? <span className="task-graph-arrow" aria-hidden="true">→</span> : null}
        <div className="task-graph-nodes">{layer.map((id) => {
          const stage = stages.find((s) => s.stage_id === id);
          const kind = workflow.stages.find((s) => s.stage_id === id)?.kind ?? id;
          const available = stageAvailable(id, workflow, states);
          const finished = !ACTIVE_RUNS.has(current.state) || stage?.state === "PASSED" || stage?.state === "FAILED";
          const destination = finished ? verificationTarget(root, current, id).to : stageDestination(root, current, kind);
          const label = stage?.state === "PASSED" ? "passed" : stateLabels.get(stage?.state ?? "");
          const parents = workflow.edges.filter((edge) => edge.downstream_id === id && edge.required).map((edge) => edge.upstream_id);
          return <div key={id} className={`task-node ${!available ? "is-locked" : ""}`}>
            {available ? <Link to={destination} onClick={onClose}>{kind}</Link>
              : <span aria-disabled="true">{kind}</span>}
            <small title={stage?.state}>{label ? t(`tasks.state.${label}`) : stage?.state ?? "—"}</small>
            {parents.length ? <small>{t("tasks.requires")} {parents.join(", ")}</small> : null}
          </div>;
        })}</div>
      </div>)}
    </div>
    <Link to={stageDestination(root, current, "simulation")} onClick={onClose}>{t("tasks.configure")}</Link>
  </div>;
}

function ResourceRow({ sample }: { sample: TaskRuntimeSample }) {
  const t = useT();
  const { risk, cause, stage, memory_used_mib: used, memory_limit_mib: limit } = sample;
  const elevated = risk === "high" || risk === "critical";
  const time = new Date(sample.sampled_at).toLocaleTimeString();
  if (cause) return <div className="task-monitor" data-risk="issue">
    <strong>{stage}</strong><span>{t(`tasks.issue.${cause}`)}</span>
    {cause === "host_memory_low" && sample.available_mib != null && limit != null && sample.reserve_mib != null &&
      <span>{t("tasks.available")} {sample.available_mib} MiB · {t("tasks.required")} {limit + sample.reserve_mib} MiB</span>}
    {sample.memory_peak_mib != null && <span>{t("tasks.peak")} {sample.memory_peak_mib} MiB</span>}
    <small>{time}</small>
  </div>;
  return <div className="task-monitor" data-risk={risk}>
    <strong>{stage}</strong>
    {risk && <span role={elevated ? "status" : undefined}>{t(`tasks.risk.${risk}`)}</span>}
    {used != null && limit != null && limit > 0 &&
      <meter aria-label="RAM" value={Math.min(used, limit)} max={limit} />}
    <span>RAM {used ?? "—"} / {limit ?? "—"} MiB</span>
    {sample.cpu_percent != null && <span>CPU {sample.cpu_percent.toFixed(0)}%</span>}
    {sample.swap_mib != null && <span>Swap {sample.swap_mib} MiB</span>}
    {sample.pressure_pct != null && <span>PSI {sample.pressure_pct}%</span>}
    {sample.memory_peak_mib != null && <span>{t("tasks.peak")} {sample.memory_peak_mib} MiB</span>}
    {sample.seconds_to_limit != null && sample.seconds_to_limit <= 90 &&
      <span>{t("tasks.limitEta")} ≈ {sample.seconds_to_limit}s</span>}
    {sample.remaining_s != null && <span>{t("tasks.budget")} {sample.remaining_s}s</span>}
    {elevated && <span>{t("tasks.riskTip")}</span>}
    <small>{time}</small>
  </div>;
}

export function TaskOverview({ api, root, onClose }: { api: WorkspaceClient; root: string; onClose: () => void }) {
  const t = useT();
  const [expanded, setExpanded] = useState<string | null>(null);
  const runs = useAbortableLoad((signal) => api.runs({ limit: 50 }, signal), [api]);
  const physical = useAbortableLoad((signal) => api.orfsRuns(50, signal), [api]);
  const optimizations = useAbortableLoad(signal => api.optimizationActivity(signal), [api]);
  const resources = useAbortableLoad((signal) => api.taskResources(signal), [api]);
  const events = useAbortableLoad((signal) => api.notifications({ limit: 20 }, signal), [api]);
  const designs = useAbortableLoad((signal) => api.designs(signal), [api]);
  const refreshRuns = runs.refresh, refreshPhysical = physical.refresh, refreshResources = resources.refresh;
  const refreshEvents = events.refresh;
  const refreshOptimizations = optimizations.refresh;
  useEffect(() => {
    const timer = window.setInterval(() => { refreshRuns(); refreshPhysical(); refreshEvents(); refreshOptimizations(); }, 30_000);
    return () => window.clearInterval(timer);
  }, [refreshRuns, refreshPhysical, refreshEvents, refreshOptimizations]);
  useEffect(() => {
    if (resources.loading) return;
    const timer = window.setTimeout(refreshResources, 5_000);
    return () => window.clearTimeout(timer);
  }, [resources.loading, refreshResources]);
  const tasks: Task[] = [
    ...(runs.data?.items ?? []).map((run): Task => ({ kind: "verification", run })),
    ...(physical.data ?? []).map((run): Task => ({ kind: "physical", run })),
  ];
  const time = (task: Task) => task.kind === "physical" ? task.run.createdAt : task.run.created_at;
  tasks.sort((a, b) => (time(b) ?? "").localeCompare(time(a) ?? ""));
  const usage = resources.data?.workspace_allocated;
  const samples = resources.error ? [] : resources.data?.runtime_samples ?? [];
  const taskIds = new Set(tasks.map(task => task.kind === "physical" ? task.run.runId : task.run.run_id));
  return <section className="task-overview" aria-label={t("tasks.title")}>
    <div className="task-resource">
      <strong>{t("tasks.resources")}</strong>
      {usage ? <p>{usage.concurrent} {t("tasks.leases")} · {usage.cpus} CPU · {usage.memory_mib} MiB</p>
        : <p className="task-subtle">{resources.loading ? t("common.loading") : t("tasks.resourcesUnknown")}</p>}
      {resources.data?.hosts.map((host) => <p key={host.host_id} className="task-subtle">
        {host.host_id} · {host.workspace_allocated.cpus}/{host.capacity_cpus} CPU · {host.workspace_allocated.memory_mib}/{host.capacity_memory_mib} MiB
      </p>)}
      {resources.error != null && <p role="status">{t("tasks.telemetryLost")}</p>}
      {samples.filter(s => !s.run_id || !taskIds.has(s.run_id)).map(sample =>
        <ResourceRow key={sample.execution_id} sample={sample} />)}
      {usage && !resources.data?.runtime_metrics_available ? <p className="task-subtle">{t("tasks.schedulerOnly")}</p> : null}
    </div>
    <div className="task-list-heading"><strong>{t("tasks.recent")}</strong>
      <button type="button" className="button" onClick={() => { refreshRuns(); refreshPhysical(); refreshResources(); refreshEvents(); refreshOptimizations(); }}>{t("tasks.refresh")}</button>
    </div>
    {runs.error || physical.error ? <p role="status" className="task-subtle">{t("tasks.partial")}</p> : null}
    {!tasks.length && !runs.loading && !physical.loading ? <p role="status">{t("tasks.empty")}</p> : null}
    <ul className="task-list">{tasks.map((task) => {
      const id = task.kind === "physical" ? task.run.runId : task.run.run_id;
      const state = task.kind === "physical" ? task.run.status : task.run.state;
      const title = task.kind === "physical" ? `ORFS · ${task.run.topModule}` : task.run.workflow_id;
      const target = taskTarget(root, task);
      const label = stateLabels.get(state);
      const completed = label === "completed";
      const tone = completed ? "is-success" : label === "queued" || label === "running" || label === "canceling"
        ? "is-active" : label === "failed" || label === "timeout" || label === "blocked" ? "is-error" : "";
      const hint = completed ? t(task.kind === "physical" ? "tasks.physicalDone" : "tasks.verificationDone") : state;
      const designId = task.kind === "physical" ? task.run.designId : task.run.design_id;
      const designName = designs.data?.items.find((item) => item.design_id === designId)?.display_name;
      const key = `${task.kind}:${id}`;
      const isOpen = expanded === key;
      const active = samples.filter(sample => sample.run_id === id);
      const issue = resources.data?.recent_issues?.find(sample => sample.run_id === id);
      return <li key={key} className="task-entry">
        <div className="task-entry-row">
          <button type="button" className="task-entry-toggle" aria-expanded={isOpen} onClick={() => setExpanded(isOpen ? null : key)}>
            <span aria-hidden="true">{isOpen ? "▾" : "▸"}</span>
            <span className="task-kind">{t(`tasks.${task.kind}`)}</span>
            <span className="task-entry-name"><strong title={title}>{title}</strong><small title={designName || designId}>{designName || designId.slice(0, 12)} · {time(task) ? new Date(time(task)!).toLocaleString() : "—"}</small></span>
            <span className="task-state" title={hint}><span className={`task-state-dot ${tone}`} />{label ? t(`tasks.state.${label}`) : state}</span>
          </button>
          <Link className="task-result" to={target.to} title={`${title} · ${id}`} onClick={onClose}>{t(target.label)}</Link>
        </div>
        {active.map(sample => <ResourceRow key={sample.execution_id} sample={sample} />)}
        {issue && !active.length && !completed && <ResourceRow sample={issue} />}
        {isOpen ? task.kind === "verification"
          ? <VerificationStages api={api} run={task.run} root={root} onClose={onClose} />
          : <div className="task-stages"><div className="task-stage"><span className="task-stage-dot" />
            <Link to={target.to} onClick={onClose}>
              ORFS · {task.run.platform}</Link><span className="task-subtle">{completed ? hint : label ? t(`tasks.state.${label}`) : state}</span></div>
            {task.run.reason ? <p className="task-subtle">{task.run.reason}</p> : null}</div> : null}
      </li>;
    })}</ul>
    {events.data && events.data.items.length > 0 ? <section className="task-activity">
      <strong>{t("tasks.activity")}</strong>
      <ul>{events.data.items.map((event) => {
        const run = runs.data?.items.find(item => item.run_id === event.run_id);
        return <li key={event.event_id}>
          <Link to={run ? verificationTarget(root, run).to : `${root}/runs/${encodeURIComponent(event.run_id)}`} onClick={onClose}>{event.kind}</Link>
          <span className="task-subtle"> · {new Date(event.created_at).toLocaleString()}</span>
        </li>;
      })}</ul>
    </section> : null}
    {optimizations.data?.items.length ? <section className="task-activity"><strong>Physical optimization</strong>
      <ul>{optimizations.data.items.map(item => <li key={item.session_id}>
        <Link to={`${root}/designs/${encodeURIComponent(item.design_id)}/implementation?optimization=${encodeURIComponent(item.session_id)}`} onClick={onClose}>{item.summary || item.session_id.slice(0, 8)}</Link>
        <span className="task-subtle"> · {item.status}</span>
      </li>)}</ul>
    </section> : null}
    {optimizations.error ? <p className="task-subtle" role="status">Optimization activity unavailable.</p> : null}
    <Link to={`${root}/runs`} onClick={onClose}>{t("tasks.allRuns")}</Link>
  </section>;
}
