"""执行环境注册：描述工具实际运行在哪里、使用什么版本。

Environment 与 Capability 是两个独立概念：
- Capability 描述工具**能做什么**（stage, target, inputs, outputs）
- Environment 描述工具**在哪里运行**（镜像、工具链版本、资源、安全策略）

一个 Environment 可以包含多个 Capability。
一个 Capability 可以由不同 Environment 提供。

设计原则：
- 镜像使用不可变 Digest 固定版本
- 环境版本化管理，已执行的 Run 保留使用的版本
- 不重复 Capability Registry，只做映射
- ResourceProfile 和 SecurityProfile 从硬编码提升为可配置实体
"""
from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.errors import ConfigurationError

#: 内置示例环境使用的占位镜像摘要：全零，不对应任何真实镜像。
PLACEHOLDER_IMAGE_DIGEST = "sha256:" + "0" * 64

# ---------------------------------------------------------------------------
# Toolchain Manifest
# ---------------------------------------------------------------------------


class ToolVersion(BaseModel):
    """一个工具的版本声明。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    version: str = Field(min_length=1, max_length=64)
    #: 可选：工具的可执行文件名（用于探测）
    binary: str = ""
    #: 可选：验证命令 key（白名单中的探测命令）
    probe_command: str = ""

    @model_validator(mode="after")
    def consistent_binary(self) -> ToolVersion:
        if self.binary and self.probe_command and self.binary not in self.probe_command:
            # 允许 probe_command 是复合命令（如 "yosys.version"），不强制包含 binary
            pass
        return self


class ToolchainManifest(BaseModel):
    """一个环境中安装的工具清单。

    不允许只根据镜像 Tag 判断工具版本——必须显式声明。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    tools: tuple[ToolVersion, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def unique_tool_names(self) -> ToolchainManifest:
        names = [t.name for t in self.tools]
        if len(names) != len(set(names)):
            raise ValueError(f"工具链清单包含重复工具名: {names}")
        return self

    def get_tool(self, name: str) -> ToolVersion | None:
        for tool in self.tools:
            if tool.name == name:
                return tool
        return None

    @property
    def tool_names(self) -> tuple[str, ...]:
        return tuple(t.name for t in self.tools)


# ---------------------------------------------------------------------------
# Resource Profile
# ---------------------------------------------------------------------------


class ResourceProfile(BaseModel):
    """资源配置档案。

    从硬编码的 ResourceTier 提升为可配置实体。
    资源配置由控制面决定，用户不能直接传入任意 Docker HostConfig。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    display_name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)

    # 计算资源
    cpus: float = Field(ge=0.5, le=8.0)
    memory_mib: int = Field(ge=256, le=16 * 1024)
    memory_swap_mib: int | None = Field(default=None, ge=0, le=32 * 1024)
    pids_limit: int = Field(default=256, ge=16, le=65536)

    # 存储
    tmpfs_size_mib: int = Field(default=64, ge=16, le=1024)
    max_artifact_size_mib: int = Field(default=256, ge=1, le=2048)

    # 时间
    timeout_s: int = Field(default=600, ge=30, le=7200)

    @model_validator(mode="after")
    def swap_ge_memory(self) -> ResourceProfile:
        if self.memory_swap_mib is not None and self.memory_swap_mib < self.memory_mib:
            raise ValueError("memory_swap_mib 不能小于 memory_mib")
        return self


# 内置资源档案（与现有 ResourceTier 对齐）
BUILTIN_RESOURCE_PROFILES: dict[str, ResourceProfile] = {
    "small": ResourceProfile(
        profile_id="small",
        display_name="Small (1 CPU, 2 GiB)",
        description="轻量任务：仿真、覆盖率",
        cpus=1.0, memory_mib=2048, pids_limit=256, timeout_s=600,
    ),
    "medium": ResourceProfile(
        profile_id="medium",
        display_name="Medium (2 CPU, 4 GiB)",
        description="标准任务：综合、形式验证",
        cpus=2.0, memory_mib=4096, pids_limit=512, timeout_s=1800,
    ),
    "large": ResourceProfile(
        profile_id="large",
        display_name="Large (4 CPU, 8 GiB)",
        description="重型任务：物理实现、多阶段 Flow",
        cpus=4.0, memory_mib=8192, pids_limit=1024, timeout_s=3600,
    ),
}


# ---------------------------------------------------------------------------
# Security Profile
# ---------------------------------------------------------------------------


class NetworkPolicy(StrEnum):
    """网络策略。"""

    NONE = "none"          # 完全断网（默认）
    RESTRICTED = "restricted"  # 仅允许访问批准的端点
    # 不允许 OPEN — 沙箱内不应有不受限网络


class SecurityProfile(BaseModel):
    """安全策略档案。

    安全策略由服务端可信配置控制，用户不能通过 API 覆盖。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    display_name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)

    # 文件系统
    read_only_rootfs: bool = True
    tmpfs_enabled: bool = True
    tmpfs_size_mib: int = Field(default=64, ge=16, le=1024)
    tmpfs_noexec: bool = True
    tmpfs_nosuid: bool = True

    # 网络
    network_policy: NetworkPolicy = NetworkPolicy.NONE

    # Linux 安全
    cap_drop_all: bool = True
    cap_add: tuple[str, ...] = Field(default=(), max_length=8)
    no_new_privileges: bool = True
    seccomp_profile: str = ""  # 空 = Docker 默认
    apparmor_profile: str = ""  # 空 = 不指定

    # 用户
    run_as_non_root: bool = True
    user: str = Field(default="", pattern=r"^(?:\d{1,6}:\d{1,6})?$")

    # 设备
    device_access: bool = False  # 默认禁止所有设备访问

    # 挂载白名单（只允许控制面批准的挂载）
    allowed_mount_sources: tuple[str, ...] = ()

    @model_validator(mode="after")
    def cap_add_requires_cap_drop(self) -> SecurityProfile:
        if self.cap_add and not self.cap_drop_all:
            raise ValueError("cap_add 只在 cap_drop_all=True 时有意义")
        return self


