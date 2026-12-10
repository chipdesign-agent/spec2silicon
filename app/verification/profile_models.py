"""产品侧 Simulator Profile 的领域契约（对应 unified_15 的 profile 两张表）。

与 ``app/tools/eda/profiles.py`` 的分工：那个模块是**唯一**能解析真实命令的批准目录；
本模块是产品可增删改的配置外壳——命名、描述、状态、默认版本指针、HDL 标准、
能力开关、资源上限与远程 Provider 绑定。

不得越过的边界（方案 §5.3 第 151-152 行、§2「Simulator Profiles」行）：

* profile 版本只能**选择**批准目录里的配方（``catalogue_profile_id``），绝不携带
  argv / compile_args / 镜像 / 宿主路径 / 脚本 —— 字段里根本不存在这些入口，
  ``extra="forbid"`` 让多写的键直接 422，而不是被忽略；
* ``simulator``、``experimental``、本地可执行性一律由 catalogue 反查得出，
  不接受客户端声明，因此也就无法把实验性商业仿真器说成本地可跑；
* 能力是 catalogue 声明的**子集**：请求超出即 ``UNSUPPORTED``，
  绝不静默降级（不支持覆盖率却请求覆盖率 = 报错，不是自动关掉）；
* 资源沿用 :class:`app.scheduling.models.ResourceRequest` 与既有 clamp 机制，
  裁剪差异写进记录，预检据此展示「请求 vs 批准」，不假装拿到了请求的量；
* 版本行只追加；禁用/设默认只动 head，历史版本内容永远不变。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from app.errors import InvalidRequestError
from app.models.rtl_bundle import text_bundle_digest
from app.scheduling.models import ResourceLimits, ResourceRequest, decide_resources
from app.security.scope import ResourceScope
from app.tools.eda.profiles import (
    PROFILE_ID_PATTERN,
    SimulatorProfile,
    TraceFormat,
    ensure_capabilities,
    get_profile,
)
from app.workflow.unified.models import Checksum, Contract, StageKind

#: 对外领域模型标识（存储里的 ``config_json`` 自带 schema 判别式）。
PROFILE_MODEL_ID = "simulator-profile@1"
CONFIG_SCHEMA_VERSION = 1

#: 方案 §5.3：profile 允许声明的阶段就是执行链上真实存在的阶段，不含后端演示位。
PROFILE_STAGE_KINDS: frozenset[StageKind] = frozenset({
    StageKind.LINT, StageKind.SIMULATION, StageKind.FORMAL, StageKind.COVERAGE,
    StageKind.MUTATION, StageKind.SYNTHESIS, StageKind.NETLIST,
})

#: hdl_standard -> ``SimulatorProfile.top_level_lang`` 所属语言族。
#: 声明 vhdl 但批准目录是 verilog 配方属于配置错误，必须在写入前拦住。
HDL_STANDARD_LANG: dict[str, str] = {
    "verilog-2001": "verilog",
    "verilog-2005": "verilog",
    "systemverilog-2012": "verilog",
    "systemverilog-2017": "verilog",
    "vhdl-93": "vhdl",
    "vhdl-2008": "vhdl",
}
HdlStandard = Literal[
    "verilog-2001", "verilog-2005", "systemverilog-2012",
    "systemverilog-2017", "vhdl-93", "vhdl-2008",
]
TraceChoice = Literal["none", "vcd", "fst"]
ProviderRef = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")]
_SIMULATOR_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,63}$")

#: 产品侧硬上限；workspace 配额只能进一步收紧，不能放宽。
PROFILE_RESOURCE_CEILING = ResourceLimits(
    max_cpus=8, max_memory_mib=16 * 1024, max_timeout_s=3600,
    sources={
        "cpus": "simulator_profile_ceiling",
        "memory_mib": "simulator_profile_ceiling",
        "timeout_s": "simulator_profile_ceiling",
    },
)


class ProfileStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"
    ARCHIVED = "archived"


class VersionStatus(StrEnum):
    ACTIVE = "active"
    RETIRED = "retired"


class ProfileDiagnostic:
    """profile 校验条目；与图诊断分词表，避免两个域互相耦合。"""

    __slots__ = ("code", "level", "message", "field")

    def __init__(self, code: str, level: str, message: str, field: str | None = None) -> None:
        self.code = code
        self.level = level
        self.message = message
        self.field = field

    def payload(self) -> dict[str, object]:
        return {"code": self.code, "level": self.level, "message": self.message, "field": self.field}

    def __repr__(self) -> str:  # pragma: no cover - 只为排错输出可读
        return f"ProfileDiagnostic({self.level}:{self.code})"


class SimulatorProfileSpec(Contract):
    """一个 profile 版本的可编辑正文。

    刻意没有 argv/args/image/script 一类字段：真实参数只由批准目录解析。
    """

    schema_version: Literal[1] = Field(default=CONFIG_SCHEMA_VERSION, alias="schema")
    catalogue_profile_id: str = Field(pattern=PROFILE_ID_PATTERN.pattern)
    hdl_standard: HdlStandard
    trace_format: TraceChoice = "none"
    coverage: StrictBool = False
    stages: tuple[StageKind, ...] = Field(default=(), max_length=8)
    resources: ResourceRequest
    provider_id: ProviderRef | None = None
    notes: str = Field(default="", max_length=500)

    @field_validator("stages")
    @classmethod
    def known_stages(cls, value: tuple[StageKind, ...]) -> tuple[StageKind, ...]:
        unknown = [str(item) for item in value if item not in PROFILE_STAGE_KINDS]
        if unknown:
            raise ValueError(f"阶段不在允许列表: {sorted(set(unknown))}")
        if len(set(value)) != len(value):
            raise ValueError("stages 不能重复")
        # 按名字固化顺序：同一组阶段的不同书写顺序必须得到同一 checksum，
        # 否则重排下拉框会凭空多出一个不可变版本。
        return tuple(sorted(value, key=str))

    @model_validator(mode="after")
    def simulation_is_always_approved(self) -> Self:
        # 仿真是判定门槛所在（红线 1/9）：profile 若不批准 simulation 就等于
        # 绕开 results.xml，这里直接把它固定进去，而不是允许用户取消。
        if StageKind.SIMULATION not in self.stages:
            raise ValueError("simulator profile 必须批准 simulation 阶段")
        return self

    def payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", by_alias=True)

    @property
    def checksum(self) -> Checksum:
        return text_bundle_digest(self.payload())


@dataclass(frozen=True)
class ResolvedProfile:
    """catalogue + spec 解析出的运行期事实；所有字段都不是客户端可声明的。"""

    simulator: str
    experimental: bool
    local_runnable: bool
    top_level_lang: str
    catalogue_digest: str
    trace_formats: tuple[TraceFormat, ...]
    coverage: bool
    stages: tuple[str, ...]
    resources: ResourceRequest
    requested_resources: ResourceRequest
    clamped: tuple[dict[str, object], ...]

    def capabilities(self) -> dict[str, object]:
        """存进 ``capabilities_json`` 的判定依据；运行期只读这里，不重算。"""

        return {
            "simulator": self.simulator,
            "experimental": self.experimental,
            "local_runnable": self.local_runnable,
            "top_level_lang": self.top_level_lang,
            "trace_formats": list(self.trace_formats),
            "coverage": self.coverage,
            "stages": list(self.stages),
            "catalogue_digest": self.catalogue_digest,
        }

    def resources_payload(self) -> dict[str, object]:
        return {
            "approved": self.resources.model_dump(mode="json"),
            "requested": self.requested_resources.model_dump(mode="json"),
            "clamped": list(self.clamped),
        }


def resolve_profile_spec(
    spec: SimulatorProfileSpec,
    *,
    limits: ResourceLimits = PROFILE_RESOURCE_CEILING,
) -> ResolvedProfile:
    """把产品配置解析成运行期事实；任何超出批准目录的诉求都直接拒绝。

    未登记的 ``catalogue_profile_id`` 走 :class:`~app.errors.UnsupportedToolError`
    （不回落默认值，见 ``get_profile``），能力越界同理。
    """

    profile: SimulatorProfile = get_profile(spec.catalogue_profile_id)
    if HDL_STANDARD_LANG[spec.hdl_standard] != profile.top_level_lang:
        raise InvalidRequestError(
            "HDL 标准与该配方的语言不符",
            catalogue_profile_id=spec.catalogue_profile_id,
            hdl_standard=spec.hdl_standard,
            top_level_lang=profile.top_level_lang,
        )
    # 先校验能力再取资源：能力不成立时后面都无意义，也不能把 NOT_READY 说成 PASS。
    ensure_capabilities(profile, trace_format=spec.trace_format, coverage=spec.coverage)
    decision = decide_resources(spec.resources, limits, accept_clamp=True)
    clamped = tuple(
        {"field": name, "requested": entry.requested, "approved": entry.approved,
         "source": entry.source}
        for name, entry in sorted(decision.clamped.items())
    )
    return ResolvedProfile(
        simulator=profile.simulator,
        experimental=profile.experimental,
        local_runnable=profile.local_runnable,
        top_level_lang=profile.top_level_lang,
        catalogue_digest=profile.digest(),
        # 「none」表示本版本不产出波形；capabilities 只承诺这一版真正拿得到的东西。
        trace_formats=() if spec.trace_format == "none" else (spec.trace_format,),
        coverage=spec.coverage,
        stages=tuple(sorted(str(item) for item in spec.stages)),
        resources=decision.approved,
        requested_resources=decision.requested,
        clamped=clamped,
    )


def profile_findings(
    spec: SimulatorProfileSpec, resolved: ResolvedProfile
) -> tuple[ProfileDiagnostic, ...]:
    """不抛异常但必须让 UI 说清楚的事项；``error`` 级会挡住发布与绑定。"""

    findings: list[ProfileDiagnostic] = []
    if resolved.experimental and not spec.provider_id:
        findings.append(ProfileDiagnostic(
            "provider_required", "error",
            f"{resolved.simulator} 是实验性配方，本地不可执行，必须绑定远程 EDA Provider",
            field="provider_id",
        ))
    for entry in resolved.clamped:
        findings.append(ProfileDiagnostic(
            "resources_clamped", "warning",
            f"资源 {entry['field']} 由 {entry['requested']} 裁剪到 {entry['approved']}"
            f"（来源 {entry['source']}）",
            field=str(entry["field"]),
        ))
    if not resolved.local_runnable and not resolved.experimental:
        findings.append(ProfileDiagnostic(
            "local_execution_unavailable", "error",
            f"{resolved.simulator} 没有本地执行链，本轮不能产出真实仿真证据",
            field="catalogue_profile_id",
        ))
    if StageKind.COVERAGE in resolved.stages and not resolved.coverage:
        findings.append(ProfileDiagnostic(
            "coverage_unsupported", "error",
            "该配方未声明覆盖率能力，不能批准 coverage 阶段",
            field="coverage",
        ))
    if StageKind.SIMULATION in resolved.stages and spec.trace_format != "none":
        findings.append(ProfileDiagnostic(
            "trace_enabled", "warning",
            f"已开启 {spec.trace_format} 波形转储，运行时长与产物体积都会上升",
            field="trace_format",
        ))
    return tuple(findings)


@dataclass(frozen=True)
class ProfileVersionRecord:
    """不可变的 profile 版本行：正文 + catalogue 解析结果 + 内容摘要。"""

    profile_version_id: str
    profile_id: str
    scope: ResourceScope
    version: int
    spec: SimulatorProfileSpec
    simulator: str
    hdl_standard: str
    capabilities: dict[str, object]
    resources: dict[str, object]
    status: VersionStatus
    checksum: str
    message: str
    created_by: str
    created_at: datetime

    def __post_init__(self) -> None:
        if self.checksum != self.spec.checksum:
            raise ValueError("profile 版本正文与 checksum 不一致")
        # 历史行只做**自洽**校验：批准目录日后加了配方时，旧版本仍须可读。
        # 与 catalogue 的对账只发生在写入（add_version）与显式 validate。
        if not _SIMULATOR_PATTERN.match(self.simulator):
            raise ValueError("profile 版本登记了非法的仿真器标识")
        if self.capabilities.get("simulator") != self.simulator:
            raise ValueError("profile 版本能力快照与登记的仿真器不一致")
        if self.hdl_standard != self.spec.hdl_standard:
            raise ValueError("profile 版本登记的 HDL 标准与正文不符")
        approved = self.resources.get("approved")
        if approved != self.spec.resources.model_dump(mode="json"):
            raise ValueError("profile 版本批准资源与正文不一致")

    @property
    def local_runnable(self) -> bool:
        return bool(self.capabilities.get("local_runnable"))

    def payload(self) -> dict[str, object]:
        return {
            "profile_version_id": self.profile_version_id,
            "profile_id": self.profile_id,
            "version": self.version,
            "simulator": self.simulator,
            "hdl_standard": self.hdl_standard,
            "config": self.spec.payload(),
            "capabilities": self.capabilities,
            "resources": self.resources,
            "status": str(self.status),
            "checksum": self.checksum,
            "message": self.message,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat(),
        }


@dataclass(frozen=True)
class SimulatorProfileRecord:
    """profile head：命名、状态与版本指针；正文在版本表里。"""

    profile_id: str
    scope: ResourceScope
    name: str
    display_name: str
    description: str
    status: ProfileStatus
    default_version: int
    head_version: int
    version: int
    checksum: str
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime

    @property
    def has_default(self) -> bool:
        """``default_version = 0`` 表示尚未指定默认（避免为空头指针引入可空外键）。"""

        return self.default_version > 0

    def payload(self) -> dict[str, object]:
        return profile_head_bundle(
            name=self.name, display_name=self.display_name, description=self.description,
            status=self.status, default_version=self.default_version,
            head_version=self.head_version,
        )

    @property
    def expected_checksum(self) -> Checksum:
        return text_bundle_digest(self.payload())

    def __post_init__(self) -> None:
        if self.checksum != self.expected_checksum:
            raise ValueError("profile head 正文与 checksum 不一致")
        if self.head_version < 0 or self.default_version < 0:
            raise ValueError("profile 版本指针不能为负")
        if self.default_version > self.head_version:
            raise ValueError("默认版本指针不得越过 head")

    def describe(self) -> dict[str, object]:
        return {
            "profile_id": self.profile_id,
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "status": str(self.status),
            "default_version": self.default_version,
            "head_version": self.head_version,
            "version": self.version,
            "checksum": self.checksum,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat(),
            "updated_by": self.updated_by,
            "updated_at": self.updated_at.isoformat(),
        }


def profile_head_bundle(
    *,
    name: str,
    display_name: str,
    description: str,
    status: ProfileStatus | str,
    default_version: int,
    head_version: int,
) -> dict[str, object]:
    """head 的可变元数据集合；写侧与读侧共用一份，避免摘要算法漂移。"""

    return {
        "name": name,
        "display_name": display_name,
        "description": description,
        "status": str(status),
        "default_version": default_version,
        "head_version": head_version,
    }


def profile_head_digest(**kwargs: object) -> str:
    return text_bundle_digest(profile_head_bundle(**kwargs))  # type: ignore[arg-type]


__all__ = [
    "CONFIG_SCHEMA_VERSION",
    "HDL_STANDARD_LANG",
    "PROFILE_MODEL_ID",
    "PROFILE_RESOURCE_CEILING",
    "PROFILE_STAGE_KINDS",
    "ProfileDiagnostic",
    "ProfileStatus",
    "ProfileVersionRecord",
    "ResolvedProfile",
    "SimulatorProfileRecord",
    "SimulatorProfileSpec",
    "VersionStatus",
    "profile_findings",
    "profile_head_bundle",
    "profile_head_digest",
    "resolve_profile_spec",
]
