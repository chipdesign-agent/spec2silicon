/**
 * 运行时配置：前端不再把控制台地址写进构建产物。
 *
 * 服务端（`scripts/serve_web.py`）在 `/config.json` 返回 `api_base_url`：
 * - 空串 = 同源（默认）；页面用相对路径 `/api/v3/*`，经 8080 反代到企业 API；
 * - 相对路径或 http(s) 绝对地址 = 覆盖值，改配置后重启服务即可，无需重新构建前端。
 *
 * 读不到、超时、字段非法时一律退回同源：宁可让请求失败在可见的同源路径上，
 * 也不把页面悄悄指向另一个地址。
 */
export interface RuntimeConfig {
  /** 空串表示同源。 */
  apiBaseUrl: string;
}

export const CONFIG_PATH = "/config.json";
export const SAME_ORIGIN = "";
export const CONFIG_TIMEOUT_MS = 3000;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** 只接受空串、以单个 / 开头的相对路径、或 http(s) 绝对地址；其它值退回同源。 */
export function normalizeApiBaseUrl(raw: unknown): string {
  if (typeof raw !== "string") {
    return SAME_ORIGIN;
  }
  const trimmed = raw.trim().replace(/\/+$/, "");
  if (trimmed === "") {
    return SAME_ORIGIN;
  }
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) {
    return trimmed;
  }
  return /^https?:\/\/[^\s]+$/i.test(trimmed) ? trimmed : SAME_ORIGIN;
}

export interface LoadOptions {
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
  path?: string;
}

export async function loadRuntimeConfig(options: LoadOptions = {}): Promise<RuntimeConfig> {
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  const timeoutMs = options.timeoutMs ?? CONFIG_TIMEOUT_MS;
  const path = options.path ?? CONFIG_PATH;
  if (typeof fetchImpl !== "function") {
    return { apiBaseUrl: SAME_ORIGIN };
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetchImpl(path, {
      signal: controller.signal,
      cache: "no-store",
      headers: { Accept: "application/json" },
    });
    if (!response.ok) {
      return { apiBaseUrl: SAME_ORIGIN };
    }
    const body: unknown = await response.json();
    const raw = isRecord(body) ? body["api_base_url"] : undefined;
    return { apiBaseUrl: normalizeApiBaseUrl(raw) };
  } catch {
    // 网络错误、超时、非 JSON：同源兜底，不阻断应用启动。
    return { apiBaseUrl: SAME_ORIGIN };
  } finally {
    clearTimeout(timer);
  }
}
