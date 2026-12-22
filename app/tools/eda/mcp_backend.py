"""外部仿真后端（阶段 E4）：把 MCP/HTTP 桥的原生 ``results.xml`` 接进 v2 工作流。

判定口径（与红线 1 一致，不放宽）：

* 传输成功、外部 ``status: PASS``、exit 0 都**不是**结论；只有回传的
  ``results.xml`` 能被 :func:`assess_results_xml` 解析，才进入正常判定；
* 回传不了可解析 XML（缺字段、XML 截断、工程/验证包指纹不匹配）一律
  ``EXTERNAL_REPORT_UNVERIFIED``，不得计为 PASS；
* XML 能解析但用例失败 → 正常 FAILED（这是有效结论，不是"未校验"）；
* request/response 都不携带隐藏测试文本：外部桥按 ``verification_digest``
  自行挂载同一份验证包，响应必须回显该指纹，否则判未校验。

本模块不做网络编程之外的事：限流、断路器、SSRF 校验与调用归档全部复用
:class:`~app.protocols.gateway.ProtocolGateway`。
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.errors import (
    EndpointDeniedError,
    ExternalReportUnverifiedError,
    GatewayCallError,
    InvalidRequestError,
    SimulationResultError,
    UnsupportedToolError,
)
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.results import SimulationSummary
from app.models.rtl_bundle import RTLBundle
from app.models.workflow_contracts import content_digest
from app.observability.logging import get_logger
from app.protocols.gateway import ProtocolGateway, Transport, TransportResponse
from app.protocols.models import (
    DEFAULT_TIMEOUT_S,
    MAX_RESPONSE_BYTES,
    MAX_TIMEOUT_S,
    EndpointApproval,
    EndpointState,
    EndpointTarget,
    ProtocolKind,
)
from app.protocols.security import EndpointGuard
from app.runtime.workspace import RunWorkspace
from app.security.llm_endpoint import EndpointPolicy
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.backends import McpBridgeConfig
from app.tools.eda.cocotb_runner import SimulationRun, artifact_name, testbench_visibility
from app.tools.eda.profiles import SimulatorProfile
from app.tools.eda.results_xml import assess_results_xml

logger = get_logger("tools.eda.mcp_backend")

#: 归档执行记录里的登记入口名（只表示"一次外部仿真调用"，不是 PASS 依据）。
MCP_COMMAND_KEY = "mcp.simulate"
MCP_SIMULATE_OPERATION = "simulate"

#: 请求体上限：与 bundle 总预算一致；超限直接拒绝，不静默截断。
MAX_REQUEST_BYTES = 8 * 1024 * 1024
#: 外部桥必须回显的身份指纹（防止"跑的是别的工程/别的验证包"）。
MAX_STDOUT_CHARS = 64 * 1024


class McpSimulationFile(BaseModel):
    """随请求发出的 RTL 源文件；只含候选工程，不含隐藏测试。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=1, max_length=240)
    text: str = Field(max_length=MAX_REQUEST_BYTES)


class McpSimulationRequest(BaseModel):
    """发给外部桥的仿真请求（版本化契约；见 ``docs/execution-targets.md``）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    operation: Literal["simulate"] = MCP_SIMULATE_OPERATION
    design: str = Field(min_length=1, max_length=64)
    top: str = Field(min_length=1, max_length=128)
    parameters: dict[str, int] = Field(default_factory=dict)
    entry_file: str = Field(min_length=1, max_length=240)
    files: tuple[McpSimulationFile, ...] = ()
    verification_package: str = Field(default="legacy", max_length=32)
    verification_digest: str | None = None
    suite: str | None = None
    visibility: Literal["visible", "hidden"] = "visible"
    seed: int | None = None
    timeout_s: float = Field(default=DEFAULT_TIMEOUT_S, gt=0)
    trace_format: Literal["none"] = "none"
    bundle_digest: str | None = None
    expected_tests: int | None = Field(default=None, ge=0)
    simulator: str = Field(default="", max_length=32)


class McpSimulationResponse(BaseModel):
    """外部桥的响应；``status`` 只做记录，不参与判定。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    results_xml: str = Field(min_length=1, max_length=MAX_RESPONSE_BYTES)
    stdout: str = Field(default="", max_length=MAX_STDOUT_CHARS)
    stderr: str = Field(default="", max_length=MAX_STDOUT_CHARS)
    exit_code: int = 0
    duration_s: float = Field(default=0.0, ge=0.0)
    simulator_version: str | None = Field(default=None, max_length=80)
    bundle_digest: str | None = Field(default=None, max_length=80)
    verification_digest: str | None = Field(default=None, max_length=80)
    status: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def bounded(self) -> McpSimulationResponse:
        if len(self.results_xml.encode("utf-8")) > MAX_RESPONSE_BYTES:
            raise ValueError("results_xml 超过响应预算")
        return self


