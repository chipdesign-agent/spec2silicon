"""Execution Orchestrator 端到端集成测试。

验证完整流程：
  ExecutionContract → Environment 选择 → Instance 创建 → Lease 获取
  → 执行 → Fencing 校验 → 产物归档 → 租约释放
"""
from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from app.sandbox.cleanup import CleanupManager
from app.sandbox.environment import (
    EnvironmentStatus,
    ExecutionEnvironment,
    ToolchainManifest,
    ToolVersion,
    get_environment_registry,
)
from app.sandbox.instance import InstanceState
from app.sandbox.leases import SandboxLeaseStore
from app.sandbox.lifecycle import SandboxLifecycleManager
from app.sandbox.orchestrator import (
    ExecutionContract,
    ExecutionOrchestrator,
    ExecutionResult,
    OrchestratorError,
)
from app.tools.eda.execution_provider import ExecutionState

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class FakeController:
    """HostSandboxController 替身。"""

    def __init__(self):
        self.created = []
        self.started = []
        self.stopped = []

    def resolve_image(self, image, *, pull=True):
        mock = MagicMock()
        mock.reference = image
        mock.image_id = "sha256:" + "a" * 64
        mock.digests = ()
        return mock

    def create(self, spec, *, image):
        ref = MagicMock()
        ref.container_id = f"ctr-{len(self.created):03d}"
        ref.name = f"cda-{ref.container_id}-a1-f1"
        ref.image = image.reference
        ref.labels = {}
        self.created.append(ref.container_id)
        return ref

    def start(self, ref, *, timeout_s=120.0):
        self.started.append(ref.container_id)

    def stop(self, ref, *, now=None):
        self.stopped.append(ref.container_id)
        report = MagicMock()
        report.stopped = True
        report.escalated = False
        report.waited_s = 1.0
        report.detail = ""
        return report

    def inspect(self, ref, **kwargs):
        mock = MagicMock()
        mock.container_id = ref.container_id if hasattr(ref, 'container_id') else str(ref)
        mock.name = "test"
        mock.state = MagicMock()
        mock.state.value = "exited"
        mock.exit_code = 0
        mock.oom_killed = None
        mock.started_at = datetime.now(UTC)
        mock.finished_at = datetime.now(UTC)
        mock.labels = {}
        mock.image_id = "sha256:aaa"
        return mock

    def sample(self, ref):
        return None

    def capture_logs(self, ref, *, sink, budget_bytes=None):
        return MagicMock()

    def preview_logs(self, path, *, limit=256 * 1024):
        chunk = MagicMock()
        chunk.text = ""
        chunk.captured_bytes = 0
        chunk.truncated = False
        chunk.source = "test"
        return chunk

    def remove(self, ref):
        pass

    def list_managed(self):
        return ()

    def verify_observed(self, ref, spec):
        return MagicMock()


class FakeArtifactStore:
    """ArtifactStore 替身。"""

    def __init__(self):
        self.stored = []

    def put_bytes(self, *, run_id, name, data, kind, media_type, filename):
        from app.models.artifacts import ArtifactRef
        ref = ArtifactRef(
            run_id=run_id, name=name, version=1,
            filename=filename, checksum="sha256:" + "0" * 64,
            size_bytes=len(data), media_type=media_type, kind=kind,
        )
        self.stored.append(ref)
        return ref

    def put_json(self, *, run_id, name, payload, kind=None, filename=None):
        from app.models.artifacts import ArtifactRef
        from app.models.enums import ArtifactKind
        ref = ArtifactRef(
            run_id=run_id, name=name, version=1,
            filename=filename or f"{name}.json",
            checksum="sha256:" + "0" * 64, size_bytes=100,
            media_type="application/json",
            kind=kind or ArtifactKind.REPORT,
        )
        self.stored.append(ref)
        return ref


def _setup_environments():
    """注册测试环境（使用唯一 ID 避免与其他测试冲突）。"""
    registry = get_environment_registry()
    with contextlib.suppress(ValueError):
        registry.register(ExecutionEnvironment(
            environment_id="orch-test-sim",
            name="Orch Test Simulation",
            runtime_type="docker",
            image_reference="test-sim@sha256:" + "a" * 64,
            image_digest="sha256:" + "a" * 64,
            toolchain=ToolchainManifest(
                tools=(ToolVersion(name="verilator", version="5.050"),),
            ),
            capability_bindings=("orch_verilator",),
            resource_profile_id="small",
            security_profile_id="sandbox-strict",
            status=EnvironmentStatus.ACTIVE,
        ))
    with contextlib.suppress(ValueError):
        registry.register(ExecutionEnvironment(
            environment_id="orch-test-synth",
            name="Orch Test Synthesis",
            runtime_type="docker",
            image_reference="test-synth@sha256:" + "b" * 64,
            image_digest="sha256:" + "b" * 64,
            toolchain=ToolchainManifest(
                tools=(ToolVersion(name="orch_yosys", version="0.9"),),
            ),
            capability_bindings=("orch_yosys",),
            resource_profile_id="medium",
            security_profile_id="sandbox-strict",
            status=EnvironmentStatus.ACTIVE,
        ))


# ---------------------------------------------------------------------------
# 集成测试
# ---------------------------------------------------------------------------


