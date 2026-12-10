"""执行目标 = 仿真器 Profile × 执行后端（阶段 E3）。

三条边界：

* 请求体只能给 ``<profile_id>@<backend>`` 这一个稳定字符串，不接受 URL、argv 或
  镜像名；具体连接信息一律来自部署环境变量与已审批端点；
* 未登记、未启用或与 profile 不匹配的组合一律 ``UNSUPPORTED``，不回落默认值；
* 实验性 profile（questa / vcs / xcelium）只能在外部后端上执行——本机没有许可证，
  本地目标直接拒绝，避免"选了个商业仿真器然后悄悄用 verilator 跑"。

容器后端（``docker``）不由请求自由开启：是否允许以容器为目标由部署方用
``CDA_DOCKER_TARGET=1`` 显式声明，实际隔离强度仍由 :mod:`app.workflow.v2.sandbox`
在运行时判定（拿不到就 BLOCKED）。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import UnsupportedToolError
from app.tools.eda.profiles import (
    DEFAULT_PROFILE_ID,
    SimulatorProfile,
    get_profile,
    list_profiles,
)

BackendKind = Literal["local_process", "docker", "mcp"]

DEFAULT_BACKEND: BackendKind = "local_process"
BACKEND_KINDS: tuple[BackendKind, ...] = ("local_process", "docker", "mcp")

#: MCP 后端必须显式配置：已审批端点 id 与它的 https 入口。
ENV_MCP_ENDPOINT_ID = "CDA_MCP_ENDPOINT_ID"
ENV_MCP_ENDPOINT_URI = "CDA_MCP_ENDPOINT_URI"
#: 可选：主机白名单（逗号分隔）与私网例外（客户内网部署）。
ENV_MCP_ALLOWED_HOSTS = "CDA_MCP_ALLOWED_HOSTS"
ENV_MCP_ALLOW_PRIVATE = "CDA_MCP_ALLOW_PRIVATE"
#: 可选：凭据引用名（真正的密钥只存环境变量，不进入请求体或归档）。
ENV_MCP_SECRET_REF = "CDA_MCP_SECRET_REF"
#: 部署方显式允许把容器作为执行目标（否则只作为运行时隔离手段）。
ENV_DOCKER_TARGET = "CDA_DOCKER_TARGET"

TARGET_PATTERN = re.compile(r"^(?P<profile>[a-z][a-z0-9-]{0,31})@(?P<backend>[a-z_]{1,16})$")
ENDPOINT_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")

_TRUTHY = frozenset({"1", "true", "yes", "on"})


class ExecutionTargetView(BaseModel):
    """``/v2/capabilities`` 的执行目标投影；``signoff`` 恒为 False。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    target_id: str = Field(min_length=1, max_length=64)
    profile_id: str
    profile_version: int = Field(ge=1)
    display_name: str
    simulator: str
    backend: str
    experimental: bool = False
    available: bool = False
    unavailable_reason: str = Field(default="", max_length=200)
    trace_formats: tuple[str, ...] = ()
    coverage: bool = False
    signoff: Literal[False] = False


