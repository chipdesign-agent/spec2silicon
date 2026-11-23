/**
 * 侧边导航：按「工作区 / 目录 / 企业 / 设置」分组。
 *
 * v2 页面的作用域仍是「本 API 实例、全部运行」；项目、成员与权限只在 v3 生效，
 * 所以这里只放一个控制台入口，不在 v2 页面里摆无法生效的空间切换器。
 */
import { NavLink } from "react-router-dom";

import type { HealthView } from "../api/types";

interface SidebarNavProps {
  health: HealthView | null;
  /** 企业服务不可用时为 false：整组入口隐藏（不是禁用，也不留占位）。 */
  enterpriseAvailable?: boolean;
}

interface NavItem {
  to: string;
  label: string;
  end?: boolean;
  hint?: string;
}

interface NavGroup {
  title: string;
  items: NavItem[];
  /** 需要企业服务可用才显示；不可用时整组隐藏，不摆"未部署"占位入口。 */
  requiresEnterprise?: boolean;
}

const GROUPS: readonly NavGroup[] = [
  {
    title: "Workspace",
    items: [
      { to: "/", label: "Overview", end: true },
      { to: "/canvas", label: "Canvas", hint: "editable" },
      { to: "/runs", label: "Runs" },
      { to: "/runs/new", label: "New run" },
    ],
  },
  {
    title: "Catalog",
    items: [
      { to: "/designs", label: "Designs", hint: "registered" },
      { to: "/artifacts", label: "Artifacts", hint: "all runs" },
    ],
  },
  {
    title: "Enterprise",
    requiresEnterprise: true,
    items: [{ to: "/enterprise", label: "Console", hint: "optional" }],
  },
  {
    title: "Settings",
    items: [{ to: "/settings", label: "Connection" }],
  },
];

export function SidebarNav({ health, enterpriseAvailable = true }: SidebarNavProps) {
  // /v2/health 的 runs 计数用小写 key，与运行状态枚举的大小写不同。
  const active = (health?.runs["running"] ?? 0) + (health?.runs["pending"] ?? 0);
  const groups = enterpriseAvailable
    ? GROUPS
    : GROUPS.filter((group) => group.requiresEnterprise !== true);

  return (
    <aside className="sidebar">
      <nav className="sidebar-nav" aria-label="Main">
        {groups.map((group) => (
          <div key={group.title} className="sidebar-group">
            <p className="sidebar-title">{group.title}</p>
            <ul>
              {group.items.map((item) => (
                <li key={item.to}>
                  <NavLink to={item.to} end={item.end}>
                    <span>{item.label}</span>
                    {item.hint ? <span className="sidebar-hint">{item.hint}</span> : null}
                    {item.to === "/runs" && active > 0 ? (
                      <span className="sidebar-count" title="Runs queued or running">
                        {active}
                      </span>
                    ) : null}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        <p className="sidebar-title">Scope</p>
        <p className="muted">
          This API instance, all runs. v3 spaces, members and service tokens are managed in the
          enterprise console.
        </p>
      </div>
    </aside>
  );
}
