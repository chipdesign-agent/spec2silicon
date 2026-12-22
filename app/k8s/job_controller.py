"""K8sJobController：全自动化 K8s Job 生命周期管理。

职责：
- 将 RuntimeContainerSpec 转化为 K8s Job manifest
- 创建/监控/清理 K8s Job
- 日志采集
- 资源采样
- 与 K8s Control Layer 的配置集成

不直接调用 K8s API——通过 K8sClient 抽象，便于测试和切换。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from app.errors import ConflictError
from app.k8s import (
    K8sClusterConfig,
    NodePool,
    ResourceProfileMapping,
    SecurityPolicyMapping,
    get_k8s_registry,
)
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

logger = get_logger("k8s.job_controller")


# ---------------------------------------------------------------------------
# K8s Client Protocol（抽象 K8s API 调用）
# ---------------------------------------------------------------------------


class K8sClient(Protocol):
    """K8s API 客户端抽象。真实实现使用 kubernetes Python client。"""

    def create_job(self, namespace: str, manifest: dict[str, Any]) -> dict[str, Any]:
        """返回创建响应，直接绑定服务端分配的 UID。"""
        ...

    def get_job(self, namespace: str, name: str) -> dict[str, Any]:
        """获取 Job 状态。"""
        ...

    def get_pod_logs(self, namespace: str, pod_name: str, *, tail_lines: int = 5000) -> str:
        """获取 Pod 日志。"""
        ...

    def list_jobs(self, namespace: str, *, label_selector: str) -> list[dict[str, Any]]:
        ...

    def delete_job(self, namespace: str, name: str, *, uid: str, resource_version: str,
                   grace_period_s: int = 10) -> None:
        """删除 Job。"""
        ...

    def get_pod_metrics(self, namespace: str, pod_name: str) -> dict[str, Any] | None:
        """获取 Pod 资源使用指标。"""
        ...

    def list_pods(self, namespace: str, *, label_selector: str = "") -> list[dict[str, Any]]:
        """列出 Pod。"""
        ...


# ---------------------------------------------------------------------------
# Job Manifest Builder
# ---------------------------------------------------------------------------


def build_job_manifest(
    *,
    job_name: str,
    namespace: str,
    image_reference: str,
    spec: RuntimeContainerSpec,
    resource_mapping: ResourceProfileMapping | None = None,
    security_mapping: SecurityPolicyMapping | None = None,
    node_pool: NodePool | None = None,
    cluster_config: K8sClusterConfig,
    labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    """将 RuntimeContainerSpec 转化为 K8s Job manifest。"""

    # 容器定义
    container: dict[str, Any] = {
        "name": "eda",
        "image": image_reference,
        "command": list(spec.argv) if spec.argv else ["echo", "no command"],
        "workingDir": spec.workdir,
    }

    # 资源需求
    if resource_mapping:
        req = resource_mapping.k8s_requirements
        container["resources"] = {
            "requests": {
                "cpu": req.cpu_request,
                "memory": req.memory_request,
                "ephemeral-storage": req.ephemeral_storage_request,
            },
            "limits": {
                "cpu": req.cpu_limit,
                "memory": req.memory_limit,
                "ephemeral-storage": req.ephemeral_storage_limit,
            },
        }
        if req.gpu_request > 0:
            container["resources"]["requests"]["nvidia.com/gpu"] = str(req.gpu_request)
            container["resources"]["limits"]["nvidia.com/gpu"] = str(req.gpu_limit)
    else:
        container["resources"] = {
            "requests": {"cpu": "1", "memory": "2Gi"},
            "limits": {"cpu": "2", "memory": "4Gi"},
        }

    # 安全上下文
    sec_ctx: dict[str, Any] = {}
    if security_mapping:
        sc = security_mapping.security_context
        sec_ctx = {
            "readOnlyRootFilesystem": sc.read_only_rootfs,
            "runAsNonRoot": sc.run_as_non_root,
            "runAsUser": sc.run_as_user,
            "runAsGroup": sc.run_as_group,
            "fsGroup": sc.fs_group,
            "allowPrivilegeEscalation": sc.allow_privilege_escalation,
            "capabilities": {"drop": list(sc.capabilities_drop)},
            "seccompProfile": {"type": sc.seccomp_profile_type},
        }
    else:
        sec_ctx = {
            "readOnlyRootFilesystem": True,
            "runAsNonRoot": True,
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
        }
    container["securityContext"] = sec_ctx

    # 挂载
    volumes: list[dict[str, Any]] = []
    volume_mounts: list[dict[str, Any]] = []
    for mount in spec.mounts:
        vol_name = f"mount-{len(volumes)}"
        volumes.append({
            "name": vol_name,
            "hostPath": {"path": mount.host_path, "type": "Directory"},
        })
        volume_mounts.append({
            "name": vol_name,
            "mountPath": mount.container_path,
            "readOnly": mount.read_only,
        })
    if volume_mounts:
        container["volumeMounts"] = volume_mounts

    # tmpfs
    if spec.tmpfs:
        for path in spec.tmpfs:
            vol_name = f"tmpfs-{len(volumes)}"
            volumes.append({"name": vol_name, "emptyDir": {"medium": "Memory"}})
            volume_mounts.append({"name": vol_name, "mountPath": path})

    # Pod 模板
    # 完整作用域、主体和摘要不能直接作为 K8s 标签值。
    attributes = labels or {}
    annotations = {k: v for k, v in attributes.items() if k.startswith("cda.")}
    pod_labels = {
        **{k: v for k, v in attributes.items() if k.startswith("chipdesign.io/")},
        "app.kubernetes.io/managed-by": "chipdesign-agent",
        "chipdesign.io/job": job_name,
    }
    pod_spec: dict[str, Any] = {
        "restartPolicy": "Never",
        "containers": [container],
    }
    if "fsGroup" in sec_ctx:
        pod_spec["securityContext"] = {"fsGroup": sec_ctx.pop("fsGroup")}
    if volumes:
        pod_spec["volumes"] = volumes

    # 节点选择
    if node_pool and node_pool.node_selector:
        pod_spec["nodeSelector"] = dict(node_pool.node_selector)
    if node_pool and node_pool.tolerations:
        pod_spec["tolerations"] = [dict(t) for t in node_pool.tolerations]

    # 镜像拉取密钥
    if cluster_config.image_pull_secrets:
        pod_spec["imagePullSecrets"] = [
            {"name": s} for s in cluster_config.image_pull_secrets
        ]

    # Job 定义
    manifest: dict[str, Any] = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": job_name,
            "namespace": namespace,
            "labels": pod_labels,
            "annotations": annotations,
        },
        "spec": {
            "backoffLimit": cluster_config.default_backoff_limit,
            "activeDeadlineSeconds": cluster_config.default_active_deadline_s,
            # 账本管理的任务不能在归档前被集群 TTL 抢先清除。
            **({} if annotations.get("cda.managed") == "1" else {
                "ttlSecondsAfterFinished": cluster_config.default_ttl_seconds_after_finished,
            }),
            "template": {
                "metadata": {"labels": pod_labels, "annotations": annotations},
                "spec": pod_spec,
            },
        },
    }
    return manifest


# ---------------------------------------------------------------------------
# K8sJobController
# ---------------------------------------------------------------------------


@dataclass
class JobRecord:
    """K8s Job 跟踪记录。"""

    job_name: str
    namespace: str
    pod_name: str = ""
    state: str = "pending"
    exit_code: int | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    finished_at: datetime | None = None


class K8sJobController:
    """K8s Job 全生命周期控制器。

    职责：
    - 创建 Job（从 RuntimeContainerSpec 生成 manifest）
    - 监控 Job 状态
    - 采集日志
    - 清理 Job
    """

    def __init__(self, client: K8sClient) -> None:
        self._client = client
        self._jobs: dict[str, JobRecord] = {}
        self._registry = get_k8s_registry()

    def create_job(
        self,
        spec: RuntimeContainerSpec,
        *,
        image: ResolvedImage,
        resource_profile_id: str = "",
        security_profile_id: str = "",
        node_pool_id: str = "",
    ) -> RuntimeContainerRef:
        """创建 K8s Job，返回容器引用。"""
        config = self._registry.cluster_config
        job_name = spec.name or f"cda-{uuid.uuid4().hex[:12]}"
        namespace = config.jobs_namespace

        # 查找配置映射
        resource_mapping = None
        if resource_profile_id:
            resource_mapping = self._registry.get_resource_mapping(resource_profile_id)
        security_mapping = None
        if security_profile_id:
            security_mapping = self._registry.get_security_mapping(security_profile_id)
        node_pool = None
        if node_pool_id:
            node_pool = self._registry.get_node_pool(node_pool_id)

        # 构建 manifest
        manifest = build_job_manifest(
            job_name=job_name,
            namespace=namespace,
            image_reference=image.reference,
            spec=spec,
            resource_mapping=resource_mapping,
            security_mapping=security_mapping,
            node_pool=node_pool,
            cluster_config=config,
            labels=spec.labels,
        )

        # 创建 Job
        created = self._client.create_job(namespace, manifest)
        ref = self._reference(created, namespace)
        created_name = ref.name
        record = JobRecord(job_name=created_name, namespace=namespace)
        self._jobs[created_name] = record

        logger.info(
            "K8s Job 已创建",
            extra={"job": created_name, "namespace": namespace, "image": image.reference},
        )

        return ref

    @staticmethod
    def _reference(job: dict[str, Any], namespace: str) -> RuntimeContainerRef:
        meta = job["metadata"]
        labels = meta.get("labels", {})
        if (meta.get("namespace") != namespace or not meta.get("uid")
                or labels.get("app.kubernetes.io/managed-by") != "chipdesign-agent"
                or labels.get("chipdesign.io/job") != meta["name"]):
            raise ConflictError("Job 归属不匹配")
        attrs = {k: v for k, v in meta.get("annotations", {}).items() if k.startswith("cda.")}
        return RuntimeContainerRef(
            container_id=meta["uid"], name=meta["name"],
            image=job["spec"]["template"]["spec"]["containers"][0]["image"],
            labels={**{k: v for k, v in labels.items() if not k.startswith("cda.")}, **attrs},
        )

    def inspect(self, ref: RuntimeContainerRef | str) -> RuntimeContainerState:
        """获取 Job 状态。"""
        job_name = ref.name if isinstance(ref, RuntimeContainerRef) else ref
        config = self._registry.cluster_config
        namespace = config.jobs_namespace

        job_data = self._client.get_job(namespace, job_name)
        status = job_data.get("status", {})

        current = self._reference(job_data, namespace)
        if isinstance(ref, RuntimeContainerRef) and current != ref:
            raise ConflictError("Job 身份已变化")
        # 失败的 Pod 可能仍在重试，只有 Job 条件能确认终态。
        terminal = [c for c in status.get("conditions", []) if c.get("status") == "True"
                    and c.get("type") in {"Complete", "Failed"}]
        state = "running" if status.get("active") or status.get("terminating") else "created"
        exit_code = None
        finished = None
        if job_data["metadata"].get("deletionTimestamp"):
            state = "unknown"
        elif state == "created" and len(terminal) == 1:
            state = "exited"
            exit_code = int(terminal[0]["type"] == "Failed")
            finished = terminal[0].get("lastTransitionTime") or status.get("completionTime")

        # 查找 Pod 名
        pod_name = self._find_pod_name(namespace, job_name)
        if pod_name and job_name in self._jobs:
            self._jobs[job_name].pod_name = pod_name

        return RuntimeContainerState(
            container_id=current.container_id, state=state, exit_code=exit_code,
            labels=current.labels, finished_at=finished,
        )

    def sample(self, ref: RuntimeContainerRef) -> RuntimeResourceSample | None:
        """采集资源使用指标。"""
        job_name = ref.name
        config = self._registry.cluster_config
        namespace = config.jobs_namespace

        record = self._jobs.get(job_name)
        pod_name = record.pod_name if record else ""
        if not pod_name:
            pod_name = self._find_pod_name(namespace, job_name)
        if not pod_name:
            return None

        metrics = self._client.get_pod_metrics(namespace, pod_name)
        if metrics is None:
            return None

        return RuntimeResourceSample(
            container_id=ref.container_id,
            sampled_at=datetime.now(UTC),
            cpu_percent=None,
            memory_used_mib=_parse_memory(metrics.get("memory", "0")),
            pids=None,
        )

    def capture_logs(
        self, ref: RuntimeContainerRef, *, sink: Path, budget_bytes: int | None = None,
    ) -> None:
        """采集 Job 日志到文件。"""
        job_name = ref.name
        config = self._registry.cluster_config
        namespace = config.jobs_namespace

        record = self._jobs.get(job_name)
        pod_name = record.pod_name if record else ""
        if not pod_name:
            pod_name = self._find_pod_name(namespace, job_name)
        if not pod_name:
            sink.write_text("")
            return

        log_text = self._client.get_pod_logs(namespace, pod_name, tail_lines=5000)
        if budget_bytes and len(log_text.encode()) > budget_bytes:
            log_text = log_text[:budget_bytes]
        sink.write_text(log_text)

    def preview_logs(self, path: Path, *, limit: int = 256 * 1024) -> RuntimeLogChunk:
        """读取日志文件尾部。"""
        if not path.is_file():
            return RuntimeLogChunk(text="")
        size = path.stat().st_size
        keep = min(size, limit)
        with path.open("rb") as f:
            f.seek(max(0, size - keep))
            data = f.read()
        return RuntimeLogChunk(
            text=data.decode("utf-8", errors="replace"),
            captured_bytes=size,
            truncated=size > keep,
        )

    def stop(self, ref: RuntimeContainerRef, *, grace_s: int = 10) -> RuntimeStopReport:
        """停止（删除）Job。"""
        try:
            self._delete(ref, grace_s=grace_s, terminal_only=False)
            return RuntimeStopReport(container_id=ref.container_id, stopped=True, waited_s=0)
        except Exception as exc:
            return RuntimeStopReport(container_id=ref.container_id, stopped=False,
                                     detail=type(exc).__name__)

    def remove(self, ref: RuntimeContainerRef) -> None:
        """删除 Job。"""
        self._delete(ref, grace_s=10, terminal_only=True)

    def _delete(self, ref: RuntimeContainerRef, *, grace_s: int, terminal_only: bool) -> None:
        namespace = self._registry.cluster_config.jobs_namespace
        job = self._client.get_job(namespace, ref.name)
        if job:
            if self._reference(job, namespace) != ref:
                raise ConflictError("拒绝删除同名替换 Job")
            if terminal_only and self.inspect(ref).state != "exited":
                raise ConflictError("Job 尚未结束")
            if not job["metadata"].get("deletionTimestamp"):
                self._client.delete_job(namespace, ref.name, uid=ref.container_id,
                                        resource_version=job["metadata"]["resourceVersion"],
                                        grace_period_s=grace_s)
        if self._client.get_job(namespace, ref.name) or self._client.list_pods(
            namespace, label_selector=f"batch.kubernetes.io/controller-uid={ref.container_id}"
        ):
            raise ConflictError("Job 或 Pod 尚未确认消失")
        self._jobs.pop(ref.name, None)

    def verify_resources(self, ref: RuntimeContainerRef, spec: RuntimeContainerSpec) -> None:
        """K8s 资源由 manifest 保证，无需额外校验。"""
        pass

    def list_managed(self) -> tuple[RuntimeContainerRef, ...]:
        """列出受管 Job。"""
        config = self._registry.cluster_config
        namespace = config.jobs_namespace
        jobs = self._client.list_jobs(
            namespace, label_selector="app.kubernetes.io/managed-by=chipdesign-agent",
        )
        return tuple(self._reference(job, namespace) for job in jobs)

    # -- 内部 --

    def _find_pod_name(self, namespace: str, job_name: str) -> str:
        pods = self._client.list_pods(
            namespace,
            label_selector=f"chipdesign.io/job={job_name}",
        )
        if pods:
            return pods[0].get("metadata", {}).get("name", "")
        return ""


def _parse_memory(value: str) -> int | None:
    """解析 K8s 内存格式（如 '128Mi', '1Gi'）为 MiB。"""
    if not value:
        return None
    value = value.strip()
    try:
        if value.endswith("Gi"):
            return int(float(value[:-2]) * 1024)
        if value.endswith("Mi"):
            return int(float(value[:-2]))
        if value.endswith("Ki"):
            return int(float(value[:-2]) / 1024)
        return int(value) // (1024 * 1024)
    except (ValueError, TypeError):
        return None
