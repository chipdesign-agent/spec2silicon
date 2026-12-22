/** 统一的错误呈现：把 ApiError 的 code/status 带出来，未知错误也只报可读文本。 */
import { ApiError } from "../../api/shared";

export function describeError(error: unknown): string {
  if (error instanceof ApiError) return `${error.code || "REQUEST_FAILED"} (${error.status}): ${error.message}`;
  return error instanceof Error ? error.message : "Request failed.";
}
