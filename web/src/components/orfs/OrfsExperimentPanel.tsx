import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import type { OrfsRunView } from "../../api/orfs";
import type { ExperimentObjective, ExperimentPolicy, OrfsExperimentView } from "../../api/orfsExperiments";
import { ApiError } from "../../api/shared";
import type { WorkspaceClient } from "../../api/workspace";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useT } from "../../i18n/I18nContext";
import "./OrfsExperimentPanel.css";

const OBJECTIVES: readonly ExperimentObjective[] = ["balanced", "area", "power", "timing"];
const GATE_REASONS = new Set([
  "passes_policy", "physical_gate_failed", "paired_regression", "insufficient_area_improvement",
  "incomplete_pairs", "trial_input_mismatch", "incomplete_physical_evidence",
  "wall_clock_budget", "trial_incomplete",
]);

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function metric(value: number | null | undefined, scale = 1): string {
  return typeof value === "number" && Number.isFinite(value) ? Number((value * scale).toPrecision(5)).toString() : "—";
}

function Policy({ value }: { value: ExperimentPolicy }) {
  const t = useT();
  return <span>
    {t(`physical.experiment.${value.generator}`)} · {t(`physical.experiment.${value.objective}`)}
    {" "}<code title={value.policy_id}>{value.policy_id.slice(0, 8)}</code>
  </span>;
}