# 内置安全档案（与现有 whitelist.py docker.create 硬编码对齐）
BUILTIN_SECURITY_PROFILES: dict[str, SecurityProfile] = {
    "sandbox-strict": SecurityProfile(
        profile_id="sandbox-strict",
        display_name="Sandbox Strict (Default)",
        description="受管执行容器的默认安全策略",
        read_only_rootfs=True,
        network_policy=NetworkPolicy.NONE,
        cap_drop_all=True,
        no_new_privileges=True,
        run_as_non_root=True,
        device_access=False,
    ),
    "sandbox-with-network": SecurityProfile(
        profile_id="sandbox-with-network",
        display_name="Sandbox with Restricted Network",
        description="需要网络访问的任务（如远程 EDA Provider）",
        read_only_rootfs=True,
        network_policy=NetworkPolicy.RESTRICTED,
        cap_drop_all=True,
        no_new_privileges=True,
        run_as_non_root=True,
        device_access=False,
    ),
}


# ---------------------------------------------------------------------------
# Execution Environment
# ---------------------------------------------------------------------------


class EnvironmentStatus(StrEnum):
    """环境状态。"""

    DRAFT = "draft"            # 草稿，不可使用
    ACTIVE = "active"          # 活跃，可用于新任务
    DEPRECATED = "deprecated"  # 已弃用，不再接受新任务，已有 Run 不受影响
    ARCHIVED = "archived"      # 已归档，只读


