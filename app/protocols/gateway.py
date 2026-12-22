"""协议网关（E 批）：限流、断路器、凭据解引用与调用归档。

这个模块负责把"审批过的 endpoint + 固定目标"变成一次受控调用，并明确：

* 传输 success / exit 0 / 外部 JSON ``PASS`` **不是**验证结论；本模块只产出
  ``transported`` 位与原生报告引用，PASS 仍由原生解析器决定；
* 超时、连接、TLS、响应过大都映射为明确的 ``GatewayFailure``，不静默重试；
* 每个 endpoint 独立令牌桶与断路器；限流/断路器打开直接抛错，不排队阻塞；
* 真正的 HTTP/MCP 客户端由部署层以 :class:`Transport` 注入，本模块不发起
  任何网络连接，也不读取环境变量以外的配置。
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from pydantic import Field

from app.errors import (
    GatewayCircuitOpenError,
    GatewayRateLimitedError,
    InvalidRequestError,
)
from app.protocols.models import (
    DEFAULT_TIMEOUT_S,
    MAX_RESPONSE_BYTES,
    MAX_TIMEOUT_S,
    MIN_TIMEOUT_S,
    OPERATION_PATTERN,
    CircuitPolicy,
    CircuitState,
    EndpointApproval,
    EndpointDecision,
    EndpointTarget,
    FrozenModel,
    GatewayCallResult,
    GatewayFailure,
    ProtocolKind,
    RateLimitPolicy,
)
from app.protocols.security import (
    EndpointGuard,
    EnvSecretResolver,
    SecretValue,
    redact_secret,
)


class TransportResponse(FrozenModel):
    """传输层原始响应；body 作为不可信数据，交给上层解析器。"""

    status: int = Field(ge=100, le=599)
    body: bytes = b""
    content_type: str = Field(default="", max_length=200)
    # Only protocol session/version headers are retained for a legacy MCP
    # handshake. The gateway never archives response headers.
    headers: dict[str, str] = Field(default_factory=dict, max_length=4)


class Transport(Protocol):
    """部署层注入的客户端协议（HTTP/MCP/RPC/Agent 共用）。

    ``body`` 是已由上层校验过的请求体（例如 MCP 仿真请求）；只读调用可以不给。
    实现方只负责传输，不得解析或据此给出验证结论。
    """

    def call(
        self,
        *,
        uri: str,
        headers: Mapping[str, str],
        timeout_s: float,
        body: bytes = b"",
    ) -> TransportResponse: ...


class TokenBucket:
    """令牌桶；``now`` 为单调时钟秒数，由调用方注入以便测试。"""

    def __init__(self, policy: RateLimitPolicy, *, now: float) -> None:
        self._policy = policy
        self._tokens = float(policy.capacity)
        self._updated = now

    @property
    def tokens(self) -> float:
        return self._tokens

    def try_acquire(self, now: float) -> bool:
        if now < self._updated:
            # 时钟回拨：保守重置，避免瞬间放出大量令牌。
            self._updated = now
        elapsed = max(0.0, now - self._updated)
        self._tokens = min(
            float(self._policy.capacity),
            self._tokens + elapsed * self._policy.refill_per_s,
        )
        self._updated = now
        if self._tokens >= 1.0:
            self._tokens -= 1.0
            return True
        return False


class CircuitBreaker:
    """连续失败打开；冷却后半开，命中成功配额才恢复。"""

    def __init__(self, policy: CircuitPolicy, *, now: float) -> None:
        self._policy = policy
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self._probes = 0

    @property
    def state(self) -> CircuitState:
        return self._state

    def allow(self, now: float) -> bool:
        if self._state is CircuitState.OPEN:
            if now - self._opened_at >= self._policy.open_s:
                self._state = CircuitState.HALF_OPEN
                self._probes = 0
                return True
            return False
        return True

    def record_success(self, now: float) -> None:
        if self._state is CircuitState.HALF_OPEN:
            self._probes += 1
            if self._probes >= self._policy.half_open_successes:
                self._state = CircuitState.CLOSED
                self._failures = 0
            return
        self._failures = 0

    def record_failure(self, now: float) -> None:
        if self._state is CircuitState.HALF_OPEN:
            self._state = CircuitState.OPEN
            self._opened_at = now
            self._failures = self._policy.failure_threshold
            self._probes = 0
            return
        self._failures += 1
        if self._failures >= self._policy.failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = now


@dataclass(frozen=True)
class CallPlan:
    """一次已校验的调用计划；secret 只保留引用名，执行时才解引用。"""

    approval: EndpointApproval
    target: EndpointTarget
    operation: str
    timeout_s: float
    decision: EndpointDecision
    secret_ref: str | None = None

    @property
    def endpoint_id(self) -> str:
        return self.approval.endpoint_id

    @property
    def protocol(self) -> ProtocolKind:
        return self.approval.protocol

    @property
    def uri(self) -> str:
        return self.target.uri


class ProtocolGateway:
    """受控调用编排：校验 → 限流 → 断路器 → 传输 → 结果归档。"""

    def __init__(
        self,
        *,
        guard: EndpointGuard | None = None,
        secrets: EnvSecretResolver | None = None,
        rate_limits: Mapping[str, RateLimitPolicy] | None = None,
        circuits: Mapping[str, CircuitPolicy] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._guard = guard or EndpointGuard()
        self._secrets = secrets or EnvSecretResolver()
        self._rate_limits = dict(rate_limits or {})
        self._circuits = dict(circuits or {})
        self._buckets: dict[str, TokenBucket] = {}
        self._breakers: dict[str, CircuitBreaker] = {}
        self._clock = clock

    # ------------------------------------------------------------------ 计划

    def plan(
        self,
        approval: EndpointApproval,
        *,
        operation: str,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        target: EndpointTarget | None = None,
        secret_ref: str | None = None,
        redirect_count: int = 0,
        pinned_ips: tuple[str, ...] | None = None,
        checked_at: datetime | None = None,
    ) -> CallPlan:
        """校验目标与超时；任何不合规都直接拒绝，不做默认放宽。"""

        if not OPERATION_PATTERN.match(operation):
            raise InvalidRequestError("operation 非法", operation=operation)
        if not MIN_TIMEOUT_S <= timeout_s <= MAX_TIMEOUT_S:
            raise InvalidRequestError(
                "timeout_s 超出允许范围",
                timeout_s=timeout_s,
                minimum=MIN_TIMEOUT_S,
                maximum=MAX_TIMEOUT_S,
            )
        if secret_ref is not None:
            # 提前校验引用形态，避免未批准格式进入环境变量名。
            self._secrets.env_name(secret_ref)
        decision = self._guard.require(
            approval,
            target,
            redirect_count=redirect_count,
            pinned_ips=pinned_ips,
            now=checked_at,
        )
        return CallPlan(
            approval=approval,
            target=target or approval.target,
            operation=operation,
            timeout_s=timeout_s,
            decision=decision,
            secret_ref=secret_ref,
        )

    # ------------------------------------------------------------------ 执行

    def execute(
        self,
        plan: CallPlan,
        transport: Transport,
        *,
        call_id: str,
        payload: bytes = b"",
        native_report: str | None = None,
        native_report_checksum: str | None = None,
        now: float | None = None,
    ) -> GatewayCallResult:
        """执行一次调用；失败不抛传输异常，而是返回带原因的归档记录。

        ``payload`` 非空时作为请求体交给 transport；只读调用维持原签名。
        """

        moment = self._now(now)
        bucket = self._bucket(plan.endpoint_id)
        if not bucket.try_acquire(moment):
            raise GatewayRateLimitedError(
                "endpoint 触发限流", endpoint_id=plan.endpoint_id
            )
        breaker = self._breaker(plan.endpoint_id)
        if not breaker.allow(moment):
            raise GatewayCircuitOpenError(
                "endpoint 断路器打开", endpoint_id=plan.endpoint_id
            )

        secret = (
            self._secrets.resolve(plan.secret_ref) if plan.secret_ref is not None else None
        )
        started = self._clock()
        try:
            kwargs: dict[str, object] = {
                "uri": plan.uri,
                "headers": self._headers(secret),
                "timeout_s": plan.timeout_s,
            }
            if payload:
                kwargs["body"] = payload
            response = transport.call(**kwargs)  # type: ignore[arg-type]
        except TimeoutError:
            breaker.record_failure(moment)
            return self._failed(
                plan,
                call_id=call_id,
                failure=GatewayFailure.TIMEOUT,
                detail="调用超时",
                started=started,
            )
        except OSError as exc:
            breaker.record_failure(moment)
            failure = (
                GatewayFailure.TLS
                if "ssl" in str(exc).lower() or "tls" in str(exc).lower()
                else GatewayFailure.CONNECTION
            )
            return self._failed(
                plan,
                call_id=call_id,
                failure=failure,
                detail=redact_secret(str(exc)[:200], secret),
                started=started,
            )

        duration_ms = max(0, int((self._clock() - started) * 1000))
        body = bytes(response.body)
        if len(body) > MAX_RESPONSE_BYTES:
            breaker.record_failure(moment)
            return self._failed(
                plan,
                call_id=call_id,
                failure=GatewayFailure.RESPONSE_TOO_LARGE,
                detail=f"响应超过 {MAX_RESPONSE_BYTES} 字节",
                started=started,
                duration_ms=duration_ms,
            )

        digest = "sha256:" + hashlib.sha256(body).hexdigest()
        failure = _status_failure(response.status)
        if failure is None:
            breaker.record_success(moment)
            return GatewayCallResult(
                call_id=call_id,
                endpoint_id=plan.endpoint_id,
                protocol=plan.protocol,
                target_uri=plan.uri,
                transported=True,
                exit_code=response.status,
                duration_ms=duration_ms,
                response_digest=digest,
                native_report=native_report,
                native_report_checksum=native_report_checksum,
                detail="传输成功；等待原生报告解析，不构成 PASS",
            )

        if failure is GatewayFailure.INTERNAL:
            breaker.record_failure(moment)
        return self._failed(
            plan,
            call_id=call_id,
            failure=failure,
            detail=_body_snippet(body, secret),
            started=started,
            duration_ms=duration_ms,
            exit_code=response.status,
            digest=digest,
            secret=secret,
        )

    # ------------------------------------------------------------------ 内部

    def _now(self, value: float | None) -> float:
        return self._clock() if value is None else value

    def _bucket(self, endpoint_id: str) -> TokenBucket:
        bucket = self._buckets.get(endpoint_id)
        if bucket is None:
            policy = self._rate_limits.get(endpoint_id, RateLimitPolicy())
            bucket = TokenBucket(policy, now=self._clock())
            self._buckets[endpoint_id] = bucket
        return bucket

    def _breaker(self, endpoint_id: str) -> CircuitBreaker:
        breaker = self._breakers.get(endpoint_id)
        if breaker is None:
            policy = self._circuits.get(endpoint_id, CircuitPolicy())
            breaker = CircuitBreaker(policy, now=self._clock())
            self._breakers[endpoint_id] = breaker
        return breaker

    def _headers(self, secret: SecretValue | None) -> dict[str, str]:
        headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "user-agent": "cda-gateway/1",
        }
        if secret is not None:
            headers["authorization"] = f"Bearer {secret.reveal()}"
        return headers

    def _failed(
        self,
        plan: CallPlan,
        *,
        call_id: str,
        failure: GatewayFailure,
        detail: str,
        started: float,
        duration_ms: int | None = None,
        exit_code: int | None = None,
        digest: str | None = None,
        secret: SecretValue | None = None,
    ) -> GatewayCallResult:
        elapsed = (
            duration_ms
            if duration_ms is not None
            else max(0, int((self._clock() - started) * 1000))
        )
        return GatewayCallResult(
            call_id=call_id,
            endpoint_id=plan.endpoint_id,
            protocol=plan.protocol,
            target_uri=plan.uri,
            transported=False,
            exit_code=exit_code,
            duration_ms=elapsed,
            response_digest=digest,
            failure=failure,
            detail=redact_secret(detail, secret)[:500],
        )


def _status_failure(status: int) -> GatewayFailure | None:
    if 200 <= status < 300:
        return None
    if status == 401:
        return GatewayFailure.UNAUTHORIZED
    if status == 403:
        return GatewayFailure.FORBIDDEN
    if status == 429:
        return GatewayFailure.RATE_LIMITED
    if status >= 500:
        return GatewayFailure.INTERNAL
    return GatewayFailure.INVALID_RESPONSE


def _body_snippet(body: bytes, secret: SecretValue | None) -> str:
    text = body[:300].decode("utf-8", errors="replace")
    return redact_secret(text, secret)


__all__ = [
    "CallPlan",
    "CircuitBreaker",
    "ProtocolGateway",
    "TokenBucket",
    "Transport",
    "TransportResponse",
]