def approval_from_bridge(
    bridge: McpBridgeConfig, *, now: datetime | None = None
) -> EndpointApproval:
    """把部署配置变成已批准端点；请求体永远不参与目标选择。"""
    parts = urlsplit(bridge.uri)
    if parts.scheme not in {"https", "http"}:
        raise UnsupportedToolError("MCP 入口必须是 http(s) URL", uri_scheme=parts.scheme)
    if parts.username or parts.password or parts.query or parts.fragment:
        raise UnsupportedToolError("MCP 入口不得包含凭据、查询串或片段")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise UnsupportedToolError("MCP 入口缺少主机名")
    target = EndpointTarget(scheme=parts.scheme, host=host, port=parts.port, path=parts.path)
    moment = now or datetime.now(UTC)
    return EndpointApproval(
        endpoint_id=bridge.endpoint_id,
        protocol=ProtocolKind.MCP,
        scope=_deployment_scope(),
        target=target,
        host_allowlist=bridge.allowed_hosts or (target.host,),
        allow_private=bridge.allow_private,
        max_redirects=0,
        state=EndpointState.APPROVED,
        requested_by="deployment",
        approved_by="deployment",
        approved_at=moment,
        note="由部署配置 CDA_MCP_ENDPOINT_URI 登记；不接受请求体指定目标",
        created_at=moment,
        updated_at=moment,
    )


