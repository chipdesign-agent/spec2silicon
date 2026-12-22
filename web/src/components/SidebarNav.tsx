/**
 * 产品侧边导航：按 EDA 工作台分区，而不是按后端表结构分区。
 *
 * 边界（与前端信息架构一致）：
 * - 侧栏放 **空间级** 入口 + 用户最常直接跳的 **设计级** 入口（画布、物理设计、验证任务）；
 * - 设计级入口必须拼 designId：只有「最近打开的设计」属于当前空间时才深链到画布，
 *   否则指向设计列表并标一句「先挑一个设计」。凭空的 designId 会稳定 404，
 *   而 `DesignShell` 在 404 时会把这条记忆抹掉，下一次进来就自动变成列表入口。
 * - 完整的设计级分区（概览、文件、版本、运行、报告、实现）仍在 DesignShell 的分区条里，
 *   侧栏只补三条高频入口，不做第二套全量导航。
 *
 * 诚实口径：
 * - 只使用会话中已授权的空间构造路径，不猜测未授权的工作区；
 * - 图标只辅助识别，标签默认可见（折叠成图标栏时靠 title + aria-label 保住可读性）。
 *
 * 工作区那一块已经整块移出：它过去只是把 `tenant/project/workspace` 三元组印出来，
 * 既不能点也不能切，现在由顶栏第二行的 `WorkspaceSwitcher` 承担。
 */
import { useState } from "react";
import { Link, useLocation, useMatch } from "react-router-dom";

import { useProductSession } from "./ProductSessionContext";
import { AccountMenu } from "./TopBar";
import { useT } from "../i18n/I18nContext";
import { designPageHref, type DesignPageId } from "./design/DesignShell";
import { readRecentDesign, scopeFromPath, workspaceHref } from "../lib/workspaceLink";

const COLLAPSE_KEY = "cda.sidebar.collapsed.v1";

/** 读不到、或被隐私模式挡住时按「展开」处理；折叠只是偏好，不是功能开关。 */
function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
}

function writeCollapsed(value: boolean): void {
  try {
    window.localStorage.setItem(COLLAPSE_KEY, value ? "1" : "0");
  } catch {
    // 存不下就只在本次会话生效。
  }
}

function Icon({ d, viewBox = "0 0 24 24" }: { d: string; viewBox?: string }) {
  return (
    <svg className="sidebar-icon" viewBox={viewBox} width="18" height="18" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={d} />
    </svg>
  );
}

const ICONS = {
  projects: "M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-4 0a1 1 0 01-1-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 01-1 1",
  designs: "M4 5a1 1 0 011-1h4l2 2h6a1 1 0 011 1v10a1 1 0 01-1 1H5a1 1 0 01-1-1V5z",
  canvas: "M4 4h7v7H4V4zm9 0h7v4h-7V4zM4 13h7v7H4v-7zm12-9h4v4h-4V4zm-3 9h7v7h-7v-7z",
  physical: "M9 3v2m6-2v2M9 19v2m6-2v2M3 9h2m14 0h2M3 15h2m14 0h2M9 9h6v6H9V9z",
  runs: "M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z M21 12a9 9 0 11-18 0 9 9 0 0118 0z",
  reports: "M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z",
  tasks: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4",
  profiles: "M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.066 2.573c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.573 1.066c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z M15 12a3 3 0 11-6 0 3 3 0 016 0z",
  providers: "M5 12h14M5 12a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v4a2 2 0 01-2 2M5 12a2 2 0 00-2 2v4a2 2 0 002 2h14a2 2 0 002-2v-4a2 2 0 00-2-2",
  identity: "M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z",
  access: "M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z",
  model: "M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z",
  collapse: "M15 4l-8 8 8 8M19 4v16",
} as const;

