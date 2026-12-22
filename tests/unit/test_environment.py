"""Execution Environment 单元测试。

覆盖：
- ToolVersion / ToolchainManifest 模型验证
- ResourceProfile 模型验证
- SecurityProfile 模型验证
- ExecutionEnvironment 模型验证
- EnvironmentRegistry 操作
- 内置环境完整性
- Capability ↔ Environment 映射
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.errors import ConfigurationError
from app.sandbox.environment import (
    BUILTIN_RESOURCE_PROFILES,
    BUILTIN_SECURITY_PROFILES,
    EnvironmentRegistry,
    EnvironmentStatus,
    ExecutionEnvironment,
    NetworkPolicy,
    ResourceProfile,
    SecurityProfile,
    ToolchainManifest,
    ToolVersion,
    create_builtin_environments,
    get_environment_registry,
    register_builtin_environments,
    require_executable_environment,
)

# ---------------------------------------------------------------------------
# ToolVersion / ToolchainManifest
# ---------------------------------------------------------------------------


class TestToolVersion:
    def test_minimal(self) -> None:
        tv = ToolVersion(name="verilator", version="5.050")
        assert tv.name == "verilator"
        assert tv.version == "5.050"

    def test_with_binary(self) -> None:
        tv = ToolVersion(name="yosys", version="0.9", binary="yosys", probe_command="yosys.version")
        assert tv.binary == "yosys"

    def test_invalid_name(self) -> None:
        with pytest.raises(ValidationError):
            ToolVersion(name="INVALID", version="1.0")


class TestToolchainManifest:
    def test_single_tool(self) -> None:
        manifest = ToolchainManifest(
            tools=(ToolVersion(name="verilator", version="5.050"),)
        )
        assert manifest.get_tool("verilator") is not None
        assert manifest.get_tool("nonexistent") is None
        assert manifest.tool_names == ("verilator",)

    def test_multiple_tools(self) -> None:
        manifest = ToolchainManifest(
            tools=(
                ToolVersion(name="yosys", version="0.9"),
                ToolVersion(name="openroad", version="2.0"),
                ToolVersion(name="opensta", version="2.6"),
            )
        )
        assert len(manifest.tools) == 3
        assert "yosys" in manifest.tool_names

    def test_duplicate_names_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ToolchainManifest(
                tools=(
                    ToolVersion(name="yosys", version="0.9"),
                    ToolVersion(name="yosys", version="0.10"),
                )
            )

    def test_frozen(self) -> None:
        manifest = ToolchainManifest(
            tools=(ToolVersion(name="verilator", version="5.050"),)
        )
        with pytest.raises(ValidationError):
            manifest.tools = ()  # type: ignore[misc]


# ---------------------------------------------------------------------------
# ResourceProfile
# ---------------------------------------------------------------------------


class TestResourceProfile:
    def test_small_profile(self) -> None:
        profile = BUILTIN_RESOURCE_PROFILES["small"]
        assert profile.cpus == 1.0
        assert profile.memory_mib == 2048
        assert profile.timeout_s == 600

    def test_large_profile(self) -> None:
        profile = BUILTIN_RESOURCE_PROFILES["large"]
        assert profile.cpus == 4.0
        assert profile.memory_mib == 8192

    def test_swap_ge_memory(self) -> None:
        with pytest.raises(ValidationError):
            ResourceProfile(
                profile_id="bad", display_name="Bad",
                cpus=1.0, memory_mib=2048, memory_swap_mib=1024,
            )

    def test_valid_swap(self) -> None:
        profile = ResourceProfile(
            profile_id="ok", display_name="OK",
            cpus=1.0, memory_mib=2048, memory_swap_mib=4096,
        )
        assert profile.memory_swap_mib == 4096

    def test_cpu_bounds(self) -> None:
        with pytest.raises(ValidationError):
            ResourceProfile(
                profile_id="bad", display_name="Bad",
                cpus=0.1, memory_mib=2048,
            )

    def test_memory_bounds(self) -> None:
        with pytest.raises(ValidationError):
            ResourceProfile(
                profile_id="bad", display_name="Bad",
                cpus=1.0, memory_mib=128,
            )


# ---------------------------------------------------------------------------
# SecurityProfile
# ---------------------------------------------------------------------------


class TestSecurityProfile:
    def test_default_strict(self) -> None:
        profile = BUILTIN_SECURITY_PROFILES["sandbox-strict"]
        assert profile.read_only_rootfs is True
        assert profile.network_policy == NetworkPolicy.NONE
        assert profile.cap_drop_all is True
        assert profile.no_new_privileges is True
        assert profile.run_as_non_root is True
        assert profile.device_access is False

    def test_with_network(self) -> None:
        profile = BUILTIN_SECURITY_PROFILES["sandbox-with-network"]
        assert profile.network_policy == NetworkPolicy.RESTRICTED

    def test_cap_add_requires_cap_drop(self) -> None:
        with pytest.raises(ValidationError):
            SecurityProfile(
                profile_id="bad", display_name="Bad",
                cap_drop_all=False, cap_add=("NET_RAW",),
            )


# ---------------------------------------------------------------------------
# ExecutionEnvironment
# ---------------------------------------------------------------------------


class TestExecutionEnvironment:
    def _make_env(self, **kwargs) -> ExecutionEnvironment:
        defaults = dict(
            environment_id="test-env",
            name="Test Environment",
            runtime_type="docker",
            image_reference="test-image@sha256:" + "a" * 64,
            image_digest="sha256:" + "a" * 64,
            toolchain=ToolchainManifest(
                tools=(ToolVersion(name="verilator", version="5.050"),),
            ),
        )
        defaults.update(kwargs)
        return ExecutionEnvironment(**defaults)

    def test_minimal(self) -> None:
        env = self._make_env()
        assert env.environment_id == "test-env"
        assert env.status == EnvironmentStatus.DRAFT
        assert env.pinned_reference == env.image_reference

    def test_digest_must_match_reference(self) -> None:
        with pytest.raises(ValidationError):
            self._make_env(
                image_reference="test-image@sha256:" + "b" * 64,
                image_digest="sha256:" + "a" * 64,
            )

    def test_status_transitions(self) -> None:
        env = self._make_env(status=EnvironmentStatus.ACTIVE)
        assert env.status == EnvironmentStatus.ACTIVE

    def test_capability_bindings(self) -> None:
        env = self._make_env(capability_bindings=("verilator", "coverage"))
        assert "verilator" in env.capability_bindings

    def test_frozen(self) -> None:
        env = self._make_env()
        with pytest.raises(ValidationError):
            env.name = "changed"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# EnvironmentRegistry
# ---------------------------------------------------------------------------


class TestEnvironmentRegistry:
    def setup_method(self) -> None:
        self.registry = EnvironmentRegistry()

    def _make_env(self, env_id: str = "test", version: int = 1, **kwargs) -> ExecutionEnvironment:
        defaults = dict(
            environment_id=env_id,
            name=f"Test {env_id}",
            runtime_type="docker",
            image_reference=f"test-image@sha256:{'a' * 64}",
            image_digest=f"sha256:{'a' * 64}",
            toolchain=ToolchainManifest(
                tools=(ToolVersion(name="verilator", version="5.050"),),
            ),
            version=version,
            status=EnvironmentStatus.ACTIVE,
        )
        defaults.update(kwargs)
        return ExecutionEnvironment(**defaults)

    def test_register_and_get(self) -> None:
        env = self._make_env()
        self.registry.register(env)
        assert self.registry.get("test") is env

    def test_get_nonexistent(self) -> None:
        assert self.registry.get("nonexistent") is None

    def test_version_management(self) -> None:
        v1 = self._make_env(version=1)
        v2 = self._make_env(version=2)
        self.registry.register(v1)
        self.registry.register(v2)
        assert self.registry.get("test", version=1) is v1
        assert self.registry.get("test", version=2) is v2
        # 默认返回最新活跃版本
        assert self.registry.get("test") is v2

    def test_duplicate_version_rejected(self) -> None:
        v1 = self._make_env(version=1)
        v1_dup = self._make_env(version=1)
        self.registry.register(v1)
        with pytest.raises(ValueError):
            self.registry.register(v1_dup)

    def test_list_environments(self) -> None:
        self.registry.register(self._make_env("env-a"))
        self.registry.register(self._make_env("env-b"))
        envs = self.registry.list_environments()
        assert len(envs) == 2

    def test_find_by_capability(self) -> None:
        env = self._make_env(capability_bindings=("verilator",))
        self.registry.register(env)
        results = self.registry.find_by_capability("verilator")
        assert len(results) == 1
        assert results[0].environment_id == "test"

    def test_find_by_tool(self) -> None:
        env = self._make_env()
        self.registry.register(env)
        results = self.registry.find_by_tool("verilator")
        assert len(results) == 1

    def test_find_by_tool_not_found(self) -> None:
        env = self._make_env()
        self.registry.register(env)
        results = self.registry.find_by_tool("nonexistent")
        assert len(results) == 0

    def test_deprecate(self) -> None:
        env = self._make_env(version=1, status=EnvironmentStatus.ACTIVE)
        self.registry.register(env)
        assert self.registry.deprecate("test", 1) is True
        deprecated = self.registry.get("test", version=1)
        assert deprecated is not None
        assert deprecated.status == EnvironmentStatus.DEPRECATED


# ---------------------------------------------------------------------------
# 内置环境
# ---------------------------------------------------------------------------


class TestBuiltinEnvironments:
    def test_create_builtin(self) -> None:
        envs = create_builtin_environments()
        assert len(envs) >= 4
        ids = {e.environment_id for e in envs}
        assert "cda-eda-simulation" in ids
        assert "cda-eda-formal" in ids
        assert "cda-eda-synthesis" in ids
        assert "cda-eda-backend" in ids

    def test_simulation_env_has_verilator(self) -> None:
        envs = create_builtin_environments()
        sim = next(e for e in envs if e.environment_id == "cda-eda-simulation")
        assert sim.toolchain.get_tool("verilator") is not None
        assert "verilator" in sim.capability_bindings

    def test_formal_env_has_yosys_and_sby(self) -> None:
        envs = create_builtin_environments()
        formal = next(e for e in envs if e.environment_id == "cda-eda-formal")
        assert formal.toolchain.get_tool("yosys") is not None
        assert formal.toolchain.get_tool("sby") is not None

    def test_backend_env_has_openroad(self) -> None:
        envs = create_builtin_environments()
        backend = next(e for e in envs if e.environment_id == "cda-eda-backend")
        assert backend.toolchain.get_tool("openroad") is not None
        assert backend.toolchain.get_tool("opensta") is not None

    def test_register_builtin(self) -> None:
        register_builtin_environments()
        registry = get_environment_registry()
        assert registry.get("cda-eda-simulation") is not None

    def test_all_builtin_are_active(self) -> None:
        envs = create_builtin_environments()
        for env in envs:
            assert env.status == EnvironmentStatus.ACTIVE

    def test_all_builtin_use_sandbox_strict(self) -> None:
        envs = create_builtin_environments()
        for env in envs:
            assert env.security_profile_id == "sandbox-strict"


# ---------------------------------------------------------------------------
# 可执行性硬约束（占位环境不得进入执行或探测）
# ---------------------------------------------------------------------------


class TestExecutableEnvironmentGuard:
    def _real_env(self, **kwargs) -> ExecutionEnvironment:
        defaults = dict(
            environment_id="real-env",
            name="Real",
            runtime_type="docker",
            image_reference="img@sha256:" + "a" * 64,
            image_digest="sha256:" + "a" * 64,
            toolchain=ToolchainManifest(
                tools=(ToolVersion(name="verilator", version="5.050"),),
            ),
            status=EnvironmentStatus.ACTIVE,
        )
        defaults.update(kwargs)
        return ExecutionEnvironment(**defaults)

    def test_builtin_environments_are_placeholders(self) -> None:
        """内置示例的 image_digest 是全零占位：它们是示例，不是可执行事实。"""
        for env in create_builtin_environments():
            assert env.is_placeholder

    def test_real_digest_is_not_placeholder(self) -> None:
        env = self._real_env()
        assert not env.is_placeholder
        require_executable_environment(env)  # 不抛

    def test_placeholder_is_rejected(self) -> None:
        env = create_builtin_environments()[0]
        with pytest.raises(ConfigurationError, match="占位"):
            require_executable_environment(env)

    def test_inactive_is_rejected(self) -> None:
        env = self._real_env(status=EnvironmentStatus.DRAFT)
        with pytest.raises(ConfigurationError, match="活跃"):
            require_executable_environment(env)
