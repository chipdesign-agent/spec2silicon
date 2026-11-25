/**
 * v2 API 客户端：Bearer 鉴权、统一错误体解析、二进制下载。
 *
 * 下载与导出必须走 fetch + blob：接口需要 Authorization 头，裸 ``<a href>``
 * 带不上 token；同时只有 fetch 才能读到 ``X-Export-Package`` 这类响应头。
 */
import type {
  ApiErrorBody,
  ArtifactKind,
  ArtifactRef,
  ArtifactList,
  ArtifactSearchPage,
  CapabilitiesView,
  CanvasAdvice,
  CanvasAdviceRequest,
  DesignConfiguration,
  DesignId,
  DesignList,
  VerificationPackage,
  HealthView,
  RerunRequest,
  RunDetail,
  RunList,
  RunListQuery,
  RunRequest,
} from "./types";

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

/** 任何带 name/version/filename 的引用（ArtifactView 或报告里的 ArtifactRef）。 */
export interface ArtifactHandle {
  name: string;
  version: number;
  filename: string;
  media_type: string;
}

export interface DownloadedFile {
  blob: Blob;
  filename: string;
  checksum: string | null;
  version: string | null;
}

/** 完整工程的源码在展示/编辑前复核实际字节；响应头不能代替 checksum。 */
export async function artifactText(file: DownloadedFile, ref: ArtifactRef, limit: number,
                                   requireIntegrity = false): Promise<string> {
  if ((file.checksum !== null && file.checksum !== ref.checksum)
      || (file.version !== null && Number(file.version) !== ref.version)) {
    throw new Error("The downloaded artifact identity does not match the selected version.");
  }
  if (file.blob.size > limit) throw new Error("The artifact exceeds the source byte limit.");
  if (!requireIntegrity) return file.blob.text();
  if (file.blob.size !== ref.size_bytes || !/^sha256:[0-9a-f]{64}$/.test(ref.checksum)) {
    throw new Error("The artifact byte count or checksum identity is invalid.");
  }
  if (!globalThis.crypto?.subtle) throw new Error("Source integrity is unknown: Web Crypto is unavailable.");
  const bytes = await file.blob.arrayBuffer();
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const checksum = "sha256:" + Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  if (checksum !== ref.checksum) throw new Error("The downloaded source bytes do not match the bundle checksum.");
  return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
}

export type ExportPackageKind = "verified" | "diagnostic" | "unknown";

export interface ExportedPackage extends DownloadedFile {
  packageKind: ExportPackageKind;
}

