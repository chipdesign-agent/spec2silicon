/**
 * 顶栏紧凑工作区选择器：触发器单行省略，菜单保留完整名称。
 *
 * 保留悬停、点击和键盘聚焦展开；Escape / 点击面板外收起。菜单锚定视口，
 * 即使触发器靠近屏幕边缘，完整项目名与空间名也不会超出视口。
 *
 * 显示口径：面板只列会话里**已授权**的空间，标签用管理员取的显示名；
 * `default / dev` 这类内部三元组以前直接印在顶栏和侧栏上，看起来像环境开关，
 * 实际只是 `CDA_AUTH_MODE` 自动创建的隐式工作区 ID，生产 OIDC 部署同样会出现
 * 管理员自己取的 ID。现在原始路径与 owner/visibility 只在管理员角色下可见。
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import type { SpaceViewV3 } from "../api/enterprise";
import { useT } from "../i18n/I18nContext";
import { sameScope, type WorkspaceScope } from "../lib/workspaceLink";
import {
  findSpace,
  groupByProject,
  isSpaceAdmin,
  scopePath,
  spaceHref,
  spaceLabel,
  type SpaceLabel,
} from "../lib/workspaceDisplay";
import { useProductSession } from "./ProductSessionContext";
import { describeError } from "./workbench/describeError";

/** 指针离开这一行后延迟收起，穿过触发器与面板之间的缝隙不闪断。 */
const CLOSE_DELAY_MS = 120;

/** 当前空间不在授权列表里时，退化成显示 ID 并标成回落样式，不编一个名字。 */
function fallbackLabel(scope: WorkspaceScope): SpaceLabel {
  return { primary: scope.workspace, secondary: scope.project, idFallback: true };
}

