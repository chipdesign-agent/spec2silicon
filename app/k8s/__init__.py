"""K8s Control Layer：镜像注册、资源配额、节点池管理。

为 K8s 管理员提供控制接口：
- 注册和审核 EDA 镜像（digest 固定）
- 配置资源配额（ResourceProfile → K8s ResourceRequirements）
- 配置节点池（EDA 专用节点、调度约束）
- 配置安全策略（PodSecurityStandard）

Agent 控制面通过这些配置自动生成 K8s Job manifest。
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Image Registry（镜像注册）
# ---------------------------------------------------------------------------


class ImageApprovalStatus(StrEnum):
    """镜像审核状态。"""

    PENDING = "pending"        # 待审核
    APPROVED = "approved"      # 已批准，可用于生产
    REJECTED = "rejected"      # 已拒绝
    DEPRECATED = "deprecated"  # 已弃用，不再接受新任务


class RegisteredImage(BaseModel):
    """注册到平台的 EDA 镜像。

    K8s 管理员通过 API 注册镜像，审核后才能被 Agent 使用。
    镜像必须用 digest 固定版本，不允许只依赖 tag。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    image_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)

    # 镜像引用（不可变）
    repository: str = Field(min_length=1, max_length=512)    # e.g. "registry.example.com/cda-eda"
    tag: str = Field(default="", max_length=128)              # e.g. "6.9"
    digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")    # 不可变 digest

    # 工具链声明（管理员填写，Agent 用于环境匹配）
    tools: dict[str, str] = Field(default_factory=dict)       # {"verilator": "5.050", "yosys": "0.9"}

    # 审核
    status: ImageApprovalStatus = ImageApprovalStatus.PENDING
    approved_by: str = ""
    approved_at: datetime | None = None
    rejection_reason: str = ""

    # 安全扫描
    vulnerability_scan_status: str = "pending"  # pending / passed / failed
    vulnerability_scan_at: datetime | None = None

    # 时间
    registered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    registered_by: str = ""

    @property
    def pinned_reference(self) -> str:
        """返回带 digest 的不可变镜像引用。"""
        return f"{self.repository}@{self.digest}"

    @property
    def display_reference(self) -> str:
        """返回人类可读的镜像引用。"""
        if self.tag:
            return f"{self.repository}:{self.tag}"
        return self.repository


# ---------------------------------------------------------------------------
# Resource Quota Mapping（资源配额映射）
# ---------------------------------------------------------------------------


class K8sResourceClass(StrEnum):
    """K8s 资源等级。映射到 K8s LimitRange / ResourceQuota。"""

    SMALL = "small"           # 1 CPU, 2Gi mem
    MEDIUM = "medium"         # 2 CPU, 4Gi mem
    LARGE = "large"           # 4 CPU, 8Gi mem
    XLARGE = "xlarge"         # 8 CPU, 16Gi mem
    GPU = "gpu"               # GPU 节点


class K8sResourceRequirements(BaseModel):
    """K8s 资源需求（对应 K8s ResourceRequirements）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # CPU
    cpu_request: str = "1"           # K8s 格式："1", "500m", "2"
    cpu_limit: str = "2"

    # Memory
    memory_request: str = "2Gi"      # K8s 格式："2Gi", "512Mi"
    memory_limit: str = "4Gi"

    # GPU（可选）
    gpu_request: int = Field(default=0, ge=0, le=8)
    gpu_limit: int = Field(default=0, ge=0, le=8)

    # Ephemeral storage
    ephemeral_storage_request: str = "1Gi"
    ephemeral_storage_limit: str = "2Gi"


class ResourceProfileMapping(BaseModel):
    """Agent ResourceProfile → K8s ResourceRequirements 映射。

    K8s 管理员定义每个资源等级在 K8s 中的实际资源量。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: str                           # 对应 Agent 的 ResourceProfile
    resource_class: K8sResourceClass
    k8s_requirements: K8sResourceRequirements
    max_concurrent_jobs: int = Field(default=10, ge=1, le=1000)
    max_job_duration_s: int = Field(default=3600, ge=60, le=86400)
    node_selector: dict[str, str] = Field(default_factory=dict)  # K8s nodeSelector
    tolerations: list[dict[str, str]] = Field(default_factory=list)