class ExecutionTarget(BaseModel):
    """一次运行选定的目标；:class:`SimulatorProfile` 与后端组合不可变。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile: SimulatorProfile
    backend: BackendKind = DEFAULT_BACKEND

    @property
    def target_id(self) -> str:
        return f"{self.profile.profile_id}@{self.backend}"

    @property
    def external(self) -> bool:
        return self.backend == "mcp"

    def identity(self) -> dict[str, object]:
        """构建缓存/运行记录用的稳定身份（profile 字段变化必须改变该值）。"""
        return {"profile": self.profile.identity(), "backend": self.backend}


@dataclass(frozen=True)
class McpBridgeConfig:
    """外部仿真桥的部署配置；凭据不在此处（由网关按 secret_ref 解引用）。"""

    endpoint_id: str
    uri: str
    allowed_hosts: tuple[str, ...] = ()
    allow_private: bool = False
    secret_ref: str | None = None


def default_target() -> ExecutionTarget:
    return ExecutionTarget(profile=get_profile(DEFAULT_PROFILE_ID))


def _flag(raw: str | None) -> bool:
    return (raw or "").strip().lower() in _TRUTHY


def mcp_bridge_config(env: Mapping[str, str]) -> McpBridgeConfig | None:
    """读 MCP 桥配置；两项缺一即视为未配置（返回 None，不抛错）。"""
    endpoint_id = (env.get(ENV_MCP_ENDPOINT_ID) or "").strip()
    uri = (env.get(ENV_MCP_ENDPOINT_URI) or "").strip()
    if not endpoint_id or not uri:
        return None
    if not ENDPOINT_ID_PATTERN.match(endpoint_id):
        raise UnsupportedToolError(
            f"{ENV_MCP_ENDPOINT_ID} 必须是 1..64 位小写标识符",
            endpoint_id=endpoint_id,
        )
    hosts = tuple(
        dict.fromkeys(
            item.strip().lower()
            for item in (env.get(ENV_MCP_ALLOWED_HOSTS) or "").split(",")
            if item.strip()
        )
    )
    return McpBridgeConfig(
        endpoint_id=endpoint_id,
        uri=uri,
        allowed_hosts=hosts,
        allow_private=_flag(env.get(ENV_MCP_ALLOW_PRIVATE)),
        secret_ref=(env.get(ENV_MCP_SECRET_REF) or "").strip() or None,
    )


def _unavailable_reason(
    profile: SimulatorProfile, backend: BackendKind, env: Mapping[str, str]
) -> str:
    """返回空串表示可用；否则是给能力视图看的拒绝原因。"""
    if profile.experimental and backend != "mcp":
        return "实验性 profile 只能经外部 MCP 后端执行"
    if backend == "local_process":
        return "" if profile.local_runnable else "该仿真器没有本地执行配方"
    if backend == "docker":
        if not profile.local_runnable:
            return "该仿真器没有可容器化的执行配方"
        if not _flag(env.get(ENV_DOCKER_TARGET)):
            return f"容器目标未由部署方启用（{ENV_DOCKER_TARGET}=1）"
        return ""
    if mcp_bridge_config(env) is None:
        return f"未配置外部执行后端（{ENV_MCP_ENDPOINT_ID}/{ENV_MCP_ENDPOINT_URI}）"
    return ""


def parse_execution_target(
    value: str | None, *, env: Mapping[str, str] | None = None
) -> ExecutionTarget:
    """把请求里的 ``<profile>@<backend>`` 解析成执行目标。

    ``None`` / 空串表示默认 ``verilator@local_process``（与阶段 E 之前完全一致）。
    """
    environment: Mapping[str, str] = env or {}
    text = (value or "").strip()
    if not text:
        return default_target()
    match = TARGET_PATTERN.match(text)
    if match is None:
        raise UnsupportedToolError(
            "执行目标格式必须是 <profile_id>@<backend>",
            execution_target=text,
            backends=list(BACKEND_KINDS),
        )
    backend = match.group("backend")
    if backend not in BACKEND_KINDS:
        raise UnsupportedToolError(
            "未登记的执行后端",
            execution_target=text,
            backends=list(BACKEND_KINDS),
        )
    profile = get_profile(match.group("profile"))
    reason = _unavailable_reason(profile, backend, environment)  # type: ignore[arg-type]
    if reason:
        raise UnsupportedToolError(
            "该执行目标当前不可用", execution_target=text, reason=reason
        )
    return ExecutionTarget(profile=profile, backend=backend)  # type: ignore[arg-type]


def execution_target_views(
    *, env: Mapping[str, str] | None = None, include_experimental: bool = False
) -> tuple[ExecutionTargetView, ...]:
    """能力投影：把每个 profile×backend 组合连同可用性一起列出来。"""
    environment: Mapping[str, str] = env or {}
    views: list[ExecutionTargetView] = []
    for profile in list_profiles(include_experimental=include_experimental):
        for backend in BACKEND_KINDS:
            reason = _unavailable_reason(profile, backend, environment)
            views.append(
                ExecutionTargetView(
                    target_id=f"{profile.profile_id}@{backend}",
                    profile_id=profile.profile_id,
                    profile_version=profile.version,
                    display_name=profile.display_name,
                    simulator=profile.simulator,
                    backend=backend,
                    experimental=profile.experimental,
                    available=not reason,
                    unavailable_reason=reason,
                    trace_formats=tuple(profile.trace_formats),
                    coverage=profile.coverage,
                )
            )
    return tuple(views)


__all__ = [
    "BACKEND_KINDS",
    "BackendKind",
    "DEFAULT_BACKEND",
    "ENV_DOCKER_TARGET",
    "ENV_MCP_ALLOWED_HOSTS",
    "ENV_MCP_ALLOW_PRIVATE",
    "ENV_MCP_ENDPOINT_ID",
    "ENV_MCP_ENDPOINT_URI",
    "ENV_MCP_SECRET_REF",
    "ExecutionTarget",
    "ExecutionTargetView",
    "McpBridgeConfig",
    "default_target",
    "execution_target_views",
    "mcp_bridge_config",
    "parse_execution_target",
]