export function OrfsExperimentPanel({ api, designId, selected, canManage, onClose, onOpenRun }: {
  api: WorkspaceClient;
  designId: string;
  selected: OrfsRunView | null;
  canManage: boolean;
  onClose: () => void;
  onOpenRun: (run: OrfsRunView) => void;
}) {
  const t = useT();
  const verificationListId = useId();
  const recent = useAbortableLoad((signal) => api.physicalExperiments(designId, signal), [api, designId]);
  const available = recent.data !== null;
  const disabled = recent.error instanceof ApiError && recent.error.status === 404;
  const baselines = useAbortableLoad(
    (signal) => available && canManage ? api.orfsRuns(100, signal, designId) : Promise.resolve([]),
    [api, designId, available, canManage],
  );
  const verification = useAbortableLoad(
    (signal) => available && canManage
      ? api.runs({ design_id: designId, states: ["PASSED"], limit: 100 }, signal)
      : Promise.resolve(null),
    [api, designId, available, canManage],
  );
  const [experimentId, setExperimentId] = useState("");
  const [view, setView] = useState<OrfsExperimentView | null>(null);
  const [pollError, setPollError] = useState<unknown>(null);
  const [refresh, setRefresh] = useState(0);
  const [showSetup, setShowSetup] = useState(false);
  const [baselineId, setBaselineId] = useState(selected?.status === "succeeded" ? selected.runId : "");
  const [verificationId, setVerificationId] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const [objective, setObjective] = useState<ExperimentObjective>("balanced");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);
  const lifetime = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    return () => controller.abort();
  }, [api, designId]);

  const focusedId = experimentId || recent.data?.items[0]?.experiment_id || "";
  useEffect(() => {
    if (!focusedId) return;
    const controller = new AbortController();
    let timer: number | undefined;
    setPollError(null);
    async function poll() {
      try {
        const result = await api.physicalExperiment(designId, focusedId, controller.signal);
        if (controller.signal.aborted) return;
        setView(result);
        setPollError(null);
        if (result.decision) return;
      } catch (cause) {
        if (controller.signal.aborted) return;
        setPollError(cause);
        if (cause instanceof ApiError && [401, 403, 404].includes(cause.status)) return;
      }
      timer = window.setTimeout(poll, 5000);
    }
    void poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [api, designId, focusedId, refresh]);

  const runs = (baselines.data ?? []).filter((run) => run.status === "succeeded" && run.report);
  if (selected?.status === "succeeded" && selected.report && !runs.some((run) => run.runId === selected.runId)) {
    runs.unshift(selected);
  }
  const baseline = runs.find((run) => run.runId === baselineId);
  const candidates = (verification.data?.items ?? []).filter((run) =>
    run.design_revision_id === baseline?.revisionId && run.state === "PASSED" && run.manifest,
  );
  const detail = view?.plan.experiment_id === focusedId ? view : null;
  const decision = detail?.decision;
  const evidence = new Map(decision?.evidence.map((entry) => [entry.run_id, entry]));

  async function start(event: FormEvent) {
    event.preventDefault();
    const signal = lifetime.current?.signal;
    if (!baseline || !/^[0-9a-f]{32}$/.test(verificationId) || !signal || busy) return;
    setBusy(true);
    setActionError(null);
    try {
      const result = await api.submitPhysicalExperiment(designId, {
        baseline_run_id: baseline.runId, verification_run_id: verificationId, history_run_ids: history, objective,
      }, signal);
      if (signal.aborted) return;
      setExperimentId(result.plan.experiment_id);
      setView(result);
      setShowSetup(false);
      recent.refresh();
    } catch (cause) {
      if (!signal.aborted) setActionError(cause);
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  async function openRun(runId: string) {
    const signal = lifetime.current?.signal;
    if (!signal) return;
    setActionError(null);
    try {
      const run = await api.orfsRun(runId, signal);
      if (signal.aborted) return;
      if (run.designId !== designId) throw new Error(t("physical.experiment.runMismatch"));
      onOpenRun(run);
    } catch (cause) {
      if (!signal.aborted) setActionError(cause);
    }
  }

  return <div className="orfs-experiment">
    <header className="row wrap">
      <h3>{t("physical.experiment.title")}</h3>
      <button type="button" className="button small" onClick={() => {
        recent.refresh();
        baselines.refresh();
        verification.refresh();
        setRefresh((n) => n + 1);
      }}>
        {t("common.refresh")}
      </button>
      <button type="button" className="button small" onClick={onClose}>{t("common.close")}</button>
    </header>
    {recent.loading && !available && !recent.error ? <p role="status">{t("common.loading")}</p> : null}
    {disabled ? <p role="status">{t("physical.experiment.disabled")}</p> : null}
    {recent.error && !disabled ? <p role="alert">{errorMessage(recent.error)}</p> : null}
    {recent.data && !disabled ? <>
      <div className="row wrap">
        {recent.data.items.length || detail ? <label>
          {t("physical.experiment.history")}
          <select value={focusedId} onChange={(event) => {
            setExperimentId(event.target.value);
            setActionError(null);
          }}>
            {detail && !recent.data.items.some((item) => item.experiment_id === focusedId)
              ? <option value={focusedId}>{focusedId.slice(0, 8)}</option> : null}
            {recent.data.items.map((item) => <option key={item.experiment_id} value={item.experiment_id}>
              {item.experiment_id.slice(0, 8)} · {item.created_at.slice(0, 16).replace("T", " ")}
            </option>)}
          </select>
        </label> : <span className="muted">{t("physical.experiment.empty")}</span>}
        {canManage ? <button type="button" className="button small" aria-expanded={showSetup}
          onClick={() => setShowSetup(!showSetup)}>{t("physical.experiment.new")}</button> : null}
      </div>
      {showSetup ? <form onSubmit={(event) => void start(event)}>
        <label>{t("physical.experiment.baseline")}
          <select required value={baselineId} onChange={(event) => {
            setBaselineId(event.target.value);
            setVerificationId("");
            setHistory([]);
          }}>
            <option value="">—</option>
            {runs.map((run) => <option key={run.runId} value={run.runId}>
              {run.topModule} · {run.platform} · {run.runId.slice(0, 8)}
            </option>)}
          </select>
        </label>
        <label>{t("physical.experiment.verification")}
          <input required pattern="[0-9a-f]{32}" list={verificationListId} value={verificationId}
            disabled={!baseline} placeholder={t("physical.experiment.runId")}
            onChange={(event) => setVerificationId(event.target.value.trim())} />
          <datalist id={verificationListId}>
            {candidates.map((run) => <option key={run.run_id} value={run.run_id} label={run.created_at} />)}
          </datalist>
        </label>
        <label>{t("physical.experiment.objective")}
          <select value={objective} onChange={(event) => setObjective(event.target.value as ExperimentObjective)}>
            {OBJECTIVES.map((value) => <option key={value} value={value}>{t(`physical.experiment.${value}`)}</option>)}
          </select>
        </label>
        {baseline ? <details>
          <summary>{t("physical.experiment.reference")} ({history.length}/7)</summary>
          {runs.filter((run) => run.revisionId === baseline.revisionId && run.runId !== baselineId).map((run) =>
            <label className="orfs-experiment-reference" key={run.runId}>
              <input type="checkbox" checked={history.includes(run.runId)}
                disabled={history.length >= 7 && !history.includes(run.runId)}
                onChange={(event) => setHistory((items) => event.target.checked
                  ? [...items, run.runId] : items.filter((id) => id !== run.runId))} />
              <code>{run.runId}</code> · {run.platform}
            </label>,
          )}
        </details> : null}
        {baselines.error || verification.error ? <p role="alert">{errorMessage(baselines.error ?? verification.error)}</p> : null}
        <div className="row wrap">
          <button type="submit" className="button primary" disabled={busy || !baseline || !/^[0-9a-f]{32}$/.test(verificationId)}>
            {t(busy ? "common.loading" : "physical.experiment.start")}
          </button>
          <span className="muted">3 × 2 ORFS · CORE_UTILIZATION</span>
        </div>
      </form> : null}
      {actionError ? <p role="alert">{errorMessage(actionError)}</p> : null}
      {pollError ? <p role="alert">{errorMessage(pollError)}</p> : null}
      {focusedId && !detail && !pollError ? <p role="status">{t("common.loading")}</p> : null}
      {detail ? <>
        <dl className="orfs-experiment-policies">
          <dt>{t("physical.experiment.inputs")}</dt><dd>
            <code title={detail.plan.revision_id}>{detail.plan.revision_id.slice(0, 8)}</code>
            {" · ORFS "}<code title={detail.plan.baseline_run_id}>{detail.plan.baseline_run_id.slice(0, 8)}</code>
            {" · "}{t("physical.experiment.simulation")}{" "}
            <code title={detail.plan.verification_run_id}>{detail.plan.verification_run_id.slice(0, 8)}</code>
          </dd>
          <dt>{t("physical.experiment.control")}</dt><dd><Policy value={detail.plan.control_policy} /></dd>
          <dt>{t("physical.experiment.challenger")}</dt><dd><Policy value={detail.plan.challenger_policy} /></dd>
          <dt>{t("physical.experiment.default")}</dt><dd><Policy value={detail.default_policy} /></dd>
        </dl>
        <p role="status" className="orfs-experiment-status">
          <strong>{t(`physical.experiment.${decision?.outcome ?? "active"}`)}</strong>
          {" · "}{detail.trials.filter(({ status }) => status === "succeeded" || status === "failed").length}/{detail.trials.length}
          {decision ? <>
            {" · "}{GATE_REASONS.has(decision.reason) ? t(`physical.experiment.${decision.reason}`) : decision.reason}
            {decision.median_area_improvement != null
              ? ` · ${t("physical.experiment.areaGain")} ${metric(decision.median_area_improvement, 100)}%` : null}
          </> : null}
        </p>
        <div className="table-scroll"><table className="data-table">
          <thead><tr><th>{t("physical.experiment.pair")}</th><th>{t("physical.experiment.policy")}</th><th>Util. %</th>
            <th>{t("impl.orfs.status")}</th>
            {decision ? <><th>µm²</th><th>Setup ns</th><th>Hold ns</th><th>mW</th><th>DRC</th><th>s</th></> : null}
            <th>Run</th></tr></thead>
          <tbody>{detail.trials.map((trial) => {
            const record = evidence.get(trial.run_id);
            return <tr key={trial.run_id}>
              <td>{trial.pair}</td><td>{t(`physical.experiment.${trial.arm}`)}</td><td>{trial.core_utilization}</td>
              <td>{t(`physical.experiment.${trial.status ?? (decision ? "notDispatched" : "unsubmitted")}`)}</td>
              {decision ? <>
                <td>{metric(record?.ppa.core_area_um2)}</td><td>{metric(record?.ppa.setup_ws_ns)}</td>
                <td>{metric(record?.ppa.hold_ws_ns)}</td><td>{metric(record?.ppa.power_total_w, 1000)}</td>
                <td>{metric(record?.route_drc_violations)}</td><td>{metric(record?.elapsed_seconds)}</td>
              </> : null}
              <td><button type="button" className="button small" title={trial.run_id} disabled={!trial.status}
                onClick={() => void openRun(trial.run_id)}>{trial.run_id.slice(0, 8)}</button></td>
            </tr>;
          })}</tbody>
        </table></div>
      </> : null}
    </> : null}
  </div>;
}
