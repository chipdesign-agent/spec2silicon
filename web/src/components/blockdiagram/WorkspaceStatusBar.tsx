/**
 * EDA 工作台状态栏：底部一行只放结构化读数（对象计数、选中、保存态、缩放、版本/校验和）。
 *
 * 不用 role="status"：页面里已有真正的保存/错误提示，这里只是常驻读数，
 * 避免和操作反馈争夺读屏播报。行内分组用 flex，右组靠右对齐。
 */
import type { ReactNode } from "react";

import { useT } from "../../i18n/I18nContext";

export function WorkspaceStatusBar({ children, label }: { children: ReactNode; label?: string }) {
  const t = useT();
  return (
    <footer className="ws-statusbar" aria-label={label ?? t("status.aria")}>
      {children}
    </footer>
  );
}

export function StatusBarGroup({ children, align = "start", className }: {
  children: ReactNode;
  align?: "start" | "end";
  className?: string;
}) {
  return (
    <div className={`ws-statusgroup${align === "end" ? " is-end" : ""}${className ? ` ${className}` : ""}`}>
      {children}
    </div>
  );
}
