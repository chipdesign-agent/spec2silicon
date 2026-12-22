"""统一异常类型。

所有异常都携带稳定的 ``code`` 字符串，便于 API 层、日志与 Artifact 报告统一呈现。
红线 2：工具缺失、许可证不可用必须映射到明确的状态，不得静默降级为"成功"。
"""

from __future__ import annotations

from typing import Any


class ChipDesignError(Exception):
    """项目内所有异常的基类。"""

    code: str = "CHIPDESIGN_ERROR"
    http_status: int = 500

    def __init__(self, message: str, **context: Any) -> None:
        super().__init__(message)
        self.message = message
        self.context: dict[str, Any] = context

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.context:
            payload["context"] = self.context
        return payload

    def public_dict(self) -> dict[str, Any]:
        """HTTP 响应用的公开投影：结构与 ``to_dict`` 一致，但抹掉路径/摘要/端点等内部细节。

        内部语义（日志、数据库、run 记录）仍用 :meth:`to_dict`，两者互不替代。
        """

        from app.security.redaction import public_error_payload

        return public_error_payload(self.code, self.message, self.context)

    def __str__(self) -> str:  # pragma: no cover - 便于人工阅读
        if not self.context:
            return f"[{self.code}] {self.message}"
        detail = ", ".join(f"{k}={v!r}" for k, v in sorted(self.context.items()))
        return f"[{self.code}] {self.message} ({detail})"


# --------------------------------------------------------------------------- 配置


class ConfigurationError(ChipDesignError):
    """环境变量或运行配置缺失/非法。"""

    code = "CONFIGURATION_ERROR"
    http_status = 500


# --------------------------------------------------------------------------- 模型


class SpecValidationError(ChipDesignError):
    """Specification 结构化校验失败（LLM 输出或人工输入）。"""

    code = "SPEC_VALIDATION_ERROR"
    http_status = 422


# --------------------------------------------------------------------------- Artifact


class ArtifactError(ChipDesignError):
    """Artifact 存取相关错误。"""

    code = "ARTIFACT_ERROR"


class ArtifactNotFoundError(ArtifactError):
    code = "ARTIFACT_NOT_FOUND"
    http_status = 404


class ArtifactIntegrityError(ArtifactError):
    """checksum 与内容不一致，或元数据被篡改。"""

    code = "ARTIFACT_INTEGRITY_ERROR"


class ArtifactNameError(ArtifactError):
    """Artifact 名称非法（防目录穿越）。"""

    code = "ARTIFACT_NAME_ERROR"
    http_status = 400


class StorageBackendError(ArtifactError):
    """远程存储（MinIO / MySQL）不可用或写失败。

    红线：远程存储配置了就必须真的写进去；写失败一律抛错，不得"本地成功即宣告成功"。
    """

    code = "STORAGE_BACKEND_ERROR"
    http_status = 503


# --------------------------------------------------------------------------- 执行器


class CommandNotAllowedError(ChipDesignError):
    """命令或参数不在白名单内（红线 5）。"""

    code = "COMMAND_NOT_ALLOWED"
    http_status = 403


# --------------------------------------------------------------------------- EDA 工具


class ToolError(ChipDesignError):
    code = "TOOL_ERROR"
    http_status = 503


class ToolNotInstalledError(ToolError):
    """可执行文件不存在（NOT_INSTALLED）。"""

    code = "NOT_INSTALLED"


class LicenseUnavailableError(ToolError):
    """商业工具许可证不可用（LICENSE_UNAVAILABLE）。"""

    code = "LICENSE_UNAVAILABLE"


class UnsupportedToolError(ToolError):
    """工具存在但版本/功能不满足要求（UNSUPPORTED）。"""

    code = "UNSUPPORTED"


class IsolationUnavailableError(ChipDesignError):
    """要求 Docker 隔离但 daemon 不可用。"""

    code = "ISOLATION_UNAVAILABLE"
    http_status = 503


# --------------------------------------------------------------------------- 协议网关


class EndpointDeniedError(ChipDesignError):
    """外部 endpoint 未获批准或违反 SSRF 策略（默认拒绝）。"""

    code = "ENDPOINT_DENIED"
    http_status = 403


class GatewayRateLimitedError(ChipDesignError):
    """协议网关限流（每个 endpoint 独立令牌桶）。"""

    code = "GATEWAY_RATE_LIMITED"
    http_status = 429


class GatewayCircuitOpenError(ChipDesignError):
    """断路器打开：目标连续失败后暂时不再连接。"""

    code = "GATEWAY_CIRCUIT_OPEN"
    http_status = 503


class GatewayCallError(ChipDesignError):
    """外部调用失败（超时/连接/TLS/响应非法），不是验证结论。"""

    code = "GATEWAY_CALL_FAILED"
    http_status = 502


# --------------------------------------------------------------------------- 结果证据


class ResultEvidenceError(ChipDesignError):
    """结果证据（results.xml / coverage.dat / sby status / 报告）缺失或不可解析。"""

    code = "RESULT_EVIDENCE_ERROR"
    http_status = 502


class SimulationResultError(ResultEvidenceError):
    code = "SIMULATION_RESULT_INVALID"


class ExternalReportUnverifiedError(ResultEvidenceError):
    """外部后端回了成功，但没有可解析的原生 results.xml（不得判 PASS）。

    典型来源：MCP/HTTP 桥只回了 ``{"status": "PASS"}``、exit 0 或截断的 XML。
    该结论只能记为"外部报告（未校验）"，与真实仿真 PASS 分开归档。
    """

    code = "EXTERNAL_REPORT_UNVERIFIED"
    http_status = 502


