/** 设置表单与详情抽屉：模态焦点、Escape 与关闭后的焦点恢复。 */
import { useEffect, useRef, type ReactNode } from "react";

export function SettingsDialog({ title, children, close, busy = false, drawer = false }: {
  title: string; children: ReactNode; close: () => void; busy?: boolean; drawer?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const opener = document.activeElement;
    const el = ref.current!;
    if (el.showModal) el.showModal(); else el.setAttribute("open", "");
    el.querySelector<HTMLElement>("input, button")?.focus();
    return () => { el.close?.(); if (opener instanceof HTMLElement) opener.focus(); };
  }, []);
  return <dialog className={`settings-dialog${drawer ? " settings-detail-drawer" : ""}`} ref={ref}
    aria-label={title} onCancel={event => { event.preventDefault(); if (!busy) close(); }}>
    <header><h2>{title}</h2><button type="button" className="link-button" aria-label="Close" disabled={busy} onClick={close}>×</button></header>
    {children}
  </dialog>;
}