# 默认映射
DEFAULT_RESOURCE_MAPPINGS: dict[str, ResourceProfileMapping] = {
    "small": ResourceProfileMapping(
        profile_id="small",
        resource_class=K8sResourceClass.SMALL,
        k8s_requirements=K8sResourceRequirements(
            cpu_request="500m", cpu_limit="1",
            memory_request="1Gi", memory_limit="2Gi",
        ),
    ),
    "medium": ResourceProfileMapping(
        profile_id="medium",
        resource_class=K8sResourceClass.MEDIUM,
        k8s_requirements=K8sResourceRequirements(
            cpu_request="1", cpu_limit="2",
            memory_request="2Gi", memory_limit="4Gi",
        ),
    ),
    "large": ResourceProfileMapping(
        profile_id="large",
        resource_class=K8sResourceClass.LARGE,
        k8s_requirements=K8sResourceRequirements(
            cpu_request="2", cpu_limit="4",
            memory_request="4Gi", memory_limit="8Gi",
        ),
    ),
}


# ---------------------------------------------------------------------------
# Node Pool（节点池）
# ---------------------------------------------------------------------------


class NodePoolPurpose(StrEnum):
    """节点池用途。"""

    GENERAL = "general"       # 通用（Agent 控制面）
    EDA_SIMULATION = "eda_simulation"   # EDA 仿真
    EDA_SYNTHESIS = "eda_synthesis"     # EDA 综合
    EDA_PHYSICAL = "eda_physical"       # EDA 物理实现
    GPU = "gpu"               # GPU 加速


class NodePool(BaseModel):
    """K8s 节点池定义。

    K8s 管理员定义节点池，Agent 据此调度 EDA 任务。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    pool_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=120)
    purpose: NodePoolPurpose

    # K8s 节点选择器
    node_selector: dict[str, str] = Field(default_factory=dict)
    # 例如: {"node-type": "eda", "gpu": "false"}

    # 容忍度（用于专用节点）
    tolerations: list[dict[str, str]] = Field(default_factory=list)
    # 例如: [{"key": "eda", "operator": "Equal", "value": "true", "effect": "NoSchedule"}]

    # 资源限制
    max_cpu_per_job: str = "4"
    max_memory_per_job: str = "8Gi"
    max_concurrent_jobs: int = Field(default=10, ge=1, le=1000)

    # 状态
    enabled: bool = True
    description: str = ""


# 默认节点池
DEFAULT_NODE_POOLS: list[NodePool] = [
    NodePool(
        pool_id="general",
        name="General Purpose",
        purpose=NodePoolPurpose.GENERAL,
        node_selector={},
        max_concurrent_jobs=20,
    ),
    NodePool(
        pool_id="eda-sim",
        name="EDA Simulation",
        purpose=NodePoolPurpose.EDA_SIMULATION,
        node_selector={"node-type": "eda"},
        tolerations=[{"key": "eda", "operator": "Equal", "value": "true", "effect": "NoSchedule"}],
        max_cpu_per_job="2",
        max_memory_per_job="4Gi",
        max_concurrent_jobs=10,
    ),
    NodePool(
        pool_id="eda-synth",
        name="EDA Synthesis",
        purpose=NodePoolPurpose.EDA_SYNTHESIS,
        node_selector={"node-type": "eda-highcpu"},
        tolerations=[{"key": "eda", "operator": "Equal", "value": "true", "effect": "NoSchedule"}],
        max_cpu_per_job="8",
        max_memory_per_job="16Gi",
        max_concurrent_jobs=5,
    ),
]


# ---------------------------------------------------------------------------
# Security Policy（安全策略）
# ---------------------------------------------------------------------------


class K8sSecurityContext(BaseModel):
    """K8s Pod SecurityContext。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    read_only_rootfs: bool = True
    run_as_non_root: bool = True
    run_as_user: int = 1000
    run_as_group: int = 1000
    fs_group: int = 1000
    allow_privilege_escalation: bool = False
    capabilities_drop: tuple[str, ...] = ("ALL",)
    seccomp_profile_type: str = "RuntimeDefault"  # RuntimeDefault / Localhost / Unconfined


class K8sNetworkPolicy(StrEnum):
    """K8s 网络策略。"""

    DENY_ALL = "deny_all"             # 完全隔离（默认）
    ALLOW_DNS_ONLY = "dns_only"       # 仅允许 DNS
    ALLOW_INTERNAL = "internal"       # 允许集群内部通信


