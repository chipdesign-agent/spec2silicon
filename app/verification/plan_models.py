"""Plan 的 schema 2 完整输入契约（对应 unified_14 的 ``plan_bindings`` 旁表）。

为什么要另立一个模型，而不是给 :class:`app.verification.task_models.VerificationPlanBody`
加字段：``task_store`` 读旧 Plan 行时用 ``VerificationPlanBody.model_validate_json(body_json)``
并校验 ``body.checksum == row.checksum``。任何字段增删都会改变已有行的摘要，
历史 Run 立刻读不出来。所以 schema 1 正文一字不动，schema 2 的完整输入落在
``platform_verification_plan_bindings.spec_json``（unified_14 建这张表就是为了它），
由 ``plan_version_id`` 的 UNIQUE 约束保证「一个 Plan 版本一份输入」。

不得越过的边界（方案 §5.3 第 149 行、§5.4 第 156-157 行）：

* ``providers`` 只能选**已登记的配方名**与 Provider ID，没有任何命令、镜像、宿主路径
  入口（``extra="forbid"`` 让多写的键直接 422），因此也无法把任意 shell 塞进 Plan；
* 验证资产用「逻辑路径 + 期望 checksum + 字节数」引用 Revision 里的文件，不复制正文；
  testbench / reference_model / assertions 三个角色的清单单独出一个摘要，
  这就是红线 4 里「测试文件 checksum 变化即失败」的比对基准；
* 资源 clamp 只在 ``accept_clamp`` 为真时才允许被裁剪，预检据此把差异列成阻塞项，
  绝不静默按小配置跑完再声称拿到了请求的量；
* 本模块只做**结构冻结**：某个阶段在本机到底能不能跑，属于
  :mod:`app.verification.preflight_service` 的判定，不在 Plan 里伪造结论。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictInt, field_validator, model_validator

from app.errors import InvalidRequestError
from app.models.rtl_bundle import logical_path, text_bundle_digest
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.verification.profile_models import ProviderRef
from app.verification.workflow_models import MAX_REPAIR_GENERATIONS
from app.workflow.unified.models import (
    Checksum,
    Contract,
    StableId,
    StageKind,
    VerilogName,
)

#: 对外领域模型标识；旁表 ``spec_json`` 内的 ``schema`` 判别式与之对应。
PLAN_INPUT_MODEL_ID = "verification-plan-input@2"
PLAN_INPUT_SCHEMA = 2

#: 一份 Plan 最多能挂的阶段/资产数：与既有画布安全边界一致，防解压炸弹式清单。
MAX_PLAN_PROVIDERS = 16
MAX_ASSET_FILES = 64
MAX_ASSET_BYTES = 16 * 1024 * 1024

#: 配方名：小写、可含点/横杠，但不含空格、引号、分号、$、反引号等 shell 元字符。
RECIPE_PATTERN = re.compile(r"^[a-z][a-z0-9._+-]{0,63}$")

LogicalFile = Annotated[str, Field(min_length=1, max_length=240)]


class AssetRole(StrEnum):
    TESTBENCH = "testbench"
    REFERENCE_MODEL = "reference_model"
    ASSERTIONS = "assertions"
    CONSTRAINTS = "constraints"
    SUPPORT = "support"


#: 红线 4：这些角色的文件一旦变化，Debug/重跑必须判失败，而不是「测试终于过了」。
#: constraints 允许用户调（例如放宽断言前的假设），因此不在保护集内。
PROTECTED_ROLES: frozenset[AssetRole] = frozenset({
    AssetRole.TESTBENCH, AssetRole.REFERENCE_MODEL, AssetRole.ASSERTIONS,
})

#: Plan 可声明交付后端的阶段：与 profile 允许批准的同源集合。
PLAN_STAGE_KINDS: frozenset[StageKind] = frozenset({
    StageKind.LINT, StageKind.SIMULATION, StageKind.FORMAL, StageKind.COVERAGE,
    StageKind.MUTATION, StageKind.SYNTHESIS, StageKind.NETLIST,
})


class PlanAsset(Contract):
    """指向 Revision 内一个验证文件；只存身份，不存正文。"""

    path: LogicalFile
    role: AssetRole
    checksum: Checksum
    size_bytes: StrictInt = Field(ge=1, le=MAX_ASSET_BYTES)

    @field_validator("path")
    @classmethod
    def safe_path(cls, value: str) -> str:
        try:
            return logical_path(value)
        except ValueError as exc:  # 逻辑路径越界属于请求错误，不是存储事故
            raise ValueError(str(exc)) from exc


class PlanAssets(Contract):
    """一次运行使用的验证包：文件清单 + 预期测试数 + 保护摘要。"""

    files: tuple[PlanAsset, ...] = Field(min_length=1, max_length=MAX_ASSET_FILES)
    expected_tests: StrictInt = Field(ge=1, le=512)
    entry_file: LogicalFile | None = None
    notes: str = Field(default="", max_length=500)

    @field_validator("files")
    @classmethod
    def unique_paths(cls, value: tuple[PlanAsset, ...]) -> tuple[PlanAsset, ...]:
        seen: set[str] = set()
        for asset in value:
            key = asset.path.casefold()
            if key in seen:
                raise ValueError(f"验证资产路径重复（大小写不敏感）: {asset.path}")
            seen.add(key)
        # 固定顺序：客户端传来的数组顺序不得改变 Plan 摘要，
        # 否则同一份清单换个排列就多出一个不可变版本。
        return tuple(sorted(value, key=lambda item: item.path.casefold()))

    @model_validator(mode="after")
    def must_have_a_testbench(self) -> Self:
        if not any(asset.role is AssetRole.TESTBENCH for asset in self.files):
            raise ValueError("验证包至少要有一个 testbench 文件")
        if self.entry_file is not None and all(
            asset.path != self.entry_file for asset in self.files
        ):
            raise ValueError("entry_file 必须指向清单内的文件")
        return self

    @property
    def protected_files(self) -> tuple[PlanAsset, ...]:
        return tuple(asset for asset in self.files if asset.role in PROTECTED_ROLES)

    @property
    def protected_digest(self) -> str:
        """红线 4 的比对基准：只覆盖测试与参考模型，不含可读性说明。"""

        return text_bundle_digest({
            asset.path: asset.checksum for asset in self.protected_files
        })

    def payload(self) -> dict[str, object]:
        return self.model_dump(mode="json")


class StageProvider(Contract):
    """某个阶段用哪个后端、哪个配方跑；一律是「选择」，不是「构造命令」。"""

    stage: StageKind
    backend: Literal["local", "provider"] = "local"
    provider_id: ProviderRef | None = None
    # A provider binding must name an immutable approved version. ``provider_id``
    # alone is a mutable registry head and is not sufficient for Run replay.
    provider_version_id: StableId | None = None
    recipe: str = Field(default="default", max_length=64)
    max_attempts: StrictInt = Field(default=1, ge=1, le=8)

    @field_validator("recipe")
    @classmethod
    def safe_recipe(cls, value: str) -> str:
        if RECIPE_PATTERN.fullmatch(value) is None:
            raise ValueError("配方名只能是小写字母、数字、点、下划线、加号或横杠")
        return value

    @model_validator(mode="after")
    def backend_matches_binding(self) -> Self:
        if self.stage not in PLAN_STAGE_KINDS:
            raise ValueError(f"阶段 {self.stage} 不在 Plan 允许列表")
        if self.backend == "provider" and self.provider_id is None:
            raise ValueError("backend=provider 时必须给出 provider_id")
        if self.provider_version_id is not None and self.provider_id is None:
            raise ValueError("provider_version_id 必须与其 provider_id 成对绑定")
        if self.backend == "local" and (self.provider_id is not None or self.provider_version_id is not None):
            raise ValueError("backend=local 时不能绑定 provider")
        return self


class AgentRepairPolicy(Contract):
    """自动 Debug 的预算上限；关掉就必须把预算清零，防止「已关闭但仍烧调用」。"""

    enabled: StrictBool = False
    max_generations: StrictInt = Field(default=0, ge=0, le=MAX_REPAIR_GENERATIONS)
    max_iterations: StrictInt = Field(default=0, ge=0, le=24)
    llm_calls_budget: StrictInt = Field(default=0, ge=0, le=64)
    model_ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")] | None = None

    @model_validator(mode="after")
    def consistency(self) -> Self:
        if not self.enabled:
            if self.max_generations or self.max_iterations or self.llm_calls_budget:
                raise ValueError("Agent 修复未启用时预算必须为 0")
            if self.model_ref is not None:
                raise ValueError("Agent 修复未启用时不能指定模型")
            return self
        if self.max_generations < 1 or self.llm_calls_budget < 1:
            raise ValueError("启用 Agent 修复必须给出代数与调用预算")
        if self.max_iterations < 1:
            raise ValueError("启用 Agent 修复必须给出单代迭代上限")
        return self


class PlanInputPin(Contract):
    """一次运行的完整输入：绑定 + 工作流版本 + Profile + 交付后端 + 资产 + 预算。"""

    schema_version: Literal[2] = Field(default=PLAN_INPUT_SCHEMA, alias="schema")
    revision_id: StableId
    workflow_version_id: StableId | None = None
    simulator_profile_version_id: StableId | None = None
    top_module: VerilogName | None = None
    resources: ResourceRequest
    accept_clamp: StrictBool = False
    seed: StrictInt | None = Field(default=None, ge=0, le=2**31 - 1)
    repeats: StrictInt = Field(default=1, ge=1, le=10)
    providers: tuple[StageProvider, ...] = Field(default=(), max_length=MAX_PLAN_PROVIDERS)
    assets: PlanAssets
    agent: AgentRepairPolicy = Field(default_factory=AgentRepairPolicy)
    notes: str = Field(default="", max_length=500)

    @field_validator("providers")
    @classmethod
    def one_provider_per_stage(
        cls, value: tuple[StageProvider, ...]
    ) -> tuple[StageProvider, ...]:
        seen: set[str] = set()
        for entry in value:
            key = str(entry.stage)
            if key in seen:
                raise ValueError(f"阶段 {key} 重复登记交付后端")
            seen.add(key)
        return tuple(sorted(value, key=lambda item: str(item.stage)))

    @model_validator(mode="after")
    def simulation_is_pinned(self) -> Self:
        # 判定门槛在真实仿真证据上（红线 1/9）：完整输入必须把 simulation 阶段的
        # 交付后端固定下来，否则 Run 无法说明「用哪个配方跑的」。
        if not any(entry.stage is StageKind.SIMULATION for entry in self.providers):
            raise ValueError("完整输入必须为 simulation 阶段登记交付后端")
        if self.agent.enabled and self.seed is None:
            raise ValueError("启用 Agent 修复必须固定随机种子，否则重放无法复现")
        return self

    @property
    def remote_stages(self) -> tuple[str, ...]:
        return tuple(str(entry.stage) for entry in self.providers if entry.backend == "provider")

    @property
    def expected_tests(self) -> int:
        return self.assets.expected_tests

    @property
    def protected_digest(self) -> str:
        return self.assets.protected_digest

    def payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", by_alias=True)

    @property
    def checksum(self) -> Checksum:
        return text_bundle_digest(self.payload())


@dataclass(frozen=True)
class PlanBindingRecord:
    """旁表读回的一行：Plan 身份 + 冻结的 schema 2 输入。"""

    plan_binding_id: str
    scope: ResourceScope
    design_id: str
    task_id: str
    plan_version_id: str
    pin: PlanInputPin
    checksum: str
    created_by: str
    created_at: datetime

    def __post_init__(self) -> None:
        if self.checksum != self.pin.checksum:
            raise ValueError("Plan 完整输入正文与登记 checksum 不一致")


def parse_plan_pin(raw: object) -> PlanInputPin:
    """把旁表 ``spec_json`` 解析回领域对象；未知 schema 显式报错，不猜。"""

    if not isinstance(raw, dict):
        raise InvalidRequestError("Plan 完整输入不是对象")
    schema = raw.get("schema")
    if schema != PLAN_INPUT_SCHEMA:
        raise InvalidRequestError("Plan 完整输入 schema 未知", schema=schema)
    try:
        return PlanInputPin.model_validate(raw)
    except ValueError as exc:
        raise InvalidRequestError("Plan 完整输入不合法", error=str(exc)) from exc


__all__ = [
    "AgentRepairPolicy",
    "AssetRole",
    "MAX_ASSET_BYTES",
    "MAX_ASSET_FILES",
    "PLAN_INPUT_MODEL_ID",
    "PLAN_INPUT_SCHEMA",
    "PLAN_STAGE_KINDS",
    "PROTECTED_ROLES",
    "PlanAsset",
    "PlanAssets",
    "PlanBindingRecord",
    "PlanInputPin",
    "StageProvider",
    "parse_plan_pin",
]
