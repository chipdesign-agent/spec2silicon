"""Agent Debug / RTL Patch / 子 Run 谱系的领域契约（对应 unified_17 的三张表）。

方案 §3.4 与 §5.5 把「失败之后让 Agent 改 RTL」这件事拆成四个互不越界的事实，本模块
用类型把它们钉死：

* :class:`PatchProposal` —— Agent 基于**某一次真实失败证据**提出的改法。它必须带着
  ``base_pin_sha256``（该 Run 的冻结输入摘要）与 ``protected_digest``（测试包/参考模型/
  断言的摘要）：没有基准就无法判定「批准时输入是否已被换掉」，也无法判定「Agent 有没有
  顺手改测试来掩盖缺陷」（红线 4）。
* :class:`PatchDecision` —— 人工批准或拒绝。`expected_version` / `applied_version` 让
  CAS 可复盘；`verified_*` 两个字段是**批准那一刻**重新复验的摘要，与提案里的基准不相等
  就说明输入被替换过，该决定只能记成 ``refused``。
* :class:`RunLineageEdge` —— 批准后产生的新 Revision / 新 Plan 与**子 Run** 的唯一绑定。
  父 Run 的失败结论不因它改变（红线 1/9）。
* :class:`DebugBudget` —— 世代与调用次数的上限，来自 Plan 固定值，不是运行时可调参数。

不得越过的边界：

* **本域没有 PASS**。补丁是否真的修好了，只由子 Run 的 ``results.xml`` 说；
  :class:`PatchProposal` 里没有任何字段能表达「验证通过」。
* **Agent 改不了验证包**：:attr:`PatchProposal.files` 里出现任何受保护路径，构造期就
  ``ValidationError``，不等审批、更不在服务层「记个警告」。
* **空补丁不是补丁**：``proposed_checksum == base_checksum`` 的文件条目直接被拒，
  避免「提一个什么都没改的提案然后批准」把 lineage 污染成假闭环。
* 受保护的输入路径来自 :data:`PROTECTED_ROLES`，只允许 ``rtl`` 一种角色进入补丁；
  要改测试/参考模型必须走用户显式的新版本操作（方案 §3.3），不属本域。
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import text_bundle_digest
from app.security.scope import ResourceScope
from app.workflow.unified.models import Checksum, Contract, Name, StableId

#: 提案正文的 schema 版本；写侧与读侧必须同源。
PROPOSAL_SCHEMA_VERSION = 1
#: 方案 §3.4 第 78 行：默认最多 3 个修复世代，达到上限停止并报告。
MAX_FIX_GENERATIONS = 3
#: 提案与决定里可出现的机器码；空串表示「无异常」，只有 ``applied`` 允许为空。
REASON_CODES: frozenset[str] = frozenset({
    "BASE_PIN_DRIFT",
    "PROTECTED_INPUT_CHANGED",
    "REVISION_REPLACED",
    "RUN_CANCELED",
    "RUN_NOT_TERMINAL",
    "STATE_NOT_APPROVABLE",
    "CAS_MISMATCH",
    "GENERATION_LIMIT",
    "BUDGET_EXCEEDED",
    "ALREADY_LINKED",
    "EVIDENCE_MISSING",
    "PROPOSAL_STALE",
})
#: 只有这一种角色的文件可以被补丁改动。
PATCHABLE_ROLE = "rtl"

_PATH_PATTERN = r"^[A-Za-z0-9_.\-][A-Za-z0-9_.\-/]{0,190}$"
Comment = Annotated[str, Field(max_length=500)]
ReasonCode = Annotated[str, Field(max_length=48)]
RelativePath = Annotated[str, Field(pattern=_PATH_PATTERN)]


class ProposalState(StrEnum):
    """提案在数据库里的生命周期；不含任何验证结论。"""

    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    #: 父 Run 被取消：等待中的审批随后到达也必须拒（方案 §3.4 第 79 行）。
    CANCELED = "canceled"
    #: 超时未被批准，分支明确终止，不静默保留可批准状态。
    EXPIRED = "expired"
    #: 批准前复验发现基准变了（输入被换 / 受保护输入改动），提案失效。
    INVALIDATED = "invalidated"


#: 终态：不可回退，后续动作只能新开支案。
TERMINAL_PROPOSALS: frozenset[ProposalState] = frozenset({
    ProposalState.REJECTED, ProposalState.CANCELED,
    ProposalState.EXPIRED, ProposalState.INVALIDATED,
})

#: 批准决定始终保留；生成子 Run 前可取消或失效，不擦除已发生的审批事实。
PROPOSAL_TRANSITIONS: dict[ProposalState, frozenset[ProposalState]] = {
    ProposalState.PROPOSED: TERMINAL_PROPOSALS | {ProposalState.APPROVED},
    ProposalState.APPROVED: frozenset({ProposalState.INVALIDATED, ProposalState.CANCELED}),
    ProposalState.REJECTED: frozenset(),
    ProposalState.CANCELED: frozenset(),
    ProposalState.EXPIRED: frozenset(),
    ProposalState.INVALIDATED: frozenset(),
}


def proposal_allows(source: ProposalState, target: ProposalState) -> bool:
    """``source -> target`` 是否是允许的提案状态迁移。"""

    return target in PROPOSAL_TRANSITIONS[source]


class ProtectedRole(StrEnum):
    """验证包里受保护输入的角色（红线 4/8 的数据化）。"""

    TEST = "test"
    REFERENCE_MODEL = "reference_model"
    ASSERTION = "assertion"
    CONSTRAINT = "constraint"
    VERIFICATION_CONFIG = "verification_config"


class PatchAction(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class DecisionOutcome(StrEnum):
    """决定是否真正落地。``refused`` 也是一行真实记录，不是「当作没发生」。"""

    APPLIED = "applied"
    REFUSED = "refused"


def _reject_bad_path(path: str) -> str:
    if path.startswith("/") or "\\" in path or ":" in path:
        raise ValueError("补丁路径必须是仓库内相对 POSIX 路径")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("补丁路径包含 . / .. / 空段")
    return path


def _artifact_identity(ref: ArtifactRef) -> dict[str, object]:
    """只取 ArtifactRef 的**内容身份**字段。

    ``created_at`` 是引用对象的构造时刻（默认 ``now``）、``duplicate_of`` 是写入时的
    去重备注、``phase`` 是历史归属——它们都不属于提案正文。``version`` 是写入分配
    序号：同内容重写会拿到新版本号（对象存储不覆盖历史），计入摘要会让「同一内容
    的提案登记两次」得到两个不同 checksum，幂等判定当场失效。字节身份由
    ``checksum`` 单独钉死，以上字段一律排除。
    """

    return {
        "run_id": ref.run_id,
        "name": ref.name,
        "filename": ref.filename,
        "checksum": ref.checksum,
        "size_bytes": ref.size_bytes,
        "media_type": ref.media_type,
        "kind": ref.kind.value,
    }


class PatchFile(Contract):
    """一个被提议改动的 RTL 文件：只存摘要与有界统计，正文在 MinIO。"""

    path: RelativePath
    role: Literal["rtl"]
    base_checksum: Checksum
    proposed_checksum: Checksum
    additions: int = Field(ge=0, le=200_000)
    deletions: int = Field(ge=0, le=200_000)
    diff_ref: ArtifactRef

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        _reject_bad_path(self.path)
        if self.role != PATCHABLE_ROLE:
            raise ValueError("补丁只允许改动 RTL 角色")
        if self.base_checksum == self.proposed_checksum:
            raise ValueError("补丁没有改变任何字节")
        if self.diff_ref.checksum == self.proposed_checksum:
            raise ValueError("diff 引用与补丁正文同值，疑似伪造")
        if self.additions == 0 and self.deletions == 0:
            raise ValueError("补丁统计为零但正文摘要不同，证据不一致")
        return self


class ProtectedInput(Contract):
    """验证包里禁止 Debug 自动改动的输入：路径 + 角色 + 真实摘要。"""

    path: RelativePath
    role: ProtectedRole
    checksum: Checksum

    @model_validator(mode="after")
    def check_path(self) -> Self:
        _reject_bad_path(self.path)
        return self


def protected_digest(inputs: Iterable[ProtectedInput]) -> Checksum:
    """受保护输入的有序摘要：批准时复验的正是这个值，改动任何一项都会变。"""

    items = sorted(inputs, key=lambda item: (item.path, item.role.value, item.checksum))
    if not items:
        raise ValueError("受保护输入为空，无法建立基准")
    body = [{"path": item.path, "role": item.role.value, "checksum": item.checksum} for item in items]
    return text_bundle_digest({"protected": body, "schema": PROPOSAL_SCHEMA_VERSION})


class DebugBudget(Contract):
    """Plan 固定的调试预算；运行时只能消耗，不能自我放宽。"""

    max_generations: int = Field(default=MAX_FIX_GENERATIONS, ge=1, le=MAX_FIX_GENERATIONS)
    max_iterations: int = Field(ge=1, le=16)
    max_llm_calls: int = Field(ge=1, le=64)

    @model_validator(mode="after")
    def calls_cover_iterations(self) -> Self:
        if self.max_llm_calls < self.max_iterations:
            raise ValueError("LLM 调用预算不得小于迭代上限")
        return self


class PatchProposal(Contract):
    """一次基于真实失败证据的 RTL 改动提案。"""

    proposal_id: StableId
    scope: ResourceScope
    run_id: StableId
    stage_id: Name
    #: 提案挂在哪一次真实尝试上；手工发起时为 None，并在 refusal_reasons 里留机器码。
    attempt_id: StableId | None = None
    design_id: StableId
    base_revision_id: StableId
    base_pin_sha256: Checksum
    protected_inputs: tuple[ProtectedInput, ...] = Field(min_length=1, max_length=64)
    files: tuple[PatchFile, ...] = Field(min_length=1, max_length=32)
    #: Agent 轨迹与结构化诊断的引用（正文不入 MySQL）。
    trace_ref: ArtifactRef | None = None
    #: 补丁正文 bundle（被改文件的提议全文）的引用；批准与 reverify 都从它取字节。
    patch_ref: ArtifactRef
    generation: int = Field(ge=1, le=MAX_FIX_GENERATIONS)
    llm_calls: int = Field(ge=0, le=64)
    agent_config_digest: Checksum
    schema_version: int = PROPOSAL_SCHEMA_VERSION
    state: ProposalState = ProposalState.PROPOSED
    decision_version: int = Field(ge=0, default=0)
    created_by: str = Field(min_length=1, max_length=191)
    created_at: datetime
    closed_at: datetime | None = None

    @model_validator(mode="after")
    def check_lineage_and_protection(self) -> Self:
        paths = [file.path for file in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("补丁文件路径重复")
        guarded = {item.path for item in self.protected_inputs}
        touched = guarded & set(paths)
        if touched:
            raise ValueError(f"Agent 不得改动受保护输入：{sorted(touched)}")
        roles = {item.role for item in self.protected_inputs}
        if len({item.path for item in self.protected_inputs}) != len(self.protected_inputs):
            raise ValueError("受保护输入路径重复")
        if ProtectedRole.TEST not in roles and ProtectedRole.REFERENCE_MODEL not in roles:
            raise ValueError("缺少测试或参考模型基准，无法判定掩盖缺陷")
        if self.patch_ref.kind is not ArtifactKind.REPORT:
            raise ValueError("补丁正文必须以 REPORT 类对象归档")
        if self.trace_ref is not None and self.trace_ref.kind is not ArtifactKind.REPORT:
            raise ValueError("Agent 轨迹必须以 REPORT 类对象归档")
        if self.state in TERMINAL_PROPOSALS or self.state is ProposalState.APPROVED:
            if self.closed_at is None:
                raise ValueError("已终结的提案必须带终结时间")
        elif self.closed_at is not None:
            raise ValueError("未终结的提案不能带终结时间")
        return self

    @property
    def approval_deadline(self) -> datetime:
        """审批策略 v1：登记后 24 小时；不改既有内容身份与 hash。"""
        return self.created_at + timedelta(hours=24)

    @property
    def protected_checksum(self) -> str:
        return protected_digest(self.protected_inputs)

    def body(self) -> dict[str, object]:
        """规范化提案正文：列表按稳定键排序，ArtifactRef 只留内容身份。

        状态、决定版本、创建时间**不进**摘要——它们描述「这条记录走到哪一步」，
        而摘要描述「被批准的到底是哪份改动」；把前者计入会让 CAS 与幂等互相干扰。
        """

        return {
            "agent_config_digest": self.agent_config_digest,
            "attempt_id": self.attempt_id,
            "base_pin_sha256": self.base_pin_sha256,
            "base_revision_id": self.base_revision_id,
            "design_id": self.design_id,
            "files": [
                {
                    "additions": item.additions,
                    "base_checksum": item.base_checksum,
                    "deletions": item.deletions,
                    "diff_ref": _artifact_identity(item.diff_ref),
                    "path": item.path,
                    "proposed_checksum": item.proposed_checksum,
                    "role": item.role,
                }
                for item in sorted(self.files, key=lambda item: item.path)
            ],
            "generation": self.generation,
            "llm_calls": self.llm_calls,
            "patch_ref": _artifact_identity(self.patch_ref),
            "protected_inputs": [
                {"checksum": item.checksum, "path": item.path, "role": item.role.value}
                for item in sorted(self.protected_inputs, key=lambda item: (item.path, item.role.value))
            ],
            "run_id": self.run_id,
            "schema_version": self.schema_version,
            "scope_key": self.scope.scope_key,
            "stage_id": self.stage_id,
            "trace_ref": _artifact_identity(self.trace_ref) if self.trace_ref is not None else None,
        }

    @property
    def checksum(self) -> str:
        return text_bundle_digest(self.body())

    def is_decidable(self) -> bool:
        """当前还能不能被批准/拒绝。"""

        return proposal_allows(self.state, ProposalState.APPROVED) or proposal_allows(
            self.state, ProposalState.REJECTED
        )


class PatchDecision(Contract):
    """一次审批动作的落库记录：拒绝与「试图重复批准」同样留痕。"""

    decision_id: StableId
    scope: ResourceScope
    proposal_id: StableId
    run_id: StableId
    action: PatchAction
    expected_version: int = Field(ge=0)
    applied_version: int = Field(ge=0)
    request_digest: Checksum
    verified_pin_sha256: Checksum
    verified_protected_digest: Checksum
    outcome: DecisionOutcome
    reason_code: ReasonCode = ""
    comment: Comment = ""
    actor: str = Field(min_length=1, max_length=191)
    occurred_at: datetime

    @model_validator(mode="after")
    def check_outcome(self) -> Self:
        if self.outcome is DecisionOutcome.APPLIED:
            if self.reason_code:
                raise ValueError("落地的决定不能带异常码")
            if self.expected_version != self.applied_version:
                raise ValueError("落地决定的 CAS 版本必须一致")
            return self
        if self.reason_code not in REASON_CODES:
            raise ValueError(f"被拒决定的异常码不在白名单：{self.reason_code or '（空）'}")
        return self


class RunLineageEdge(Contract):
    """父 Run → 子 Run 的谱系边；批准后新 Revision/新 Plan 的唯一登记处。"""

    lineage_id: StableId
    scope: ResourceScope
    parent_run_id: StableId
    child_run_id: StableId
    proposal_id: StableId
    decision_id: StableId
    reverify_operation: StableId
    design_id: StableId
    parent_revision_id: StableId
    new_revision_id: StableId
    plan_version_id: StableId
    generation: int = Field(ge=1, le=MAX_FIX_GENERATIONS)
    created_by: str = Field(min_length=1, max_length=191)
    created_at: datetime

    @model_validator(mode="after")
    def check_not_self_referential(self) -> Self:
        if self.parent_run_id == self.child_run_id:
            raise ValueError("子 Run 不能是父 Run 自身")
        if self.parent_revision_id == self.new_revision_id:
            raise ValueError("补丁必须产生新的 Revision，不能复用父输入")
        return self


class ReverifyReceipt(Contract):
    """``POST .../reverify`` 的回执：只说明「子 Run 已登记」，不含任何结论。"""

    parent_run_id: StableId
    child_run_id: StableId
    proposal_id: StableId
    new_revision_id: StableId
    plan_version_id: StableId
    generation: int = Field(ge=1, le=MAX_FIX_GENERATIONS)
    #: 同一 operation 幂等重放时复用已有子 Run，而不是再建一个。
    reused_existing: bool
    created_at: datetime