export function SidebarNav({ compact = false }: { compact?: boolean }) {
  const { scope: sessionScope, workbench } = useProductSession();
  const t = useT();
  const location = useLocation();
  const scope = scopeFromPath(location.pathname) ?? sessionScope;
  const designMatch = useMatch("/workspaces/:tenant/:project/:workspace/designs/:designId/*");
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const root = scope ? workspaceHref(scope) : "/projects";
  const scoped = (path: string) => (scope ? `${root}/${path}` : "/projects");

  // 设计级入口只有在「最近打开的设计属于当前空间」时才深链，否则老实指向设计列表。
  const recent = readRecentDesign(scope);
  const designId = designMatch?.params.designId ?? recent?.designId;
  const designHref = (page: DesignPageId) => designId
    ? designPageHref(root, designId, page)
    : scope ? `${root}/designs?open=${page}` : "/projects";
  const open = new URLSearchParams(location.search).get("open");
  const selectingDesign = open === "canvas" || open === "implementation";
  const designActive = (page: DesignPageId) => designId
    ? isCurrent(designHref(page))
    : !!scope && isCurrent(scoped("designs")) && open === page;
  const isCurrent = (to: string, enabled = true, exact = true) => {
    if (!enabled) return false;
    const currentPath = location.pathname.replace(/\/+$/, "") || "/";
    const targetPath = to.replace(/\/+$/, "") || "/";
    return currentPath === targetPath || (!exact && currentPath.startsWith(`${targetPath}/`));
  };
  const activeClass = (to: string, enabled = true, exact = true) => isCurrent(to, enabled, exact) ? "active" : undefined;
  const currentPage = (to: string, enabled = true, exact = true) => isCurrent(to, enabled, exact) ? "page" as const : undefined;

  function toggleCollapsed() {
    setCollapsed((value) => {
      writeCollapsed(!value);
      return !value;
    });
  }

  return (
    <aside className={collapsed || compact ? "sidebar sidebar-collapsed" : "sidebar"} aria-label="Main navigation">
      {compact ? null : <div className="sidebar-head">
        <button type="button" className="sidebar-collapse" onClick={toggleCollapsed}
          aria-expanded={!collapsed}
          aria-label={collapsed ? t("nav.expand") : t("nav.collapse")}
          title={collapsed ? t("nav.expand") : t("nav.collapse")}>
          <Icon d={ICONS.collapse} />
          <span className="sidebar-collapse-text">{collapsed ? t("nav.expand") : t("nav.collapse")}</span>
        </button>
      </div>}
      <nav className="sidebar-nav">
        <div className="sidebar-group">
          <p className="sidebar-title">{t("nav.group.design")}</p>
          <ul>
            <li><Link to="/projects" title={t("nav.projects")} className={activeClass("/projects")} aria-current={currentPage("/projects")}><Icon d={ICONS.projects} /><span>{t("nav.projects")}</span></Link></li>
            <li><Link to={scoped("designs")} title={t("nav.designs")} className={activeClass(scoped("designs"), scope !== null && !selectingDesign)} aria-current={currentPage(scoped("designs"), scope !== null && !selectingDesign)}><Icon d={ICONS.designs} /><span>{t("nav.designs")}</span></Link></li>
            {(["canvas", "implementation"] as const).map((page) => {
              const canvas = page === "canvas";
              const label = t(canvas ? "nav.canvas" : "nav.physical");
              const active = designActive(page);
              return <li key={page}><Link to={designHref(page)} title={label} className={active ? "active" : undefined} aria-current={active ? "page" : undefined}>
                <Icon d={canvas ? ICONS.canvas : ICONS.physical} /><span>{label}</span>
              </Link></li>;
            })}
          </ul>
        </div>
        <div className="sidebar-group">
          <p className="sidebar-title">{t("nav.group.execution")}</p>
          <ul>
            <li><Link to={scoped("runs")} title={t("nav.runs")} className={activeClass(scoped("runs"), scope !== null)} aria-current={currentPage(scoped("runs"), scope !== null)}><Icon d={ICONS.runs} /><span>{t("nav.runs")}</span></Link></li>
            <li><Link to={scoped("reports")} title={t("nav.evidence")} className={activeClass(scoped("reports"), scope !== null)} aria-current={currentPage(scoped("reports"), scope !== null)}><Icon d={ICONS.reports} /><span>{t("nav.evidence")}</span></Link></li>
            <li><Link to={scoped("tasks")} title={t("nav.tasks")} className={activeClass(scoped("tasks"), scope !== null)} aria-current={currentPage(scoped("tasks"), scope !== null, false)}><Icon d={ICONS.tasks} /><span>{t("nav.tasks")}</span></Link></li>
          </ul>
        </div>
      </nav>
      <div className="sidebar-foot">
        <Link to="/settings" className={`sidebar-settings${isCurrent("/settings", true, false) ? " active" : ""}`}
          title={t("nav.settings")} aria-label={t("nav.settings")}
          aria-current={currentPage("/settings", true, false)}>
          <Icon d={ICONS.profiles} /><span className="sidebar-settings-label">{t("nav.settings")}</span>
          {workbench?.hasActivity ? <span className="settings-activity-dot" aria-label={t("tasks.unread")} /> : null}
        </Link>
        <AccountMenu />
      </div>
    </aside>
  );
}
