import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useI18n } from "../i18n/I18nContext";
import { auditTenants, projectRole, roleAtLeast } from "../lib/enterpriseRoles";
import { useProductSession } from "./ProductSessionContext";
import { ThemeControl } from "./ConsoleCommands";
import "../pages/AccessSettingsPage.css";

/** 统一分类只决定入口可见性，写权限仍由各页面与服务端验证。 */
function useSettingsGroups() {
  const { session } = useProductSession();
  const { lang } = useI18n();
  const tr = (en: string, zh: string) => lang === "zh" ? zh : en;
  const data = session.data;
  const tenants = data ? auditTenants(data.roles) : [];
  const historyAllowed = session.spaces.some(space => !!space.project && !!space.workspace &&
    roleAtLeast(projectRole(data?.roles ?? [], space.tenant, space.project), "project_admin") &&
    roleAtLeast(space.role, "developer"));
  return [
    { label: tr("Preferences", "偏好"), items: [
      ["", tr("General", "通用")], ["planning", tr("Planning & tasks", "规划与任务")],
    ] },
    { label: tr("Personal", "个人"), items: [
      ["model", tr("AI Models", "AI 模型")], ["account/security", tr("Security", "安全")],
      ["account/access", tr("My access", "我的访问权限")],
    ] },
    { label: tr("Tools", "工具"), items: [
      ["profiles", tr("Simulators", "仿真器")], ["providers", tr("EDA Tools", "EDA 工具")],
      ["identity", "Login / SSO"],
    ] },
    { label: tr("Workspace", "工作区"), items: [
      ["workspace/members", tr("Members", "成员")], ["workspace/tokens", tr("Service tokens", "服务令牌")],
    ] },
    { label: tr("Administration", "管理"), items: [
      ...(data?.instance_admin ? [["admin/users", tr("Users", "用户")]] : []),
      ...(data?.instance_admin || tenants.length ? [["admin/audit", tr("Audit log", "审计日志")]] : []),
      ...(historyAllowed ? [["admin/history", tr("History import", "历史导入")]] : []),
    ] },
  ];
}

export function SettingsTabs() {
  const groups = useSettingsGroups();
  const location = useLocation();
  const { workbench } = useProductSession();
  return <nav aria-label="Settings sections" className="settings-center-nav">
    {groups.filter(group => group.items.length).map(group => <section key={group.label}>
      <h2>{group.label}</h2>
      {group.items.map(([path, label]) => <NavLink key={path} end={path === ""}
        to={{ pathname: path ? `/settings/${path}` : "/settings", search: location.search, hash: location.hash }}>
        <span>{label}</span>
        {path === "planning" && workbench?.hasActivity ? <span className="settings-activity-dot" aria-label="Unread task updates" /> : null}
      </NavLink>)}
    </section>)}
  </nav>;
}

/** 所有设置共享一个框架；保留原 URL 与页面内部功能，不复制业务面板。 */
export function SettingsLayout() {
  const { lang, t } = useI18n();
  return <div className="settings-center">
    <aside className="settings-center-sidebar">
      <Link to="/projects" className="settings-center-back">← {lang === "zh" ? "返回项目" : "Back to projects"}</Link>
      <h1>{t("nav.settings")}</h1>
      <SettingsTabs />
    </aside>
    <div className="settings-center-surface"><Outlet /></div>
  </div>;
}

export function GeneralSettingsPage({ planning = false }: { planning?: boolean }) {
  const { lang, setLang, t } = useI18n();
  const { workbench } = useProductSession();
  const tr = (en: string, zh: string) => lang === "zh" ? zh : en;
  return <section className="settings-general">
    <header className="settings-heading"><div>
      <h1>{planning ? tr("Planning & tasks", "规划与任务") : tr("General", "通用")}</h1>
      <p>{planning ? tr("Plan work, launch workflows and follow task activity.", "规划工作、提交流程并追踪任务动态。") :
        tr("Make ChipDesign feel right for you.", "按你的偏好使用 ChipDesign。")}</p>
    </div></header>
    {!planning ? <>
      <div className="settings-preference-row">
        <div><h2>{tr("Appearance", "外观")}</h2><p>{tr("Choose a theme, or follow your system.", "选择主题，或跟随系统。")}</p></div>
        <ThemeControl />
      </div>
      <div className="settings-preference-row">
        <div><h2>{tr("Language", "语言")}</h2><p>{tr("Display language for the application.", "应用界面的显示语言。")}</p></div>
        <select aria-label={tr("Language", "语言")} value={lang} onChange={event => setLang(event.target.value === "zh" ? "zh" : "en")}>
          <option value="en">English</option><option value="zh">中文</option>
        </select>
      </div>
    </> : null}
    <div className="settings-preference-row settings-planning-row">
      <div><h2>{tr("Planning & task overview", "规划与任务总览")}</h2>
        <p>{tr("Open the existing task workspace for plans, runs, tools and verification evidence.", "打开现有任务工作台，查看规划、运行、工具与验证证据。")}</p></div>
      <button type="button" className="button" onClick={workbench?.toggle} disabled={!workbench}
        aria-label={workbench?.hasActivity ? `${t("workbench.title")} · ${t("tasks.unread")}` : t("workbench.title")}
        aria-expanded={workbench?.open ?? false} aria-controls="workbench-drawer">
        {t("workbench.title")}
        {workbench?.hasActivity ? <span className="settings-activity-dot" aria-label={t("tasks.unread")} /> : null}
      </button>
    </div>
  </section>;
}
