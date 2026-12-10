import { ApiError } from "../api/shared";

/**
 * 后端确实表达"工具/许可不可用"的错误码，逐个给出各自的原因。
 *
 * 依据 ``app/errors.py``：这三个 code 都继承 :class:`ToolError`，真实 HTTP 状态是
 * **503**。只有它们可以说明工具用不了；其余状态码都不构成能力声明。
 */
const TOOL_UNAVAILABLE: Record<string, string> = {
  NOT_INSTALLED: "The required tool is not installed in this deployment.",
  UNSUPPORTED: "The tool is installed, but this version or feature set is not supported.",
  LICENSE_UNAVAILABLE: "The tool is installed, but its license is not available right now.",
};

/**
 * 前端预留语义：**后端目前不产出 501，也不产出 ``CAPABILITY_NOT_AVAILABLE``**
 * （``app/errors.py`` 里没有任何 501 状态码，v3 也没有对应错误类）。保留这个分支只为
 * 将来后端显式声明"该能力未启用"时不至于退化成通用错误；不得反过来用它解释现状。
 */
const DECLARED_UNAVAILABLE = new Set(["CAPABILITY_NOT_AVAILABLE"]);

/**
 * 响应体里没有 ``code`` 时 ``toApiError()`` 兜底成 ``HTTP_<status>``；v3 的全局
 * ``HTTPException`` 处理器则固定给 ``HTTP_ERROR``。这两种都只说明"接口按预期之外的
 * 方式失败了"，与后端是否部署某项能力无关，必须与 ``RESOURCE_NOT_FOUND`` 分开说。
 */
function isInterfaceFailure(code: string): boolean {
  return code === "HTTP_ERROR" || /^HTTP_\d{3}$/.test(code);
}

function Notice({ heading, detail, technical, onRetry }: {
  heading: string;
  detail: string;
  technical: string;
  onRetry?: () => void;
}) {
  return <div className="panel stack capability-notice" role="alert">
    <h2>{heading}</h2>
    <p>{detail}</p>
    <p className="inline-error">{technical}</p>
    {onRetry ? <button type="button" className="button align-start" onClick={onRetry}>Retry</button> : null}
  </div>;
}

export function CapabilityNotice({ error, onRetry, capability = "This capability" }: {
  error: unknown;
  onRetry?: () => void;
  capability?: string;
}) {
  if (!error) return null;
  if (error instanceof ApiError) {
    const technical = `${error.code || "REQUEST_FAILED"} (${error.status})`;
    if (error.status === 401) {
      return <p role="alert" className="inline-error">Your session is no longer valid. Sign in again to read this resource.</p>;
    }
    if (error.status === 403) {
      return <p role="alert" className="inline-error">You do not have permission to read this resource.</p>;
    }
    const tool = TOOL_UNAVAILABLE[error.code];
    if (tool) {
      return <Notice heading={`${capability} is unavailable`} detail={`${tool} No legacy fallback was used.`}
                     technical={technical} onRetry={onRetry} />;
    }
    if (error.status === 501 || DECLARED_UNAVAILABLE.has(error.code)) {
      return <Notice heading={`${capability} is not enabled`}
                     detail="The backend explicitly reports this v3 capability as not enabled. No legacy fallback was used."
                     technical={technical} onRetry={onRetry} />;
    }
    if (isInterfaceFailure(error.code)) {
      return <Notice heading={`${capability} request failed`}
                     detail="The interface answered with an error that carries no machine-readable code, so nothing can be concluded about the capability itself. No legacy fallback was used."
                     technical={technical} onRetry={onRetry} />;
    }
    if (error.status === 404 || error.code === "RESOURCE_NOT_FOUND") {
      // v3 刻意把"不存在"与"当前身份无权得知其存在"合并成一个 404（反探测），所以这里
      // 只能说拿不到资源，不能推断部署缺了什么，也不能暗示用户一定没有权限。
      return <Notice heading={`${capability} is not available`}
                     detail="The server returned no such resource for this account. It may be absent, or hidden from you; the response alone does not say which. No legacy fallback was used."
                     technical={technical} onRetry={onRetry} />;
    }
    if (error.status >= 500) {
      return <Notice heading={`${capability} could not be loaded`}
                     detail="The service failed while handling this request. That is a runtime fault, not a statement about what is deployed. No legacy fallback was used."
                     technical={technical} onRetry={onRetry} />;
    }
    // 409 / 412 / 422 / 429 等：业务结论仍由各自的 code 表达，这里只保留技术细节。
    return <p role="alert" className="inline-error">{technical}</p>;
  }
  const message = error instanceof Error ? error.message : "Request failed.";
  return <p role="alert" className="inline-error">{message}</p>;
}