class CoverageReportError(ResultEvidenceError):
    code = "COVERAGE_REPORT_INVALID"


class CoverageReportMissingError(CoverageReportError):
    code = "COVERAGE_REPORT_MISSING"


class CoverageReportEmptyError(CoverageReportError):
    code = "COVERAGE_REPORT_EMPTY"


class CoverageReportFormatError(CoverageReportError):
    code = "COVERAGE_REPORT_FORMAT"


class CoverageReportMismatchError(CoverageReportError):
    code = "COVERAGE_REPORT_MISMATCH"


class CoverageExecutionError(CoverageReportError):
    code = "COVERAGE_EXECUTION_FAILED"


class CoverageTimeoutError(CoverageExecutionError):
    code = "COVERAGE_TIMEOUT"


class WaveformError(ResultEvidenceError):
    """要求波形但仿真没有产出波形文件（不得当作"已抓波形"）。"""

    code = "WAVEFORM_INVALID"


class FormalReportError(ResultEvidenceError):
    code = "FORMAL_REPORT_INVALID"


class BackendReportError(ResultEvidenceError):
    code = "BACKEND_REPORT_INVALID"


# --------------------------------------------------------------------------- LLM / 工作流


class LLMUnavailableError(ChipDesignError):
    """LLM 未配置或模式不允许调用（如 replay 下无录制响应）。"""

    code = "LLM_UNAVAILABLE"
    http_status = 503


class StructuredOutputError(ChipDesignError):
    """LLM 输出无法通过 Pydantic 结构化校验（已用尽重试）。"""

    code = "STRUCTURED_OUTPUT_INVALID"
    http_status = 502


class PromptInjectionError(ChipDesignError):
    """不可信文本里检出了提示注入痕迹（不能默默继续）。"""

    code = "PROMPT_INJECTION_DETECTED"
    http_status = 422


class SecretLeakError(ChipDesignError):
    """出向文本里检出了疑似凭据/密钥，拒绝送进模型（fail closed，不做静默脱敏）。

    与 :class:`PromptInjectionError` 的区别：那条拦"把数据当指令"，这条拦"把凭据外发"。
    检出即终止，不由 Agent 自行改写文本后继续。
    """

    code = "SECRET_LEAK_DETECTED"
    http_status = 422


class DesignGenerationError(ChipDesignError):
    """RTL 设计阶段无法产出可仿真的产物（文件缺失/越出示例目录）。"""

    code = "DESIGN_GENERATION_FAILED"


class WorkflowStateError(ChipDesignError):
    """工作流内部状态不满足节点前置条件（缺字段/字段自相矛盾）。"""

    code = "WORKFLOW_STATE_INVALID"


class StateContractError(ChipDesignError):
    """节点返回了 State 未声明的字段（LangGraph 会静默丢弃，必须先拦住）。"""

    code = "STATE_CONTRACT_VIOLATION"


# --------------------------------------------------------------------------- API


class InvalidRequestError(ChipDesignError):
    """API 请求参数非法（路径越出示例目录、文件不存在、选项互斥）。"""

    code = "INVALID_REQUEST"
    http_status = 422


class UnauthorizedError(ChipDesignError):
    """缺少或错误的 Bearer Token（仅当服务端配置了 token 时）。"""

    code = "UNAUTHORIZED"
    http_status = 401


class TooManyRunsError(ChipDesignError):
    """排队任务已达上限（超出并发能力时拒绝新任务，而不是无限堆内存）。"""

    code = "TOO_MANY_RUNS"
    http_status = 429


class ProbeBackpressureError(ChipDesignError):
    """连接探测队列已满：拒绝新的外部探测，而不是把后台线程堆到不可控。"""

    code = "PROBE_BACKPRESSURE"
    http_status = 429


# --------------------------------------------------------------------------- 企业平台


class AuthenticationError(ChipDesignError):
    """未登录、会话过期或令牌验证失败（企业模式）。"""

    code = "AUTHENTICATION_REQUIRED"
    http_status = 401


class AccessDeniedError(ChipDesignError):
    """身份有效，但不具备该作用域/动作的权限。"""

    code = "ACCESS_DENIED"
    http_status = 403


class ResourceNotFoundError(ChipDesignError):
    """对象不存在，或当前身份无权得知其存在（统一 404，避免探测）。"""

    code = "RESOURCE_NOT_FOUND"
    http_status = 404


class ConflictError(ChipDesignError):
    """版本/基线过期、幂等键内容不一致等需要客户端重新加载的冲突。"""

    code = "CONFLICT"
    http_status = 409


class PreconditionRequiredError(ChipDesignError):
    """新 IDE 契约缺少资源版本条件；旧契约不使用此错误码。"""

    code = "PRECONDITION_REQUIRED"
    http_status = 428


class PreconditionFailedError(ChipDesignError):
    """新 IDE 契约的资源版本已变化。"""

    code = "PRECONDITION_FAILED"
    http_status = 412


class NotAcceptableError(ChipDesignError):
    """客户端要求了服务端不支持的表示版本。"""

    code = "NOT_ACCEPTABLE"
    http_status = 406


class DesignBindingRequiredError(ConflictError):
    """企业作业缺少显式版本或持久化绑定。"""

    code = "DESIGN_BINDING_REQUIRED"


class DesignBindingInvalidError(ConflictError):
    """企业作业引用、绑定校验和或快照不一致。"""

    code = "DESIGN_BINDING_INVALID"


class QuotaExceededError(ChipDesignError):
    """资源或并发配额超限；默认不静默裁剪，由客户端显式确认降级。"""

    code = "QUOTA_EXCEEDED"
    http_status = 422
