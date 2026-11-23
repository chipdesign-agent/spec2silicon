/**
 * 轻量提示队列（C 批）。
 *
 * 规则：屏幕上最多 3 条；成功/信息自动消失，警告与失败**必须手动关闭**，
 * 避免失败信息在用户还没读完时消失。
 */
import { useCallback, useEffect, useRef, useState } from "react";

export type ToastKind = "success" | "info" | "warning" | "error";

export interface ToastItem {
  id: string;
  kind: ToastKind;
  message: string;
  detail?: string;
}

const MAX_TOASTS = 3;
const AUTO_DISMISS_MS = 4000;
const AUTO_KINDS = new Set<ToastKind>(["success", "info"]);

let counter = 0;

export interface ToastQueue {
  toasts: ToastItem[];
  push(kind: ToastKind, message: string, detail?: string): void;
  dismiss(id: string): void;
}

export function useToasts(): ToastQueue {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const timers = useRef(new Map<string, number>());

  const dismiss = useCallback((id: string) => {
    const timer = timers.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timers.current.delete(id);
    }
    setToasts((previous) => previous.filter((item) => item.id !== id));
  }, []);

  const push = useCallback(
    (kind: ToastKind, message: string, detail?: string) => {
      counter += 1;
      const id = `toast-${Date.now()}-${counter}`;
      setToasts((previous) => {
        const next = [...previous, { id, kind, message, detail }];
        while (next.length > MAX_TOASTS) {
          // 超限时优先丢弃最旧的非失败提示，失败提示留到用户手动关闭。
          const index = next.findIndex((item) => AUTO_KINDS.has(item.kind));
          next.splice(index >= 0 ? index : 0, 1);
        }
        return next;
      });
      if (AUTO_KINDS.has(kind)) {
        timers.current.set(
          id,
          window.setTimeout(() => dismiss(id), AUTO_DISMISS_MS),
        );
      }
    },
    [dismiss],
  );

  useEffect(() => {
    const pending = timers.current;
    return () => {
      for (const timer of pending.values()) {
        window.clearTimeout(timer);
      }
      pending.clear();
    };
  }, []);

  return { toasts, push, dismiss };
}
