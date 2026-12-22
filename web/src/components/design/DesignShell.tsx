/**
 * Design 一级页面外壳：七个页面共用同一套面包屑、分区导航与设计上下文。
 *
 * 这里的导航是「链接」而不是 tablist：每个条目都是一个真实路由，切换即换页面，
 * 所以不用 aria-selected / 懒挂载面板那一套；键盘可达与焦点顺序由原生 <a> 保证。
 *
 * `designError` 为 404 时说明这个 designId 已经不存在（深链残留、设计被删、或换了一套
 * 后端数据）：此时分区链接全都是死链，必须整条隐藏并把用户送回设计列表，同时清掉
 * 「最近打开的设计」记忆，否则侧栏会一遍遍把人带到同一个 404。
 */
import { useEffect, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { ApiError } from "../../api/shared";
import { useT } from "../../i18n/I18nContext";
import { forgetDesign, scopeFromPath } from "../../lib/workspaceLink";
import "./DesignShell.css";

interface DesignPageEntry {
  id: string;
  labelKey: string;
  icon: string;
}

export const DESIGN_PAGES: readonly DesignPageEntry[] = [
  { id: "overview", labelKey: "design.overview", icon: "M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3" },
  { id: "canvas", labelKey: "design.blockDiagram", icon: "M4 5a1 1 0 011-1h4l2 2h6a1 1 0 011 1v10a1 1 0 01-1 1H5a1 1 0 01-1-1V5z" },
  { id: "files", labelKey: "design.files", icon: "M7 21h10a2 2 0 002-2V9.414a1 1 0 00-.293-.707l-5.414-5.414A1 1 0 0012.586 3H7a2 2 0 00-2 2v14a2 2 0 002 2z" },
  { id: "revisions", labelKey: "design.revisions", icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" },
  { id: "tasks", labelKey: "design.tasks", icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4" },
  { id: "runs", labelKey: "design.runs", icon: "M14.752 11.168l-3.197-2.132A1 1 0 0010 9.87v4.263a1 1 0 001.555.832l3.197-2.132a1 1 0 000-1.664z M21 12a9 9 0 11-18 0 9 9 0 0118 0z" },
  { id: "reports", labelKey: "design.reports", icon: "M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" },
  // 后端实现流（FPGA/ASIC + ORFS 触发）：路由是 designs/:designId/implementation。
  { id: "implementation", labelKey: "design.implementation", icon: "M9 3v2m6-2v2M9 19v2m6-2v2M3 9h2m14 0h2M3 15h2m14 0h2M9 9h6v6H9V9z" },
] as const;

export type DesignPageId = (typeof DESIGN_PAGES)[number]["id"];

export function designPageHref(root: string, designId: string, page: DesignPageId): string {
  return `${root}/designs/${encodeURIComponent(designId)}/${page}`;
}

function TabIcon({ d }: { d: string }) {
  return (
    <svg className="design-tab-icon" viewBox="0 0 24 24" width="16" height="16" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={d} />
    </svg>
  );
}

export function DesignShell({ root, designId, current, eyebrow, title, description, context, actions, designError, compact = false, tabContext, children }: {
  root: string;
  designId: string;
  current: DesignPageId;
  eyebrow: string;
  title: string;
  description?: string;
  /** 设计上下文摘要（design key、head revision、权限等），七个页面读到的应当一致。 */
  context?: ReactNode;
  actions?: ReactNode;
  /** 读取该设计本身的错误；仅 404 被视为「设计已不存在」。 */
  designError?: unknown;
  compact?: boolean;
  tabContext?: string;
  children: ReactNode;
}) {
  const t = useT();
  // 只有 404 才是「这个设计不在了」：500/503/401 时链接仍然有效，不能顺手抹掉用户记忆。
  const designMissing = designError instanceof ApiError && designError.status === 404;
  useEffect(() => {
    if (!designMissing) return;
    // 空间取自 `root` 而不是 window.location：同源反代下两者路径可能不同步。
    forgetDesign(scopeFromPath(root), designId);
  }, [designMissing, designId, root]);
  return <section className={`stack design-shell design-shell-${current}${compact ? " design-shell-compact" : ""}`}>
    <nav aria-label="Design breadcrumb" className="row wrap design-shell-breadcrumb">
      <Link to={`${root}/designs`}>{t("design.backToDesigns")}</Link>
      <span aria-current="page" className="muted">{t(DESIGN_PAGES.find(p => p.id === current)?.labelKey ?? current)}</span>
    </nav>
    {designMissing ? <p role="alert" className="inline-error design-shell-gone">{t("design.gone")}</p> : (
      <nav aria-label="Design sections" className="design-shell-tabs">
        {current === "implementation" ? <h1 className="design-shell-tab-context">{tabContext ?? title}</h1>
          : <span className="design-shell-tab-context">{tabContext ?? title}</span>}
        {DESIGN_PAGES.map((page) => (
          <Link
            key={page.id}
            to={designPageHref(root, designId, page.id)}
            aria-current={page.id === current ? "page" : undefined}
            className={`design-shell-tab${page.id === current ? " design-shell-tab-current" : ""}`}
          >
            <TabIcon d={page.icon} />
            {t(page.labelKey)}
          </Link>
        ))}
      </nav>
    )}
    {current !== "implementation" ? <header className={`page-heading${compact ? " page-heading-compact" : ""}`}>
      <div>
        {compact ? null : <p className="eyebrow">{eyebrow}</p>}
        <h1>{title}</h1>
        {!compact && description ? <p className="muted">{description}</p> : null}
        {!compact && context ? <p className="muted design-shell-context">{context}</p> : null}
      </div>
      {actions ? <div className="row wrap design-shell-actions">{actions}</div> : null}
    </header> : null}
    {children}
  </section>;
}