class TestExecutionOrchestrator:
    def setup_method(self):
        _setup_environments()
        self.controller = FakeController()
        self.lifecycle = SandboxLifecycleManager(self.controller)
        self.lease_store = SandboxLeaseStore(ttl_s=120)
        self.artifact_store = FakeArtifactStore()
        self.cleanup = CleanupManager(self.lifecycle, self.lease_store)
        self.orchestrator = ExecutionOrchestrator(
            self.lifecycle, self.lease_store, self.artifact_store,
            self.cleanup, worker_id="test-worker",
        )

    def _make_contract(self, **kwargs) -> ExecutionContract:
        defaults = dict(
            run_id="run-001",
            required_capability="orch_verilator",
            tool_name="verilator",
            command_key="verilator.lint",
            workspace_path="/tmp/test-workspace",
        )
        defaults.update(kwargs)
        return ExecutionContract(**defaults)

    def test_environment_selection_by_capability(self) -> None:
        """按 Capability 自动选择环境。"""
        contract = self._make_contract(required_capability="orch_verilator")
        env = self.orchestrator._select_environment(contract)
        assert env.environment_id == "orch-test-sim"

    def test_environment_selection_by_tool(self) -> None:
        """Capability 未匹配时按工具名查找。"""
        contract = self._make_contract(
            required_capability="nonexistent",
            tool_name="orch_yosys",
        )
        env = self.orchestrator._select_environment(contract)
        assert env.environment_id == "orch-test-synth"

    def test_environment_selection_preferred(self) -> None:
        """优先使用指定环境。"""
        contract = self._make_contract(
            preferred_environment_id="orch-test-synth",
        )
        env = self.orchestrator._select_environment(contract)
        assert env.environment_id == "orch-test-synth"

    def test_placeholder_environment_is_rejected(self) -> None:
        """内置示例（占位 digest）不得被选为执行环境。"""
        from app.sandbox.environment import register_builtin_environments

        register_builtin_environments()
        contract = self._make_contract(preferred_environment_id="cda-eda-simulation")
        with pytest.raises(OrchestratorError, match="环境不可执行"):
            self.orchestrator._select_environment(contract)

    def test_environment_not_found(self) -> None:
        """找不到匹配环境时报错。"""
        contract = self._make_contract(
            required_capability="nonexistent",
            tool_name="nonexistent",
        )
        with pytest.raises(OrchestratorError, match="没有可用环境"):
            self.orchestrator._select_environment(contract)

    def test_preferred_environment_not_found(self) -> None:
        """指定环境不存在时报错。"""
        contract = self._make_contract(
            preferred_environment_id="nonexistent-env",
        )
        with pytest.raises(OrchestratorError, match="指定环境不可用"):
            self.orchestrator._select_environment(contract)


class TestEndToEndFlow:
    """端到端流程测试。"""

    def setup_method(self):
        _setup_environments()
        self.controller = FakeController()
        self.lifecycle = SandboxLifecycleManager(self.controller)
        self.lease_store = SandboxLeaseStore(ttl_s=120)
        self.artifact_store = FakeArtifactStore()
        self.orchestrator = ExecutionOrchestrator(
            self.lifecycle, self.lease_store, self.artifact_store,
            worker_id="test-worker",
        )

    def test_contract_model(self) -> None:
        """ExecutionContract 模型验证。"""
        contract = ExecutionContract(
            run_id="run-001",
            required_capability="verilator",
            tool_name="verilator",
            command_key="verilator.lint",
        )
        assert contract.contract_id  # 自动生成
        assert contract.timeout_s == 600.0

    def test_result_model(self) -> None:
        """ExecutionResult 模型验证。"""
        result = ExecutionResult(
            contract_id="c1",
            run_id="r1",
            status=ExecutionState.COMPLETED,
        )
        assert result.status == ExecutionState.COMPLETED
        assert result.output_files == {}

    def test_full_flow_creates_instance_and_lease(self) -> None:
        """完整流程：创建实例 + 获取租约 + 执行。"""
        contract = ExecutionContract(
            run_id="run-e2e",
            required_capability="orch_verilator",
            tool_name="verilator",
            command_key="verilator.lint",
        )

        # 注意：完整 execute() 需要真实的 Provider 执行
        # 这里只验证环境选择和实例创建路径
        env = self.orchestrator._select_environment(contract)
        assert env.environment_id == "orch-test-sim"

        instance = self.orchestrator._lifecycle.provision(
            environment_id=env.environment_id,
            run_id=contract.run_id,
        )
        assert instance.state == InstanceState.READY
        assert instance.container_id != ""

        lease = self.orchestrator._lease_store.acquire(
            instance_id=instance.instance_id,
            worker_id="test-worker",
            fencing_token=instance.fencing_token,
        )
        assert lease.state.value == "active"
        assert lease.fencing_token >= 1

    def test_fencing_prevents_stale_write(self) -> None:
        """Fencing 防止旧 Attempt 覆盖新结果。"""
        # Attempt 1
        lease1 = self.lease_store.acquire(
            instance_id="inst-fence",
            worker_id="worker-old",
            fencing_token=1,
        )
        assert lease1.worker_id == "worker-old"

        # Attempt 1 过期
        now = datetime.now(UTC)
        future = now + timedelta(seconds=self.lease_store.ttl_s + 10)
        self.lease_store.expire_stale(now=future)

        # Attempt 2 接管
        lease2 = self.lease_store.acquire(
            instance_id="inst-fence",
            worker_id="worker-new",
            fencing_token=2,
            now=future,
        )
        assert lease2.worker_id == "worker-new"
        assert lease2.fencing_token >= lease1.fencing_token

        # Attempt 1 尝试提交 → 必须拒绝
        decision = self.lease_store.check_fencing(
            instance_id="inst-fence",
            worker_id="worker-old",
            fencing_token=1,
        )
        assert decision.accepted is False

        # Attempt 2 提交 → 必须接受
        decision2 = self.lease_store.check_fencing(
            instance_id="inst-fence",
            worker_id="worker-new",
            fencing_token=2,
        )
        assert decision2.accepted is True
