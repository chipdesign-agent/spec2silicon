"""Runtime Adapter 单元测试。

覆盖：
- 通用模型验证（ResolvedImage, RuntimeContainerRef, RuntimeContainerSpec 等）
- RuntimeAdapter Protocol 验证
- DockerRuntimeAdapter 基本结构
"""
from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.sandbox.runtime_adapter import (
    DockerRuntimeAdapter,
    ResolvedImage,
    RuntimeAdapter,
    RuntimeContainerRef,
    RuntimeContainerSpec,
    RuntimeContainerState,
    RuntimeMountSpec,
    RuntimeResourceSample,
    RuntimeStopReport,
)

# ---------------------------------------------------------------------------
# 通用模型
# ---------------------------------------------------------------------------


class TestResolvedImage:
    def test_minimal(self) -> None:
        img = ResolvedImage(reference="test@sha256:abc", image_id="sha256:abc")
        assert img.reference == "test@sha256:abc"
        assert img.digests == ()

    def test_with_digests(self) -> None:
        img = ResolvedImage(
            reference="test@sha256:abc",
            image_id="sha256:abc",
            digests=("sha256:abc", "sha256:def"),
        )
        assert len(img.digests) == 2

    def test_frozen(self) -> None:
        img = ResolvedImage(reference="test", image_id="id")
        with pytest.raises(ValidationError):
            img.reference = "changed"  # type: ignore[misc]


class TestRuntimeContainerRef:
    def test_minimal(self) -> None:
        ref = RuntimeContainerRef(container_id="abc123", name="test", image="img")
        assert ref.container_id == "abc123"
        assert ref.labels == {}

    def test_with_labels(self) -> None:
        ref = RuntimeContainerRef(
            container_id="abc123", name="test", image="img",
            labels={"cda.managed": "1"},
        )
        assert ref.labels["cda.managed"] == "1"


class TestRuntimeContainerState:
    def test_running(self) -> None:
        state = RuntimeContainerState(
            container_id="abc", state="running",
        )
        assert state.state == "running"
        assert state.exit_code is None

    def test_exited(self) -> None:
        state = RuntimeContainerState(
            container_id="abc", state="exited", exit_code=0,
        )
        assert state.exit_code == 0


class TestRuntimeContainerSpec:
    def test_minimal(self) -> None:
        spec = RuntimeContainerSpec(
            name="test", image_reference="img", argv=("echo", "hello"),
        )
        assert spec.read_only_rootfs is True
        assert spec.network_none is True
        assert spec.cap_drop_all is True

    def test_with_mounts(self) -> None:
        spec = RuntimeContainerSpec(
            name="test", image_reference="img", argv=("echo",),
            mounts=(RuntimeMountSpec(host_path="/src", container_path="/dst"),),
        )
        assert len(spec.mounts) == 1
        assert spec.mounts[0].read_only is True

    def test_custom_resources(self) -> None:
        spec = RuntimeContainerSpec(
            name="test", image_reference="img", argv=("echo",),
            cpus=4.0, memory_mib=8192, pids_limit=1024,
        )
        assert spec.cpus == 4.0
        assert spec.memory_mib == 8192


class TestRuntimeResourceSample:
    def test_sample(self) -> None:
        sample = RuntimeResourceSample(
            container_id="abc",
            sampled_at=datetime.now(UTC),
            cpu_percent=50.0,
            memory_used_mib=512,
        )
        assert sample.cpu_percent == 50.0


class TestRuntimeStopReport:
    def test_stopped(self) -> None:
        report = RuntimeStopReport(
            container_id="abc", stopped=True,
        )
        assert report.stopped is True
        assert report.escalated is False

    def test_escalated(self) -> None:
        report = RuntimeStopReport(
            container_id="abc", stopped=True, escalated=True, waited_s=12.0,
        )
        assert report.escalated is True


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------


class TestRuntimeAdapterProtocol:
    def test_docker_is_adapter(self) -> None:
        controller = MagicMock()
        adapter = DockerRuntimeAdapter(controller)
        assert isinstance(adapter, RuntimeAdapter)
        assert adapter.runtime_type == "docker"


# ---------------------------------------------------------------------------
# DockerRuntimeAdapter
# ---------------------------------------------------------------------------


class TestDockerRuntimeAdapter:
    def setup_method(self) -> None:
        self.controller = MagicMock()
        self.adapter = DockerRuntimeAdapter(self.controller)

    def test_resolve_image(self) -> None:
        mock_resolved = MagicMock()
        mock_resolved.reference = "test@sha256:abc"
        mock_resolved.image_id = "sha256:abc"
        mock_resolved.digests = ("sha256:abc",)
        self.controller.resolve_image.return_value = mock_resolved

        result = self.adapter.resolve_image("test:latest")
        assert result.reference == "test@sha256:abc"
        self.controller.resolve_image.assert_called_once_with("test:latest", pull=True)

    def test_inspect(self) -> None:
        mock_inspection = MagicMock()
        mock_inspection.container_id = "abc123"
        mock_inspection.state = MagicMock()
        mock_inspection.state.value = "running"
        mock_inspection.exit_code = None
        mock_inspection.oom_killed = None
        mock_inspection.started_at = None
        mock_inspection.finished_at = None
        mock_inspection.labels = {"cda.managed": "1"}
        self.controller.inspect.return_value = mock_inspection

        ref = RuntimeContainerRef(container_id="abc123", name="test", image="img")
        result = self.adapter.inspect(ref)
        assert result.state == "running"
        assert result.container_id == "abc123"

    def test_sample_returns_none_when_not_running(self) -> None:
        self.controller.sample.return_value = None
        ref = RuntimeContainerRef(container_id="abc123", name="test", image="img")
        result = self.adapter.sample(ref)
        assert result is None

    def test_sample_returns_data(self) -> None:
        mock_sample = MagicMock()
        mock_sample.container_id = "abc123"
        mock_sample.sampled_at = datetime.now(UTC)
        mock_sample.cpu_percent = 50.0
        mock_sample.cpus_used = 1.0
        mock_sample.memory_used_mib = 512
        mock_sample.memory_limit_mib = 2048
        mock_sample.pids = 10
        mock_sample.sampled_max = False
        self.controller.sample.return_value = mock_sample

        ref = RuntimeContainerRef(container_id="abc123", name="test", image="img")
        result = self.adapter.sample(ref)
        assert result is not None
        assert result.cpu_percent == 50.0
        assert result.memory_used_mib == 512

    def test_stop(self) -> None:
        mock_report = MagicMock()
        mock_report.stopped = True
        mock_report.escalated = False
        mock_report.waited_s = 2.0
        mock_report.detail = ""
        self.controller.stop.return_value = mock_report

        ref = RuntimeContainerRef(container_id="abc123", name="test", image="img")
        result = self.adapter.stop(ref)
        assert result.stopped is True

    def test_list_managed(self) -> None:
        mock_ref = MagicMock()
        mock_ref.container_id = "abc123"
        mock_ref.name = "test"
        mock_ref.image = "img"
        mock_ref.labels = {"cda.managed": "1"}
        self.controller.list_managed.return_value = (mock_ref,)

        result = self.adapter.list_managed()
        assert len(result) == 1
        assert result[0].container_id == "abc123"


def test_runtime_models_are_the_active_sandbox_models() -> None:
    """2b-2：容器引用与挂载规格与现役 app.sandbox.models 是同一份模型，不再两套互转。"""
    from app.sandbox.models import ContainerRef, MountSpec

    assert RuntimeContainerRef is ContainerRef
    assert RuntimeMountSpec is MountSpec
