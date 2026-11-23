/** 错误展示：把 ApiError 的 code/message 原样带出来，不吞掉服务端措辞。 */
import { ApiError } from "../api/client";

export function errorMessage(cause: unknown): string {
  if (cause instanceof ApiError) {
    return `${cause.code}: ${cause.message}`;
  }
  if (cause instanceof Error) {
    return cause.message;
  }
  return String(cause);
}

export function errorHint(cause: unknown): string {
  if (!(cause instanceof ApiError)) {
    return "";
  }
  switch (cause.status) {
    case 401:
      return "The API requires a Bearer token. Enter a valid token to continue.";
    case 422:
      return "The server rejected the request body. See the field errors below.";
    case 429:
      return "The single-worker queue is full. Wait for a running job to finish.";
    case 503:
      return "Isolation is unavailable: the server refused to run untrusted RTL without Docker.";
    default:
      return "";
  }
}
