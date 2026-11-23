/**
 * 企业功能可用性探测：入口显隐只由服务端答复决定。
 *
 * - 探测 `GET /api/v3/health`（同源；由 8080 反代或 vite dev proxy 转发）；
 * - 只有 200 才算可用；502/503/404/网络错误/超时都视为不可用，入口直接隐藏，
 *   不显示"未部署"占位页；
 * - 没有 Provider 时按"可用"处理：既有组件测试注入假客户端，行为不变。
 */
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type EnterpriseAvailability = "checking" | "available" | "unavailable";

export const ENTERPRISE_HEALTH_PATH = "/api/v3/health";
export const ENTERPRISE_PROBE_TIMEOUT_MS = 2500;

const AvailabilityContext = createContext<EnterpriseAvailability>("available");

export interface ProbeOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
  fetchImpl?: typeof fetch;
}

/** 单次探测：仅 200 视为可用，其余（含超时）一律不可用。 */
export async function probeEnterprise(options: ProbeOptions = {}): Promise<boolean> {
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  if (typeof fetchImpl !== "function") {
    return false;
  }
  const timeoutMs = options.timeoutMs ?? ENTERPRISE_PROBE_TIMEOUT_MS;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const abortExternal = () => controller.abort();
  options.signal?.addEventListener("abort", abortExternal, { once: true });
  try {
    const response = await fetchImpl(ENTERPRISE_HEALTH_PATH, {
      signal: controller.signal,
      cache: "no-store",
      credentials: "include",
      headers: { Accept: "application/json" },
    });
    return response.status === 200;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", abortExternal);
  }
}

export function EnterpriseAvailabilityProvider({
  value,
  children,
}: {
  value: EnterpriseAvailability;
  children: ReactNode;
}) {
  return <AvailabilityContext.Provider value={value}>{children}</AvailabilityContext.Provider>;
}

export function useEnterpriseAvailability(): EnterpriseAvailability {
  return useContext(AvailabilityContext);
}

/** 应用启动时探测一次；卸载时中止请求，迟到结果不会写回。 */
export function useEnterpriseAvailabilityProbe(enabled = true): EnterpriseAvailability {
  const [state, setState] = useState<EnterpriseAvailability>(enabled ? "checking" : "unavailable");

  useEffect(() => {
    if (!enabled) {
      setState("unavailable");
      return;
    }
    const controller = new AbortController();
    setState("checking");
    void probeEnterprise({ signal: controller.signal }).then((ok) => {
      if (!controller.signal.aborted) {
        setState(ok ? "available" : "unavailable");
      }
    });
    return () => controller.abort();
  }, [enabled]);

  return state;
}
