/**
 * ORFS 后端运行面板：把已提交设计的某个 revision 送进 ORFS 跑完整 6 阶段 flow。
 *
 * 三条硬约束体现在界面上：
 * 1. 提交是 202 语义——点完只得到 pending/running，PPA 必须轮询到终态才出现；
 * 2. 所有数字来自后端 `report`（即 ORFS 生成的 `6_report.json`），缺键显示「—」，绝不补 0；
 * 3. 结果永远是演示级：`signoff: false` 与单 corner / 仅详细布线器 DRC 口径常驻展示。
 */
import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";

import { ApiError } from "../../api/shared";
import {
  ORFS_METRIC_GROUPS,
  isOrfsActive,

  orfsMetricRows,
  type ImplementationRunSetup,
  type OrfsMetricGroup,
  type OrfsRunView,
} from "../../api/orfs";
import type { IdeDesignClient, IdeRevisionSummary } from "../../api/ideDesigns";
import type { WorkspaceClient } from "../../api/workspace";
import { PhysicalLayoutExplorer, layoutFormat, type LayoutNavigator } from "../physical/PhysicalLayoutExplorer";
import { PhysicalToolIcon } from "../physical/PhysicalToolIcon";
import { ChangeComparison } from "../physical/ChangeComparison";
import type { RegionContext } from "../../api/physicalRisk";
import { PhysicalRiskPanel } from "../physical/PhysicalRiskPanel";
import { AssistantDrawer } from "../AssistantDrawer";
import { PhysicalDesignView } from "./PhysicalDesignView";
import { PhysicalOptimizationWorkspace } from "../physical/PhysicalOptimizationWorkspace";
import type { AsyncState } from "../../hooks/useAbortableLoad";
import { useI18n, useT } from "../../i18n/I18nContext";

/** 轮询节奏：一次完整 flow 以十秒计，4s 足够跟上又不打扰后端。 */
const POLL_INTERVAL_MS = 4000;

const STATUS_TONES: Record<string, string> = {
  pending: "#6b7280",
  running: "#f59e0b",
  succeeded: "#10b981",
  failed: "#ef4444",
};

function describeError(error: unknown): string {
  if (error instanceof ApiError) return `${error.code} (${error.status}): ${error.message}`;
  return error instanceof Error ? error.message : "Request failed.";
}

/** 时间戳只到秒：flow 耗时以分钟计，毫秒噪音大于信息。 */
function shortTime(value: string | null): string {
  if (!value) return "—";
  return value.replace("T", " ").replace(/\.\d+/, "").slice(0, 19);
}

/** 英文标签 → i18n 键：orfsMetricRows 的 label 是英文常量，这里映射到翻译。 */
const PPA_LABEL_KEYS: Record<string, string> = {
  "Instance area": "ppa.instance_area",
  "Core area": "ppa.core_area",
  "Die area": "ppa.die_area",
  "Utilization": "ppa.utilization",
  "Std cells": "ppa.std_cells",
  "Instances (incl. filler)": "ppa.instances",
  "Sequential cells": "ppa.sequential",
  "Setup WS": "ppa.setup_ws",
  "Setup TNS": "ppa.setup_tns",
  "Hold WS": "ppa.hold_ws",
  "Hold TNS": "ppa.hold_tns",
  "fmax": "ppa.fmax",
  "Total power": "ppa.total_power",
  "Internal": "ppa.internal",
  "Switching": "ppa.switching",
  "Leakage": "ppa.leakage",
  "Route DRC violations": "ppa.route_drc",
  "Setup violations": "ppa.setup_violations",
  "Hold violations": "ppa.hold_violations",
  "Flow errors": "ppa.flow_errors",
  "Flow warnings": "ppa.flow_warnings",
};

const PPA_GROUP_KEYS: Record<string, string> = {
  area: "ppa.group.area",
  cells: "ppa.group.cells",
  timing: "ppa.group.timing",
  power: "ppa.group.power",
  checks: "ppa.group.checks",
};