class ExecutionEnvironment(BaseModel):
    """执行环境注册。

    描述一个可重复的执行环境：镜像 + 工具链 + 能力绑定 + 资源/安全档案。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    environment_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)

    # 运行时类型
    runtime_type: Literal["docker", "kubernetes", "gvisor", "firecracker", "remote"] = "docker"

    # 镜像（不可变 Digest 固定）
    image_reference: str = Field(min_length=1, max_length=512)
    image_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")

    # 工具链清单
    toolchain: ToolchainManifest

    # 绑定的 Capability（工具名列表，映射到 Capability Registry）
    capability_bindings: tuple[str, ...] = Field(default=(), max_length=32)

    # 档案引用
    resource_profile_id: str = Field(default="small")
    security_profile_id: str = Field(default="sandbox-strict")

    # 版本管理
    version: int = Field(default=1, ge=1, le=2**31 - 1)
    status: EnvironmentStatus = EnvironmentStatus.DRAFT

    # 时间戳
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def digest_matches_reference(self) -> ExecutionEnvironment:
        """镜像引用必须包含 digest 或与之匹配。"""
        # 引用已包含 digest 时，必须与 image_digest 一致
        if "@" in self.image_reference and self.image_digest not in self.image_reference:
            raise ValueError("image_digest 与 image_reference 中的 digest 不一致")
        return self

    @property
    def pinned_reference(self) -> str:
        """返回带 digest 的不可变镜像引用。"""
        if "@" in self.image_reference:
            return self.image_reference
        return f"{self.image_reference}@{self.image_digest}"

    @property
    def is_placeholder(self) -> bool:
        """镜像摘要仍是全零占位：示例定义，不是可执行事实。"""
        return self.image_digest == PLACEHOLDER_IMAGE_DIGEST


def require_executable_environment(env: ExecutionEnvironment) -> None:
    """执行与探测前的硬约束：占位或非活跃环境一律拒绝。

    内置示例的 ``image_digest`` 是全零占位（见 :func:`create_builtin_environments`）：
    拿它去 ``resolve_image`` 必然失败，而基于环境声明的探测会把它当成“工具可用”。
    两者都属于假装可用，因此这里 fail-closed，不允许靠注册内置环境把执行侧点亮。
    """
    if env.is_placeholder:
        raise ConfigurationError(
            "环境仍是占位镜像摘要，禁止用于执行或探测",
            environment_id=env.environment_id,
            image_digest=env.image_digest,
        )
    if env.status is not EnvironmentStatus.ACTIVE:
        raise ConfigurationError(
            "环境不是活跃状态，禁止用于执行或探测",
            environment_id=env.environment_id,
            status=env.status.value,
        )


# ---------------------------------------------------------------------------
# 内置环境（示例）
# ---------------------------------------------------------------------------


def create_builtin_environments() -> list[ExecutionEnvironment]:
    """创建内置环境定义。

    这些是**示例**定义：``image_digest`` 仍是全零占位（:data:`PLACEHOLDER_IMAGE_DIGEST`），
    实际部署必须用真实镜像 digest 替换。占位环境不得进入执行或探测路径
    （见 :func:`require_executable_environment`）；只读端点可以展示它们，但必须
    同时告诉调用方来源是示例而不是库里的事实。
    """
    return [
        ExecutionEnvironment(
            environment_id="cda-eda-simulation",
            name="CDA EDA Simulation Environment",
            description="Verilator 仿真 + cocotb 测试",
            runtime_type="docker",
            image_reference="cda-eda",
            image_digest="sha256:" + "0" * 64,  # 占位，部署时替换
            toolchain=ToolchainManifest(
                tools=(
                    ToolVersion(
                        name="verilator",
                        version="5.050",
                        binary="verilator",
                        probe_command="verilator.version",
                    ),
                    ToolVersion(name="python", version="3.12", binary="python3"),
                    ToolVersion(name="cocotb", version="2.1.0"),
                    ToolVersion(name="make", version="4.3", binary="make", probe_command="make.version"),
                ),
            ),
            capability_bindings=("verilator",),
            resource_profile_id="small",
            security_profile_id="sandbox-strict",
            status=EnvironmentStatus.ACTIVE,
        ),
        ExecutionEnvironment(
            environment_id="cda-eda-formal",
            name="CDA EDA Formal Verification Environment",
            description="Yosys + SymbiYosys 形式验证",
            runtime_type="docker",
            image_reference="cda-eda",
            image_digest="sha256:" + "0" * 64,  # 占位
            toolchain=ToolchainManifest(
                tools=(
                    ToolVersion(name="yosys", version="0.9", binary="yosys", probe_command="yosys.version"),
                    ToolVersion(name="sby", version="0.5", binary="sby", probe_command="sby.version"),
                ),
            ),
            capability_bindings=("yosys", "sby"),
            resource_profile_id="medium",
            security_profile_id="sandbox-strict",
            status=EnvironmentStatus.ACTIVE,
        ),
        ExecutionEnvironment(
            environment_id="cda-eda-synthesis",
            name="CDA EDA Synthesis Environment",
            description="Yosys 综合（ASIC + FPGA）",
            runtime_type="docker",
            image_reference="cda-eda",
            image_digest="sha256:" + "0" * 64,  # 占位
            toolchain=ToolchainManifest(
                tools=(
                    ToolVersion(name="yosys", version="0.9", binary="yosys", probe_command="yosys.version"),
                ),
            ),
            capability_bindings=("yosys",),
            resource_profile_id="medium",
            security_profile_id="sandbox-strict",
            status=EnvironmentStatus.ACTIVE,
        ),
        ExecutionEnvironment(
            environment_id="cda-eda-backend",
            name="CDA EDA Physical Design Environment",
            description="OpenROAD 物理实现 + OpenSTA 时序分析",
            runtime_type="docker",
            image_reference="cda-eda",
            image_digest="sha256:" + "0" * 64,  # 占位
            toolchain=ToolchainManifest(
                tools=(
                    ToolVersion(name="yosys", version="0.9", binary="yosys", probe_command="yosys.version"),
                    ToolVersion(name="openroad", version="2.0", binary="openroad", probe_command="openroad.version"),
                    ToolVersion(name="opensta", version="2.6", binary="sta"),
                ),
            ),
            capability_bindings=("yosys", "openroad", "opensta"),
            resource_profile_id="large",
            security_profile_id="sandbox-strict",
            status=EnvironmentStatus.ACTIVE,
        ),
    ]


# ---------------------------------------------------------------------------
# Environment Registry
# ---------------------------------------------------------------------------


class EnvironmentRegistry:
    """执行环境注册表。

    管理环境的注册、查找和版本控制。
    """

    def __init__(self) -> None:
        self._environments: dict[str, list[ExecutionEnvironment]] = {}

    def register(self, env: ExecutionEnvironment) -> None:
        """注册一个环境版本。"""
        if env.environment_id not in self._environments:
            self._environments[env.environment_id] = []
        versions = self._environments[env.environment_id]
        # 检查版本不重复
        for existing in versions:
            if existing.version == env.version:
                raise ValueError(
                    f"环境 {env.environment_id} 版本 {env.version} 已存在"
                )
        versions.append(env)
        versions.sort(key=lambda e: e.version)

    def get(self, environment_id: str, version: int | None = None) -> ExecutionEnvironment | None:
        """获取环境。version=None 时返回最新活跃版本。"""
        versions = self._environments.get(environment_id)
        if not versions:
            return None
        if version is not None:
            for env in versions:
                if env.version == version:
                    return env
            return None
        # 返回最新活跃版本
        for env in reversed(versions):
            if env.status == EnvironmentStatus.ACTIVE:
                return env
        return None

    def get_active(self, environment_id: str) -> ExecutionEnvironment | None:
        """获取最新活跃版本。"""
        return self.get(environment_id)

    def list_environments(self) -> list[ExecutionEnvironment]:
        """列出所有环境的最新活跃版本。"""
        result = []
        for env_id in self._environments:
            latest = self.get_active(env_id)
            if latest:
                result.append(latest)
        return result

    def list_all_versions(self, environment_id: str) -> list[ExecutionEnvironment]:
        """列出某环境的所有版本。"""
        return list(self._environments.get(environment_id, []))

    def find_by_capability(self, capability: str) -> list[ExecutionEnvironment]:
        """查找提供指定 Capability 的所有环境。"""
        result = []
        for versions in self._environments.values():
            for env in versions:
                if env.status == EnvironmentStatus.ACTIVE and capability in env.capability_bindings:
                    result.append(env)
                    break
        return result

    def find_by_tool(self, tool_name: str) -> list[ExecutionEnvironment]:
        """查找包含指定工具的所有环境。"""
        result = []
        for versions in self._environments.values():
            for env in versions:
                if env.status == EnvironmentStatus.ACTIVE and env.toolchain.get_tool(tool_name):
                    result.append(env)
                    break
        return result

    def deprecate(self, environment_id: str, version: int) -> bool:
        """弃用一个环境版本。"""
        versions = self._environments.get(environment_id)
        if not versions:
            return False
        for env in versions:
            if env.version == version:
                # 创建新版本标记为 deprecated
                deprecated = env.model_copy(update={
                    "status": EnvironmentStatus.DEPRECATED,
                    "updated_at": datetime.now(UTC),
                })
                idx = versions.index(env)
                versions[idx] = deprecated
                return True
        return False


# 全局注册表
_registry = EnvironmentRegistry()


def get_environment_registry() -> EnvironmentRegistry:
    """获取全局 Environment Registry。"""
    return _registry


def register_builtin_environments() -> None:
    """把内置**示例**环境注册进进程内全局注册表。

    仅供测试与演示；生产不得在启动期调用：它会把全零 digest 的占位环境注入执行侧，
    使环境选择与声明式探测把“示例”当成“事实”。生产事实源是
    :class:`app.persistence.execution_infra_store.EnvironmentStore`（MySQL）。
    """
    registry = get_environment_registry()
    for env in create_builtin_environments():
        # 已注册则跳过（重复调用时不会报错）
        with contextlib.suppress(ValueError):
            registry.register(env)