class SecurityPolicyMapping(BaseModel):
    """Agent SecurityProfile → K8s SecurityContext + NetworkPolicy 映射。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: str
    security_context: K8sSecurityContext
    network_policy: K8sNetworkPolicy = K8sNetworkPolicy.DENY_ALL


# 默认安全策略映射
DEFAULT_SECURITY_MAPPINGS: dict[str, SecurityPolicyMapping] = {
    "sandbox-strict": SecurityPolicyMapping(
        profile_id="sandbox-strict",
        security_context=K8sSecurityContext(),
        network_policy=K8sNetworkPolicy.DENY_ALL,
    ),
    "sandbox-with-network": SecurityPolicyMapping(
        profile_id="sandbox-with-network",
        security_context=K8sSecurityContext(),
        network_policy=K8sNetworkPolicy.ALLOW_INTERNAL,
    ),
}


# ---------------------------------------------------------------------------
# K8s Cluster Config（集群配置）
# ---------------------------------------------------------------------------


class K8sClusterConfig(BaseModel):
    """K8s 集群配置。

    K8s 管理员通过此模型告诉 Agent 如何连接和使用 K8s 集群。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    cluster_id: str = Field(default="default", max_length=64)
    name: str = Field(default="Default Cluster", max_length=120)

    # K8s API 连接（Agent 使用 in-cluster config 或 kubeconfig）
    api_server: str = ""  # 空 = 使用 in-cluster config
    kubeconfig_path: str = ""  # 空 = 使用 in-cluster config

    # Namespace 配置
    jobs_namespace: str = "chipdesign-jobs"     # EDA Job 运行在此
    infra_namespace: str = "chipdesign-system"  # Agent 基础设施运行在此

    # 镜像拉取
    image_pull_secrets: tuple[str, ...] = ()    # K8s Secret 名称

    # Job 默认配置
    default_ttl_seconds_after_finished: int = 300  # Job 完成后 5 分钟清理
    default_backoff_limit: int = 0                  # 不重试（由 Agent 管理重试）
    default_active_deadline_s: int = 3600           # 1 小时超时

    # 功能开关
    enabled: bool = True


# ---------------------------------------------------------------------------
# Registry（注册表）
# ---------------------------------------------------------------------------


class K8sControlRegistry:
    """K8s 控制层注册表。

    管理镜像、资源映射、节点池、安全策略和集群配置。
    内存实现，生产环境应持久化到 MySQL。
    """

    def __init__(self) -> None:
        self._images: dict[str, RegisteredImage] = {}
        self._resource_mappings: dict[str, ResourceProfileMapping] = dict(DEFAULT_RESOURCE_MAPPINGS)
        self._node_pools: dict[str, NodePool] = {p.pool_id: p for p in DEFAULT_NODE_POOLS}
        self._security_mappings: dict[str, SecurityPolicyMapping] = dict(DEFAULT_SECURITY_MAPPINGS)
        self._cluster_config: K8sClusterConfig = K8sClusterConfig()

    # -- Images --

    def register_image(self, image: RegisteredImage) -> None:
        if image.image_id in self._images:
            raise ValueError(f"镜像已注册: {image.image_id}")
        self._images[image.image_id] = image

    def approve_image(self, image_id: str, *, approved_by: str) -> RegisteredImage:
        image = self._images.get(image_id)
        if image is None:
            raise KeyError(f"镜像未注册: {image_id}")
        approved = image.model_copy(update={
            "status": ImageApprovalStatus.APPROVED,
            "approved_by": approved_by,
            "approved_at": datetime.now(UTC),
        })
        self._images[image_id] = approved
        return approved

    def get_image(self, image_id: str) -> RegisteredImage | None:
        return self._images.get(image_id)

    def list_images(self, *, status: ImageApprovalStatus | None = None) -> list[RegisteredImage]:
        images = list(self._images.values())
        if status is not None:
            images = [i for i in images if i.status == status]
        return images

    def find_image_by_tool(self, tool_name: str) -> list[RegisteredImage]:
        return [
            img for img in self._images.values()
            if img.status == ImageApprovalStatus.APPROVED and tool_name in img.tools
        ]

    # -- Resource Mappings --

    def get_resource_mapping(self, profile_id: str) -> ResourceProfileMapping | None:
        return self._resource_mappings.get(profile_id)

    def set_resource_mapping(self, mapping: ResourceProfileMapping) -> None:
        self._resource_mappings[mapping.profile_id] = mapping

    # -- Node Pools --

    def get_node_pool(self, pool_id: str) -> NodePool | None:
        return self._node_pools.get(pool_id)

    def list_node_pools(self, *, purpose: NodePoolPurpose | None = None) -> list[NodePool]:
        pools = list(self._node_pools.values())
        if purpose is not None:
            pools = [p for p in pools if p.purpose == purpose]
        return [p for p in pools if p.enabled]

    def set_node_pool(self, pool: NodePool) -> None:
        self._node_pools[pool.pool_id] = pool

    # -- Security Mappings --

    def get_security_mapping(self, profile_id: str) -> SecurityPolicyMapping | None:
        return self._security_mappings.get(profile_id)

    # -- Cluster Config --

    @property
    def cluster_config(self) -> K8sClusterConfig:
        return self._cluster_config

    def set_cluster_config(self, config: K8sClusterConfig) -> None:
        self._cluster_config = config


# 全局注册表
_registry = K8sControlRegistry()


def get_k8s_registry() -> K8sControlRegistry:
    return _registry