export interface ClientOptions {
  baseUrl: string;
  token?: string;
  /** 收到 401 时回调（通常是清空本地 token 并重新要求输入）。 */
  onUnauthorized?: () => void;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function normalizeBaseUrl(raw: string): string {
  const trimmed = raw.trim().replace(/\/+$/, "");
  return trimmed;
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

export function exportPackageKind(header: string | null): ExportPackageKind {
  return header === "verified" || header === "diagnostic" ? header : "unknown";
}

async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  const record = isRecord(body) ? body : null;
  const code = typeof record?.["code"] === "string" ? record["code"] : `HTTP_${response.status}`;
  const message =
    typeof record?.["message"] === "string"
      ? record["message"]
      : `${response.status} ${response.statusText}`.trim();
  const context = isRecord(record?.["context"]) ? (record["context"] as ApiErrorBody["context"]) : null;
  return new ApiError(response.status, code, message, context);
}

export interface ArtifactSearchFilters {
  /** 按 artifact 名 / 文件名 / checksum 的子串匹配（不区分大小写）；空串表示不过滤。 */
  q?: string;
  kind?: ArtifactKind | null;
  /** 最多返回多少条命中（服务端上限 200）。 */
  limit?: number;
  /** 扫描最近多少个 run（服务端上限 200）。 */
  runs?: number;
}

export interface ApiClient {
  readonly baseUrl: string;
  readonly hasToken: boolean;
  health(signal?: AbortSignal): Promise<HealthView>;
  /** 旧客户端适配器可缺失；缺失不能视作支持新特性。 */
  capabilities?(signal?: AbortSignal): Promise<CapabilitiesView>;
  designs(signal?: AbortSignal): Promise<DesignList>;
  designConfiguration(
    design: DesignId, verificationPackage: VerificationPackage,
    parameters?: Record<string, number>, signal?: AbortSignal,
  ): Promise<DesignConfiguration>;
  createRun(payload: RunRequest, signal?: AbortSignal): Promise<RunDetail>;
  /** 在既有 run 上从某个阶段续跑；返回新建的 run（base run 不被修改）。 */
  rerunRun(runId: string, payload: RerunRequest, signal?: AbortSignal): Promise<RunDetail>;
  listRuns(limit: number, signal?: AbortSignal, query?: RunListQuery): Promise<RunList>;
  getRun(runId: string, signal?: AbortSignal): Promise<RunDetail>;
  listArtifacts(runId: string, signal?: AbortSignal): Promise<ArtifactList>;
  /** 跨 run 检索产物元信息；只扫最近 ``runs`` 个 run。 */
  searchArtifacts(
    filters: ArtifactSearchFilters,
    signal?: AbortSignal,
  ): Promise<ArtifactSearchPage>;
  fetchArtifact(runId: string, artifact: ArtifactHandle, signal?: AbortSignal): Promise<DownloadedFile>;
  exportRun(runId: string, signal?: AbortSignal): Promise<ExportedPackage>;
  /** 画布 AI 建议；旧服务端缺失该端点时以 API_UPGRADE_REQUIRED 失败，不降级成本地摘要。 */
  canvasAdvice?(payload: CanvasAdviceRequest, signal?: AbortSignal): Promise<CanvasAdvice>;
}

export function createClient(options: ClientOptions): ApiClient {
  const baseUrl = normalizeBaseUrl(options.baseUrl);
  const token = (options.token ?? "").trim();

  async function request(path: string, init: RequestInit = {}): Promise<Response> {
    const headers = new Headers(init.headers);
    headers.set("Accept", "application/json");
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
    const response = await fetch(resolveRequestUrl(baseUrl, path), { ...init, headers });
    if (!response.ok) {
      const error = await toApiError(response);
      if (error.status === 401) {
        options.onUnauthorized?.();
      }
      throw error;
    }
    return response;
  }

  async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
    const response = await request(path, { signal });
    return (await response.json()) as T;
  }

