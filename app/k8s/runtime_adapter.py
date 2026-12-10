"""K8sRuntimeAdapter：实现 RuntimeAdapter Protocol 的 K8s 版本。

将 K8s Job API 映射为统一的 RuntimeAdapter 接口。
Agent 控制面通过此适配器与 K8s 集群交互，无需关心 K8s 细节。
"""
from __future__ import annotations

from pathlib import Path

from app.k8s import get_k8s_registry
from app.k8s.job_controller import K8sJobController
from app.observability.logging import get_logger
from app.sandbox.runtime_adapter import (
    ResolvedImage,
    RuntimeContainerRef,
    RuntimeContainerSpec,
    RuntimeContainerState,
    RuntimeLogChunk,
    RuntimeResourceSample,
    RuntimeStopReport,
)

logger = get_logger("k8s.runtime_adapter")


class K8sRuntimeAdapter:
    """K8s 运行时适配器。

    实现 RuntimeAdapter Protocol，将容器操作映射为 K8s Job API 调用。
    """

    runtime_type = "kubernetes"

    def __init__(self, controller: K8sJobController) -> None:
        self._controller = controller
        self._registry = get_k8s_registry()

    def resolve_image(self, image: str, *, pull: bool = True) -> ResolvedImage:
        """解析镜像引用。K8s 中镜像由 registry 管理，此处验证格式。"""
        if "@" in image:
            parts = image.split("@", 1)
            ref = parts[0]
            digest = parts[1]
        elif ":" in image.split("/")[-1]:
            ref = image
            digest = ""  # tag-only, not pinned
        else:
            ref = image
            digest = ""

        return ResolvedImage(
            reference=image,
            image_id=digest or ref,
            digests=(digest,) if digest else (),
        )

    def create(
        self, spec: RuntimeContainerSpec, *, image: ResolvedImage,
    ) -> RuntimeContainerRef:
        """创建 K8s Job。"""
        # 从 spec.labels 中提取配置 ID
        resource_profile_id = spec.labels.get("chipdesign.io/resource-profile", "")
        security_profile_id = spec.labels.get("chipdesign.io/security-profile", "")
        node_pool_id = spec.labels.get("chipdesign.io/node-pool", "")

        return self._controller.create_job(
            spec,
            image=image,
            resource_profile_id=resource_profile_id,
            security_profile_id=security_profile_id,
            node_pool_id=node_pool_id,
        )

    def start(self, ref: RuntimeContainerRef) -> None:
        """K8s Job 创建即启动，此操作为空。"""
        pass

    def inspect(self, ref: RuntimeContainerRef | str) -> RuntimeContainerState:
        """获取 Job 状态。"""
        return self._controller.inspect(ref)

    def sample(self, ref: RuntimeContainerRef) -> RuntimeResourceSample | None:
        """采集资源指标。"""
        return self._controller.sample(ref)

    def capture_logs(
        self, ref: RuntimeContainerRef, *, sink: Path, budget_bytes: int | None = None,
    ) -> object:
        """采集日志。"""
        self._controller.capture_logs(ref, sink=sink, budget_bytes=budget_bytes)
        return None

    def preview_logs(self, path: Path, *, limit: int = 256 * 1024) -> RuntimeLogChunk:
        """预览日志。"""
        return self._controller.preview_logs(path, limit=limit)

    def stop(self, ref: RuntimeContainerRef, *, grace_s: int = 10) -> RuntimeStopReport:
        """停止 Job。"""
        return self._controller.stop(ref, grace_s=grace_s)

    def remove(self, ref: RuntimeContainerRef) -> None:
        """删除 Job。"""
        self._controller.remove(ref)

    def verify_resources(self, ref: RuntimeContainerRef, spec: RuntimeContainerSpec) -> None:
        """K8s 资源由 manifest 保证。"""
        self._controller.verify_resources(ref, spec)

    def list_managed(self) -> tuple[RuntimeContainerRef, ...]:
        """列出受管 Job。"""
        return self._controller.list_managed()
