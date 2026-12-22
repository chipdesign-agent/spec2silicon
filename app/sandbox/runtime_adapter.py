"""Runtime Adapter 接口：隔离容器运行时专有逻辑。

设计目标：
- 业务层（LifecycleManager / ManagedProvider）只依赖 RuntimeAdapter Protocol
- 具体运行时（Docker / gVisor / Firecracker / Remote）各自实现此接口
- 未来扩展新运行时不需要修改业务层代码

接口覆盖容器全生命周期：
  resolve_image → create → start → inspect → sample → logs → stop → remove
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.sandbox.models import ContainerRef, MountSpec

# ---------------------------------------------------------------------------
# 通用模型（运行时无关）
# ---------------------------------------------------------------------------


class ResolvedImage(BaseModel):
    """解析后的镜像引用。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reference: str           # 带 digest 的不可变引用
    image_id: str            # 镜像 ID
    digests: tuple[str, ...] = ()


#: 容器引用与挂载规格与现役 :mod:`app.sandbox.models` 是**同一份模型**：
#: 旧名保留为别名，K2（k8s）与既有测试不需要改 import，也不再需要两套互转。
RuntimeContainerRef = ContainerRef
RuntimeMountSpec = MountSpec


class RuntimeContainerState(BaseModel):
    """容器状态快照。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    container_id: str
    state: str              # "created" | "running" | "exited" | "dead" | "unknown"
    exit_code: int | None = None
    oom_killed: bool | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    labels: dict[str, str] = Field(default_factory=dict)


class RuntimeResourceSample(BaseModel):
    """资源采样快照。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    container_id: str
    sampled_at: datetime
    cpu_percent: float | None = None
    memory_used_mib: int | None = None
    memory_limit_mib: int | None = None
    pids: int | None = None


class RuntimeLogChunk(BaseModel):
    """日志片段。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    captured_bytes: int = 0
    truncated: bool = False
    source: str = "runtime_logs"


class RuntimeStopReport(BaseModel):
    """停止操作结果。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    container_id: str
    stopped: bool
    escalated: bool = False   # 是否从 TERM 升级到 KILL
    waited_s: float = 0.0
    detail: str = ""


# ---------------------------------------------------------------------------
# Runtime Container Spec（运行时无关的容器创建参数）
# ---------------------------------------------------------------------------


