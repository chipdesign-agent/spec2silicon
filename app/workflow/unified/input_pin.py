"""Run 的完整固定输入（unified_16 领域模型）。

一个 Run 事后必须能自证「跑的是什么」：Revision 快照、受管工作流版本、批准资源，
以及当次绑定的 Task/Plan 的 schema 2 完整输入（工作流版本、Simulator Profile 版本、
每个阶段的交付后端与配方、测试资产、Agent 预算）。这一份投影在提交瞬间冻结，
Plan 之后被改、Profile 之后改版都不得回写它——否则报告就说不清自己基于什么。

边界：

* **只冻结、不复制真相**：``plan_pin`` 是 Plan 旁表正文的镜像，权威行仍在
  ``platform_verification_plan_bindings``；本模型带 checksum，读回时与登记摘要逐字比对；
* 未绑定 Task/Plan 的入口（旧 Job 兼容口、回归派发）也必须留下 pin 行，但
  ``source='unbound'`` 且 Plan 侧字段一律为空，缺哪些维度用 ``reasons`` 机器码写死，
  绝不伪造一个「默认 Plan」来填坑；
* ``missing_dimensions()`` 只是**可读的缺项清单**，不构成通过判定；执行资格仍由
  真实工具证据决定（红线 1/9）。
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, model_validator

from app.models.rtl_bundle import text_bundle_digest
from app.scheduling.models import ResourceRequest
from app.verification.plan_models import PlanInputPin, StageProvider
from app.verification.task_models import VerificationContext
from app.workflow.unified.models import (
    Checksum,
    Contract,
    LaunchSpec,
    Name,
    StableId,
    VerilogName,
    Workflow,
)

#: 冻结输入正文的 schema；正文里以别名 ``schema`` 出现，与 Plan 完整输入同一风格。
RUN_PIN_SCHEMA = 1
PinSource = Literal["plan", "unbound"]
ReasonCode = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]

#: 未绑定 Task/Plan 时允许出现在 ``reasons`` 里的机器码；新增入口必须显式登记。
UNBOUND_REASONS: frozenset[str] = frozenset({
    "no_verification_context",
    "legacy_job_entry",
    "regression_dispatch",
})


class RunInputPin(Contract):
    """一次 Run 实际使用的全部固定输入；字段少一个就说明那一维没被冻结。"""

    schema_version: Literal[1] = Field(default=RUN_PIN_SCHEMA, alias="schema")
    design_id: StableId
    revision_id: StableId
    snapshot_hash: Checksum
    binding_checksum: Checksum
    workflow_id: Name
    workflow_version: int = Field(ge=1, le=2**31 - 1)
    workflow_sha256: Checksum
    runtime_profile: Name
    runtime_profile_version: int = Field(ge=1, le=2**31 - 1)
    requested_resources: ResourceRequest
    approved_resources: ResourceRequest
    top_module: VerilogName | None = None
    accept_clamp: StrictBool = False
    source: PinSource
    task_id: StableId | None = None
    plan_version_id: StableId | None = None
    plan_version: int | None = Field(default=None, ge=1, le=2**31 - 1)
    plan_checksum: Checksum | None = None
    plan_pin: PlanInputPin | None = None
    reasons: tuple[ReasonCode, ...] = ()

    @model_validator(mode="after")
    def source_matches_content(self) -> Self:
        reasons = tuple(self.reasons)
        if len(set(reasons)) != len(reasons):
            raise ValueError("缺项码重复")
        bound = (self.task_id, self.plan_version_id, self.plan_version, self.plan_checksum)
        if self.source == "unbound":
            if any(value is not None for value in bound) or self.plan_pin is not None:
                raise ValueError("unbound 固定输入不得携带 Task/Plan 引用")
            if not reasons or not set(reasons) <= UNBOUND_REASONS:
                raise ValueError("unbound 固定输入必须列出已登记的缺项码")
            return self
        if reasons:
            raise ValueError("绑定 Task/Plan 的固定输入不能有缺项码")
        if any(value is None for value in bound):
            raise ValueError("plan 固定输入必须完整给出 Task/Plan 四字段")
        if self.plan_pin is None:
            raise ValueError("plan 固定输入必须镜像 Plan 的 schema 2 完整正文")
        self._require_plan_agreement()
        return self

    def _require_plan_agreement(self) -> None:
        """冻结正文必须与本次实际提交一致；不一致说明入口绕过了 Plan 或被事后改写。"""

        pin = self.plan_pin
        assert pin is not None  # 调用方已保证
        if pin.revision_id != self.revision_id:
            raise ValueError("Plan 完整输入的 Revision 与本次 Run 不一致")
        if pin.resources != self.requested_resources:
            raise ValueError("Plan 完整输入的资源与本次 Run 的请求不一致")
        if pin.top_module != self.top_module:
            raise ValueError("Plan 完整输入的 Top 与本次 Run 不一致")
        if pin.accept_clamp != self.accept_clamp:
            raise ValueError("Plan 完整输入的 clamp 许可与本次 Run 不一致")

    @property
    def providers(self) -> tuple[StageProvider, ...]:
        return () if self.plan_pin is None else self.plan_pin.providers

    @property
    def provider_digest(self) -> Checksum:
        return text_bundle_digest([item.model_dump(mode="json", by_alias=True) for item in self.providers])

    @property
    def workflow_version_id(self) -> StableId | None:
        return None if self.plan_pin is None else self.plan_pin.workflow_version_id

    @property
    def simulator_profile_version_id(self) -> StableId | None:
        return None if self.plan_pin is None else self.plan_pin.simulator_profile_version_id

    @property
    def assets_digest(self) -> Checksum | None:
        return None if self.plan_pin is None else self.plan_pin.protected_digest

    @property
    def expected_tests(self) -> int | None:
        return None if self.plan_pin is None else self.plan_pin.expected_tests

    def missing_dimensions(self) -> tuple[str, ...]:
        """还差哪些维度才算「完整输入」；只报告事实，不代替真实工具证据。"""

        if self.source == "unbound":
            return tuple(self.reasons)
        missing: list[str] = []
        if self.workflow_version_id is None:
            missing.append("workflow_version_unpinned")
        if self.simulator_profile_version_id is None:
            missing.append("simulator_profile_unpinned")
        if not any(str(item.stage) == "simulation" for item in self.providers):
            missing.append("simulation_backend_unpinned")
        return tuple(missing)

    @property
    def complete(self) -> bool:
        return not self.missing_dimensions()

    def payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", by_alias=True)

    @property
    def checksum(self) -> Checksum:
        return text_bundle_digest(self.payload())

    @classmethod
    def from_payload(cls, raw: object) -> RunInputPin:
        """读回冻结正文；正文不是对象或 schema 未知一律拒绝，不猜字段。"""

        if not isinstance(raw, dict) or raw.get("schema") != RUN_PIN_SCHEMA:
            raise ValueError("Run 固定输入正文或 schema 无效")
        return cls.model_validate(raw)


def pin_managed_run(
    *, design_id: str, revision_id: str, snapshot_hash: str, binding_checksum: str,
    workflow: Workflow, spec: LaunchSpec, accept_clamp: bool,
    verification: VerificationContext | None, plan_pin: PlanInputPin | None,
    reason: str | None = None,
) -> RunInputPin:
    """由受管提交入口构造冻结输入：有 Task/Plan 就镜像完整正文，没有就写明缺项。"""

    if (verification is None) != (plan_pin is None):
        raise ValueError("Verification 上下文与 Plan 完整正文必须同时提供或同时为空")
    base = {
        "design_id": design_id, "revision_id": revision_id,
        "snapshot_hash": snapshot_hash, "binding_checksum": binding_checksum,
        "workflow_id": workflow.workflow_id, "workflow_version": workflow.version,
        "workflow_sha256": workflow.checksum,
        "runtime_profile": spec.runtime_profile, "runtime_profile_version": spec.runtime_profile_version,
        "requested_resources": spec.requested_resources, "approved_resources": spec.approved_resources,
        "top_module": spec.top_module, "accept_clamp": accept_clamp,
    }
    if verification is None or plan_pin is None:
        return RunInputPin.model_validate({
            **base, "source": "unbound", "reasons": (reason or "no_verification_context",),
        })
    return RunInputPin.model_validate({
        **base, "source": "plan",
        "task_id": verification.task_id, "plan_version_id": verification.plan_version_id,
        "plan_version": verification.plan_version, "plan_checksum": verification.plan_checksum,
        "plan_pin": plan_pin,
    })


__all__ = [
    "RUN_PIN_SCHEMA",
    "UNBOUND_REASONS",
    "RunInputPin",
    "pin_managed_run",
]
