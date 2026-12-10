/**
 * ORFS 后端运行面板：把已提交设计的某个 revision 送进 ORFS 跑完整 6 阶段 flow。
 *
 * 三条硬约束体现在界面上：
 * 1. 提交是 202 语义——点完只得到 pending/running，PPA 必须轮询到终态才出现；
 * 2. 所有数字来自后端 `report`（即 ORFS 生成的 `6_report.json`），缺键显示「—」，绝不补 0；
 * 3. 结果永远是演示级：`signoff: false` 与单 corner / 仅详细布线器 DRC 口径常驻展示。
 */
import { useCallback, useEffect, useMemo, useState } from "react";

import { ApiError } from "../../api/shared";
import {
  ORFS_METRIC_GROUPS,
  isOrfsActive,
  orfsMetricRows,
  type OrfsMetricGroup,
  type OrfsRunView,
} from "../../api/orfs";
import type { IdeDesignClient, IdeRevisionSummary } from "../../api/ideDesigns";
import type { WorkspaceClient } from "../../api/workspace";
import { useT } from "../../i18n/I18nContext";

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
  api, ide, designId, canManage = true,
}: {
  api: WorkspaceClient;
  ide: IdeDesignClient;
  designId: string;
  canManage?: boolean;
}) {
  const t = useT();
  const [revisions, setRevisions] = useState<IdeRevisionSummary[]>([]);
  const [revisionId, setRevisionId] = useState("");
  const [rtlPath, setRtlPath] = useState("");
  const [sourceFiles, setSourceFiles] = useState<{ path: string; role: string }[]>([]);
  const [top, setTop] = useState("");
  const [platform, setPlatform] = useState("sky130hd");
  const [clockPort, setClockPort] = useState("clk");
  const [clockPeriod, setClockPeriod] = useState("10");
  const [utilization, setUtilization] = useState("40");
  const [runs, setRuns] = useState<OrfsRunView[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 历史列表：失败版本后端保留不覆盖，这里也照单全收，按提交时间倒序展示。
  useEffect(() => {
    const controller = new AbortController();
    api.orfsRuns(20, controller.signal)
      .then((items) => {
        setRuns(items);
        setSelectedId((prev) => prev || items[0]?.runId || "");
      })
      .catch((err: unknown) => { if (!controller.signal.aborted) setError(describeError(err)); });
    return () => controller.abort();
  }, [api]);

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
        const files = (view.source.files ?? []).filter((file) => file.role === "source");
        setSourceFiles(files.map((file) => ({ path: file.path, role: file.role })));
        setTop(view.source.top_module || "");
        setRtlPath((prev) => {
          if (prev && files.some((file) => file.path === prev)) return prev;
          return view.source.entry_file ?? files[0]?.path ?? "";
        });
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
  const rows = orfsMetricRows(selected?.report ?? null);
  const report = selected?.report ?? null;

  const period = Number(clockPeriod);
  const util = Number(utilization);
  const formReady = Boolean(revisionId && rtlPath && top.trim() && clockPort.trim())
    && Number.isFinite(period) && period > 0
    && Number.isInteger(util) && util >= 1 && util <= 95;
  // 禁用态必须看得出来：只给可用态主色，禁用态降透明度 + 禁用手型，否则看起来像可点。
  const submitEnabled = canManage && !busy && formReady;

  async function submit() {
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
        design_id: designId,
        revision_id: revisionId,
        top: top.trim(),
        rtl_source: text,
        platform,
        clock_port: clockPort.trim(),
        clock_period_ns: period,
        core_utilization: util,
      });
      upsert(created);
      setSelectedId(created.runId);
    } catch (err: unknown) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel stack" style={{ gap: "12px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start", gap: "12px" }}>
        <div>
          <h3 style={{ margin: "0 0 4px" }}>{t("impl.orfs.title")}</h3>
          <p className="muted" style={{ margin: 0, fontSize: "0.875rem" }}>{t("impl.orfs.subtitle")}</p>
        </div>
        <span style={{
          background: "#b45309", color: "white", padding: "2px 8px",
          borderRadius: "4px", fontSize: "0.75rem", fontWeight: 600,
        }}>
          signoff: false
        </span>
      </div>

      <div style={{ display: "flex", gap: "12px", flexWrap: "wrap", alignItems: "flex-end" }}>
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

      {!canManage ? <p className="muted" style={{ margin: 0, fontSize: "0.8125rem" }}>{t("impl.orfs.readonly")}</p> : null}
      {error ? <p role="alert" className="inline-error" style={{ margin: 0 }}>{error}</p> : null}

      <div style={{ display: "grid", gridTemplateColumns: "minmax(220px, 1fr) minmax(0, 2fr)", gap: "16px" }}>
        <div>
          <h4 style={{ margin: "0 0 8px", fontSize: "0.9375rem" }}>{t("impl.orfs.history")}</h4>
          {runs.length === 0 ? (
            <p className="muted" style={{ fontSize: "0.8125rem" }}>{t("impl.orfs.noRuns")}</p>
          ) : (
            <ul className="plain-list stack" style={{ gap: "6px" }}>
              {runs.map((run) => (
                <li key={run.runId}>
                  <button type="button" onClick={() => setSelectedId(run.runId)}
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
                </li>
              ))}
            </ul>
          )}
        </div>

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
      </div>
    </div>
  );
}
