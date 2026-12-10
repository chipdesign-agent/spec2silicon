/**
 * 产品侧边导航：图标 + 标签，分组展示。
 *
 * 边界：
 * - 只使用会话中已授权的空间构造路径，不猜测未授权的工作区；
 * - 图标只辅助识别，标签始终可见，不靠图标单独传达含义；
 * - 当前路由高亮由 NavLink 的 active 类控制，不在此重复判断。
 */
import { NavLink } from "react-router-dom";

import { useProductSession } from "./ProductSessionContext";
import { useT } from "../i18n/I18nContext";
import { workspaceHref } from "../lib/workspaceLink";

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
  runs: "M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z M21 12a9 9 0 11-18 0 9 9 0 0118 0z",
  reports: "M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z",
  profiles: "M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.066 2.573c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.573 1.066c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.066-2.573c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z M15 12a3 3 0 11-6 0 3 3 0 016 0z",
  providers: "M5 12h14M5 12a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v4a2 2 0 01-2 2M5 12a2 2 0 00-2 2v4a2 2 0 002 2h14a2 2 0 002-2v-4a2 2 0 00-2-2",
  identity: "M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z",
  access: "M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z",
  model: "M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z",
} as const;

export function SidebarNav() {
  const { scope } = useProductSession();
  const t = useT();
  const root = scope ? workspaceHref(scope) : "/projects";
  const scoped = (path: string) => scope ? `${root}/${path}` : "/projects";

  return (
    <aside className="sidebar" aria-label="Main navigation">
      <nav className="sidebar-nav">
        <div className="sidebar-group">
          <p className="sidebar-title">{t("nav.design")}</p>
          <ul>
            <li><NavLink to="/projects" end><Icon d={ICONS.projects} />{t("nav.projects")}</NavLink></li>
            <li><NavLink to={scoped("designs")} end><Icon d={ICONS.designs} />{t("nav.designs")}</NavLink></li>
          </ul>
        </div>
        <div className="sidebar-group">
          <p className="sidebar-title">{t("nav.verification")}</p>
          <ul>
            <li><NavLink to={scoped("runs")} end><Icon d={ICONS.runs} />{t("nav.runs")}</NavLink></li>
            <li><NavLink to={scoped("reports")} end><Icon d={ICONS.reports} />{t("nav.reports")}</NavLink></li>
          </ul>
        </div>
        <div className="sidebar-group">
          <p className="sidebar-title">{t("nav.settings")}</p>
          <ul>
            <li><NavLink to="/settings/profiles"><Icon d={ICONS.profiles} />{t("nav.simulators")}</NavLink></li>
            <li><NavLink to="/settings/providers"><Icon d={ICONS.providers} />{t("nav.edaTools")}</NavLink></li>
            <li><NavLink to="/settings/identity"><Icon d={ICONS.identity} />{t("nav.loginSso")}</NavLink></li>
            <li><NavLink to="/settings/model"><Icon d={ICONS.model} />{t("nav.aiModels")}</NavLink></li>
            <li><NavLink to="/settings/access"><Icon d={ICONS.access} />{t("nav.accessControl")}</NavLink></li>
          </ul>
        </div>
      </nav>
      <div className="sidebar-foot">
        <p className="sidebar-title">{t("nav.workspace")}</p>
        <p className="sidebar-scope">
          {scope ? <><span className="sidebar-scope-tenant">{scope.tenant}</span> / {scope.project} / {scope.workspace}</> : t("nav.noWorkspace")}
        </p>
      </div>
    </aside>
  );
}
