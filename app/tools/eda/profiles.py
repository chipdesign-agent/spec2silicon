"""仿真器 Profile 声明与 ``profile.mk`` 生成（阶段 E1）。

约束：

* profile 只来自本模块的静态登记，请求体只能给 ``profile_id``，不能带 argv；
* 写进 ``profile.mk`` 的每个 token 都过字符白名单，不拼接未校验参数；
* 默认 profile 与历史配方逐项一致：``SIM := verilator`` + ``EXTRA_ARGS += --timing``；
* 实验性 profile（questa/vcs/xcelium）默认不可在本地执行，必须由外部后端提供
  ``results.xml``，判定门槛见 :mod:`app.tools.eda.mcp_backend`。
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import UnsupportedToolError

PROFILE_ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
MAKE_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9._/:+=,@-]{1,200}$")
LANG_PATTERN = re.compile(r"^[A-Za-z]{1,16}$")
WAVEFORM_FILENAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MEDIA_TYPE_PATTERN = re.compile(r"^[a-z]+/[a-z0-9.+-]{1,64}$")

DEFAULT_PROFILE_ID = "verilator"

#: 允许在本地（宿主或受管容器）直接执行的仿真器；其余必须走外部后端。
LOCAL_SIMULATORS = frozenset({"verilator", "icarus"})

SimulatorKind = Literal["verilator", "icarus", "questa", "vcs", "xcelium"]
TraceFormat = Literal["vcd", "fst"]


class SimulatorProfile(BaseModel):
    """一个可选择的仿真器配方；不包含任何请求期参数。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")
    version: int = Field(default=1, ge=1, le=1000)
    display_name: str = Field(min_length=1, max_length=80)
    simulator: SimulatorKind
    experimental: bool = False
    trace_formats: tuple[TraceFormat, ...] = ()
    coverage: bool = False
    waveform_filename: str = "dump.vcd"
    waveform_media_type: str = "application/vcd"
    top_level_lang: str = "verilog"
    compile_args: tuple[str, ...] = ()
    sim_args: tuple[str, ...] = ()
    extra_args: tuple[str, ...] = ()
    description: str = Field(default="", max_length=200)

    @field_validator("compile_args", "sim_args", "extra_args")
    @classmethod
    def make_tokens(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            if not MAKE_TOKEN_PATTERN.match(value):
                raise ValueError(f"make 参数不符合白名单: {value!r}")
        return values

    @field_validator("top_level_lang")
    @classmethod
    def lang_token(cls, value: str) -> str:
        if not LANG_PATTERN.match(value):
            raise ValueError(f"top_level_lang 非法: {value!r}")
        return value

    @field_validator("waveform_filename")
    @classmethod
    def filename_token(cls, value: str) -> str:
        if not WAVEFORM_FILENAME_PATTERN.match(value):
            raise ValueError(f"波形文件名非法: {value!r}")
        return value

    @field_validator("waveform_media_type")
    @classmethod
    def media_type_token(cls, value: str) -> str:
        if not MEDIA_TYPE_PATTERN.match(value):
            raise ValueError(f"波形 media type 非法: {value!r}")
        return value

    @model_validator(mode="after")
    def capability_consistency(self) -> SimulatorProfile:
        if self.experimental and (self.coverage or self.trace_formats):
            raise ValueError("实验性 profile 不得声明覆盖率或波形能力")
        if self.trace_formats and not self.waveform_filename:
            raise ValueError("声明波形能力时必须给出波形文件名")
        return self

    @property
    def local_runnable(self) -> bool:
        """是否允许在本地执行链上真实启动。"""
        return not self.experimental and self.simulator in LOCAL_SIMULATORS

    def identity(self) -> dict[str, object]:
        """构建缓存与运行记录用的稳定身份；参数变化必须改变该值。"""
        return {
            "profile_id": self.profile_id,
            "version": self.version,
            "simulator": self.simulator,
            "experimental": self.experimental,
            "trace_formats": list(self.trace_formats),
            "coverage": self.coverage,
            "compile_args": list(self.compile_args),
            "sim_args": list(self.sim_args),
            "extra_args": list(self.extra_args),
            "top_level_lang": self.top_level_lang,
        }

    def digest(self) -> str:
        payload = json.dumps(self.identity(), sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


BUILTIN_PROFILES: tuple[SimulatorProfile, ...] = (
    SimulatorProfile(
        profile_id="verilator",
        display_name="Verilator",
        simulator="verilator",
        trace_formats=("vcd",),
        coverage=True,
        extra_args=("--timing",),
        description="默认开源仿真器；支持 VCD 波形与行/翻转覆盖率",
    ),
    SimulatorProfile(
        profile_id="icarus",
        display_name="Icarus Verilog",
        simulator="icarus",
        compile_args=("-g2012",),
        description="开源仿真器；波形与覆盖率能力尚未接通",
    ),
    SimulatorProfile(
        profile_id="questa-experimental",
        display_name="Questa（实验）",
        simulator="questa",
        experimental=True,
        description="需客户侧 MCP 后端回传 results.xml；本地不可执行",
    ),
    SimulatorProfile(
        profile_id="vcs-experimental",
        display_name="VCS（实验）",
        simulator="vcs",
        experimental=True,
        description="需客户侧 MCP 后端回传 results.xml；本地不可执行",
    ),
    SimulatorProfile(
        profile_id="xcelium-experimental",
        display_name="Xcelium（实验）",
        simulator="xcelium",
        experimental=True,
        description="需客户侧 MCP 后端回传 results.xml；本地不可执行",
    ),
)


def list_profiles(*, include_experimental: bool = False) -> tuple[SimulatorProfile, ...]:
    return tuple(
        profile
        for profile in BUILTIN_PROFILES
        if include_experimental or not profile.experimental
    )


def get_profile(profile_id: str) -> SimulatorProfile:
    """按稳定 id 取 profile；未登记一律拒绝，不回落默认值。"""
    for profile in BUILTIN_PROFILES:
        if profile.profile_id == profile_id:
            return profile
    raise UnsupportedToolError(
        "未登记的仿真器 profile", profile=profile_id, known=sorted(
            item.profile_id for item in BUILTIN_PROFILES
        )
    )


def default_profile() -> SimulatorProfile:
    return get_profile(DEFAULT_PROFILE_ID)


def profile_for_simulator(simulator: str) -> SimulatorProfile:
    """按仿真器名取可本地执行的 profile；实验性 profile 不在此路经。"""
    for profile in BUILTIN_PROFILES:
        if profile.simulator == simulator and profile.local_runnable:
            return profile
    raise UnsupportedToolError(
        "该仿真器没有可本地执行的 profile",
        simulator=simulator,
        local=sorted(item.simulator for item in BUILTIN_PROFILES if item.local_runnable),
    )


def ensure_capabilities(
    profile: SimulatorProfile, *, trace_format: str = "none", coverage: bool = False
) -> None:
    """请求能力超出 profile 声明时直接拒绝；不做静默降级。"""
    if trace_format != "none" and trace_format not in profile.trace_formats:
        raise UnsupportedToolError(
            "该仿真器 profile 未声明此波形格式",
            profile=profile.profile_id,
            trace_format=trace_format,
            supported=list(profile.trace_formats) or ["none"],
        )
    if coverage and not profile.coverage:
        raise UnsupportedToolError(
            "该仿真器 profile 未声明覆盖率能力",
            profile=profile.profile_id,
            coverage=True,
        )


def render_profile_mk(profile: SimulatorProfile) -> str:
    """生成确定性 ``profile.mk``；内容只来自已校验的静态声明。"""
    lines = [
        "# generated by chipdesign-agent; do not edit.",
        f"# profile: {profile.profile_id} v{profile.version}",
        f"SIM := {profile.simulator}",
        f"CDA_SIMULATOR_FAMILY := {profile.simulator}",
        f"TOPLEVEL_LANG := {profile.top_level_lang}",
    ]
    for name, values in (
        ("COMPILE_ARGS", profile.compile_args),
        ("SIM_ARGS", profile.sim_args),
        ("EXTRA_ARGS", profile.extra_args),
    ):
        if values:
            lines.append(f"{name} += {' '.join(values)}")
    return "\n".join(lines) + "\n"


__all__ = [
    "BUILTIN_PROFILES",
    "DEFAULT_PROFILE_ID",
    "LOCAL_SIMULATORS",
    "SimulatorProfile",
    "default_profile",
    "ensure_capabilities",
    "get_profile",
    "list_profiles",
    "profile_for_simulator",
    "render_profile_mk",
]
