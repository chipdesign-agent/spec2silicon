/**
 * 任务提交工作区（左侧抽屉）。
 *
 * 交互形态：顶栏左上角一个按钮打开，像 Word 的文件选项卡那样在左侧展开一整块
 * 功能区，而不是把「跑什么」散落在各个页面的表单里。分区固定为
 * 前端验证 / 物理实现 / 证据查看，与设计画布、验证画布平级。
 *
 * 三条不得违反的口径：
 * 1. 可提交的流程只来自服务端 `workflow-profiles`：镜像没配、工具没装时目录本身
 *    就是空的，界面显示「没有可提交流程」，绝不摆几个假按钮占位；
 * 2. Run 绑定不可变 Revision：没有已提交版本就明确说明原因并禁用提交；
 * 3. 提交后一律跳到真实的 Run / 实现页面看进度与证据，抽屉不自己判读结论。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { ACTIVE_RUNS, type WorkflowProfile } from "../../api/workspace";
import { useProductSession } from "../ProductSessionContext";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { useAction } from "../../hooks/useAction";
import { useOperationKey } from "../../hooks/useOperationKey";
import { useT } from "../../i18n/I18nContext";
import { readRecentDesign, workspaceHref } from "../../lib/workspaceLink";
import {
  PURPOSE_LABEL_KEYS,
  classifyProfiles,
  profileKey,
  profilePurposes,
  submissionBlocker,
} from "../../lib/workbench";
import { OrfsLauncher } from "./OrfsLauncher";
import { ToolingPanel } from "./ToolingPanel";
import { describeError } from "./describeError";
import { TaskOverview } from "./TaskOverview";

export interface WorkbenchDrawerProps {
  open: boolean;
  onClose: () => void;
}

function SectionHeading({ id, children }: { id: string; children: string }) {
  return <h2 id={id} className="workbench-heading">{children}</h2>;
}

/** 单个可提交流程：列真实阶段、给真实提交入口，禁用原因写在按钮旁边。 */
function ProfileLauncher({
  profile, resources, disabled, busy, onSubmit,
}: {
  profile: WorkflowProfile;
  resources: string;
  disabled: boolean;
  busy: boolean;
  onSubmit: (profile: WorkflowProfile) => void;
}) {
  const t = useT();
  const purposes = profilePurposes(profile);
  const chain = profile.stages.map((stage) => stage.kind).join(" → ");
  return (
    <li className="workbench-item">
      <div className="workbench-item-head">
        <span className="workbench-item-title">{profileKey(profile)}</span>
        <button type="button" className="button" disabled={disabled || busy}
          onClick={() => onSubmit(profile)}>
          {busy ? t("workbench.submitting") : t("workbench.submit")}
        </button>
      </div>
      <ul className="workbench-chips" aria-label={t("workbench.purposes")}>
        {purposes.map((purpose) => <li key={purpose}>{t(PURPOSE_LABEL_KEYS[purpose])}</li>)}
      </ul>
      <p className="muted workbench-chain" title={chain}>{chain}</p>
      <p className="muted workbench-resources">{resources}</p>
    </li>
  );
}

