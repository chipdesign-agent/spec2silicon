"""执行身份与 typed receipt 的领域契约（对应 unified_16b 的三张执行表）。

方案 §5.4 第 165 行要求 ``ExecutionReceipt`` 是 **判别联合**，本模块把它写成两个
互斥的形状，而不是一个大字典里塞满可空字段：

* :class:`LocalContainerReceipt` —— 一次本地容器执行的回执。**必须**带真实容器身份
  （``container_execution_id`` / ``image_id`` / ``command_key`` / ``trace_sha256``）；
  这些值只能来自 :mod:`app.scheduling.unified_publication` 已经落库的容器台账，
  控制器与 Worker 都不能凭空填一个 id 来蒙过发布门禁；
* :class:`RemoteProviderReceipt` —— 一次远程 provider 执行的回执。**必须**带
  provider 版本、``remote_job_id``、``input_digest``、工具身份与证据摘要；
  它没有容器身份，``container_execution_id`` 这个属性在这个类型上不存在。

为什么要费劲做判别式而不是 ``container_id: str | None``：一旦可空，"缺容器身份"
和"这是远程执行"在数据上就分不开，旧发布逻辑会把后者读成前者、或者被塞进一个
占位 id（红线 1/6）。判别联合让这种混淆在构造期就报 ``ValidationError``。

不得越过的边界：

* **没有 PASS**。:class:`AdapterStatus` 只描述"哪个动作成了/没成"，
  执行结论仍然只来自 ``results.xml`` 的解析（``app/tools/eda/results_xml``）；
* 终态不可回退：``succeeded``/``failed``/``cancelled``/``lost`` 是终点，
  迟到结果只能作为新回执追加，不能改写已终结的执行状态（方案 §7.2）；
* ``uncertain`` 是本域特有的一等状态：提交超时后**既不算失败也不算成功**，
  必须先按幂等键回查，回查仍无定论就一直留在 ``uncertain``；
* 幂等键列里只存摘要（``idempotency_key_sha256``），但回查必须能原样重放，
  所以正文留在 ``payload_json``：它是 attempt 身份派生的标识符，**不是凭据**。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import Field, ValidationError, model_validator

from app.errors import ArtifactIntegrityError, ConflictError
from app.models.rtl_bundle import text_bundle_digest
from app.security.scope import ResourceScope
from app.tools.eda.remote_adapter import AdapterStatus, SubmitRequest
from app.workflow.unified.models import Checksum, Contract, Name, StableId

#: 回执正文的 schema 版本；写侧与读侧必须同源。
RECEIPT_SCHEMA_VERSION = 1
#: 回执的通道判别式（``platform_execution_receipts.transport`` 的取值）。
TRANSPORT_LOCAL = "local_container"
TRANSPORT_REMOTE = "remote_provider"

#: 一次回执对应七个远程动作里的哪一个（``discover`` 不产生执行回执，它属于探测）。
RECEIPT_KINDS: frozenset[str] = frozenset({"submit", "query", "cancel", "collect", "recover"})
#: 只有这两类动作的 ``ok`` 回执才允许携带证据摘要。
EVIDENCE_KINDS: frozenset[str] = frozenset({"collect", "query"})

_IDENTITY_PATTERN = r"^[0-9a-zA-Z._:-]{1,191}$"
_REMOTE_DESIGN_PATTERN = r"^(?:[a-z][a-z0-9_-]{0,63}|[0-9a-f]{32})$"


class ExecutionTransport(StrEnum):
    """执行落在哪个通道上；判别联合的键。"""

    LOCAL_CONTAINER = TRANSPORT_LOCAL
    REMOTE_PROVIDER = TRANSPORT_REMOTE


class ExecutionState(StrEnum):
    """一次远程执行在数据库里的进度；不含任何"验证通过"语义。"""

    SUBMITTED = "submitted"
    RUNNING = "running"
    COLLECTING = "collecting"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNCERTAIN = "uncertain"
    LOST = "lost"


#: 终态：不可回退，迟到结果只能另开回执。
TERMINAL_STATES: frozenset[ExecutionState] = frozenset({
    ExecutionState.SUCCEEDED, ExecutionState.FAILED,
    ExecutionState.CANCELLED, ExecutionState.LOST,
})

#: 允许的状态迁移。``UNCERTAIN`` 是唯一能回到"进行中"视图的状态——因为回查可能
#: 证实作业其实一直在跑；其余状态一旦终结就只能追加证据，不再改状态。
EXECUTION_TRANSITIONS: dict[ExecutionState, frozenset[ExecutionState]] = {
    ExecutionState.SUBMITTED: frozenset({
        ExecutionState.RUNNING, ExecutionState.COLLECTING, ExecutionState.CANCELLED,
        ExecutionState.FAILED, ExecutionState.UNCERTAIN, ExecutionState.LOST,
    }),
    ExecutionState.RUNNING: frozenset({
        ExecutionState.COLLECTING, ExecutionState.CANCELLED, ExecutionState.FAILED,
        ExecutionState.UNCERTAIN, ExecutionState.LOST,
    }),
    ExecutionState.COLLECTING: frozenset({
        ExecutionState.SUCCEEDED, ExecutionState.FAILED, ExecutionState.CANCELLED,
        ExecutionState.UNCERTAIN, ExecutionState.LOST,
    }),
    ExecutionState.UNCERTAIN: frozenset({
        ExecutionState.RUNNING, ExecutionState.COLLECTING, ExecutionState.CANCELLED,
        ExecutionState.FAILED, ExecutionState.LOST,
    }),
    ExecutionState.SUCCEEDED: frozenset(),
    ExecutionState.FAILED: frozenset(),
    ExecutionState.CANCELLED: frozenset(),
    ExecutionState.LOST: frozenset(),
}


class LeaseState(StrEnum):
    """``platform_execution_leases`` 的租约视图：谁有权收尾这个远程作业。"""

    HELD = "held"
    RELEASED = "released"
    EXPIRED = "expired"


def state_allows(source: ExecutionState, target: ExecutionState) -> bool:
    """状态机判定；终态出去一律 False，由调用方翻成冲突。"""

    return target in EXECUTION_TRANSITIONS[source]


def digest_idempotency_key(value: str) -> Checksum:
    """幂等键的落库形态：只存摘要，索引与对账都按摘要做。"""

    return text_bundle_digest({"idempotency_key": value})


class ReceiptTool(Contract):
    """回执里回显的工具身份。

    与 :class:`app.verification.provider_models.DiscoveredTool` 同形但**更严**：
    这里没有 ``license_state``、也没有 ``signoff``——一次执行的回执不携带许可事实，
    更不携带签核结论（红线 9）。
    """

    name: str = Field(min_length=1, max_length=80)
    version: str = Field(min_length=1, max_length=80)
    adapter: str = Field(min_length=1, max_length=64)
    parser: str = Field(min_length=1, max_length=64)


class ReceiptHead(Contract):
    """两种回执共有的动作身份；``transport`` 由子类型钉死，不接受调用方传入。"""

    kind: Literal["submit", "query", "cancel", "collect", "recover"]
    outcome: AdapterStatus
    #: 脱敏后的一句话；正文再长也不进这里（日志预算由调用方负责）。
    detail: str = Field(default="", max_length=500)
    occurred_at: datetime
    evidence_digest: Checksum | None = None
    tool: ReceiptTool | None = None

    @model_validator(mode="after")
    def _attributable(self) -> Self:
        """带了证据就必须说清是谁产的、由哪个动作带回。

        不可归因的证据不能当成证据用（红线 1）：``submit``/``cancel``/``recover``
        只改变作业进度，它们出现证据摘要说明有人把不属于这个动作的东西塞了进来。
        """

        if self.evidence_digest is not None and self.tool is None:
            raise ValueError("证据必须点名是哪个工具产出的")
        if (self.evidence_digest is not None or self.tool is not None) \
                and self.kind not in EVIDENCE_KINDS:
            raise ValueError(f"{self.kind} 动作不产生证据")
        return self


class LocalContainerReceipt(ReceiptHead):
    """本地容器执行的回执：身份必须来自真实容器台账。"""

    transport: Literal[TRANSPORT_LOCAL]
    container_execution_id: StableId
    image_id: str = Field(min_length=1, max_length=191)
    command_key: str = Field(min_length=1, max_length=191)
    #: 执行痕迹摘要：容器实际跑了什么的可复核指纹，不能与结论同时缺席。
    trace_sha256: Checksum

    @model_validator(mode="after")
    def _agree(self) -> Self:
        if self.outcome is AdapterStatus.OK and self.evidence_digest is None:
            raise ValueError("本地执行声明成功却没给出证据摘要")
        return self


class RemoteProviderReceipt(ReceiptHead):
    """远程 provider 执行的回执：远程身份 + 输入摘要 + 工具身份 + 证据摘要。"""

    transport: Literal[TRANSPORT_REMOTE]
    #: ``platform_remote_executions`` 行；回执必须挂在已登记的执行上。
    execution_id: StableId
    provider_version_id: StableId
    remote_job_id: str | None = Field(default=None, min_length=1, max_length=191)
    input_digest: Checksum
    #: 桥侧回显的 attempt 身份；与登记值不一致时上游已经拒绝，这里只做留痕。
    attempt_identity: Checksum | None = None
    #: 产物名称只存相对引用；形如 URL 的引用在 Adapter 层就被拒了。
    evidence_ref: str | None = Field(default=None, max_length=128)
    #: 远程执行没有容器：这个字段恒为 ``None``，任何非 None 值都是伪造。
    container_execution_id: Literal[None] = None

    @model_validator(mode="after")
    def _agree(self) -> Self:
        if self.kind == "collect" and self.outcome is AdapterStatus.OK \
                and self.evidence_digest is None:
            raise ValueError("远程 collect 成功必须带回证据摘要")
        if self.evidence_digest is not None and self.remote_job_id is None:
            raise ValueError("远程证据必须归属于一个具体作业")
        if self.evidence_ref is not None and (
            self.evidence_ref.startswith("/") or ".." in self.evidence_ref
            or "://" in self.evidence_ref
        ):
            raise ValueError("远程证据引用必须是登记目录内的相对路径")
        return self


ExecutionReceipt = Annotated[
    LocalContainerReceipt | RemoteProviderReceipt, Field(discriminator="transport")
]


def receipt_payload(receipt: ExecutionReceipt) -> dict[str, Any]:
    """回执落库正文：契约字段 + 显式 ``schema`` 版本号。

    正文里多出来的 ``schema`` 键不在契约字段内，读回时由 :func:`parse_receipt`
    摘掉——两侧必须成对，否则 checksum 对账会把每一行都判成被篡改。
    """

    return {"schema": RECEIPT_SCHEMA_VERSION, **receipt.model_dump(mode="json", by_alias=True)}


def parse_receipt(payload: object) -> ExecutionReceipt:
    """从落库正文读回一条回执；结构不干净就报完整性错误，不猜字段。"""

    try:
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, dict):
            raise ValueError("回执正文必须是对象")
        body = dict(payload)
        version = body.pop("schema", RECEIPT_SCHEMA_VERSION)
        if version != RECEIPT_SCHEMA_VERSION:
            raise ValueError(f"回执正文版本不受支持：{version!r}")
        return LocalContainerReceipt.model_validate(body) if _is_local(body) \
            else RemoteProviderReceipt.model_validate(body)
    except (ValidationError, ValueError) as exc:
        raise ArtifactIntegrityError("执行回执正文与契约不符") from exc


def _is_local(payload: object) -> bool:
    return isinstance(payload, dict) and payload.get("transport") == TRANSPORT_LOCAL


def container_execution_id(receipt: ExecutionReceipt) -> str | None:
    """本地回执给出容器 id，远程回执给出 ``None``。

    调用方拿到 ``None`` 时必须走远程发布门禁，**不得**拿占位串去满足旧的
    ``container_execution_id NOT NULL`` 约束（方案 §5.4 第 165 行）。
    """

    return receipt.container_execution_id if isinstance(receipt, LocalContainerReceipt) else None


def receipt_evidence(receipt: ExecutionReceipt) -> tuple[Checksum, str]:
    """回执 → ``(证据摘要, 产出工具标签)``；没有证据就明确拒绝。"""

    if receipt.evidence_digest is None:
        raise ConflictError("该回执没有可复核的证据摘要", kind=receipt.kind,
                            outcome=receipt.outcome.value)
    tool = receipt.tool
    label = "unknown" if tool is None else f"{tool.name}@{tool.version}/{tool.parser}"
    return receipt.evidence_digest, label


class SubmitIdentity(Contract):
    """``platform_remote_executions.payload_json`` 的可重放正文。

    这些字段是**回查/恢复**需要的最小集合：Worker 重启后要能原样重发
    ``recover``，所以幂等键必须留正文而不是只留摘要。
    """

    schema_version: Literal[1] = Field(default=1, alias="schema")
    # Unified Runs use immutable 32-character design IDs, while direct/legacy
    # submissions use a human-readable slug. Preserve both forms for replay.
    design: Annotated[str, Field(pattern=_REMOTE_DESIGN_PATTERN)]
    top: str = Field(min_length=1, max_length=128)
    entry_file: str = Field(min_length=1, max_length=240)
    idempotency_key: str = Field(min_length=8, max_length=191)
    timeout_s: float = Field(gt=0, le=7200)
    expected_tests: int | None = Field(default=None, ge=0)

    def payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


def submit_identity_of(request: SubmitRequest) -> SubmitIdentity:
    """从一次真实提交抽出处置正文；不把 files 正文搬进数据库。"""

    return SubmitIdentity(
        design=request.design, top=request.top, entry_file=request.entry_file,
        idempotency_key=request.idempotency_key, timeout_s=request.timeout_s,
        expected_tests=request.expected_tests,
    )


@dataclass(frozen=True)
class RemoteExecutionRecord:
    """``platform_remote_executions`` 的一行：本次 attempt 的远程执行身份。"""

    execution_id: str
    scope: ResourceScope
    run_id: str
    stage_id: str
    attempt_id: str
    provider_version_id: str
    state: ExecutionState
    identity: SubmitIdentity
    transport: str
    remote_job_id: str | None
    idempotency_key_sha256: Checksum
    input_digest: Checksum
    attempt_identity: Checksum
    fencing_token: int
    outcome_code: AdapterStatus | None
    result_digest: Checksum | None
    submitted_at: datetime
    updated_at: datetime
    finished_at: datetime | None

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    @property
    def needs_reconcile(self) -> bool:
        """结果未定且还没有远程身份 → 必须先回查，不许二次提交。"""

        return self.state is ExecutionState.UNCERTAIN and self.remote_job_id is None

    def digest(self) -> str:
        """行内容摘要：读回时用它挡住"列与正文互相不一致"。"""

        return text_bundle_digest({
            "run_id": self.run_id, "stage_id": self.stage_id, "attempt_id": self.attempt_id,
            "provider_version_id": self.provider_version_id, "state": self.state.value,
            "transport": self.transport, "remote_job_id": self.remote_job_id,
            "idempotency_key_sha256": self.idempotency_key_sha256,
            "input_digest": self.input_digest, "attempt_identity": self.attempt_identity,
            "fencing_token": self.fencing_token, "outcome_code":
            None if self.outcome_code is None else self.outcome_code.value,
            "result_digest": self.result_digest,
            "identity": self.identity.payload(),
        })


@dataclass(frozen=True)
class ExecutionReceiptRow:
    """``platform_execution_receipts`` 的一行：一次动作的不可变留痕。"""

    receipt_id: str
    execution_id: str
    run_id: str
    stage_id: str
    seq: int
    scope: ResourceScope
    receipt: ExecutionReceipt
    request_digest: Checksum
    response_digest: Checksum
    actor: str
    payload_checksum: Checksum

    def payload(self) -> dict[str, Any]:
        return receipt_payload(self.receipt)


@dataclass(frozen=True)
class ExecutionLease:
    """``platform_execution_leases`` 的一行：这个远程作业当前归谁收尾。"""

    execution_id: str
    scope: ResourceScope
    run_id: str
    stage_id: str
    attempt_id: str
    worker_id: str
    session_id: str
    fencing_token: int
    state: LeaseState
    heartbeat_at: datetime
    expires_at: datetime
    released_at: datetime | None

    @property
    def active(self) -> bool:
        return self.state is LeaseState.HELD


def json_object(raw: object, *, label: str) -> dict[str, Any]:
    """列里的 JSON 正文 → 字典；不是对象就报完整性错误。"""

    try:
        value = json.loads(str(raw))
    except ValueError as exc:
        raise ArtifactIntegrityError(f"{label} 不是合法 JSON") from exc
    if not isinstance(value, dict):
        raise ArtifactIntegrityError(f"{label} 结构非法")
    return value


def execution_payload_digest(identity: SubmitIdentity) -> Checksum:
    """提交正文的可复核摘要（列与正文对账用）。"""

    return text_bundle_digest(identity.payload())


def receipt_row_digest(payload: dict[str, Any]) -> Checksum:
    """回执正文摘要：读回时逐字重算，挡住"正文被换过"。"""

    return text_bundle_digest(payload)


def outcomes_for(state: ExecutionState) -> tuple[AdapterStatus, ...]:
    """给定状态下允许的收尾归类；用于拒绝"终结态却没有结论"。"""

    if state is ExecutionState.SUCCEEDED:
        return (AdapterStatus.OK,)
    if state is ExecutionState.LOST:
        return (AdapterStatus.UNCERTAIN,)
    return tuple(AdapterStatus)


#: 供 store 读回时校验 ``transport`` 列；varchar(24) 留了余量但取值只有两个。
VALID_TRANSPORTS: frozenset[str] = frozenset(ExecutionTransport)


def coerce_transport(value: str) -> str:
    if value not in VALID_TRANSPORTS:
        raise ArtifactIntegrityError("执行回执的通道不在允许列表")
    return value


def state_value(value: str) -> ExecutionState:
    try:
        return ExecutionState(value)
    except ValueError as exc:
        raise ArtifactIntegrityError("执行状态不在允许列表") from exc


def lease_state_value(value: str) -> LeaseState:
    try:
        return LeaseState(value)
    except ValueError as exc:
        raise ArtifactIntegrityError("执行租约状态不在允许列表") from exc


def outcome_value(value: object) -> AdapterStatus | None:
    if value is None or value == "":
        return None
    try:
        return AdapterStatus(str(value))
    except ValueError as exc:
        raise ArtifactIntegrityError("执行结论归类不在允许列表") from exc


@dataclass(frozen=True)
class ReconcileHint:
    """恢复查询给 Worker 的下一步提示；只说"该做什么"，不猜结果。"""

    execution: RemoteExecutionRecord
    action: Literal["reconcile", "query", "collect", "stop"]
    reason: str


#: 读回时用来挡掉被截断/多余键的哨兵：正文必须是 dict 且带 schema=1。
REQUIRED_PAYLOAD_KEYS: frozenset[str] = frozenset({"schema", "design", "idempotency_key"})

__all__ = [
    "EVIDENCE_KINDS",
    "EXECUTION_TRANSITIONS",
    "RECEIPT_KINDS",
    "REQUIRED_PAYLOAD_KEYS",
    "TERMINAL_STATES",
    "TRANSPORT_LOCAL",
    "TRANSPORT_REMOTE",
    "VALID_TRANSPORTS",
    "AdapterStatus",
    "ExecutionLease",
    "ExecutionReceipt",
    "ExecutionReceiptRow",
    "ExecutionState",
    "ExecutionTransport",
    "LeaseState",
    "LocalContainerReceipt",
    "ReceiptHead",
    "ReceiptTool",
    "ReconcileHint",
    "RemoteExecutionRecord",
    "RemoteProviderReceipt",
    "SubmitIdentity",
    "coerce_transport",
    "container_execution_id",
    "digest_idempotency_key",
    "execution_payload_digest",
    "json_object",
    "lease_state_value",
    "outcome_value",
    "RECEIPT_SCHEMA_VERSION",
    "parse_receipt",
    "receipt_evidence",
    "receipt_payload",
    "receipt_row_digest",
    "state_allows",
    "state_value",
    "submit_identity_of",
]
