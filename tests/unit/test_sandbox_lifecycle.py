"""SandboxInstance 状态机 + LifecycleManager + ManagedProvider 单元测试。"""
from __future__ import annotations

import contextlib
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.sandbox.instance import (
    ACTIVE_STATES,
    TERMINAL_STATES,
    VALID_TRANSITIONS,
    InstanceState,
    SandboxInstance,
    create_instance,
)
from app.sandbox.lifecycle import LifecycleError, SandboxLifecycleManager

# ---------------------------------------------------------------------------
# SandboxInstance 状态机
# ---------------------------------------------------------------------------


class TestInstanceState:
    def test_all_states_defined(self) -> None:
        assert len(InstanceState) == 10

    def test_terminal_states(self) -> None:
        assert InstanceState.SUCCEEDED in TERMINAL_STATES
        assert InstanceState.FAILED in TERMINAL_STATES
        assert InstanceState.TIMED_OUT in TERMINAL_STATES
        assert InstanceState.TERMINATED in TERMINAL_STATES
        assert InstanceState.RUNNING not in TERMINAL_STATES

    def test_active_states(self) -> None:
        assert InstanceState.PENDING in ACTIVE_STATES
        assert InstanceState.RUNNING in ACTIVE_STATES
        assert InstanceState.SUCCEEDED not in ACTIVE_STATES


class TestSandboxInstance:
    def _make_instance(self, **kwargs) -> SandboxInstance:
        defaults = dict(
            instance_id="test-001",
            environment_id="test-env",
            environment_version=1,
        )
        defaults.update(kwargs)
        return create_instance(**defaults)

    def test_initial_state(self) -> None:
        inst = self._make_instance()
        assert inst.state == InstanceState.PENDING
        assert inst.is_active is True
        assert inst.is_terminal is False
        assert inst.is_lost is False

    def test_valid_transition_pending_to_provisioning(self) -> None:
        inst = self._make_instance()
        inst2 = inst.transition(InstanceState.PROVISIONING, reason="开始配置")
        assert inst2.state == InstanceState.PROVISIONING
        assert len(inst2.history) == 1
        assert inst2.history[0].from_state == InstanceState.PENDING
        assert inst2.history[0].to_state == InstanceState.PROVISIONING
        # 原实例不变（不可变）
        assert inst.state == InstanceState.PENDING

    def test_invalid_transition_rejected(self) -> None:
        inst = self._make_instance()
        with pytest.raises(ValueError, match="非法状态转换"):
            inst.transition(InstanceState.RUNNING)  # PENDING → RUNNING 不合法

    def test_full_lifecycle(self) -> None:
        inst = self._make_instance()
        inst = inst.transition(InstanceState.PROVISIONING)
        inst = inst.transition(InstanceState.READY)
        inst = inst.transition(InstanceState.RUNNING)
        assert inst.started_at is not None
        inst = inst.transition(InstanceState.SUCCEEDED)
        assert inst.is_terminal
        assert inst.finished_at is not None
        assert len(inst.history) == 4

    def test_failure_path(self) -> None:
        inst = self._make_instance()
        inst = inst.transition(InstanceState.PROVISIONING)
        inst = inst.transition(InstanceState.FAILED, reason="配置失败")
        assert inst.is_terminal
        assert inst.state == InstanceState.FAILED

    def test_timeout_path(self) -> None:
        inst = self._make_instance()
        inst = inst.transition(InstanceState.PROVISIONING)
        inst = inst.transition(InstanceState.READY)
        inst = inst.transition(InstanceState.RUNNING)
        inst = inst.transition(InstanceState.TIMED_OUT, reason="超时")
        assert inst.state == InstanceState.TIMED_OUT
        assert inst.is_terminal

    def test_lost_from_running(self) -> None:
        inst = self._make_instance()
        inst = inst.transition(InstanceState.PROVISIONING)
        inst = inst.transition(InstanceState.READY)
        inst = inst.transition(InstanceState.RUNNING)
        inst = inst.transition(InstanceState.LOST, reason="心跳丢失")
        assert inst.is_lost
        assert not inst.is_active

    def test_lost_can_terminate(self) -> None:
        inst = self._make_instance()
        inst = inst.transition(InstanceState.LOST, reason="Worker 崩溃")
        inst = inst.transition(InstanceState.TERMINATING, reason="清理")
        assert inst.state == InstanceState.TERMINATING

    def test_terminated_is_final(self) -> None:
        inst = self._make_instance()
        inst = inst.transition(InstanceState.PROVISIONING)
        inst = inst.transition(InstanceState.FAILED)
        inst = inst.transition(InstanceState.TERMINATING)
        inst = inst.transition(InstanceState.TERMINATED)
        assert inst.is_terminal
        # 终态不能再转换
        with pytest.raises(ValueError):
            inst.transition(InstanceState.RUNNING)

    def test_heartbeat(self) -> None:
        inst = self._make_instance()
        assert inst.last_heartbeat_at is None
        inst2 = inst.heartbeat()
        assert inst2.last_heartbeat_at is not None

    def test_with_container(self) -> None:
        inst = self._make_instance()
        inst2 = inst.with_container("abc123", "cda-abc-a1-f1")
        assert inst2.container_id == "abc123"
        assert inst2.container_name == "cda-abc-a1-f1"

    def test_with_result(self) -> None:
        inst = self._make_instance()
        inst2 = inst.with_result(0)
        assert inst2.exit_code == 0
        inst3 = inst.with_result(1, failure_reason="test failed")
        assert inst3.exit_code == 1
        assert inst3.failure_reason == "test failed"

    def test_frozen(self) -> None:
        inst = self._make_instance()
        with pytest.raises(ValidationError):
            inst.state = InstanceState.RUNNING  # type: ignore[misc]