class RuntimeContainerSpec(BaseModel):
    """容器创建参数（运行时无关）。

    具体运行时将此规格翻译为原生参数。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    image_reference: str
    argv: tuple[str, ...]
    mounts: tuple[RuntimeMountSpec, ...] = ()
    workdir: str = "/"
    user: str = ""
    labels: dict[str, str] = Field(default_factory=dict)

    # 资源
    cpus: float = 1.0
    memory_mib: int = 2048
    memory_swap_mib: int | None = None
    pids_limit: int = 256

    # 安全
    read_only_rootfs: bool = True
    network_none: bool = True
    cap_drop_all: bool = True
    no_new_privileges: bool = True
    seccomp_profile: str = ""
    tmpfs: dict[str, str] = Field(default_factory=dict)  # path -> options

    # 超时
    timeout_s: float | None = None


# ---------------------------------------------------------------------------
# RuntimeAdapter Protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class RuntimeAdapter(Protocol):
    """容器运行时适配器接口。

    所有方法都是同步的。异步运行时（如远程执行）应在内部阻塞等待。
    实现必须保证幂等性：重复调用相同操作不应产生副作用。
    """

    runtime_type: str

    def resolve_image(
        self, image: str, *, pull: bool = True,
    ) -> ResolvedImage:
        """解析镜像引用，绑定 digest。pull=True 时允许拉取。"""
        ...

    def create(
        self, spec: RuntimeContainerSpec, *, image: ResolvedImage,
    ) -> RuntimeContainerRef:
        """创建容器（不启动）。返回容器引用。"""
        ...

    def start(self, ref: RuntimeContainerRef) -> None:
        """启动已创建的容器。"""
        ...

    def inspect(
        self, ref: RuntimeContainerRef | str,
    ) -> RuntimeContainerState:
        """获取容器当前状态。"""
        ...

    def sample(
        self, ref: RuntimeContainerRef,
    ) -> RuntimeResourceSample | None:
        """采集资源使用快照。容器未运行时返回 None。"""
        ...

    def capture_logs(
        self, ref: RuntimeContainerRef, *, sink: Path, budget_bytes: int | None = None,
    ) -> object:
        """采集容器日志到文件。返回 StreamResult。"""
        ...

    def preview_logs(
        self, path: Path, *, limit: int = 256 * 1024,
    ) -> RuntimeLogChunk:
        """读取日志文件的尾部片段。"""
        ...

    def stop(
        self, ref: RuntimeContainerRef, *, grace_s: int = 10,
    ) -> RuntimeStopReport:
        """停止容器。先 TERM，grace_s 后 KILL。"""
        ...

    def remove(self, ref: RuntimeContainerRef) -> None:
        """删除已停止的容器。容器仍在运行时抛异常。"""
        ...

    def verify_resources(
        self, ref: RuntimeContainerRef, spec: RuntimeContainerSpec,
    ) -> None:
        """核对容器实际资源与 spec 一致。不一致时停止容器并抛异常。"""
        ...

    def list_managed(self) -> tuple[RuntimeContainerRef, ...]:
        """列出所有受管容器（按标签筛选）。"""
        ...


# ---------------------------------------------------------------------------
# DockerRuntimeAdapter（包装现有 HostSandboxController）
# ---------------------------------------------------------------------------


class DockerRuntimeAdapter:
    """Docker 运行时实现。包装现有 HostSandboxController。

    这是第一个 RuntimeAdapter 实现。将 Docker CLI 专有逻辑
    封装在适配器内部，业务层不再直接接触 Docker。
    """

    runtime_type = "docker"

    def __init__(self, controller: object) -> None:
        """
        Args:
            controller: HostSandboxController 实例
        """
        self._controller = controller

    def resolve_image(self, image: str, *, pull: bool = True) -> ResolvedImage:
        resolved = self._controller.resolve_image(image, pull=pull)
        return ResolvedImage(
            reference=resolved.reference,
            image_id=resolved.image_id,
            digests=resolved.digests,
        )

    def create(
        self, spec: RuntimeContainerSpec, *, image: ResolvedImage,
    ) -> RuntimeContainerRef:
        from app.sandbox.models import ContainerSpec

        # 将运行时无关的 spec 转换为 Docker ContainerSpec；挂载规格已是同一份模型，直接透传。
        docker_spec = ContainerSpec(
            job_id=_extract_job_id(spec.name),
            attempt=_extract_attempt(spec.labels),
            fencing_token=_extract_fencing(spec.labels),
            tenant=spec.labels.get("cda.tenant", ""),
            project=spec.labels.get("cda.project", ""),
            workspace=spec.labels.get("cda.workspace", ""),
            subject=spec.labels.get("cda.subject", ""),
            owner=spec.labels.get("cda.owner", ""),
            image=image.reference,
            argv=spec.argv,
            mounts=spec.mounts,
            cpus=int(spec.cpus),
            memory_mib=spec.memory_mib,
            pids_limit=spec.pids_limit,
            workdir=spec.workdir,
            user=spec.user,
        )

        return self._controller.create(docker_spec, image=image)

    def start(self, ref: RuntimeContainerRef) -> None:
        self._controller.start(ref)

    def inspect(self, ref: RuntimeContainerRef | str) -> RuntimeContainerState:
        inspection = self._controller.inspect(ref)

        return RuntimeContainerState(
            container_id=inspection.container_id,
            state=inspection.state.value,
            exit_code=inspection.exit_code,
            oom_killed=inspection.oom_killed,
            started_at=inspection.started_at,
            finished_at=inspection.finished_at,
            labels=dict(inspection.labels),
        )

    def sample(self, ref: RuntimeContainerRef) -> RuntimeResourceSample | None:
        sample = self._controller.sample(ref)
        if sample is None:
            return None
        return RuntimeResourceSample(
            container_id=sample.container_id,
            sampled_at=sample.sampled_at,
            cpu_percent=sample.cpu_percent,
            memory_used_mib=sample.memory_used_mib,
            memory_limit_mib=sample.memory_limit_mib,
            pids=sample.pids,
        )

    def capture_logs(
        self, ref: RuntimeContainerRef, *, sink: Path, budget_bytes: int | None = None,
    ) -> object:
        return self._controller.capture_logs(ref, sink=sink, budget_bytes=budget_bytes)

    def preview_logs(self, path: Path, *, limit: int = 256 * 1024) -> RuntimeLogChunk:
        chunk = self._controller.preview_logs(path, limit=limit)
        return RuntimeLogChunk(
            text=chunk.text,
            captured_bytes=chunk.captured_bytes,
            truncated=chunk.truncated,
            source=chunk.source,
        )

    def stop(self, ref: RuntimeContainerRef, *, grace_s: int = 10) -> RuntimeStopReport:
        report = self._controller.stop(ref)
        return RuntimeStopReport(
            container_id=ref.container_id,
            stopped=report.stopped,
            escalated=report.escalated,
            waited_s=report.waited_s,
            detail=report.detail,
        )

    def remove(self, ref: RuntimeContainerRef) -> None:
        self._controller.remove(ref)

    def verify_resources(self, ref: RuntimeContainerRef, spec: RuntimeContainerSpec) -> None:
        # 未实现：Docker 适配器目前不核对实际资源（与 protocol 声明有差距）。
        # 调用方不得依赖此处产生任何校验结论；需真实核对请走 controller.verify_observed。
        return

    def list_managed(self) -> tuple[RuntimeContainerRef, ...]:
        return tuple(self._controller.list_managed())


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


def _extract_job_id(container_name: str) -> str:
    """从容器名提取 job_id（cda-<job12>-a<attempt>-f<fencing>）。"""
    import re
    match = re.match(r"^cda-([0-9a-f]{6,12})-", container_name)
    if match:
        return match.group(1).ljust(32, "0")
    return "0" * 32


def _extract_attempt(labels: dict[str, str]) -> int:
    return int(labels.get("cda.attempt", "1"))


def _extract_fencing(labels: dict[str, str]) -> int:
    return max(1, int(labels.get("cda.fencing", "1")))
