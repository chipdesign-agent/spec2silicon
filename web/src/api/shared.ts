/** 前端 API 公共 helper：不依赖任何旧 v2 客户端或旧 v2 类型模块。 */

export interface ValidationItem {
  loc: string[];
  msg: string;
  type: string;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  context?: {
    errors?: ValidationItem[];
    [key: string]: unknown;
  };
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly context: ApiErrorBody["context"] | null;

  constructor(status: number, code: string, message: string, context: ApiErrorBody["context"] | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.context = context;
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function normalizeBaseUrl(raw: string): string {
  return raw.trim().replace(/\/+$/, "");
}

/**
 * 同源部署时 baseUrl 为空串或相对路径，这里在运行时拼成绝对地址：
 * 请求仍然发往当前源（不经第三方域），也不再依赖构建期写死的地址。
 */
export function resolveRequestUrl(baseUrl: string, path: string): string {
  if (/^https?:\/\//i.test(baseUrl)) {
    return `${baseUrl}${path}`;
  }
  const origin = typeof window !== "undefined" ? window.location.origin : "";
  return `${origin}${baseUrl}${path}`;
}

export function parseFilename(disposition: string | null, fallback: string): string {
  if (!disposition) {
    return fallback;
  }
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  if (encoded?.[1]) {
    try {
      return decodeURIComponent(encoded[1].trim());
    } catch {
      return fallback;
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(disposition);
  return plain?.[1]?.trim() ?? fallback;
}

/** 在读取过程中限制内存占用，不能等大文件全部进入 Blob 后才拒绝。 */
export async function readBoundedBlob(response: Response, maxBytes: number, signal?: AbortSignal): Promise<Blob> {
  const length = Number(response.headers.get("content-length"));
  if (Number.isFinite(length) && length > maxBytes) {
    await response.body?.cancel();
    throw new Error("Artifact exceeds the download limit.");
  }
  if (!response.body) throw new Error("Artifact response has no readable body.");
  const reader = response.body.getReader();
  const chunks: ArrayBuffer[] = [];
  let total = 0;
  const cancel = () => { void reader.cancel().catch(() => undefined); };
  signal?.addEventListener("abort", cancel, { once: true });
  try {
    while (true) {
      signal?.throwIfAborted();
      const { done, value } = await reader.read();
      signal?.throwIfAborted();
      if (done) break;
      total += value.byteLength;
      if (total > maxBytes) throw new Error("Artifact exceeds the download limit.");
      chunks.push(value.slice().buffer);
    }
    return new Blob(chunks, { type: response.headers.get("content-type") ?? "application/octet-stream" });
  } finally {
    signal?.removeEventListener("abort", cancel);
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

export async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  const record = isRecord(body) ? body : null;
  const decision = isRecord(record?.["decision"]) ? record["decision"] : null;
  if ([409, 412].includes(response.status) && decision?.["outcome"] === "refused"
    && typeof decision["reason_code"] === "string" && /^[A-Z_]{1,48}$/.test(decision["reason_code"])) {
    return new ApiError(response.status, "PATCH_DECISION_REFUSED",
      `Patch decision refused: ${decision["reason_code"]}. Refresh and review the current proposal.`,
      { reason_code: decision["reason_code"], decision_id: decision["decision_id"] });
  }
  const code = typeof record?.["code"] === "string" ? record["code"] : `HTTP_${response.status}`;
  const message =
    typeof record?.["message"] === "string"
      ? record["message"]
      : `${response.status} ${response.statusText}`.trim();
  const context = isRecord(record?.["context"]) ? (record["context"] as ApiErrorBody["context"]) : null;
  return new ApiError(response.status, code, message, context);
}