export function WorkbenchDrawer({ open, onClose }: WorkbenchDrawerProps) {
  const { client, scope } = useProductSession();
  const navigate = useNavigate();
  const t = useT();
  const [designId, setDesignId] = useState("");
  const [revisionId, setRevisionId] = useState("");
  const [acceptClamp, setAcceptClamp] = useState(true);
  const [busyProfile, setBusyProfile] = useState("");
  const [view, setView] = useState<"tasks" | "launch">("tasks");
  const submitAction = useAction();
  const key = useOperationKey();
  const closeRef = useRef<HTMLButtonElement | null>(null);

  const api = useMemo(() => (scope ? client.workspace(scope) : null), [client, scope]);
  // ORFS 要按 revision 读 RTL 正文，只有 IDE 契约提供文件读取；复用同一会话传输层。
  const ide = useMemo(() => (scope ? client.ide(scope) : null), [client, scope]);
  const root = scope ? workspaceHref(scope) : "/projects";

  const designs = useAbortableLoad((signal) => (api ? api.designs(signal) : Promise.resolve(null)), [api]);
  const profiles = useAbortableLoad((signal) => (api ? api.profiles(signal) : Promise.resolve(null)), [api]);
  const revisions = useAbortableLoad(
    (signal) => (api && designId ? api.revisions(designId, null, signal) : Promise.resolve(null)),
    [api, designId],
  );
  const recentRuns = useAbortableLoad(
    (signal) => (api ? api.runs({ limit: 5 }, signal) : Promise.resolve(null)), [api],
  );

  // 默认落到最近打开的设计；没有记录就用列表第一项，避免用户进来先看见空选择。
  useEffect(() => {
    if (!open || !scope || !designs.data) return;
    const items = designs.data.items;
    if (items.some((item) => item.design_id === designId)) return;
    const recent = readRecentDesign(scope);
    const fallback = recent && items.some((item) => item.design_id === recent.designId)
      ? recent.designId : items[0]?.design_id ?? "";
    if (fallback) setDesignId(fallback);
  }, [open, scope, designs.data, designId]);

  useEffect(() => {
    if (!revisions.data) return;
    const items = revisions.data.items;
    if (items.some((item) => item.design_revision_id === revisionId)) return;
    setRevisionId(items[0]?.design_revision_id ?? "");
  }, [revisions.data, revisionId]);

  // Esc 关闭 + 打开时把焦点送进抽屉：它是模态式的工作区，键盘必须走得通。
  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const catalog = classifyProfiles(profiles.data?.items ?? []);
  const defaultResources = profiles.data?.default_resources;
  const resourcesText = defaultResources
    ? `${defaultResources.cpus} CPU · ${defaultResources.memory_mib} MiB · ${defaultResources.timeout_s}s`
    : t("workbench.resources.unknown");
  const designReady = !designs.loading && (designs.data?.items.length ?? 0) > 0;
  const blocker = submissionBlocker({
    designId, revisionId, loadingDesigns: designs.loading, loadingRevisions: revisions.loading,
  });
  const revisionTop = revisions.data?.items.find((item) => item.design_revision_id === revisionId)?.top_module ?? null;
  const loadError = designs.error || profiles.error || revisions.error;

  function submitRun(profile: WorkflowProfile) {
    if (!api || !defaultResources || blocker || !revisionTop) return;
    setBusyProfile(profileKey(profile));
    const body = {
      design_revision_id: revisionId,
      profile: profile.workflow_id,
      profile_version: profile.version,
      top_module: revisionTop,
      resources: defaultResources,
      accept_clamp: acceptClamp,
    };
    void submitAction.perform(
      () => api.submit(designId, body, key.get(JSON.stringify(body))),
      (result) => { key.clear(); setBusyProfile(""); onClose(); navigate(`${root}/runs/${result.run.run_id}`); },
      () => setBusyProfile(""),
    );
  }

  return (
    <div className="workbench-layer" role="region" aria-label={t("workbench.title")}
      onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <aside id="workbench-drawer" className="workbench-drawer" aria-labelledby="workbench-heading-title">
        <header className="workbench-head">
          <h2 id="workbench-heading-title">{t("workbench.title")}</h2>
          <button ref={closeRef} type="button" className="button workbench-close" onClick={onClose}
            aria-label={t("workbench.close")}>×</button>
        </header>
        {scope && api ? <nav className="task-overview-tabs" aria-label={t("tasks.title")}>
          <button type="button" aria-pressed={view === "tasks"} onClick={() => setView("tasks")}>{t("tasks.title")}</button>
          <button type="button" aria-pressed={view === "launch"} onClick={() => setView("launch")}>{t("tasks.newRun")}</button>
        </nav> : null}

        {!scope ? (
          <p className="workbench-note" role="status">{t("workbench.noWorkspace")}</p>
        ) : !api ? null : view === "tasks" ? <TaskOverview api={api} root={root} onClose={onClose} /> : (
          <>
            {loadError ? <p className="inline-error" role="alert">{describeError(loadError)}</p> : null}
            <div className="workbench-context">
              <label className="workbench-field">
                <span className="muted">{t("workbench.design")}</span>
                <select value={designId} onChange={(event) => { setDesignId(event.target.value); setRevisionId(""); }}>
                  {designs.loading ? <option value="">{t("common.loading")}</option> : null}
                  {!designs.loading && !designReady ? <option value="">{t("workbench.design.empty")}</option> : null}
                  {(designs.data?.items ?? []).map((item) => (
                    <option key={item.design_id} value={item.design_id}>{item.display_name}</option>
                  ))}
                </select>
              </label>
              <label className="workbench-field">
                <span className="muted">{t("workbench.revision")}</span>
                <select value={revisionId} onChange={(event) => setRevisionId(event.target.value)}>
                  {revisions.loading ? <option value="">{t("common.loading")}</option> : null}
                  {!revisions.loading && !revisionId ? <option value="">{t("workbench.revision.empty")}</option> : null}
                  {(revisions.data?.items ?? []).map((item) => (
                    <option key={item.design_revision_id} value={item.design_revision_id}>
                      {`r${item.seq} · ${item.top_module}`}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {blocker ? <p className="workbench-note" role="status">{t(blocker)}</p> : null}
            <label className="workbench-clamp">
              <input type="checkbox" checked={acceptClamp} onChange={(event) => setAcceptClamp(event.target.checked)} />
              {t("workbench.acceptClamp")}
            </label>

            <ToolingPanel />

            <SectionHeading id="workbench-verify-heading">{t("workbench.group.verify")}</SectionHeading>
            {profiles.loading ? <p className="workbench-note">{t("common.loading")}</p> : null}
            {!profiles.loading && catalog.verify.length === 0 ? (
              <p className="workbench-note" role="status">{t("workbench.profiles.empty")}</p>
            ) : null}
            <ul className="workbench-list">
              {catalog.verify.map((profile) => (
                <ProfileLauncher key={profileKey(profile)} profile={profile} resources={resourcesText}
                  busy={busyProfile === profileKey(profile)}
                  disabled={Boolean(blocker) || !defaultResources || submitAction.busy}
                  onSubmit={submitRun} />
              ))}
            </ul>

            <SectionHeading id="workbench-implement-heading">{t("workbench.group.implement")}</SectionHeading>
            <ul className="workbench-list">
              {catalog.implement.map((profile) => (
                <ProfileLauncher key={profileKey(profile)} profile={profile} resources={resourcesText}
                  busy={busyProfile === profileKey(profile)}
                  disabled={Boolean(blocker) || !defaultResources || submitAction.busy}
                  onSubmit={submitRun} />
              ))}
            </ul>
            {catalog.implement.length === 0 && !profiles.loading ? (
              <p className="workbench-note" role="status">{t("workbench.implement.empty")}</p>
            ) : null}
            {designId && revisionId && ide ? (
              <OrfsLauncher api={api} ide={ide} designId={designId} revisionId={revisionId}
                topModule={revisionTop} root={root} onClose={onClose} />
            ) : null}
            {catalog.unknownKinds.length > 0 ? (
              <p className="workbench-note">{`${t("workbench.unknownKinds")}: ${catalog.unknownKinds.join(", ")}`}</p>
            ) : null}
            {submitAction.error ? (
              <p className="inline-error" role="alert">{describeError(submitAction.error)}</p>
            ) : null}
            {recentRuns.data && recentRuns.data.items.length > 0 ? (
              <>
                <SectionHeading id="workbench-evidence-heading">{t("workbench.group.evidence")}</SectionHeading>
                <ul className="workbench-list workbench-runs">
                  {recentRuns.data.items.map((run) => (
                    <li key={run.run_id}>
                      <Link to={`${root}/runs/${run.run_id}`} onClick={onClose}>
                        {ACTIVE_RUNS.has(run.state) ? t("workbench.run.active") : t("workbench.run.done")} · {run.run_id}
                      </Link>
                    </li>
                  ))}
                </ul>
              </>
            ) : null}
            <footer className="workbench-links">
              <Link to={`${root}/runs`} onClick={onClose}>{t("nav.runs")}</Link>
              <Link to={`${root}/reports`} onClick={onClose}>{t("workbench.evidence")}</Link>
              {/* 画布是核心入口：抽屉里也必须能一键回到当前设计的设计画布与物理设计。 */}
              {designId ? <Link to={`${root}/designs/${designId}/canvas`} onClick={onClose}>
                {t("nav.canvas")}</Link> : null}
              {designId ? <Link to={`${root}/designs/${designId}/implementation`} onClick={onClose}>
                {t("workbench.physical")}</Link> : null}
            </footer>
          </>
        )}
      </aside>
    </div>
  );
}
