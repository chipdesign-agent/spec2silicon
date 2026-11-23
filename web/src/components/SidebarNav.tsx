/**
 * 侧边导航：按「工作区 / 目录 / 设置」分组，替代原先平铺在顶栏的四个链接。
 *
 * 当前服务端没有项目、成员与权限模型，因此这里只声明真实作用域
 * （本 API 实例、全部运行），不摆放无法生效的项目切换器。
 */
import { NavLink } from "react-router-dom";

import type { HealthView } from "../api/types";

interface SidebarNavProps {
  health: HealthView | null;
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
    title: "Settings",
    items: [{ to: "/settings", label: "Connection" }],
  },
];

export function SidebarNav({ health }: SidebarNavProps) {
  // /v2/health 的 runs 计数用小写 key，与运行状态枚举的大小写不同。
  const active = (health?.runs["running"] ?? 0) + (health?.runs["pending"] ?? 0);

  return (
    <aside className="sidebar">
      <nav className="sidebar-nav" aria-label="Main">
        {GROUPS.map((group) => (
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
          This API instance, all runs. Projects, members and permissions are not modelled by the
          service yet.
        </p>
      </div>
    </aside>
  );
}
