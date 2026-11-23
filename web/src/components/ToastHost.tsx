/** 提示浮层：最多 3 条，失败/警告只能手动关闭。 */
import type { ToastItem } from "../hooks/useToasts";

const MAX_VISIBLE = 3;

const KIND_LABELS: Record<ToastItem["kind"], string> = {
  success: "完成",
  info: "提示",
  warning: "警告",
  error: "失败",
};

interface ToastHostProps {
  toasts: ToastItem[];
  onDismiss(id: string): void;
}

export function ToastHost({ toasts, onDismiss }: ToastHostProps) {
  const visible = toasts.slice(-MAX_VISIBLE);
  if (visible.length === 0) {
    return null;
  }
  return (
    <div className="toast-host" aria-live="polite">
      {visible.map((item) => (
        <div
          key={item.id}
          className={`toast toast-${item.kind}`}
          role={item.kind === "error" ? "alert" : "status"}
        >
          <div className="toast-body">
            <strong>{KIND_LABELS[item.kind]}</strong>
            <p>{item.message}</p>
            {item.detail ? <p className="toast-detail">{item.detail}</p> : null}
          </div>
          <button
            type="button"
            className="toast-close"
            aria-label="关闭提示"
            onClick={() => onDismiss(item.id)}
          >
            ×
          </button>
        </div>
      ))}
    </div>
  );
}
