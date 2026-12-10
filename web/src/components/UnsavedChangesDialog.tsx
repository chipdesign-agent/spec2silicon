/**
 * 丢弃确认条：由 `useUnsavedGuard` 驱动，页面只负责给出「会丢掉什么」这句话。
 *
 * 用 `role="alertdialog"` 而不是浏览器 `confirm()`：后者在 jsdom 里测不到，
 * 而且会把焦点交给系统弹条，键盘用户容易直接按回车把改动丢掉。
 */
import type { UnsavedGuard } from "../hooks/useUnsavedGuard";

export function UnsavedChangesDialog({ guard }: { guard: UnsavedGuard }) {
  const { pending, confirm, cancel } = guard;
  if (!pending) return null;
  return <div className="panel unsaved-guard" role="alertdialog" aria-labelledby="unsaved-guard-title"
    aria-describedby="unsaved-guard-detail">
    <h2 id="unsaved-guard-title">Unsaved local edits</h2>
    <p id="unsaved-guard-detail">{pending.message}</p>
    <div className="row wrap">
      <button type="button" className="button button-primary" onClick={cancel}>Keep editing</button>
      <button type="button" className="button unsaved-guard-discard" onClick={confirm}>Discard and continue</button>
    </div>
  </div>;
}
