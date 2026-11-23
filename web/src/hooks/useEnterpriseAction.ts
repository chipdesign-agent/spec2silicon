/**
 * 企业控制台的一次性写动作：统一 pending、错误回显与提示条。
 *
 * 成功文案由调用方在 task 里从服务端 ``detail`` 组合，避免前端编造结果；
 * 失败时把 ``code: message`` 原样交给提示条与面板，服务端拒绝原因不被吞掉。
 */
import { useCallback, useMemo, useState } from "react";

import { errorMessage } from "../lib/errors";
import type { ToastKind } from "./useToasts";

export type NotifyFn = (kind: ToastKind, message: string, detail?: string) => void;

export interface EnterpriseActionState {
  pending: boolean;
  error: string | null;
  /** task 返回要展示的成功文案；返回 false 表示请求失败或已被取消。 */
  run(task: () => Promise<string>): Promise<boolean>;
  reset(): void;
}

export function useEnterpriseAction(notify: NotifyFn): EnterpriseActionState {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reset = useCallback(() => setError(null), []);

  const run = useCallback(
    async (task: () => Promise<string>): Promise<boolean> => {
      setPending(true);
      setError(null);
      try {
        const message = await task();
        notify("success", message);
        return true;
      } catch (cause) {
        // 组件卸载触发的 abort 不是用户可见的失败，不推提示条。
        if (cause instanceof DOMException && cause.name === "AbortError") {
          return false;
        }
        const detail = errorMessage(cause);
        setError(detail);
        notify("error", "Request rejected", detail);
        return false;
      } finally {
        setPending(false);
      }
    },
    [notify],
  );

  return useMemo(() => ({ pending, error, run, reset }), [pending, error, run, reset]);
}
