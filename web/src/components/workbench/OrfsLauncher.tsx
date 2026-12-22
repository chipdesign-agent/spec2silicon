/**
 * ORFS 后端任务提交（物理设计工作台入口）。
 *
 * 与 unified run 的区别必须体现在界面上：ORFS 是 202 语义，提交完只有
 * pending/running，PPA 数字要等工具产出 `6_report.json`；所以这里只负责
 * 「把任务送进去」，进度与数字一律跳到实现页去看，不在抽屉里编。
 */
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import type { IdeDesignClient } from "../../api/ideDesigns";
import type { WorkspaceClient } from "../../api/workspace";
import { useT } from "../../i18n/I18nContext";
import { describeError } from "./describeError";

export interface OrfsLauncherProps {
  api: WorkspaceClient;
  ide: IdeDesignClient;
  designId: string;
  revisionId: string;
  topModule: string | null;
  root: string;
  onClose: () => void;
}

export function OrfsLauncher({ api, ide, designId, revisionId, topModule, root, onClose }: OrfsLauncherProps) {
  const t = useT();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [files, setFiles] = useState<string[]>([]);
  const [rtlPath, setRtlPath] = useState("");
  const [top, setTop] = useState(topModule ?? "");
  const [platform, setPlatform] = useState("sky130hd");
  const [clockPort, setClockPort] = useState("clk");
  const [clockPeriod, setClockPeriod] = useState("10");
  const [utilization, setUtilization] = useState("40");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setTop(topModule ?? ""), [topModule]);

  // 源文件清单只在展开时读一次：不展开就不该给后端压请求。
  useEffect(() => {
    if (!open || !revisionId) return;
    const controller = new AbortController();
    ide.revision(designId, revisionId, controller.signal)
      .then((view) => {
        const paths = (view.source.files ?? []).filter((file) => file.role === "source").map((file) => file.path);
        setFiles(paths);
        setRtlPath((prev) => prev && paths.includes(prev) ? prev : view.source.entry_file ?? paths[0] ?? "");
        setError(null);
      })
      .catch((cause: unknown) => { if (!controller.signal.aborted) setError(describeError(cause)); });
    return () => controller.abort();
  }, [open, ide, designId, revisionId]);

  const period = Number(clockPeriod);
  const util = Number(utilization);
  const ready = Boolean(rtlPath && top.trim() && clockPort.trim())
    && Number.isFinite(period) && period > 0
    && Number.isInteger(util) && util >= 1 && util <= 95;
  const hint = useMemo(() => {
    if (!files.length) return t("workbench.orfs.noFiles");
    if (!Number.isFinite(period) || period <= 0) return t("workbench.orfs.badPeriod");
    if (!Number.isInteger(util) || util < 1 || util > 95) return t("workbench.orfs.badUtil");
    return "";
  }, [files.length, period, util, t]);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const file = await ide.file(designId, rtlPath, revisionId);
      if (!file.body.text.trim()) throw new Error(t("workbench.orfs.emptyRtl"));
      const run = await api.submitOrfs({
        design_id: designId,
        revision_id: revisionId,
        top: top.trim(),
        rtl_path: rtlPath,
        platform,
        clock_port: clockPort.trim(),
        clock_period_ns: period,
        core_utilization: util,
      });
      onClose();
      navigate(`${root}/designs/${encodeURIComponent(designId)}/implementation?run=${encodeURIComponent(run.runId)}`);
    } catch (cause: unknown) {
      setError(describeError(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="workbench-orfs" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{t("workbench.orfs.title")}</summary>
      <p className="workbench-note">{t("workbench.orfs.subtitle")}</p>
      <div className="workbench-orfs-grid">
        <label>
          <span className="muted">{t("workbench.orfs.rtlFile")}</span>
          <select value={rtlPath} onChange={(event) => setRtlPath(event.target.value)}>
            {files.length === 0 ? <option value="">{t("workbench.orfs.noFiles")}</option> : null}
            {files.map((path) => <option key={path} value={path}>{path}</option>)}
          </select>
        </label>
        <label>
          <span className="muted">{t("impl.orfs.top")}</span>
          <input value={top} onChange={(event) => setTop(event.target.value)} />
        </label>
        <label>
          <span className="muted">{t("impl.orfs.platform")}</span>
          <input value={platform} onChange={(event) => setPlatform(event.target.value)} />
        </label>
        <label>
          <span className="muted">{t("impl.orfs.clockPort")}</span>
          <input value={clockPort} onChange={(event) => setClockPort(event.target.value)} />
        </label>
        <label>
          <span className="muted">{t("impl.orfs.clockPeriod")}</span>
          <input value={clockPeriod} inputMode="decimal" onChange={(event) => setClockPeriod(event.target.value)} />
        </label>
        <label>
          <span className="muted">{t("impl.orfs.utilization")}</span>
          <input value={utilization} inputMode="numeric" onChange={(event) => setUtilization(event.target.value)} />
        </label>
      </div>
      {hint ? <p className="workbench-note">{hint}</p> : null}
      {error ? <p className="inline-error" role="alert">{error}</p> : null}
      <button type="button" className="button" disabled={busy || !ready} onClick={() => void submit()}>
        {busy ? t("workbench.submitting") : t("workbench.orfs.submit")}
      </button>
    </details>
  );
}