/** isolation 值翻译：pending 显示等待中而非 —。 */
const ISOLATION_KEYS: Record<string, string> = {
  pending: "orfs.isolation.pending",
  docker: "orfs.isolation.docker",
  none: "orfs.isolation.none",
};

export function OrfsRunPanel({
  api, ide, designId, canManage = true, initialRunId, initialRevisionId, currentRevisionId, workspace,
}: {
  api: WorkspaceClient;
  ide: IdeDesignClient;
  designId: string;
  canManage?: boolean;
  initialRunId?: string | null;
  initialRevisionId?: string | null;
  currentRevisionId?: string | null;
  workspace?: {
    title?: string;
    openCopilot?: boolean;
    runSetup?: AsyncState<ImplementationRunSetup>;
    flows: (onSetup: () => void) => ReactNode;
  };
}) {
  const t = useT();
  const { lang } = useI18n();
  const tr = (en: string, zh: string) => lang === "zh" ? zh : en;
  const binding = workspace?.runSetup;
  const orfsSetup = binding?.data;
  const setupReady = !binding || (!binding.loading && !binding.error && orfsSetup?.form === "orfs"
    && orfsSetup.available && orfsSetup.version !== null);
  const controlsId = useId();
  const [openPanel, setOpenPanel] = useState<"flows" | "history" | "setup" | "report" | "artifacts" | "ai" | "experiments" | null>(new URLSearchParams(window.location.search).has("optimization") ? "experiments" : workspace?.openCopilot ? "ai" : null);
  const [region,setRegion]=useState<RegionContext|null>(null);
  const navigatorRef = useRef<LayoutNavigator>(null);
  const [changeRequest,requestChange]=useState(0);
  const [reviewRequest,requestReview]=useState(0);
  const [assistantVisited, setAssistantVisited] = useState(!!workspace?.openCopilot);
  const [revisions, setRevisions] = useState<IdeRevisionSummary[]>([]);
  const [revisionId, setRevisionId] = useState(initialRevisionId ?? "");
  const [rtlPath, setRtlPath] = useState("");
  const [sourceFiles, setSourceFiles] = useState<{ path: string; role: string }[]>([]);
  const [loadedRevisionId, setLoadedRevisionId] = useState("");
  const [top, setTop] = useState("");
  const [platform, setPlatform] = useState("sky130hd");
  const [clockPort, setClockPort] = useState("clk");
  const [clockPeriod, setClockPeriod] = useState("10");
  const [utilization, setUtilization] = useState("40");
  const [runs, setRuns] = useState<OrfsRunView[]>([]);
  const [selectedId, setSelectedId] = useState(initialRunId ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fullWorkspace = workspace !== undefined;
  const workbenchRef = useRef<HTMLElement>(null);
  const [nativeFullscreen, setNativeFullscreen] = useState(false);
  const [immersive, setImmersive] = useState(false);
  const fullscreen = nativeFullscreen || immersive;

  useEffect(() => {
    const sync = () => setNativeFullscreen(document.fullscreenElement === workbenchRef.current);
    document.addEventListener("fullscreenchange", sync);
    return () => document.removeEventListener("fullscreenchange", sync);
  }, []);

  useEffect(() => {
    if (!immersive) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented) setImmersive(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [immersive]);

  async function toggleFullscreen() {
    if (immersive) { setImmersive(false); return; }
    if (document.fullscreenElement === workbenchRef.current) {
      await document.exitFullscreen();
      return;
    }
    if (document.fullscreenEnabled && workbenchRef.current?.requestFullscreen) {
      try { await workbenchRef.current.requestFullscreen(); return; } catch { /* Use the in-app view. */ }
    }
    setImmersive(true);
  }

  // 历史列表：失败版本后端保留不覆盖，这里也照单全收，按提交时间倒序展示。
  useEffect(() => {
    if (initialRevisionId) setRevisionId(initialRevisionId);
  }, [initialRevisionId]);

  useEffect(() => {
    const controller = new AbortController();
    api.orfsRuns(20, controller.signal, designId)
      .then((items) => {
        if (controller.signal.aborted) return;
        setRuns((previous) => [...previous, ...items.filter((item) => !previous.some((run) => run.runId === item.runId))]);
        const candidates = currentRevisionId === undefined ? items : items.filter((item) => item.revisionId === currentRevisionId);
        const withLayout = fullWorkspace && candidates.find((item) =>
          item.report?.artifacts.some((artifact) => ["def", "gds"].includes(layoutFormat(artifact.name))));
        if (!initialRunId) setSelectedId((prev) => prev || (withLayout ? withLayout.runId : candidates[0]?.runId) || "");
      })
      .catch((err: unknown) => { if (!controller.signal.aborted) setError(describeError(err)); });
    return () => controller.abort();
  }, [api, designId, fullWorkspace, currentRevisionId, initialRunId]);

  useEffect(() => {
    const controller = new AbortController();
    ide.revisions(designId, { limit: 20 }, controller.signal)
      .then((page) => {
        const items = page.items;
        setRevisions(items);
        setRevisionId((prev) => prev || items[0]?.revision_id || "");
      })
      .catch((err: unknown) => { if (!controller.signal.aborted) setError(describeError(err)); });
    return () => controller.abort();
  }, [ide, designId]);

  // 选定 revision 后取该版本的源文件清单（文件正文在提交时才按 path 读取）。
  useEffect(() => {
    if (!revisionId) return;
    const controller = new AbortController();
    ide.revision(designId, revisionId, controller.signal)
      .then((view) => {
        if (controller.signal.aborted) return;
        const files = (view.source.files ?? []).filter((file) => file.role === "source");
        setSourceFiles(files.map((file) => ({ path: file.path, role: file.role })));
        setTop(view.source.top_module || "");
        const config = view.source.design_configuration?.synthesis;
        const target = config && typeof config === "object" && "clock_period_ns" in config ? config.clock_period_ns : null;
        setClockPeriod(typeof target === "number" && target > 0 ? String(target) : "10");
        const clocks = view.source.declared_ports?.filter(p => p.direction === "input" && /^(?:[apwr]?clk|clock)$/i.test(p.name));
        setClockPort(clocks && clocks.length > 1 ? "" : clocks?.[0]?.name ?? "clk");
        setRtlPath((prev) => {
          if (prev && files.some((file) => file.path === prev)) return prev;
          return files.find((file) => file.path === view.source.entry_file)?.path ?? files[0]?.path ?? "";
        });
        setLoadedRevisionId(revisionId);
      })
      .catch((err: unknown) => { if (!controller.signal.aborted) setError(describeError(err)); });
    return () => controller.abort();
  }, [ide, designId, revisionId]);

  const upsert = useCallback((run: OrfsRunView) => {
    setRuns((prev) => {
      const index = prev.findIndex((item) => item.runId === run.runId);
      if (index === -1) return [run, ...prev];
      const next = prev.slice();
      next[index] = run;
      return next;
    });
  }, []);

  useEffect(() => {
    if (!initialRunId) return;
    const controller = new AbortController();
    api.orfsRun(initialRunId, controller.signal)
      .then((run) => {
        if (run.designId !== designId) throw new Error("The selected run belongs to a different design.");
        upsert(run);
        setSelectedId(run.runId);
      })
      .catch((err: unknown) => { if (!controller.signal.aborted) setError(describeError(err)); });
    return () => controller.abort();
  }, [api, designId, initialRunId, upsert]);

  // 只在选中的运行仍处于 pending/running 时轮询。依赖用派生出的布尔量而不是 runs 数组：
  // 否则每次回写都重建定时器，会变成无间隔的死循环。
  const tracked = useMemo(
    () => runs.find((run) => run.runId === selectedId) ?? null,
    [runs, selectedId],
  );
  const polling = tracked !== null && isOrfsActive(tracked.status);

  useEffect(() => {
    if (!polling || !selectedId) return;
    const controller = new AbortController();
    let stopped = false;
    const tick = async () => {
      try {
        const run = await api.orfsRun(selectedId, controller.signal);
        if (stopped) return;
        upsert(run);
        setError(null);
      } catch (err: unknown) {
        // 轮询失败不清空已有视图：一次网络抖动不该把结论抹掉，但要说出来。
        if (!stopped && !controller.signal.aborted) setError(describeError(err));
      }
    };
    void tick();
    const timer = window.setInterval(tick, POLL_INTERVAL_MS);
    return () => { stopped = true; controller.abort(); window.clearInterval(timer); };
  }, [api, upsert, selectedId, polling]);

  const selected = tracked;
  const baselineId=selected?.change?.baseline_run_id;
  const baseline=runs.find(r=>r.runId===baselineId);
  useEffect(()=>{
    if (!baselineId || baseline) return;
    const controller=new AbortController();
    api.orfsRun(baselineId,controller.signal).then(run=>{
      if(controller.signal.aborted)return;
      if(run.designId!==designId || run.runId!==baselineId) throw Error("ORFS baseline mismatch");
      upsert(run);
    }).catch(err=>{if(!controller.signal.aborted)setError(describeError(err))});
    return ()=>controller.abort();
  },[api,baselineId,baseline,upsert,designId]);
  useEffect(()=>{
    setRegion(null);requestChange(0);requestReview(0);
  },[selectedId,designId]);
  useEffect(()=>{
    if (selected?.change && (selected.status==="failed" ||
        (selected.status==="succeeded" && !selected.report?.artifacts.some(a=>a.name==="6_final.def"))))
      setOpenPanel("report");
  },[selected]);
  const rows = orfsMetricRows(selected?.report ?? null);
  const report = selected?.report ?? null;

  const period = Number(clockPeriod);
  const util = Number(utilization);
  const formReady = Boolean(revisionId && loadedRevisionId === revisionId && rtlPath && top.trim() && clockPort.trim())
    && Number.isFinite(period) && period > 0
    && Number.isInteger(util) && util >= 1 && util <= 95;
  // 禁用态必须看得出来：只给可用态主色，禁用态降透明度 + 禁用手型，否则看起来像可点。
  const submitEnabled = canManage && !busy && formReady && setupReady;

  async function submit() {
    if (!submitEnabled) return;
    setBusy(true);
    setError(null);
    try {
      const file = await ide.file(designId, rtlPath, revisionId);
      const text = file.body.text;
      if (!text.trim()) {
        // 空 RTL 到后端会 409，但界面上先说清楚是"这个文件没正文"，别让人以为是配额问题。
        throw new Error(t("impl.orfs.emptyRtl"));
      }
      const created = await api.submitOrfs({
        ...(orfsSetup?.version != null ? { flow_version: orfsSetup.version } : {}),
        design_id: designId,
        revision_id: revisionId,
        rtl_path: rtlPath,
        top: top.trim(),
        platform,
        clock_port: clockPort.trim(),
        clock_period_ns: period,
        core_utilization: util,
      });
      upsert(created);
      setSelectedId(created.runId);
      if (workspace) setOpenPanel("history");
    } catch (err: unknown) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  const heading = (
      <div className="physical-run-setup-heading">
        <div>
          <h3>{t("impl.orfs.title")}</h3>
          {orfsSetup ? <span className="physical-run-setup-source">
            {orfsSetup.source === "project" ? tr("Project default", "项目默认") : tr("Manual setup", "手动配置")}
            {` · v${orfsSetup.version}`}
          </span> : null}
        </div>
        <span className="physical-run-signoff">
          signoff: false
        </span>
      </div>
  );

  const setup = (
      <div className={workspace ? "physical-run-fields" : "row wrap"} style={{ gap: "12px", alignItems: "flex-end" }}>
        <label className="stack" style={{ gap: "4px", fontSize: "0.8125rem" }}>
          <span className="muted">{t("impl.orfs.revision")}</span>
          <select value={revisionId} onChange={(event) => setRevisionId(event.target.value)}>
            {revisions.length === 0 ? <option value="">{t("impl.orfs.noRevisions")}</option> : null}
            {revisions.map((rev) => (
              <option key={rev.revision_id} value={rev.revision_id}>
                {`r${rev.seq} · ${rev.top_module} · ${rev.message || rev.snapshot_hash.slice(0, 12)}`}
              </option>
            ))}
          </select>
        </label>
        <label className="stack" style={{ gap: "4px", fontSize: "0.8125rem" }}>
          <span className="muted">{t("impl.orfs.rtlFile")}</span>
          <select value={rtlPath} onChange={(event) => setRtlPath(event.target.value)}>
            {sourceFiles.length === 0 ? <option value="">{t("impl.orfs.noFiles")}</option> : null}
            {sourceFiles.map((file) => <option key={file.path} value={file.path}>{file.path}</option>)}
          </select>
        </label>
        <label className="stack" style={{ gap: "4px", fontSize: "0.8125rem" }}>
          <span className="muted">{t("impl.orfs.top")}</span>
          <input value={top} onChange={(event) => setTop(event.target.value)} style={{ width: "120px" }} />
        </label>
        <label className="stack" style={{ gap: "4px", fontSize: "0.8125rem" }}>
          <span className="muted">{t("impl.orfs.platform")}</span>
          <input value={platform} onChange={(event) => setPlatform(event.target.value)} style={{ width: "110px" }} />
        </label>
        <label className="stack" style={{ gap: "4px", fontSize: "0.8125rem" }}>
          <span className="muted">{t("impl.orfs.clockPort")}</span>
          <input value={clockPort} onChange={(event) => setClockPort(event.target.value)} style={{ width: "80px" }} />
        </label>
        <label className="stack" style={{ gap: "4px", fontSize: "0.8125rem" }}>
          <span className="muted">{t("impl.orfs.clockPeriod")}</span>
          <input value={clockPeriod} onChange={(event) => setClockPeriod(event.target.value)}
            inputMode="decimal" style={{ width: "80px" }} />
        </label>
        <label className="stack" style={{ gap: "4px", fontSize: "0.8125rem" }}>
          <span className="muted">{t("impl.orfs.utilization")}</span>
          <input value={utilization} onChange={(event) => setUtilization(event.target.value)}
            inputMode="numeric" style={{ width: "70px" }} />
        </label>
        <button type="button" className={`button${submitEnabled ? " button-primary" : ""}`} onClick={submit}
          disabled={!submitEnabled}
          style={submitEnabled ? undefined : { opacity: 0.55, cursor: "not-allowed" }}>
          {busy ? t("impl.orfs.submitting") : t("impl.orfs.submit")}
        </button>
      </div>
  );

  const permission = !canManage ? <p className="muted">{t("impl.orfs.readonly")}</p> : null;
  const runError = error ? <p role="alert" className="inline-error physical-run-error">{error}</p> : null;
  const history = (
        <div>
          <h4 style={{ margin: "0 0 8px", fontSize: "0.9375rem" }}>{t("impl.orfs.history")}</h4>
          {runs.length === 0 ? (
            <p className="muted" style={{ fontSize: "0.8125rem" }}>{t("impl.orfs.noRuns")}</p>
          ) : (
            <ul className="plain-list stack" style={{ gap: "6px" }}>
              {runs.map((run) => (
                <li key={run.runId}>
                  <button type="button" aria-pressed={run.runId === selectedId} onClick={() => setSelectedId(run.runId)}
                    style={{
                      width: "100%", textAlign: "left", padding: "6px 8px", borderRadius: "6px",
                      // 选中态用主题令牌（深浅主题都可读）：全局 button 规则把字色设成 --text-muted，
                      // 在选中背景上几乎看不见，所以这里显式用 --text。
                      background: run.runId === selectedId ? "var(--surface-alt)" : "transparent",
                      color: "var(--text)",
                      border: "1px solid var(--border)",
                    }}>
                    <span style={{
                      display: "inline-block", padding: "1px 6px", borderRadius: "3px",
                      background: STATUS_TONES[run.status] ?? "#6b7280", color: "white",
                      fontSize: "0.6875rem", marginRight: "6px",
                    }}>
                      {run.status}
                    </span>
                    <span style={{ fontSize: "0.8125rem" }}>{run.topModule}</span>
                    <div className="muted" style={{ fontSize: "0.6875rem" }}>
                      {shortTime(run.createdAt)} · {run.runId.slice(0, 8)}
                    </div>
                  </button>
                  {run.runId === selectedId && run.configuration ? <dl className="physical-run-history-config">
                    <dt>{tr("Flow", "流程")}</dt>
                    <dd>ORFS{run.configuration.flowVersion === null ? "" : ` · v${run.configuration.flowVersion}`}</dd>
                    <dt>{t("impl.orfs.revision")}</dt><dd title={run.revisionId}>{run.revisionId.slice(0, 8)}</dd>
                    <dt>{t("impl.orfs.rtlFile")}</dt><dd>{run.configuration.rtlPath ?? "—"}</dd>
                    <dt>{t("impl.orfs.platform")}</dt><dd>{run.platform}</dd>
                    <dt>{t("impl.orfs.clockPort")}</dt><dd>{run.configuration.clockPort ?? "—"}</dd>
                    <dt>{t("impl.orfs.clockPeriod")}</dt><dd>{run.configuration.clockPeriodNs ?? "—"}</dd>
                    <dt>{t("impl.orfs.utilization")}</dt><dd>{run.configuration.coreUtilization ?? "—"}</dd>
                    <dt>{tr("Execution isolation", "执行隔离")}</dt><dd>{run.report?.isolation ?? "—"}</dd>
                  </dl> : null}
                </li>
              ))}
            </ul>
          )}
        </div>
  );

  const results = (
        <div className="stack" style={{ gap: "10px" }}>
          {!selected ? (
            <p className="muted" style={{ margin: 0 }}>{t("impl.orfs.pickRun")}</p>
          ) : (
            <>
              <div style={{ display: "flex", gap: "12px", flexWrap: "wrap", fontSize: "0.8125rem" }}>
                <span>{t("impl.orfs.status")}: <strong>{selected.status}</strong></span>
                <span>{t("impl.orfs.platform")}: {selected.platform}</span>
                <span>isolation: {(() => { const iso = report?.isolation; if (!iso) return "—"; const key = ISOLATION_KEYS[iso]; return key ? t(key) : iso; })()}</span>
                <span>{shortTime(selected.startedAt)} → {shortTime(selected.finishedAt)}</span>
              </div>
              {selected.change && <ChangeComparison run={selected} base={baseline}/>}
              {selected.reason ? (
                <p className="inline-error" style={{ margin: 0, fontSize: "0.8125rem" }}>{selected.reason}</p>
              ) : null}
              {!report ? (
                <p className="muted" style={{ margin: 0, fontSize: "0.875rem" }}>
                  {isOrfsActive(selected.status) ? t("impl.orfs.waiting") : t("impl.orfs.noReport")}
                </p>
              ) : (
                <>
                  {ORFS_METRIC_GROUPS.map((group) => {
                    const items = rows.filter((row) => row.group === group.id as OrfsMetricGroup);
                    if (items.length === 0) return null;
                    return (
                      <div key={group.id}>
                        <h5 style={{ margin: "0 0 4px", fontSize: "0.8125rem" }}>{(() => { const key = PPA_GROUP_KEYS[group.id]; return key ? t(key) : group.label; })()}</h5>
                        <table style={{ width: "100%", fontSize: "0.8125rem", borderCollapse: "collapse" }}>
                          <tbody>
                            {items.map((row) => (
                              <tr key={row.label}>
                                <td className="muted" style={{ padding: "2px 8px 2px 0" }}>{(() => { const key = PPA_LABEL_KEYS[row.label]; return key ? t(key) : row.label; })()}</td>
                                <td style={{ padding: "2px 0", fontFamily: "ui-monospace, monospace" }}>{row.value}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    );
                  })}
                  <div style={{
                    border: "1px dashed var(--border)", borderRadius: "6px",
                    padding: "8px 10px", fontSize: "0.75rem",
                  }}>
                    <div className="muted" style={{ marginBottom: "4px", fontWeight: 600 }}>{t("impl.orfs.scope")}</div>
                    <ul className="plain-list" style={{ margin: 0, paddingLeft: "16px" }}>
                      <li>{t("impl.orfs.caveatSignoff")}</li>
                      <li>{t("impl.orfs.caveatSim")}</li>
                      <li>{`${t("impl.orfs.caveatTiming")}: ${report.timingScope}`}</li>
                      <li>{`${t("impl.orfs.caveatDrc")}: ${report.drcScope}`}</li>
                      <li>{`${t("impl.orfs.artifacts")}: ${report.artifactCount}`}</li>
                    </ul>
                  </div>
                </>
              )}
            </>
          )}
        </div>
  );

  const artifacts = report?.artifacts ?? null;
  const pending = selected !== null && isOrfsActive(selected.status);
  if (workspace) {
    const setupLabel = t("physical.workbench.setup");
    const reportLabel = t("physical.workbench.report");
    const flowsLabel = t("physical.workbench.flows");
    const historyLabel = t("impl.orfs.history");
    const artifactsLabel = t("impl.orfs.artifacts");

    function panelButton(panel: NonNullable<typeof openPanel>, label: string) {
      const rail = panel === "setup" || panel === "flows" || panel === "history" || panel === "ai" || panel === "experiments";
      return <button type="button" className="button small"
        title={label} aria-label={label}
        aria-expanded={openPanel === panel}
        aria-controls={`${controlsId}-${panel}`}
        onClick={() => {
          if (panel === "ai") setAssistantVisited(true);
          setOpenPanel((current) => current === panel ? null : panel);
        }}>
        {rail ? <PhysicalToolIcon tool={panel} /> : label}
      </button>;
    }

    return (
      <section ref={workbenchRef} className={`physical-workbench${fullscreen ? " is-fullscreen" : ""}${immersive ? " is-immersive" : ""}`}
        aria-label={t("physical.workbench.title")}
        onKeyDown={(event) => {
          if (event.key === "Escape" && openPanel) { event.preventDefault(); event.stopPropagation(); setOpenPanel(null); }
        }}>
        {fullscreen ? <header className="physical-workbench-toolbar">
          <h2>{workspace.title || t("physical.workbench.title")}</h2>
          <span className="muted">{t("physical.workbench.title")}</span>
        </header> : null}
        <div className="physical-workbench-body">
          <div className="physical-workbench-rail" role="group" aria-label={flowsLabel}>
            <button type="button" className="button small" aria-pressed={fullscreen}
              title={t(fullscreen ? "physical.fullscreen.exit" : "physical.fullscreen.enter")}
              aria-label={t(fullscreen ? "physical.fullscreen.exit" : "physical.fullscreen.enter")}
              onClick={() => void toggleFullscreen()}>
              <PhysicalToolIcon tool={fullscreen ? "exitFullscreen" : "fullscreen"} />
            </button>
            {panelButton("setup", setupLabel)}
            {panelButton("flows", flowsLabel)}
            {panelButton("history", historyLabel)}
            {panelButton("experiments", t("physical.experiment.title"))}
            {panelButton("ai", t("physical.risk.title"))}
          </div>
          <PhysicalLayoutExplorer key={selected?.runId ?? ""} workspace runs={runs} api={api} onRegion={setRegion} navigatorRef={navigatorRef}
            onAskExplain={()=>{requestReview(n=>n+1);setAssistantVisited(true);setOpenPanel("ai")}}
            onAskChange={()=>{requestChange(n=>n+1);setAssistantVisited(true);setOpenPanel("ai")}}
            runId={selected?.runId ?? ""} artifacts={artifacts} />
          <section id={`${controlsId}-flows`} className="physical-workbench-drawer is-left is-flows"
            aria-label={flowsLabel} hidden={openPanel !== "flows"}>
            {openPanel === "flows" ? workspace.flows(() => setOpenPanel("setup")) : null}
          </section>
          <section id={`${controlsId}-history`} className="physical-workbench-drawer is-left"
            aria-label={historyLabel} hidden={openPanel !== "history"}>{openPanel === "history" ? history : null}</section>
          <section id={`${controlsId}-experiments`} className="physical-workbench-drawer is-left orfs-experiment-drawer"
            aria-label={t("physical.experiment.title")} hidden={openPanel !== "experiments"}>
            {openPanel === "experiments" ? <PhysicalOptimizationWorkspace key={designId} api={api} designId={designId} region={region}
              selected={selected} canManage={canManage} onClose={() => setOpenPanel(null)}
              onOpenRun={(run) => {
                upsert(run);
                setSelectedId(run.runId);
                setOpenPanel(run.status === "failed" ? "report" : null);
              }} /> : null}
          </section>
          <section id={`${controlsId}-setup`} className="physical-workbench-drawer is-left is-setup"
            aria-label={setupLabel} hidden={openPanel !== "setup"}>
            {setupReady ? <>{heading}{setup}{permission}</> : binding?.loading
              ? <p role="status">{tr("Loading run setup…", "正在读取运行配置…")}</p>
              : <div>
                <p role="alert">{binding?.error ? describeError(binding.error)
                  : tr("Implementation flow is unavailable in this workspace.", "当前工作区无法运行该实现流程。")}</p>
                <button type="button" className="button small" onClick={binding?.refresh}>{tr("Retry", "重试")}</button>
              </div>}
          </section>
          <AssistantDrawer id={`${controlsId}-ai`} open={openPanel === "ai"} title={t("physical.risk.title")}
            onClose={() => setOpenPanel(null)}>
            {assistantVisited ? <PhysicalRiskPanel key={`${designId}:${selectedId}`} api={api} designId={designId}
              runId={selectedId} runStatus={selected?.status} region={region} changeRequest={changeRequest}
              runPicker={openPanel === "ai" ? history : null}
              reviewRequest={reviewRequest} top={selected?.topModule}
              locate={scope=>navigatorRef.current?.locate(scope) ?? false}
              canManage={canManage} onSubmitted={run=>{
                upsert(run);setSelectedId(run.runId);setOpenPanel(null);
              }} /> : null}
          </AssistantDrawer>
          <section id={`${controlsId}-report`} className="physical-workbench-drawer is-bottom"
            aria-label={reportLabel} hidden={openPanel !== "report"}>{results}</section>
          <section id={`${controlsId}-artifacts`} className="physical-workbench-drawer is-bottom"
            aria-label={artifactsLabel} hidden={openPanel !== "artifacts"}>
            {openPanel === "artifacts" ? <PhysicalDesignView api={api} runId={selected?.runId ?? ""}
              artifacts={artifacts} pending={pending} artifactsOnly /> : null}
          </section>
        </div>
        {runError}
        <footer className="physical-workbench-status">
          {panelButton("report", reportLabel)}
          {panelButton("artifacts", artifactsLabel)}
          <span className="muted physical-signoff">ORFS · signoff: false</span>
          <span role="status">{selected
            ? `${selected.topModule} · ${selected.platform} · ${selected.status} · ${selected.runId.slice(0, 8)}`
            : t("impl.orfs.pickRun")}</span>
        </footer>
      </section>
    );
  }

  return (
    <div className="panel stack" style={{ gap: "12px" }}>
      {heading}
      {setup}
      {permission}
      {runError}
      <div className="orfs-run-summary">
        {history}
        {results}
      </div>
      {selected ? <div data-testid="orfs-physical">
        <PhysicalDesignView api={api} runId={selected.runId} artifacts={artifacts} pending={pending} />
      </div> : null}
    </div>
  );
}
