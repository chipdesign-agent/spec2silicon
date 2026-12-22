"""远程 EDA Provider 的统一 Adapter 契约与 MCP 桥实现（方案 §5.4）。

七个动作一套词汇：``discover / submit / query / cancel / logs / collect / recover``。
每个动作返回一个带 :class:`AdapterStatus` 的结果对象，**没有** "PASS" 这个词：
执行结论只能来自 :func:`app.tools.eda.results_xml.assess_results_xml` 解析出的
``results.xml``（红线 1/9），本模块至多说"拿到了可解析的原生报告"。

不得越过的边界：

* 所有网络流量只经 :class:`app.protocols.gateway.ProtocolGateway`：端点审批、SSRF
  复检、限流、断路器、凭据解引用与脱敏都在那一处做，本模块不自己 socket；
* ``submit`` 必须携带 ``input_digest`` / ``attempt_identity`` / ``fencing_token`` /
  ``idempotency_key``；超时不返回"失败"也不返回"成功"，而是 **先按幂等键回查一次**
  （:meth:`McpBridgeAdapter.recover`），仍无结论才落 :attr:`AdapterStatus.UNCERTAIN`
  ——绝不直接创建第二个远程作业；
* ``collect`` 只接受**相对路径 + 内联正文 + 摘要**，任何形如 URL 的 artifact 引用都
  按 :attr:`AdapterStatus.UNSUPPORTED` 拒绝（不跟随远程 artifact 链接）；
* ``logs`` 返回的正文先经 ``redact_secret`` 再截断，日志里不留凭据；
*  scripted 传输（测试夹具）必须在结论里留下 ``transport="scripted"`` 的指纹，
  归档不得把协议回放冒充真实现场（同 ``mcp_backend`` 的 ``mcp_transport=scripted`` 约定）。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol, Self
from uuid import uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)

from app.observability.logging import get_logger
from app.protocols.gateway import ProtocolGateway, Transport, TransportResponse
from app.protocols.models import (
    EndpointApproval,
    GatewayCallResult,
    GatewayFailure,
    ProtocolKind,
)
from app.registry.models import is_approved_adapter
from app.security.redaction import redact_text
from app.tools.eda.mcp_backend import ScriptedTransport
from app.verification.provider_models import (
    DiscoveredTool,
    LicenseState,
    ProbeFailure,
    ProbeFindings,
    ProviderTimeouts,
    RemoteProviderSpec,
)
from app.workflow.unified.models import Checksum

logger = get_logger("tools.eda.remote_adapter")

#: 远程桥的操作名（与 ``mcp_backend`` 的 ``simulate`` 并列，走同一 endpoint 审批）。
OP_DISCOVER = "discover"
OP_SUBMIT = "submit"
OP_QUERY = "query"
OP_CANCEL = "cancel"
OP_LOGS = "logs"
OP_COLLECT = "collect"
OP_RECONCILE = "reconcile"
REMOTE_OPERATIONS: frozenset[str] = frozenset({
    OP_DISCOVER, OP_SUBMIT, OP_QUERY, OP_CANCEL, OP_LOGS, OP_COLLECT, OP_RECONCILE,
})

#: 响应体积上限：与协议网关一致，超限即 UNSUPPORTED，不截断后继续判定。
MAX_REMOTE_RESPONSE = 4 * 1024 * 1024
#: 单个远程产物上限；覆盖率/波形这类大文件应由桥侧分片，不在这里放大预算。
MAX_REMOTE_FILE = 2 * 1024 * 1024
#: 一次 collect 最多带回的文件数。
MAX_REMOTE_FILES = 32
#: 日志回显上限（字符）；超出部分只留摘要，不静默丢弃整段。
MAX_LOG_CHARS = 64 * 1024

JobState = Literal["queued", "running", "succeeded", "failed", "canceled", "unknown"]
_SHA_PREFIX = "sha256:"


class AdapterStatus(StrEnum):
    """动作层面的结果；不含任何"验证通过"语义。"""

    OK = "ok"
    UNCERTAIN = "uncertain"
    NOT_INSTALLED = "not_installed"
    LICENSE_UNAVAILABLE = "license_unavailable"
    UNSUPPORTED = "unsupported"
    REJECTED = "rejected"
    FAILED = "failed"


#: 探测/动作失败归类与 AdapterStatus 的对应关系（单一事实来源）。
STATUS_TO_FAILURE: Mapping[AdapterStatus, ProbeFailure | None] = {
    AdapterStatus.OK: None,
    AdapterStatus.UNCERTAIN: ProbeFailure.UNCERTAIN,
    AdapterStatus.NOT_INSTALLED: ProbeFailure.NOT_INSTALLED,
    AdapterStatus.LICENSE_UNAVAILABLE: ProbeFailure.LICENSE_UNAVAILABLE,
    AdapterStatus.UNSUPPORTED: ProbeFailure.UNSUPPORTED,
    AdapterStatus.REJECTED: ProbeFailure.DENIED,
    AdapterStatus.FAILED: ProbeFailure.UNREACHABLE,
}

#: 反向表：一条已归类的探测结论对应哪个动作状态，避免线性反查时因多对一而飘。
_FAILURE_STATUS: Mapping[ProbeFailure, AdapterStatus] = {
    ProbeFailure.NOT_INSTALLED: AdapterStatus.NOT_INSTALLED,
    ProbeFailure.LICENSE_UNAVAILABLE: AdapterStatus.LICENSE_UNAVAILABLE,
    ProbeFailure.UNSUPPORTED: AdapterStatus.UNSUPPORTED,
    ProbeFailure.PROTOCOL_MISMATCH: AdapterStatus.UNSUPPORTED,
    ProbeFailure.DENIED: AdapterStatus.REJECTED,
    ProbeFailure.AUTH_FAILED: AdapterStatus.REJECTED,
    ProbeFailure.UNCERTAIN: AdapterStatus.UNCERTAIN,
    ProbeFailure.TIMEOUT: AdapterStatus.UNCERTAIN,
    ProbeFailure.LOST: AdapterStatus.UNCERTAIN,
    ProbeFailure.UNREACHABLE: AdapterStatus.FAILED,
}

#: 每个动作状态可接受的失败归类（一个状态可以涵盖几种成因，但不得跨家）。
STATUS_FAILURES: Mapping[AdapterStatus, frozenset[ProbeFailure]] = {
    AdapterStatus.OK: frozenset(),
    AdapterStatus.NOT_INSTALLED: frozenset({ProbeFailure.NOT_INSTALLED}),
    AdapterStatus.LICENSE_UNAVAILABLE: frozenset({ProbeFailure.LICENSE_UNAVAILABLE}),
    AdapterStatus.UNSUPPORTED: frozenset({ProbeFailure.UNSUPPORTED,
                                          ProbeFailure.PROTOCOL_MISMATCH}),
    AdapterStatus.REJECTED: frozenset({ProbeFailure.DENIED, ProbeFailure.AUTH_FAILED}),
    AdapterStatus.UNCERTAIN: frozenset({ProbeFailure.UNCERTAIN, ProbeFailure.TIMEOUT,
                                        ProbeFailure.LOST}),
    AdapterStatus.FAILED: frozenset({ProbeFailure.UNREACHABLE}),
}

#: 网关失败归类 → 动作状态：超时/结果未知不能写成失败，也不能写成成功。
_GATEWAY_STATUS: Mapping[GatewayFailure, AdapterStatus] = {
    GatewayFailure.TIMEOUT: AdapterStatus.UNCERTAIN,
    GatewayFailure.CONNECTION: AdapterStatus.FAILED,
    GatewayFailure.TLS: AdapterStatus.FAILED,
    GatewayFailure.INTERNAL: AdapterStatus.FAILED,
    GatewayFailure.UNAUTHORIZED: AdapterStatus.REJECTED,
    GatewayFailure.FORBIDDEN: AdapterStatus.REJECTED,
    GatewayFailure.INVALID_RESPONSE: AdapterStatus.UNSUPPORTED,
    GatewayFailure.RESPONSE_TOO_LARGE: AdapterStatus.UNSUPPORTED,
    GatewayFailure.RATE_LIMITED: AdapterStatus.REJECTED,
    GatewayFailure.CIRCUIT_OPEN: AdapterStatus.REJECTED,
}

_FROZEN = ConfigDict(frozen=True, extra="forbid")


class RemoteFile(BaseModel):
    """``collect`` 带回的一个产物：只允许相对路径 + 内联正文 + 摘要。"""

    model_config = _FROZEN

    name: str = Field(min_length=1, max_length=128)
    content: str = Field(default="", max_length=MAX_REMOTE_FILE)
    checksum: Checksum
    media_type: str = Field(default="application/octet-stream", max_length=128)

    @field_validator("name")
    @classmethod
    def _relative_only(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate or candidate.startswith("/") or ".." in candidate:
            raise ValueError("远程产物名必须是登记目录内的相对路径")
        if "://" in candidate or candidate.lower().startswith(("http:", "https:", "file:", "s3:")):
            raise ValueError("禁止通过远程 URL 引用产物")
        return candidate

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.content and f"{_SHA_PREFIX}{_sha(self.content)}" != self.checksum:
            raise ValueError("远程产物正文与 checksum 不符")
        return self


class DiscoverResult(BaseModel):
    model_config = _FROZEN

    status: AdapterStatus
    findings: ProbeFindings
    detail: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _agree(self) -> Self:
        if self.status is AdapterStatus.OK and not self.findings.grants_capabilities:
            raise ValueError("discover=ok 但探测结论不足以批准能力")
        if self.status is not AdapterStatus.OK and self.findings.tools:
            raise ValueError("未通过的 discover 不得携带已发现工具")
        allowed = STATUS_FAILURES.get(self.status, frozenset())
        if self.status is not AdapterStatus.OK and self.findings.failure not in allowed:
            raise ValueError("discover 的失败归类与状态不一致")
        return self


class SubmitRequest(BaseModel):
    """一次远程提交的全部身份；桥侧必须原样回显，否则视为不可信报告。"""

    model_config = _FROZEN

    schema_version: Literal[1] = 1
    operation: Literal["submit"] = OP_SUBMIT
    design: str = Field(min_length=1, max_length=64)
    top: str = Field(min_length=1, max_length=128)
    entry_file: str = Field(min_length=1, max_length=240)
    files: tuple[tuple[str, str], ...] = Field(default=(), max_length=64)
    verification_entry_file: str | None = Field(default=None, max_length=240)
    verification_assets: tuple[tuple[str, str, str], ...] = Field(default=(), max_length=64)
    bundle_digest: Checksum
    verification_digest: Checksum
    input_digest: Checksum
    attempt_identity: Checksum
    fencing_token: int = Field(ge=1)
    idempotency_key: str = Field(min_length=8, max_length=191)
    expected_tests: int | None = Field(default=None, ge=0)
    timeout_s: float = Field(gt=0, le=7200)

    @model_validator(mode="after")
    def _verification_manifest(self) -> Self:
        if self.verification_entry_file is not None:
            from app.models.rtl_bundle import logical_path

            logical_path(self.verification_entry_file)
        paths: set[str] = set()
        for path, role, checksum in self.verification_assets:
            from app.models.rtl_bundle import logical_path

            logical_path(path)
            if path in paths or role not in {
                "testbench", "reference_model", "assertions", "constraints", "support",
            }:
                raise ValueError("verification manifest has a duplicate path or unknown role")
            if not checksum.startswith(_SHA_PREFIX) or len(checksum) != 71:
                raise ValueError("verification manifest checksum is invalid")
            paths.add(path)
        if self.verification_entry_file is not None and self.verification_entry_file not in paths:
            raise ValueError("verification entry must be present in the pinned manifest")
        return self

    def body(self) -> bytes:
        return json.dumps(
            self.model_dump(mode="json"), ensure_ascii=False, sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")


class SubmitResult(BaseModel):
    model_config = _FROZEN

    status: AdapterStatus
    remote_job_id: str | None = Field(default=None, max_length=191)
    #: 桥侧回显的 attempt 身份；与请求不一致即为不可信（可能是别人的作业）。
    echoed_identity: Checksum | None = None
    response: GatewayCallResult | None = None
    detail: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _agree(self) -> Self:
        if self.status is AdapterStatus.OK and self.remote_job_id is None:
            raise ValueError("submit=ok 必须带回 remote_job_id")
        if self.status is AdapterStatus.UNCERTAIN and self.echoed_identity is not None:
            raise ValueError("结果未定时不能声称桥侧已确认 attempt 身份")
        return self


class QueryResult(BaseModel):
    model_config = _FROZEN

    status: AdapterStatus
    remote_job_id: str = Field(min_length=1, max_length=191)
    state: JobState = "unknown"
    exit_code: int | None = None
    native_report: str | None = Field(default=None, max_length=128)
    native_report_checksum: Checksum | None = None
    detail: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _agree(self) -> Self:
        if (self.native_report is None) != (self.native_report_checksum is None):
            raise ValueError("原生报告必须同时给出名称与 checksum")
        if self.status is AdapterStatus.OK and self.state == "succeeded" and self.native_report is None:
            raise ValueError("声称成功却没原生报告的动作不能标成 ok")
        return self

    @property
    def evidence_ready(self) -> bool:
        return self.native_report is not None and self.native_report_checksum is not None


class CancelResult(BaseModel):
    model_config = _FROZEN

    status: AdapterStatus
    remote_job_id: str = Field(min_length=1, max_length=191)
    cancelled: StrictBool = False
    detail: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _agree(self) -> Self:
        if self.cancelled and self.status is not AdapterStatus.OK:
            raise ValueError("只有成功的 cancel 才能声明作业已取消")
        return self


class LogsResult(BaseModel):
    model_config = _FROZEN

    status: AdapterStatus
    remote_job_id: str = Field(min_length=1, max_length=191)
    text: str = Field(default="", max_length=MAX_LOG_CHARS)
    truncated: StrictBool = False
    digest: Checksum | None = None
    detail: str = Field(default="", max_length=500)


class CollectResult(BaseModel):
    model_config = _FROZEN

    status: AdapterStatus
    remote_job_id: str = Field(min_length=1, max_length=191)
    files: tuple[RemoteFile, ...] = Field(default=(), max_length=MAX_REMOTE_FILES)
    #: 桥侧回显的输入摘要；不一致说明拿到的不是本次 attempt 的产物。
    echoed_input_digest: Checksum | None = None
    detail: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _agree(self) -> Self:
        if self.status is AdapterStatus.OK and not self.files:
            raise ValueError("collect=ok 至少要带回一份原生报告")
        names = [item.name for item in self.files]
        if len(set(names)) != len(names):
            raise ValueError("远程产物名称不能重复")
        return self


class RecoverResult(BaseModel):
    """按 attempt 身份回查到的远程作业集合（可能为空 —— 桥侧确实没收到过）。"""

    model_config = _FROZEN

    status: AdapterStatus
    jobs: tuple[QueryResult, ...] = Field(default=(), max_length=8)
    #: True 表示回查给出了确定结论（存在或明确不存在），可以据此决定是否重提。
    reconciled: StrictBool = False
    detail: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _agree(self) -> Self:
        if len({item.remote_job_id for item in self.jobs}) != len(self.jobs):
            raise ValueError("回查到的远程作业身份不能重复")
        if self.status is not AdapterStatus.OK and self.reconciled:
            raise ValueError("未成功的 reconcile 不能声明已定论")
        return self


@dataclass(frozen=True)
class ProviderContext:
    """一次 provider 调用需要的东西：审批、超时、身份。**不含凭据明文**。"""

    tenant_id: str
    provider_id: str
    provider_version_id: str
    spec: RemoteProviderSpec
    approval: EndpointApproval
    protocol: ProtocolKind

    def __post_init__(self) -> None:
        if self.approval.endpoint_id != self.spec.endpoint_id:
            raise ValueError("端点审批与 provider 登记的 endpoint_id 不一致")
        if self.approval.target.uri != self.spec.endpoint:
            raise ValueError("端点审批的目标与 provider 登记的 endpoint 不一致")

    @property
    def timeouts(self) -> ProviderTimeouts:
        """超时只来自已登记的 spec，调用方不能绕过登记临时放宽预算。"""

        return self.spec.timeouts


class RemoteEDAAdapter(Protocol):
    """三个商业 Adapter 与 MCP 桥共用的七动作契约。"""

    def discover(self, ctx: ProviderContext) -> DiscoverResult: ...

    def submit(self, ctx: ProviderContext, request: SubmitRequest) -> SubmitResult: ...

    def query(self, ctx: ProviderContext, remote_job_id: str) -> QueryResult: ...

    def cancel(self, ctx: ProviderContext, remote_job_id: str) -> CancelResult: ...

    def logs(self, ctx: ProviderContext, remote_job_id: str) -> LogsResult: ...

    def collect(self, ctx: ProviderContext, remote_job_id: str,
                *, expected_names: Sequence[str] = ()) -> CollectResult: ...

    def recover(self, ctx: ProviderContext, *, idempotency_key: str,
                attempt_identity: Checksum) -> RecoverResult: ...


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _mask_values(text: str, values: Sequence[str]) -> str:
    """把已知凭据物料替成 ``***``；长值先替，避免短值先命中后留下碎片。"""

    scrubbed = text
    for value in sorted({item for item in values if item}, key=len, reverse=True):
        scrubbed = scrubbed.replace(value, "***")
    return scrubbed


class _CapturingBridge:
    """保留最后一次原生响应体，并记住本次请求带过的凭据物料。

    网关本身只归档摘要，正向通道必须自己拿正文；而日志/错误里最容易泄漏的
    就是网关写进请求头的 ``Bearer <secret>``，所以这里把凭据值留在内存里
    只用于掩蔽，**永不**返回给调用方。每次 :meth:`call` 前先清空，避免上一个
    调用的残留正文被当成这次的结果。
    """

    def __init__(self, inner: Transport) -> None:
        self._inner = inner
        self.last: TransportResponse | None = None
        self.credentials: tuple[str, ...] = ()
        self.operation = ""

    @property
    def inner(self) -> Transport:
        return self._inner

    def call(
        self,
        *,
        uri: str,
        headers: Mapping[str, str],
        timeout_s: float,
        body: bytes = b"",
    ) -> TransportResponse:
        self.last = None
        self.credentials = _sensitive_header_values(headers)
        # 同一批准 URL 的 query/cancel/logs/collect 正文相同，必须显式传递动作。
        if self.operation not in REMOTE_OPERATIONS:
            raise ValueError("远程 EDA 动作未设置")
        wire_headers = {**headers, "x-cda-operation": self.operation}
        kwargs: dict[str, object] = {"uri": uri, "headers": wire_headers, "timeout_s": timeout_s}
        if body:
            kwargs["body"] = body
        response = self._inner.call(**kwargs)  # type: ignore[arg-type]
        self.last = response
        return response


#: 可能携带凭据的请求头名（网关只写 ``authorization``，这里多防一层）。
_SENSITIVE_HEADERS = frozenset({
    "authorization", "proxy-authorization", "x-api-key", "apikey", "api-key",
    "x-auth-token", "token", "secret", "cookie",
})


def _sensitive_header_values(headers: Mapping[str, str]) -> tuple[str, ...]:
    """抽需掩蔽的值：整值与去掉 scheme 后的值都算（桥可能只回显后半段）。"""

    values: list[str] = []
    for key, value in headers.items():
        if str(key).lower() not in _SENSITIVE_HEADERS:
            continue
        raw = str(value or "").strip()
        if len(raw) < 4:
            continue
        values.append(raw)
        parts = raw.split()
        if len(parts) == 2 and parts[1] and parts[1] != raw:
            values.append(parts[1])
    return tuple(sorted(set(values), key=len, reverse=True))


class McpBridgeAdapter:
    """经协议网关访问远程 EDA 桥的通用实现。"""

    def __init__(
        self,
        gateway: ProtocolGateway,
        transport: Transport,
        *,
        secret_ref: str | None = None,
        call_id_factory: Callable[[], str] | None = None,
        transport_label: Literal["http", "mcp", "scripted"] | None = None,
    ) -> None:
        self._gateway = gateway
        self._capture = _CapturingBridge(transport)
        self._secret_ref = secret_ref
        self._call_id = call_id_factory or (lambda: uuid4().hex)
        #: 回放夹具必须把自己的身份带进结论，否则测试数据会被当成现场探测。
        self.transport_label: Literal["http", "mcp", "scripted"] = transport_label or (
            "scripted" if isinstance(transport, ScriptedTransport) else "http"
        )

    # ------------------------------------------------------------------ 内部

    def _call(
        self, ctx: ProviderContext, operation: str, *, timeout_s: float, body: bytes = b"",
    ) -> tuple[GatewayCallResult, bytes | None]:
        """走网关执行一次动作，同时取回响应正文（网关本身只归档摘要）。"""

        if operation not in REMOTE_OPERATIONS:
            raise ValueError(f"未知远程操作: {operation}")
        plan = self._gateway.plan(
            ctx.approval, operation=operation, timeout_s=timeout_s,
            secret_ref=ctx.spec.secret_ref or self._secret_ref,
        )
        self._capture.last = None
        self._capture.operation = operation
        result = self._gateway.execute(
            plan, self._capture, call_id=self._call_id(), payload=body,
        )
        raw = None if self._capture.last is None else bytes(self._capture.last.body)
        return result, raw or None

    def _json(
        self, ctx: ProviderContext, operation: str, *, timeout_s: float, body: bytes = b"",
    ) -> tuple[AdapterStatus, dict[str, object] | None, GatewayCallResult | None, str]:
        """调用 + 解析；把网关失败与非法载荷统一翻成状态，不猜结论。"""

        result, raw = self._call(ctx, operation, timeout_s=timeout_s, body=body)
        if result.failure is not None:
            status = _status_for_failure(result.failure)
            return status, None, result, self._mask_detail(result.detail)
        if raw is None:
            return AdapterStatus.UNSUPPORTED, None, result, "桥侧没有返回响应正文"
        if len(raw) > MAX_REMOTE_RESPONSE:
            return AdapterStatus.UNSUPPORTED, None, result, "响应超过远程预算"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            return (AdapterStatus.UNSUPPORTED, None, result,
                    f"响应不是合法 JSON: {type(exc).__name__}")
        if not isinstance(payload, dict):
            return AdapterStatus.UNSUPPORTED, None, result, "响应顶层必须是对象"
        return AdapterStatus.OK, payload, result, ""

    def _mask(self, text: str) -> str:
        """先抹本次请求的凭据物料，再做通用脱敏。

        不在这里截断：日志正文有自己的预算，随手切 500 字会把“未截断”说成假话。
        """

        scrubbed = _mask_values(text or "", self._capture.credentials)
        return redact_text(scrubbed)

    def _mask_detail(self, text: str) -> str:
        """给 ``detail`` 字段用的短版本：脱敏后硬切 500 字。"""

        return self._mask(text)[:500]

    # ------------------------------------------------------------------ 动作

    def discover(self, ctx: ProviderContext) -> DiscoverResult:
        status, payload, _, detail = self._json(
            ctx, OP_DISCOVER, timeout_s=ctx.timeouts.discover_s,
        )
        if status is not AdapterStatus.OK or payload is None:
            findings = _failed_findings(status, detail, self.transport_label)
            logger.info(
                "provider discover failed",
                extra={"run_id": ctx.provider_version_id, "provider_id": ctx.provider_id,
                       "failure": None if findings.failure is None else findings.failure.value},
            )
            return DiscoverResult(status=status, findings=findings, detail=detail)
        findings = parse_discovery_payload(
            payload, vendor=ctx.spec.vendor, transport=self.transport_label,
            mask=self._mask_detail,
        )
        logger.info(
            "provider discovery finished",
            extra={
                "run_id": ctx.provider_version_id, "provider_id": ctx.provider_id,
                "transport": self.transport_label, "tools": len(findings.tools),
                "grants_capabilities": findings.grants_capabilities,
                "ran_simulation": findings.ran_simulation,
            },
        )
        if findings.grants_capabilities:
            return DiscoverResult(status=AdapterStatus.OK, findings=findings)
        assert findings.failure is not None
        return DiscoverResult(status=_status_for_failure_code(findings.failure),
                              findings=findings, detail=findings.detail)

    def submit(self, ctx: ProviderContext, request: SubmitRequest) -> SubmitResult:
        status, payload, result, detail = self._json(
            ctx, OP_SUBMIT, timeout_s=ctx.timeouts.submit_s, body=request.body(),
        )
        if status is AdapterStatus.UNCERTAIN:
            # 提交超时时结果未知：**先按幂等键回查**，绝不直接二次提交。
            recovered = self.recover(
                ctx, idempotency_key=request.idempotency_key,
                attempt_identity=request.attempt_identity,
            )
            if recovered.reconciled and recovered.jobs:
                job = recovered.jobs[0]
                return SubmitResult(
                    status=AdapterStatus.OK, remote_job_id=job.remote_job_id,
                    echoed_identity=request.attempt_identity, response=result,
                    detail="提交超时后由回查确认作业已存在",
                )
            if recovered.reconciled and not recovered.jobs:
                return SubmitResult(
                    status=AdapterStatus.FAILED, response=result,
                    detail="回查确认桥侧没有该作业，可以安全重提",
                )
            return SubmitResult(
                status=AdapterStatus.UNCERTAIN, response=result,
                detail="提交结果未知，已回查但仍无定论；禁止二次提交",
            )
        if status is not AdapterStatus.OK or payload is None:
            return SubmitResult(status=status, response=result, detail=detail)
        job = _text(payload, "remote_job_id")
        if not job:
            return (SubmitResult(status=AdapterStatus.UNSUPPORTED, response=result,
                                 detail="桥侧没有返回 remote_job_id"))
        echoed = _text(payload, "attempt_identity")
        if echoed != request.attempt_identity:
            return (SubmitResult(status=AdapterStatus.UNSUPPORTED, remote_job_id=job,
                                 response=result,
                                 detail="桥侧回显的 attempt 身份与请求不一致"))
        return SubmitResult(status=AdapterStatus.OK, remote_job_id=job,
                            echoed_identity=echoed, response=result)

    def query(self, ctx: ProviderContext, remote_job_id: str) -> QueryResult:
        body = _job_body(remote_job_id)
        status, payload, _, detail = self._json(
            ctx, OP_QUERY, timeout_s=ctx.timeouts.query_s, body=body,
        )
        if status is not AdapterStatus.OK or payload is None:
            return QueryResult(status=status, remote_job_id=remote_job_id, detail=detail)
        return _query_from_payload(remote_job_id, payload, self._mask_detail)

    def cancel(self, ctx: ProviderContext, remote_job_id: str) -> CancelResult:
        status, payload, _, detail = self._json(
            ctx, OP_CANCEL, timeout_s=ctx.timeouts.cancel_s, body=_job_body(remote_job_id),
        )
        if status is not AdapterStatus.OK or payload is None:
            return CancelResult(status=status, remote_job_id=remote_job_id, detail=detail)
        cancelled = bool(payload.get("cancelled"))
        return CancelResult(status=AdapterStatus.OK, remote_job_id=remote_job_id,
                            cancelled=cancelled,
                            detail=self._mask_detail(_text(payload, "detail")))

    def logs(self, ctx: ProviderContext, remote_job_id: str) -> LogsResult:
        status, payload, _, detail = self._json(
            ctx, OP_LOGS, timeout_s=ctx.timeouts.query_s, body=_job_body(remote_job_id),
        )
        if status is not AdapterStatus.OK or payload is None:
            return LogsResult(status=status, remote_job_id=remote_job_id, detail=detail)
        text = str(payload.get("text") or "")
        # 先抹凭据再截断：截断点落在凭据中间也不会漏出前半段。
        cleaned = self._mask(text) or ""
        truncated = len(cleaned) > MAX_LOG_CHARS
        body = cleaned[:MAX_LOG_CHARS]
        return LogsResult(status=AdapterStatus.OK, remote_job_id=remote_job_id, text=body,
                          truncated=truncated, digest=f"{_SHA_PREFIX}{_sha(body)}",
                          detail=self._mask_detail(_text(payload, "detail")))

    def collect(self, ctx: ProviderContext, remote_job_id: str,
                *, expected_names: Sequence[str] = ()) -> CollectResult:
        status, payload, _, detail = self._json(
            ctx, OP_COLLECT, timeout_s=ctx.timeouts.collect_s, body=_job_body(remote_job_id),
        )
        if status is not AdapterStatus.OK or payload is None:
            return CollectResult(status=status, remote_job_id=remote_job_id, detail=detail)
        raw_files = payload.get("files")
        if not isinstance(raw_files, list) or not raw_files:
            return (CollectResult(status=AdapterStatus.UNSUPPORTED, remote_job_id=remote_job_id,
                                  detail="桥侧没有回传任何原生产物"))
        files: list[RemoteFile] = []
        for item in raw_files:
            if not isinstance(item, dict):
                return (CollectResult(status=AdapterStatus.UNSUPPORTED,
                                      remote_job_id=remote_job_id,
                                      detail="远程产物条目结构非法"))
            try:
                files.append(RemoteFile.model_validate(item))
            except ValidationError as exc:
                return (CollectResult(status=AdapterStatus.UNSUPPORTED,
                                      remote_job_id=remote_job_id,
                                      detail=f"远程产物被拒绝: {exc.errors()[0]['msg']}"))
        if expected_names:
            missing = [name for name in expected_names if name not in {f.name for f in files}]
            if missing:
                return (CollectResult(status=AdapterStatus.UNSUPPORTED,
                                      remote_job_id=remote_job_id,
                                      detail=f"缺少预期产物: {sorted(missing)}"))
        echoed = _text(payload, "input_digest")
        return CollectResult(status=AdapterStatus.OK, remote_job_id=remote_job_id,
                             files=tuple(files), echoed_input_digest=echoed or None)

    def recover(self, ctx: ProviderContext, *, idempotency_key: str,
                attempt_identity: Checksum) -> RecoverResult:
        body = json.dumps(
            {"idempotency_key": idempotency_key, "attempt_identity": attempt_identity},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        status, payload, _, detail = self._json(
            ctx, OP_RECONCILE, timeout_s=ctx.timeouts.query_s, body=body,
        )
        if status is not AdapterStatus.OK or payload is None:
            return RecoverResult(status=status, detail=detail)
        jobs = payload.get("jobs")
        if not isinstance(jobs, list):
            return (RecoverResult(status=AdapterStatus.UNSUPPORTED,
                                  detail="回查响应缺少 jobs 清单"))
        parsed: list[QueryResult] = []
        for item in jobs:
            if not isinstance(item, dict):
                return (RecoverResult(status=AdapterStatus.UNSUPPORTED,
                                      detail="回查作业条目结构非法"))
            job_id = _text(item, "remote_job_id")
            echoed = _text(item, "attempt_identity")
            if not job_id or echoed != attempt_identity:
                # 身份对不上就不是本次 attempt 的作业，忽略而不是当成自己的。
                continue
            parsed.append(_query_from_payload(job_id, item, self._mask_detail))
        return RecoverResult(status=AdapterStatus.OK, jobs=tuple(parsed), reconciled=True,
                             detail=self._mask_detail(_text(payload, "detail")))


def parse_discovery_payload(
    payload: Mapping[str, object], *, vendor: str, transport: Literal["http", "mcp", "scripted"],
    mask: Callable[[str], str] | None = None,
) -> ProbeFindings:
    """把桥侧 discovery 响应翻成分层事实；任何一层缺失都不往上编。"""

    reachable = bool(payload.get("reachable"))
    protocol_ok = bool(payload.get("protocol_ok")) and reachable
    auth_ok = bool(payload.get("auth_ok")) and protocol_ok
    license_raw = str(payload.get("license") or LicenseState.NOT_REPORTED.value)
    try:
        license_state = LicenseState(license_raw)
    except ValueError:
        license_state = LicenseState.NOT_REPORTED
    observed = str(payload.get("vendor") or "").strip().lower()
    tools: list[DiscoveredTool] = []
    failures: list[str] = []
    if protocol_ok and auth_ok:
        for item in payload.get("tools") or ():
            if not isinstance(item, dict):
                failures.append("tools 条目结构非法")
                continue
            adapter, parser = str(item.get("adapter") or ""), str(item.get("parser") or "")
            try:
                tools.append(DiscoveredTool(
                    name=str(item.get("name") or ""), version=str(item.get("version") or ""),
                    adapter=adapter, parser=parser,
                    stages=tuple(str(stage) for stage in item.get("stages") or ()),
                    native_report=str(item.get("native_report") or ""),
                    license_state=LicenseState(str(item.get("license") or license_raw))
                    if str(item.get("license") or license_raw) in {e.value for e in LicenseState}
                    else LicenseState.NOT_REPORTED,
                ))
            except ValidationError as exc:
                failures.append(f"工具条目被拒绝: {exc.errors()[0]['msg']}")
    detail = (mask or redact_text)(str(payload.get("detail") or ""))[:500]
    if not reachable:
        return _failed_findings(AdapterStatus.FAILED, detail or "目标不可达", transport)
    if not protocol_ok:
        return _failed_findings(AdapterStatus.UNSUPPORTED, detail or "协议未握手", transport)
    if not auth_ok:
        return _failed_findings(AdapterStatus.REJECTED, detail or "认证未通过", transport)
    if tools and not observed:
        # 桥给了工具清单却不回显品牌：这份清单无法被印证，一概不采信。
        return ProbeFindings(
            reachable=True, protocol_ok=True, auth_ok=True, license=license_state,
            tools=(), failure=ProbeFailure.PROTOCOL_MISMATCH, transport=transport,
            detail=detail or f"桥侧未回显品牌（登记的是 {vendor}），工具清单不予采信",
        )
    if license_state is LicenseState.UNAVAILABLE:
        return ProbeFindings(
            reachable=True, protocol_ok=True, auth_ok=True, license=license_state,
            observed_vendor=observed or None, tools=(),
            failure=ProbeFailure.LICENSE_UNAVAILABLE,
            detail=detail or "许可不可用", transport=transport,
        )
    if not tools:
        code = ProbeFailure.NOT_INSTALLED if payload.get("not_installed") else ProbeFailure.UNSUPPORTED
        return ProbeFindings(
            reachable=True, protocol_ok=True, auth_ok=True, license=license_state,
            observed_vendor=observed or None, tools=(), failure=code,
            detail=detail or ("; ".join(failures) or "未发现任何可用工具"),
            transport=transport,
        )
    return ProbeFindings(
        reachable=True, protocol_ok=True, auth_ok=True, license=license_state,
        observed_vendor=observed or None,
        protocol_version=(str(payload["protocol_version"])[:64]
                          if payload.get("protocol_version") else None),
        tools=tuple(tools[:16]), detail=detail, transport=transport,
    )


def approved_capabilities(findings: ProbeFindings) -> tuple[DiscoveredTool, ...]:
    """只保留 adapter/parser 仍在批准白名单里的条目（能力来源仍是 discovery）。"""

    return tuple(tool for tool in findings.tools if is_approved_adapter(tool.adapter, tool.parser))


def _query_from_payload(
    remote_job_id: str, payload: Mapping[str, object],
    mask: Callable[[str], str] | None = None,
) -> QueryResult:
    state = str(payload.get("state") or "unknown")
    if state not in {"queued", "running", "succeeded", "failed", "canceled"}:
        state = "unknown"
    report = str(payload.get("native_report") or "")
    checksum = str(payload.get("native_report_checksum") or "")
    if report and (report.startswith("/") or ".." in report or "://" in report):
        report = ""
    if checksum and not checksum.startswith(_SHA_PREFIX):
        checksum = ""
    # 引用被丢掉了就没必要留着摘要：只给一半会被当成“证据齐全”。
    if not report:
        checksum = ""
    exit_raw = payload.get("exit_code")
    # 桥自称成功却拿不出可信的报告引用：保留它的状态（不篡改事实），
    # 但这次动作记为 unsupported（不拿它当证据）。
    status = AdapterStatus.OK if report or state != "succeeded" else AdapterStatus.UNSUPPORTED
    detail = (mask or redact_text)(str(payload.get("detail") or ""))[:500]
    if status is AdapterStatus.UNSUPPORTED and not detail:
        detail = "作业自称成功，但没有可校验的原生报告引用"
    return QueryResult(
        status=status, remote_job_id=remote_job_id, state=state,  # type: ignore[arg-type]
        exit_code=None if exit_raw is None else int(exit_raw),
        native_report=report or None, native_report_checksum=checksum or None,
        detail=detail,
    )


def _failed_findings(
    status: AdapterStatus, detail: str, transport: Literal["http", "mcp", "scripted"],
) -> ProbeFindings:
    failure = STATUS_TO_FAILURE.get(status) or ProbeFailure.UNREACHABLE
    reachable = failure not in {ProbeFailure.UNREACHABLE, ProbeFailure.TIMEOUT, ProbeFailure.LOST}
    return ProbeFindings(
        reachable=reachable, protocol_ok=False, auth_ok=False, tools=(),
        failure=failure, detail=detail[:500] or failure.value, transport=transport,
    )


def _status_for_failure(failure: GatewayFailure) -> AdapterStatus:
    """网关失败→动作状态；未知归类保守地当成 FAILED，不拿它重提也不会假装已提交。"""

    return _GATEWAY_STATUS.get(failure) or AdapterStatus.FAILED


def _status_for_failure_code(failure: ProbeFailure) -> AdapterStatus:
    """结论归类→动作状态；没登记的归类一律按 FAILED，不给"通过"留口子。"""

    return _FAILURE_STATUS.get(failure) or AdapterStatus.FAILED


def _job_body(remote_job_id: str) -> bytes:
    if not remote_job_id or len(remote_job_id) > 191:
        raise ValueError("remote_job_id 非法")
    return json.dumps(
        {"remote_job_id": remote_job_id}, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _text(payload: Mapping[str, object], key: str) -> str:
    value = payload.get(key)
    return "" if value is None else str(value)


__all__ = [
    "MAX_LOG_CHARS",
    "MAX_REMOTE_FILES",
    "MAX_REMOTE_FILE",
    "MAX_REMOTE_RESPONSE",
    "OP_CANCEL",
    "OP_COLLECT",
    "OP_DISCOVER",
    "OP_LOGS",
    "OP_QUERY",
    "OP_RECONCILE",
    "OP_SUBMIT",
    "REMOTE_OPERATIONS",
    "AdapterStatus",
    "CancelResult",
    "CollectResult",
    "DiscoverResult",
    "LogsResult",
    "McpBridgeAdapter",
    "ProviderContext",
    "QueryResult",
    "RecoverResult",
    "RemoteEDAAdapter",
    "RemoteFile",
    "STATUS_FAILURES",
    "STATUS_TO_FAILURE",
    "SubmitRequest",
    "SubmitResult",
    "approved_capabilities",
    "parse_discovery_payload",
]