def _deployment_scope():
    from app.security.scope import ResourceScope

    return ResourceScope.tenant_scope("cda-local")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """外部桥不允许重定向：目标一旦固定就不跟着 3xx 走。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401, ANN001
        return None


def _default_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirect)


def _system_resolver(host: str) -> tuple[str, ...]:
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return tuple(sorted({str(item[4][0]) for item in infos}))


class BridgeHttpTransport:
    """把网关调用发到 HTTPS 桥；URL/DNS 在**发请求前**再校验一次。"""

    def __init__(
        self,
        bridge: McpBridgeConfig,
        *,
        opener: Callable[..., object] | None = None,
        resolver: Callable[[str], Sequence[str]] | None = None,
    ) -> None:
        self._bridge = bridge
        self._policy = EndpointPolicy(
            allow_private=bridge.allow_private,
            allowed_hosts=bridge.allowed_hosts,
            max_response_bytes=MAX_RESPONSE_BYTES,
        )
        # 构造期先按出站策略校验一次：非法入口在装配阶段就失败。
        self._parsed = self._policy.check_url(bridge.uri)
        self._open = opener or _default_opener().open
        self._resolve = resolver or _system_resolver

    def _verify(self) -> None:
        if not self._parsed.needs_resolution:
            return
        addresses = tuple(self._resolve(self._parsed.host))
        self._policy.check_resolved(self._parsed.host, addresses)

    def call(
        self,
        *,
        uri: str,
        headers: Mapping[str, str],
        timeout_s: float,
        body: bytes = b"",
    ) -> TransportResponse:
        if uri != self._bridge.uri:
            raise EndpointDeniedError(
                "调用目标与已批准入口不一致", endpoint=uri, approved=self._bridge.uri
            )
        self._verify()
        request = urllib.request.Request(
            uri, data=body or None, method="POST", headers=dict(headers)
        )
        try:
            with self._open(request, timeout=timeout_s) as response:  # type: ignore[union-attr]
                data = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            detail = b""
            try:
                detail = exc.read(MAX_RESPONSE_BYTES)
            except Exception:  # pragma: no cover - 读错误体失败不掩盖原始状态
                detail = b""
            return TransportResponse(
                status=exc.code,
                body=detail,
                content_type=str(exc.headers.get("content-type", ""))[:200],
                headers=_mcp_response_headers(exc.headers),
            )
        if len(data) > MAX_RESPONSE_BYTES:
            raise OSError(f"响应超过 {MAX_RESPONSE_BYTES} 字节（拒绝把截断结果当成功）")
        status = getattr(response, "status", None)
        if not isinstance(status, int):
            getcode = getattr(response, "getcode", None)
            status = getcode() if callable(getcode) else 200
        return TransportResponse(
            status=status, body=data,
            content_type=str(response.headers.get("content-type", ""))[:200],
            headers=_mcp_response_headers(response.headers),
        )


def _mcp_response_headers(headers: object) -> dict[str, str]:
    """仅把旧版 MCP 会话握手需要的响应头留在内存中。"""

    get = getattr(headers, "get", None)
    if get is None:
        return {}
    retained: dict[str, str] = {}
    for name in ("Mcp-Session-Id", "MCP-Protocol-Version"):
        value = get(name)
        if value is not None:
            retained[name.lower()] = str(value)[:256]
    return retained


@dataclass(frozen=True)
class ScriptedTransport:
    """仅用于冒烟与单测：按回调返回预设响应，不发起任何网络连接。

    名字里带 ``Scripted``，归档时必须能在运行记录里看到
    ``mcp_transport=scripted``，避免把演示结果当成真实外部执行。
    """

    responder: Callable[[bytes], TransportResponse]
    calls: list[dict[str, object]] | None = None

    def call(
        self,
        *,
        uri: str,
        headers: Mapping[str, str],
        timeout_s: float,
        body: bytes = b"",
    ) -> TransportResponse:
        if self.calls is not None:
            self.calls.append({"uri": uri, "timeout_s": timeout_s, "body": body})
        return self.responder(body)


class _CapturingTransport:
    """保留最后一次原生响应，供上层解析；网关本身只记摘要与指纹。"""

    def __init__(self, inner: Transport) -> None:
        self._inner = inner
        self.last: TransportResponse | None = None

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
        kwargs: dict[str, object] = {"uri": uri, "headers": headers, "timeout_s": timeout_s}
        if body:
            kwargs["body"] = body
        response = self._inner.call(**kwargs)  # type: ignore[arg-type]
        self.last = response
        return response


class McpBackendRunner:
    """``Runner`` 协议的外部实现：只支持仿真证据（不含波形/覆盖率/断言）。"""

    def __init__(
        self,
        *,
        store: ArtifactStore,
        profile: SimulatorProfile,
        design: str,
        gateway: ProtocolGateway,
        approval: EndpointApproval,
        transport: Transport,
        bridge: McpBridgeConfig,
        transport_label: str = "https",
    ) -> None:
        self._store = store
        self._profile = profile
        self._design = design
        self._gateway = gateway
        self._approval = approval
        self._transport: Transport = _CapturingTransport(transport)
        self._bridge = bridge
        self.transport_label = transport_label

    @property
    def endpoint_id(self) -> str:
        return self._bridge.endpoint_id

    # ------------------------------------------------------------------ 执行

    def run(
        self,
        *,
        run_id: str,
        rtl: str = "",
        seed: int | None = None,
        expected_tests: int | None = None,
        timeout_s: float | None = None,
        waves: bool = False,
        testbench: str | None = None,
        coverage: bool = False,
        assertions: Path | None = None,
        bundle: RTLBundle | None = None,
        verification_package: str = "legacy",
        verification_files: tuple[Path, ...] = (),
        verification_digest: str | None = None,
    ) -> SimulationRun:
        if waves or coverage or assertions is not None:
            raise UnsupportedToolError(
                "外部执行后端只回传仿真 results.xml；波形/覆盖率/断言不在本链路",
                waves=waves,
                coverage=coverage,
                assertions=assertions is not None,
            )
        if bundle is None or verification_digest is None:
            raise UnsupportedToolError(
                "外部执行后端要求版本化验证包与验证依赖身份（verification_digest）",
                verification_package=verification_package,
            )
        payload = McpSimulationRequest(
            design=self._design,
            top=bundle.top,
            parameters=dict(bundle.parameters),
            entry_file=bundle.entry_file,
            files=tuple(
                McpSimulationFile(
                    path=item.path,
                    text=self._store.read_bytes(item.artifact).decode("utf-8"),
                )
                for item in bundle.files
            ),
            verification_package=verification_package,
            verification_digest=verification_digest,
            suite=None if testbench is None else Path(testbench).stem,
            visibility=_visibility_of(testbench),
            seed=seed,
            timeout_s=float(timeout_s or DEFAULT_TIMEOUT_S),
            bundle_digest=bundle.digest,
            expected_tests=expected_tests,
            simulator=self._profile.simulator,
        )
        raw = json.dumps(payload.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
        encoded = raw.encode("utf-8")
        if len(encoded) > MAX_REQUEST_BYTES:
            raise InvalidRequestError(
                "外部后端请求体超过上限", size_bytes=len(encoded), limit=MAX_REQUEST_BYTES
            )
        transport = self._invoke(encoded, timeout_s=timeout_s)
        response = _parse_response(transport)
        if response.bundle_digest != bundle.digest:
            raise ExternalReportUnverifiedError(
                "外部报告未回显匹配的工程指纹",
                expected=bundle.digest,
                actual=response.bundle_digest,
            )
        if response.verification_digest != verification_digest:
            raise ExternalReportUnverifiedError(
                "外部报告未回显匹配的验证包指纹",
                expected=verification_digest,
                actual=response.verification_digest,
            )
        workspace = RunWorkspace.create("simulation", parent_run_id=run_id)
        with workspace.active():
            results_path = workspace.path / "results.xml"
            results_path.write_text(response.results_xml, encoding="utf-8")
            try:
                counts = assess_results_xml(results_path, expected_tests=expected_tests).counts
            except SimulationResultError as exc:
                raise ExternalReportUnverifiedError(
                    "外部报告的原生 results.xml 无法判读（不得判定为通过）",
                    endpoint_id=self.endpoint_id,
                    reason=exc.message,
                ) from exc
            execution = ExecutionResult(
                command_key=MCP_COMMAND_KEY,
                argv=("mcp", self.endpoint_id, MCP_SIMULATE_OPERATION),
                exit_code=response.exit_code,
                stdout=response.stdout,
                stderr=response.stderr,
                duration_s=response.duration_s,
                timed_out=False,
                cwd=None,
            )
            execution_path = workspace.path / "execution.json"
            execution_path.write_text(execution.model_dump_json(indent=2), encoding="utf-8")
            results_ref = self._store.put_bytes(
                run_id=run_id,
                name=artifact_name(self._design, Path(testbench or "external").stem, "results"),
                data=results_path.read_bytes(),
                kind=ArtifactKind.RESULTS_XML,
                media_type="application/xml",
                filename="results.xml",
            )
            log_ref = self._store.put_text(
                run_id=run_id,
                name=artifact_name(self._design, "mcp_bridge_log"),
                text=(
                    f"# endpoint: {self.endpoint_id} transport: {self.transport_label}\n"
                    f"# operation: {MCP_SIMULATE_OPERATION} external_status: {response.status}\n"
                    f"# simulator: {self._profile.simulator} "
                    f"{response.simulator_version or 'unknown'}\n"
                    f"# exit_code: {response.exit_code}\n"
                    f"===== stdout =====\n{response.stdout}\n"
                    f"===== stderr =====\n{response.stderr}\n"
                ),
                kind=ArtifactKind.LOG,
                filename="mcp_bridge.log",
            )
            configuration = {
                "schema_version": 2,
                "design": self._design,
                "top": bundle.top,
                "bundle_digest": bundle.digest,
                "verification_package": verification_package,
                "parameters": dict(bundle.parameters),
                "verification_digest": verification_digest,
                "suite": None if testbench is None else Path(testbench).stem,
                "visibility": _visibility_of(testbench),
                "seed": seed if seed is not None else 20261112,
                "coverage": False,
                "trace": "none",
                "timeout_s": timeout_s,
                "assertions": False,
                "assertions_checksum": None,
                "external_backend": {
                    "endpoint_id": self.endpoint_id,
                    "transport": self.transport_label,
                    "operation": MCP_SIMULATE_OPERATION,
                    "simulator": self._profile.simulator,
                    "simulator_version": response.simulator_version,
                },
                "results_checksum": results_ref.checksum,
                "execution_checksum": content_digest(execution_path.read_bytes()),
            }
            configuration_ref = self._store.put_json(
                run_id=run_id,
                name=artifact_name(self._design, Path(testbench or "external").stem,
                                   "run_configuration"),
                payload=configuration,
                kind=ArtifactKind.REPORT,
                filename="run_configuration.json",
            )
            summary = SimulationSummary.from_counts(
                run_id=run_id,
                design=self._design,
                simulator=self._profile.simulator,
                results_xml=results_ref,
                log=log_ref,
                counts=counts,
                expected_tests=expected_tests,
                seed=seed,
                duration_s=response.duration_s,
            )
        logger.info(
            "mcp simulation finished",
            extra={
                "endpoint_id": self.endpoint_id,
                "tests": counts.tests,
                "failures": counts.failures,
                "verdict": summary.verdict.value,
                "external_status": response.status,
            },
        )
        return SimulationRun(
            execution=execution,
            summary=summary,
            results_path=results_path,
            workspace_path=workspace.path,
            bundle_digest=bundle.digest,
            run_configuration=configuration_ref,
        )

    # ------------------------------------------------------------------ 网关

    def _invoke(self, body: bytes, *, timeout_s: float | None) -> bytes:
        budget = min(float(timeout_s or DEFAULT_TIMEOUT_S), MAX_TIMEOUT_S)
        plan = self._gateway.plan(
            self._approval,
            operation=MCP_SIMULATE_OPERATION,
            timeout_s=budget,
            secret_ref=self._bridge.secret_ref,
        )
        result = self._gateway.execute(
            plan, self._transport, call_id=uuid.uuid4().hex, payload=body
        )
        if not result.transported:
            raise GatewayCallError(
                "外部仿真后端调用失败（传输层未成功，不构成验证结论）",
                endpoint_id=result.endpoint_id,
                failure=None if result.failure is None else result.failure.value,
                detail=result.detail,
            )
        captured = self._transport
        assert isinstance(captured, _CapturingTransport)
        if captured.last is None:  # pragma: no cover - 网关成功必有响应
            raise ExternalReportUnverifiedError(
                "外部后端没有返回任何响应体", endpoint_id=result.endpoint_id
            )
        return bytes(captured.last.body)


def _parse_response(body: bytes) -> McpSimulationResponse:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExternalReportUnverifiedError(
            "外部后端响应不是 UTF-8 JSON（不得判定为通过）"
        ) from exc
    try:
        return McpSimulationResponse.model_validate(payload)
    except ValidationError as exc:
        raise ExternalReportUnverifiedError(
            "外部后端响应缺少可校验的原生 results.xml",
            problems=len(exc.errors()),
        ) from exc


def _visibility_of(testbench: str | None) -> Literal["visible", "hidden"]:
    return testbench_visibility(testbench)


def build_bridge_runner(
    *,
    store: ArtifactStore,
    profile: SimulatorProfile,
    design: str,
    bridge: McpBridgeConfig,
    transport: Transport | None = None,
    guard: EndpointGuard | None = None,
    transport_label: str | None = None,
) -> McpBackendRunner:
    """装配外部后端；入口非法在装配期就失败，不拖到第一次仿真。"""

    resolved_transport = transport or BridgeHttpTransport(bridge)
    label = transport_label or (
        "scripted" if isinstance(resolved_transport, ScriptedTransport) else "https"
    )
    return McpBackendRunner(
        store=store,
        profile=profile,
        design=design,
        gateway=ProtocolGateway(guard=guard),
        approval=approval_from_bridge(bridge),
        transport=resolved_transport,
        bridge=bridge,
        transport_label=label,
    )


__all__ = [
    "MCP_COMMAND_KEY",
    "MCP_SIMULATE_OPERATION",
    "BridgeHttpTransport",
    "McpBackendRunner",
    "McpSimulationFile",
    "McpSimulationRequest",
    "McpSimulationResponse",
    "ScriptedTransport",
    "approval_from_bridge",
    "build_bridge_runner",
]