class TestValidTransitions:
    def test_all_states_have_transitions(self) -> None:
        for state in InstanceState:
            assert state in VALID_TRANSITIONS

    def test_terminated_has_no_transitions(self) -> None:
        assert len(VALID_TRANSITIONS[InstanceState.TERMINATED]) == 0

    def test_every_non_terminal_can_reach_terminating(self) -> None:
        for state in InstanceState:
            if state not in TERMINAL_STATES and state != InstanceState.TERMINATED:
                assert InstanceState.TERMINATING in VALID_TRANSITIONS[state] or \
                       InstanceState.LOST in VALID_TRANSITIONS[state]


# ---------------------------------------------------------------------------
# SandboxLifecycleManager（使用 Mock Controller）
# ---------------------------------------------------------------------------


class FakeController:
    """HostSandboxController 替身。"""

    def __init__(self) -> None:
        self.created_containers: list[str] = []
        self.started_containers: list[str] = []
        self.stopped_containers: list[str] = []

    def resolve_image(self, image: str, *, pull: bool = True):
        mock = MagicMock()
        mock.reference = image
        mock.image_id = "sha256:" + "a" * 64
        return mock

    def create(self, spec, *, image):
        container_id = f"container-{len(self.created_containers):03d}"
        self.created_containers.append(container_id)
        mock_ref = MagicMock()
        mock_ref.container_id = container_id
        mock_ref.name = f"cda-{container_id}-a1-f1"
        return mock_ref

    def start(self, ref, *, timeout_s=120.0):
        self.started_containers.append(ref.container_id)

    def stop(self, ref, *, now=None):
        self.stopped_containers.append(ref.container_id)
        mock_report = MagicMock()
        mock_report.stopped = True
        return mock_report

    def inspect(self, ref, **kwargs):
        mock = MagicMock()
        mock.state = MagicMock()
        mock.state.value = "exited"
        return mock