export function WorkspaceSwitcher() {
  const { session, scope } = useProductSession();
  const t = useT();
  const [open, setOpen] = useState(false);
  const [panelPosition, setPanelPosition] = useState({ left: 8, top: 52, width: 360 });
  const timer = useRef<number | null>(null);
  const rowRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  /** Escape 关闭时把焦点还给触发器，那次 focus 事件不能再把面板打开。 */
  const suppressRefocus = useRef(false);

  const spaces = session.spaces;
  const current = findSpace(spaces, scope);
  const label = current ? spaceLabel(current) : scope ? fallbackLabel(scope) : null;
  const canGovern = spaces.some((space) => isSpaceAdmin(space.role));
  const showPanel = open;

  const cancelClose = useCallback(() => {
    if (timer.current === null) return;
    window.clearTimeout(timer.current);
    timer.current = null;
  }, []);

  const scheduleOpen = useCallback(() => {
    cancelClose();
    setOpen(true);
  }, [cancelClose]);

  const scheduleClose = useCallback(() => {
    cancelClose();
    timer.current = window.setTimeout(() => setOpen(false), CLOSE_DELAY_MS);
  }, [cancelClose]);

  /** 键盘聚焦打开面板；Escape 归还焦点那一次不算聚焦。 */
  function openOnFocus() {
    if (suppressRefocus.current) return;
    scheduleOpen();
  }

  useEffect(() => () => cancelClose(), [cancelClose]);
  useLayoutEffect(() => {
    if (!open) return;
    function position() {
      const box = triggerRef.current?.getBoundingClientRect();
      if (!box) return;
      const width = Math.min(360, window.innerWidth - 16);
      setPanelPosition({ width, left: Math.max(8, Math.min(box.left, window.innerWidth - width - 8)), top: box.bottom + 6 });
    }
    position();
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    return () => { window.removeEventListener("resize", position); window.removeEventListener("scroll", position, true); };
  }, [open]);

  // 展开时 Escape 关闭并把焦点还给触发器；点击这一行之外、或焦点移出这一行都关闭
  // （悬停面板没有遮罩，不收就会一直挂着挡内容区）。focusout 会冒泡，blur 不会，
  // 所以移出检测挂在原生事件上，而不是 div 的 onBlur。
  useEffect(() => {
    if (!open) return;
    const row = rowRef.current;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      setOpen(false);
      suppressRefocus.current = true;
      triggerRef.current?.focus();
      suppressRefocus.current = false;
    }
    function onPointerDown(event: MouseEvent) {
      if (rowRef.current?.contains(event.target as Node)) return;
      setOpen(false);
    }
    function onFocusOut(event: FocusEvent) {
      if (row?.contains(event.relatedTarget as Node | null)) return;
      setOpen(false);
    }
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onPointerDown);
    row?.addEventListener("focusout", onFocusOut);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onPointerDown);
      row?.removeEventListener("focusout", onFocusOut);
    };
  }, [open]);

  function renderSpace(space: SpaceViewV3) {
    const entry = spaceLabel(space);
    const href = spaceHref(space);
    const isCurrent = scope !== null && sameScope(
      { tenant: space.tenant, project: space.project ?? "", workspace: space.workspace ?? "" },
      scope,
    );
    const admin = isSpaceAdmin(space.role);
    const link = href ? (
      <Link
        className={`ws-item${isCurrent ? " ws-item-current" : ""}`}
        to={href}
        onClick={() => setOpen(false)}
        aria-current={isCurrent ? "true" : undefined}
        title={[entry.primary, entry.secondary === entry.primary ? "" : entry.secondary, admin ? scopePath(space) : ""].filter(Boolean).join(" · ")}
      >
        <span className={entry.idFallback ? "ws-name ws-name-id" : "ws-name"}>{entry.primary}</span>
        {isCurrent ? <svg className="ws-check" width="14" height="14" viewBox="0 0 24 24" fill="none"
          stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m5 12 4 4 10-10" /></svg> : null}
      </Link>
    ) : (
      // 团队级/项目级授权没有工作区可去：列出来但不给链接，说明写明白，
      // 不能渲染成一条空白条目（浏览器验收踩过）。
      <span className="ws-item ws-item-disabled" title={admin ? scopePath(space) : undefined}>
        <span className="ws-project">{t("topbar.space.unbound")}</span>
      </span>
    );
    return (
      <li key={`${space.tenant}/${space.project ?? "-"}/${space.workspace ?? "-"}`} className="ws-row">
        {link}
        <span className="ws-role">{space.role}</span>
        {admin ? <code className="ws-path" title={scopePath(space)}>{scopePath(space)}</code> : null}
      </li>
    );
  }

  function renderPanelBody() {
    if (spaces.length === 0) {
      if (session.loading) return <p className="ws-note">{t("topbar.space.loading")}</p>;
      if (session.error) {
        return <p className="ws-note ws-note-error" role="alert">{describeError(session.error)}</p>;
      }
      return (
        <div className="ws-note">
          <p>{t("topbar.space.empty")}</p>
          <Link to="/projects" onClick={() => setOpen(false)}>{t("topbar.space.browse")}</Link>
        </div>
      );
    }
    const groups = groupByProject(spaces);
    return (
      <>
        {scope && !current ? (
          <p className="ws-note ws-note-error">{t("topbar.space.notInSession")}</p>
        ) : null}
        {groups.map((group) => (
          <div className="ws-group" key={`${group.tenant}/${group.project}`}>
            <p className="ws-group-title" title={group.title}>{group.title}</p>
            <ul className="ws-list">{group.spaces.map(renderSpace)}</ul>
          </div>
        ))}
        <div className="ws-foot">
          <Link to="/projects" onClick={() => setOpen(false)}>{t("topbar.space.browse")}</Link>
          {canGovern ? (
            <Link to={`/settings/workspace/members${scope ? '?space=' + encodeURIComponent(scope.tenant + '/' + scope.project + '/' + scope.workspace) : ''}`} onClick={() => setOpen(false)}>{t("nav.workspaceSettings")}</Link>
          ) : null}
        </div>
      </>
    );
  }

  return (
    <div
      className="topbar-spaces"
      ref={rowRef}
      onMouseEnter={scheduleOpen}
      onMouseLeave={scheduleClose}
    >
      <button
        type="button"
        className="ws-trigger"
        ref={triggerRef}
        onClick={scheduleOpen}
        onKeyDown={event => {
          if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
          event.preventDefault();
          scheduleOpen();
          requestAnimationFrame(() => {
            const links = rowRef.current?.querySelectorAll<HTMLAnchorElement>(".ws-item[href]");
            (event.key === "ArrowUp" ? links?.[links.length - 1] : links?.[0])?.focus();
          });
        }}
        title={label ? [label.primary, label.secondary === label.primary ? "" : label.secondary].filter(Boolean).join(" · ") : t("topbar.space.none")}
        onFocus={openOnFocus}
        onMouseEnter={scheduleOpen}
        aria-expanded={showPanel}
        aria-controls="workspace-switcher-popover"
      >
        <span className="ws-kicker">{t("topbar.space")}</span>
        {label ? (
          <span className="ws-current">
            <span className={label.idFallback ? "ws-name ws-name-id" : "ws-name"}>{label.primary}</span>
          </span>
        ) : (
          <span className="ws-name ws-name-empty">{t("topbar.space.none")}</span>
        )}
        <svg className="ws-caret" viewBox="0 0 24 24" width="14" height="14" fill="none"
          stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M6 9l6 6 6-6" />
        </svg>
      </button>
      {showPanel ? (
        <div className="workspace-switcher-popover" id="workspace-switcher-popover" aria-label={t("topbar.space.open")}
          style={panelPosition}>
          {renderPanelBody()}
        </div>
      ) : null}
    </div>
  );
}