  async function registeredJson<T>(path: string, signal?: AbortSignal): Promise<T> {
    try {
      return await getJson<T>(path, signal);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 404) {
        throw new ApiError(404, "API_UPGRADE_REQUIRED",
          "This server does not expose the required API endpoint. Upgrade the backend; no service will be restarted automatically.", cause.context);
      }
      throw cause;
    }
  }

  async function download(path: string, fallbackName: string, signal?: AbortSignal): Promise<DownloadedFile> {
    const response = await request(path, { signal });
    const blob = await response.blob();
    return {
      blob,
      filename: parseFilename(response.headers.get("content-disposition"), fallbackName),
      checksum: response.headers.get("x-artifact-checksum"),
      version: response.headers.get("x-artifact-version"),
    };
  }

  return {
    baseUrl,
    hasToken: token.length > 0,
    health: (signal) => getJson<HealthView>("/v2/health", signal),
    capabilities: async (signal) => {
      const data = await registeredJson<CapabilitiesView>("/v2/capabilities", signal);
      if (!isRecord(data) || !Number.isSafeInteger(data.api_revision) || data.api_revision < 3
          || data.declaration_only !== true || data.tools_status !== "unknown" || data.signoff !== false
          || !isRecord(data.features) || !Object.values(data.features).every((value) => typeof value === "boolean")
          || !isRecord(data.input_limits) || !["inline_rtl_bytes", "bundle_files", "source_bytes", "bundle_bytes", "formal_tasks"]
            .every((key) => Number.isSafeInteger(data.input_limits[key as keyof CapabilitiesView["input_limits"]])
              && data.input_limits[key as keyof CapabilitiesView["input_limits"]] > 0)
          || !Array.isArray(data.profiles) || data.profiles.length === 0
          || !data.profiles.every((profile) => isRecord(profile) && isRecord(profile.parameters)
            && ["fifo", "async_fifo", "apb", "axi_lite", "uart", "spi"].includes(profile.design as string)
            && ["legacy", "enhanced-v1"].includes(profile.verification_package as string)
            && isRecord(profile.parameter_values) && Number.isSafeInteger(profile.specification_version)
            && (profile.specification_version as number) > 0
            && Object.values(profile.parameters).every(Number.isSafeInteger)
            && Object.entries(profile.parameters).every(([key, value]) => {
              const values = (profile.parameter_values as Record<string, unknown>)[key];
              return Array.isArray(values) && values.length > 0 && values.every(Number.isSafeInteger) && values.includes(value);
            })
            && Array.isArray(profile.formal_tasks) && profile.formal_tasks.every((task: unknown) => isRecord(task)
              && typeof task.name === "string" && task.name.length > 0
              && ["bmc", "prove", "cover"].includes(task.mode as string) && Number.isSafeInteger(task.depth) && (task.depth as number) > 0)
            && Array.isArray(profile.visible_suite_ids) && profile.visible_suite_ids.every((id: unknown) => typeof id === "string" && id.length > 0)
            && Array.isArray(profile.hidden_scene_ids) && profile.hidden_scene_ids.every((id: unknown) => typeof id === "string" && /^private_0[1-3]$/.test(id)))) {
        throw new ApiError(502, "INVALID_CAPABILITIES", "The server returned incomplete capability declarations; support remains unknown.", null);
      }
      return data;
    },
    designs: (signal) => getJson<DesignList>("/v2/designs", signal),
    designConfiguration: async (design, verificationPackage, parameters, signal) => {
      const query = new URLSearchParams({ verification_package: verificationPackage });
      for (const [key, value] of Object.entries(parameters ?? {})) query.set(key, String(value));
      try {
        const data = await getJson<DesignConfiguration>(`/v2/designs/${encodeURIComponent(design)}?${query}`, signal);
        if (!isRecord(data?.profile) || !isRecord(data?.specification) || !isRecord(data?.parameter_values)
            || data.profile.design !== design || data.profile.top !== design || data.specification.design !== design
            || (data.profile.verification_package ?? "legacy") !== verificationPackage
            || !Number.isSafeInteger(data.specification.version) || data.specification.version <= 0
            || !isRecord(data.specification.parameters)
            || !Array.isArray(data.profile.parameters) || !Array.isArray(data.profile.formal_tasks)
            || !Array.isArray(data.specification.ports) || !Array.isArray(data.specification.functional_requirements)
            || !Array.isArray(data.specification.corner_cases)
            || Object.keys(data.parameter_values).length !== Object.keys(data.specification.parameters).length
            || !Object.entries(data.specification.parameters).every(([key, value]) => {
              const choices = data.parameter_values[key];
              return Number.isSafeInteger(value) && Array.isArray(choices) && choices.length > 0
                && choices.every(Number.isSafeInteger) && choices.includes(value as number);
            })
            || data.profile.parameters.length !== Object.keys(data.specification.parameters).length
            || new Set(data.profile.parameters.map((parameter) => parameter?.name)).size !== data.profile.parameters.length
            || !data.profile.parameters.every((parameter) => isRecord(parameter)
              && typeof parameter.name === "string" && parameter.value === data.specification.parameters[parameter.name])
            || (parameters !== undefined && (Object.keys(parameters).length !== Object.keys(data.specification.parameters).length
              || !Object.entries(parameters).every(([key, value]) => data.specification.parameters[key] === value)))) {
          throw new ApiError(502, "INVALID_RESPONSE", "The specification response does not match the registered identity.", null);
        }
        return data;
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 404) {
          throw new ApiError(404, "API_UPGRADE_REQUIRED", "The versioned specification endpoint is missing. Upgrade the backend; no service will be restarted automatically.", cause.context);
        }
        throw cause;
      }
    },
    createRun: async (payload, signal) => {
      const response = await request("/v2/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal,
      });
      return (await response.json()) as RunDetail;
    },
    rerunRun: async (runId, payload, signal) => {
      const response = await request(`/v2/runs/${encodeURIComponent(runId)}/rerun`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal,
      });
      return (await response.json()) as RunDetail;
    },
    listRuns: (limit, signal, query) => {
      const bounded = Number.isFinite(limit) ? Math.min(Math.max(Math.trunc(limit), 1), 200) : 50;
      const params = new URLSearchParams({ limit: String(bounded) });
      if (query?.offset !== undefined) {
        if (!Number.isSafeInteger(query.offset) || query.offset < 0) throw new Error("Invalid page offset.");
        params.set("offset", String(query.offset));
      }
      if (query?.q?.trim()) params.set("q", query.q.trim());
      if (query?.status) params.set("status", query.status);
      if (query?.sort) params.set("sort", query.sort);
      return getJson<RunList>(`/v2/runs?${params}`, signal);
    },
    getRun: (runId, signal) => getJson<RunDetail>(`/v2/runs/${encodeURIComponent(runId)}`, signal),
    listArtifacts: async (runId, signal) => {
      const body = await getJson<ArtifactList>(
        `/v2/runs/${encodeURIComponent(runId)}/artifacts`,
        signal,
      );
      if (!isRecord(body) || !Array.isArray(body.items) || !Number.isSafeInteger(body.total) || body.total < 0) {
        throw new ApiError(502, "INVALID_RESPONSE", "The artifact listing is incomplete; it cannot be interpreted as an empty result.", null);
      }
      return body;
    },
    searchArtifacts: async (filters, signal) => {
      const params = new URLSearchParams();
      const query = filters.q?.trim() ?? "";
      if (query) {
        params.set("q", query);
      }
      if (filters.kind) {
        params.set("kind", filters.kind);
      }
      // 服务端同样钳制在 1..200；这里先做一遍，避免无效请求打到后端。
      params.set("limit", String(Math.min(Math.max(Math.trunc(filters.limit ?? 50), 1), 200)));
      params.set("runs", String(Math.min(Math.max(Math.trunc(filters.runs ?? 50), 1), 200)));
      const body = await registeredJson<ArtifactSearchPage>(`/v2/artifacts?${params.toString()}`, signal);
      if (!isRecord(body) || !Array.isArray(body.items) || !Number.isSafeInteger(body.total)
          || body.total < body.items.length || !Number.isSafeInteger(body.scanned_runs) || body.scanned_runs < 0
          || !Number.isSafeInteger(body.scanned_limit) || body.scanned_limit < 1
          || body.scanned_runs > body.scanned_limit || typeof body.truncated !== "boolean") {
        throw new ApiError(502, "INVALID_RESPONSE", "The artifact search response is incomplete; it cannot be interpreted as an empty result.", null);
      }
      return body;
    },
    fetchArtifact: (runId, artifact, signal) => {
      const query = artifact.version > 0 ? `?version=${artifact.version}` : "";
      const path = `/v2/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(artifact.name)}${query}`;
      return download(path, artifact.filename, signal);
    },
    exportRun: async (runId, signal) => {
      const response = await request(`/v2/runs/${encodeURIComponent(runId)}/export`, { signal });
      const blob = await response.blob();
      return {
        blob,
        filename: parseFilename(response.headers.get("content-disposition"), `${runId}.zip`),
        checksum: response.headers.get("x-artifact-checksum"),
        version: response.headers.get("x-artifact-version"),
        packageKind: exportPackageKind(response.headers.get("x-export-package")),
      };
    },
    canvasAdvice: async (payload, signal) => {
      let response: Response;
      try {
        response = await request("/v2/canvas/advice", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
          signal,
        });
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 404) {
          throw new ApiError(404, "API_UPGRADE_REQUIRED",
            "This server does not expose /v2/canvas/advice. Upgrade the backend; advice is never faked locally.", cause.context);
        }
        throw cause;
      }
      return (await response.json()) as CanvasAdvice;
    },
  };
}