class TestSandboxLifecycleManager:
    def setup_method(self) -> None:
        self.controller = FakeController()
        self.manager = SandboxLifecycleManager(self.controller)
        # 注册测试环境
        from app.sandbox.environment import (
            EnvironmentStatus,
            ExecutionEnvironment,
            ToolchainManifest,
            ToolVersion,
            get_environment_registry,
        )
        registry = get_environment_registry()
        # 全局注册表在用例间共享：重复注册抛 ValueError，忽略即可
        with contextlib.suppress(ValueError):
            registry.register(ExecutionEnvironment(
                environment_id="test-env",
                name="Test",
                runtime_type="docker",
                image_reference="test@sha256:" + "a" * 64,
                image_digest="sha256:" + "a" * 64,
                toolchain=ToolchainManifest(
                    tools=(ToolVersion(name="verilator", version="5.050"),),
                ),
                status=EnvironmentStatus.ACTIVE,
            ))

    def test_provision_creates_instance(self) -> None:
        inst = self.manager.provision(
            environment_id="test-env",
            run_id="r1",
        )
        assert inst.state == InstanceState.READY
        assert inst.container_id != ""
        assert len(self.controller.created_containers) == 1

    def test_provision_unknown环境(self) -> None:
        with pytest.raises(LifecycleError, match="环境不可用"):
            self.manager.provision(environment_id="nonexistent")

    def test_start_instance(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        inst = self.manager.start(inst.instance_id)
        assert inst.state == InstanceState.RUNNING
        assert inst.started_at is not None
        assert len(self.controller.started_containers) == 1

    def test_complete_success(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        inst = self.manager.start(inst.instance_id)
        inst = self.manager.complete(inst.instance_id, exit_code=0)
        assert inst.state == InstanceState.SUCCEEDED
        assert inst.is_terminal

    def test_complete_failure(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        inst = self.manager.start(inst.instance_id)
        inst = self.manager.complete(inst.instance_id, exit_code=1, failure_reason="test error")
        assert inst.state == InstanceState.FAILED

    def test_complete_timeout(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        inst = self.manager.start(inst.instance_id)
        inst = self.manager.complete(inst.instance_id, exit_code=-1, timed_out=True)
        assert inst.state == InstanceState.TIMED_OUT

    def test_terminate(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        inst = self.manager.start(inst.instance_id)
        inst = self.manager.terminate(inst.instance_id, reason="用户取消")
        assert inst.state == InstanceState.TERMINATED
        assert len(self.controller.stopped_containers) == 1

    def test_mark_lost(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        inst = self.manager.start(inst.instance_id)
        inst = self.manager.mark_lost(inst.instance_id, reason="心跳超时")
        assert inst.is_lost

    def test_heartbeat(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        inst = self.manager.heartbeat(inst.instance_id)
        updated = self.manager.get_instance(inst.instance_id)
        assert updated is not None
        assert updated.last_heartbeat_at is not None

    def test_list_active(self) -> None:
        inst1 = self.manager.provision(environment_id="test-env", run_id="r1")
        inst1 = self.manager.start(inst1.instance_id)
        inst2 = self.manager.provision(environment_id="test-env", run_id="r2")
        inst2 = self.manager.start(inst2.instance_id)
        self.manager.complete(inst1.instance_id, exit_code=0)
        active = self.manager.list_active()
        assert len(active) == 1
        assert active[0].instance_id == inst2.instance_id

    def test_cannot_start_non_ready(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        inst = self.manager.start(inst.instance_id)
        with pytest.raises(LifecycleError, match="只有 READY"):
            self.manager.start(inst.instance_id)

    def test_cannot_complete_non_running(self) -> None:
        inst = self.manager.provision(environment_id="test-env")
        with pytest.raises(LifecycleError, match="只有 RUNNING"):
            self.manager.complete(inst.instance_id, exit_code=0)


# ---------------------------------------------------------------------------
# ManagedExecutionProvider
# ---------------------------------------------------------------------------


class TestManagedExecutionProvider:
    def setup_method(self) -> None:
        from app.sandbox.environment import (
            EnvironmentStatus,
            ExecutionEnvironment,
            ToolchainManifest,
            ToolVersion,
            get_environment_registry,
        )
        registry = get_environment_registry()
        with contextlib.suppress(ValueError):
            registry.register(ExecutionEnvironment(
                environment_id="test-env",
                name="Test",
                runtime_type="docker",
                image_reference="test@sha256:" + "a" * 64,
                image_digest="sha256:" + "a" * 64,
                toolchain=ToolchainManifest(
                    tools=(ToolVersion(name="verilator", version="5.050"),),
                ),
                capability_bindings=("verilator",),
                status=EnvironmentStatus.ACTIVE,
            ))

    def test_probe_known_tool(self) -> None:
        from app.tools.eda.managed_provider import ManagedExecutionProvider
        controller = FakeController()
        lifecycle = SandboxLifecycleManager(controller)
        provider = ManagedExecutionProvider(lifecycle, default_environment_id="test-env")
        result = provider.probe_tool("verilator")
        assert result.is_available

    def test_probe_unknown_tool(self) -> None:
        from app.tools.eda.managed_provider import ManagedExecutionProvider
        controller = FakeController()
        lifecycle = SandboxLifecycleManager(controller)
        provider = ManagedExecutionProvider(lifecycle, default_environment_id="test-env")
        result = provider.probe_tool("nonexistent")
        assert not result.is_available

    def test_provider_kind(self) -> None:
        from app.tools.eda.execution_provider import ExecutionProvider
        from app.tools.eda.managed_provider import ManagedExecutionProvider
        controller = FakeController()
        lifecycle = SandboxLifecycleManager(controller)
        provider = ManagedExecutionProvider(lifecycle)
        assert provider.provider_kind == "managed"
        assert isinstance(provider, ExecutionProvider)


# ---------------------------------------------------------------------------
# 占位环境硬约束（TD-03）
# ---------------------------------------------------------------------------


class TestPlaceholderEnvironmentGuard:
    """内置示例的 image_digest 是全零占位：不得进入执行或探测路径。"""

    def test_provision_rejects_placeholder_environment(self) -> None:
        from app.sandbox.environment import register_builtin_environments

        register_builtin_environments()
        manager = SandboxLifecycleManager(FakeController())
        with pytest.raises(LifecycleError, match="环境不可执行"):
            manager.provision(environment_id="cda-eda-simulation")

    def test_probe_rejects_tool_only_provided_by_placeholder(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.sandbox import environment as environment_module
        from app.tools.eda.managed_provider import ManagedExecutionProvider

        registry = environment_module.EnvironmentRegistry()
        for env in environment_module.create_builtin_environments():
            registry.register(env)
        monkeypatch.setattr(environment_module, "get_environment_registry", lambda: registry)

        provider = ManagedExecutionProvider(SandboxLifecycleManager(FakeController()))
        result = provider.probe_tool("yosys")

        assert result.status == "NOT_INSTALLED"
        assert "占位" in result.reason
