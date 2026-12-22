/**
 * 鉴权模式探测：`GET /api/v3/health` 的 `auth` 字段决定界面是否显示开发模式警示。
 *
 * - 只认 200 且取值为已知模式；探测失败返回 "unknown"，不猜测当前模式；
 * - 复用可用性探测的路径与超时，避免两套探活逻辑各自漂移。
 */
import { useEffect, useState } from "react";

import { ENTERPRISE_HEALTH_PATH, ENTERPRISE_PROBE_TIMEOUT_MS } from "./useEnterpriseAvailability";

export type EnterpriseAuthMode = "oidc" | "local" | "local_token" | "none" | "unknown";

const KNOWN_MODES: ReadonlySet<string> = new Set(["oidc", "local", "local_token", "none"]);

export interface AuthModeOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
  fetchImpl?: typeof fetch;
}

/** 服务端取值映射；未知/缺失一律 "unknown"。 */
export function toAuthMode(raw: unknown): EnterpriseAuthMode {
  if (typeof raw === "string" && KNOWN_MODES.has(raw)) {
    return raw as EnterpriseAuthMode;
  }
  return "unknown";
}

/** 单次探测：任何失败都返回 "unknown"（不把网络错误当成某种模式）。 */
export async function fetchAuthMode(options: AuthModeOptions = {}): Promise<EnterpriseAuthMode> {
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  if (typeof fetchImpl !== "function") {
    return "unknown";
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
    if (response.status !== 200) {
      return "unknown";
    }
    const payload = (await response.json()) as { auth?: unknown };
    return toAuthMode(payload?.auth);
  } catch {
    return "unknown";
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", abortExternal);
  }
}

/** 非 OIDC 模式必须常驻的开发警示；OIDC/未知模式不显示。 */
export function devModeNotice(mode: EnterpriseAuthMode): string | null {
  if (mode === "local_token") {
    return (
      "Development mode: browser sign-in uses a local developer account; CLI and CI " +
      "requests can still use a local token. Use this instance only on a trusted machine."
    );
  }
  if (mode === "none") {
    return (
      "Development mode: authentication is disabled and every request maps to a local " +
      "user. Use this instance only on a trusted machine."
    );
  }
  return null;
}

/** 页面挂载时探测一次；卸载时中止，迟到结果不写回。 */
export function useEnterpriseAuthMode(enabled = true): EnterpriseAuthMode {
  const [mode, setMode] = useState<EnterpriseAuthMode>("unknown");

  useEffect(() => {
    if (!enabled) {
      setMode("unknown");
      return;
    }
    const controller = new AbortController();
    void fetchAuthMode({ signal: controller.signal }).then((next) => {
      if (!controller.signal.aborted) {
        setMode(next);
      }
    });
    return () => controller.abort();
  }, [enabled]);

  return mode;
}
