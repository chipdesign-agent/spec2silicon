"""独立企业 Worker 装配根：租约循环 + HostSandboxController + 受管执行器。"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import threading
from pathlib import Path

from app.api.v3.config import EnterpriseSettings
from app.design.binding import BindingStore, RunBindingService, VerifiedBinding
from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import (
    ChipDesignError,
    ConfigurationError,
    DesignBindingRequiredError,
    IsolationUnavailableError,
)
from app.events.store import EventStore
from app.models.rtl_bundle import text_bundle_digest
from app.k8s.cluster_client import ClusterClient
from app.k8s.worker_controller import ClusterWorkerController
from app.k8s.job_controller import K8sJobController
from app.k8s.runtime_adapter import K8sRuntimeAdapter
from app.sandbox.runtime_gc import RuntimeGC
from app.observability.logging import bind_run_id, configure_logging
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.space_store import SpaceAdminStore
from app.persistence.unified_backup import require_unified_scratch_configuration, require_unified_scratch_storage
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root
from app.sandbox.controller import HostSandboxController
from app.sandbox.executor import ManagedDockerExecutor
from app.sandbox.runtime_gc import ExecutionGate
from app.sandbox.storage import ExecutionStore, MetricsStore, SimulationResultStore
from app.sandbox.unified_recovery import UnifiedSandboxRecovery
from app.scheduling.commands import JobCommandPolicy
from app.scheduling.design_jobs import simulation_input, verify_job_binding
from app.scheduling.models import ClaimResult, JobOutcome
from app.scheduling.quota import QuotaStore
from app.scheduling.stage_scheduler import StageScheduler
from app.scheduling.unified_simulation import ManagedEDARuntime
from app.scheduling.unified_worker import UnifiedWorkerLoop
from app.scheduling.worker import ExecutionResult, WorkerLoop
from app.storage.unified_artifacts import UnifiedArtifactBytes
from app.protocols.store import ProtocolStore
from app.registry.store import RegistryStore
from app.verification.execution_service import RemoteExecutionService
from app.verification.execution_store import RemoteExecutionStore
from app.verification.provider_service import EdaProviderService
from app.verification.provider_store import EdaProviderStore
from app.tools.eda.job_verdict import EnterpriseSimulationVerdict
from app.workflow.unified.manifest import RunManifestStore


class PreparedJobExecutor:
    """从批准命令派生独占 scratch；不挂载凭据、宿主 socket 或其他作业目录。"""

    def __init__(
        self, managed: ManagedDockerExecutor, policy: JobCommandPolicy, bindings: RunBindingService
    ) -> None:
        self.managed = managed
        self.policy = policy
        self.bindings = bindings

    def prepare(
        self, claim: ClaimResult, workspace: RunWorkspace, inputs: RunWorkspace,
        approved: dict[str, object], verified: VerifiedBinding,
    ) -> ClaimResult:
        snapshot = verified.snapshot
        bundle = simulation_input(approved, snapshot)
        design_root = inputs.path / snapshot.revision.snapshot_hash.removeprefix("sha256:")
        design_root.mkdir()
        with (design_root / "bundle.json").open("x", encoding="utf-8", newline="\n") as handle:
            # 批准的仿真入口消费 BundleTextInput；普通登记命令只能得到只读草稿格式投影。
            handle.write(bundle.model_dump_json() if bundle is not None else snapshot.body.model_dump_json())
        root = repository_root()
        mounts = [
            {"host_path": str(root / name), "container_path": f"/src/{name}", "read_only": True}
            for name in ("app", "examples")
        ]
        # 输入和输出位于互不重叠的工作区，避免通过 /src/scratch 获得同一文件的可写别名。
        mounts.extend([
            {"host_path": str(design_root), "container_path": "/src/design", "read_only": True},
            {"host_path": str(workspace.path), "container_path": "/src/scratch", "read_only": False},
        ])
        prepared = dict(
            approved, workdir="/src", mounts=mounts, evidence_root=str(workspace.path),
            design_binding=verified.binding.reference().payload(),
        )
        if bundle is not None:
            prepared["design_input_digest"] = text_bundle_digest(bundle.model_dump(mode="json"))
        return claim.model_copy(update={"job": claim.job.model_copy(update={"request": prepared})})

    def __call__(self, claim: ClaimResult) -> ExecutionResult:
        def blocked(reason: str) -> ExecutionResult:
            return ExecutionResult(outcome=JobOutcome.BLOCKED, reason=reason, stop_confirmed_by="worker_preflight")

        job_id = claim.job.job_id
        request = claim.job.request
        with bind_run_id(job_id):
            try:
                if request.get("design_binding") is None:
                    raise DesignBindingRequiredError("作业未绑定设计版本")
                approved = self.policy.approved_payload(
                    str(request.get("command", "")),
                    stage=str(request.get("stage", "run")),
                    params=request.get("params", {}),
                )
                verified = verify_job_binding(claim.job, approved=approved, bindings=self.bindings)
                inputs = RunWorkspace.create("batch", parent_run_id=job_id)
                workspace = RunWorkspace.create("batch", parent_run_id=job_id)
            except ChipDesignError as exc:
                return blocked(exc.code)
            except (OSError, TypeError, ValueError):
                return blocked("DESIGN_INPUT_UNAVAILABLE")
            with inputs.active(), workspace.active():
                try:
                    prepared = self.prepare(claim, workspace, inputs, approved, verified)
                except (ChipDesignError, OSError, ValueError):
                    return blocked("DESIGN_INPUT_UNAVAILABLE")
                # 此后只有容器控制器可以确认停止；不得把执行期异常当作前置拒绝。
                return self.managed(prepared)


def build_worker(
    *,
    worker_id: str,
    host_id: str,
    capacity_cpus: int,
    capacity_memory_mib: int,
    image: str,
    settings: EnterpriseSettings | None = None, runtime: str = 'docker',
) -> WorkerLoop:
    """先真实探测 Docker/镜像/存储，再登记 Worker；缺失不降级，不拉取外网镜像。"""
    configured = settings or EnterpriseSettings.from_env()
    database, executor, controller = _worker_environment(image, runtime)
    policy = JobCommandPolicy.from_env()
    if not policy.names():
        raise ConfigurationError("CDA_JOB_COMMANDS 未登记任何命令")
    database.ensure_schema()
    artifacts = configured.storage.build_store(configured.artifacts_root)
    gate = ExecutionGate(
        database, host_id, Path(os.environ.get('CDA_JOB_LOG_ROOT') or configured.artifacts_root / 'execution-logs'),
        artifacts=artifacts,
    )
    _install_gate(controller, gate)
    managed = ManagedDockerExecutor(
        controller,
        executor,
        image=image,
        executions=ExecutionStore(database),
        metrics=MetricsStore(database),
        events=EventStore(database),
        verdict=EnterpriseSimulationVerdict(artifacts, SimulationResultStore(database)),
        log_root=Path(
            os.environ.get("CDA_JOB_LOG_ROOT") or configured.artifacts_root / "execution-logs"
        ),
        allow_image_pull=False, cleanup=False,
    )
    bindings = RunBindingService(
        designs=DesignService(DesignStore(database), artifacts), bindings=BindingStore(database)
    )
    return WorkerLoop(
        database,
        worker_id=worker_id,
        host_id=host_id,
        capacity_cpus=capacity_cpus,
        capacity_memory_mib=capacity_memory_mib,
        executor=PreparedJobExecutor(managed, policy, bindings),
    )


def _install_gate(controller: HostSandboxController | ClusterWorkerController, gate: ExecutionGate) -> None:
    if isinstance(controller, ClusterWorkerController):
        controller.gc = RuntimeGC(K8sRuntimeAdapter(K8sJobController(controller.client)), gate)
    else:
        controller.reap_guard = gate.eligible


def _worker_environment(image: str, runtime: str = 'docker') -> tuple[
    PlatformDatabase, ProcessExecutor, HostSandboxController | ClusterWorkerController
]:
    if not image:
        raise ConfigurationError("必须用 EDA_DOCKER_IMAGE 批准本地镜像")
    platform = PlatformSettings.from_env()
    if platform is None:
        raise ConfigurationError("未配置平台数据库")
    executor = ProcessExecutor(default_cwd=repository_root())
    if runtime == 'kubernetes':
        cluster = ClusterWorkerController(ClusterClient(), image, os.environ.get('CDA_JOB_PVC', ''))
        cluster.list_managed()
        return PlatformDatabase(platform), executor, cluster
    if runtime != 'docker':
        raise ConfigurationError('未知执行后端')
    controller = HostSandboxController(executor, required_digest=os.environ.get("EDA_DOCKER_DIGEST") or None)
    probe = executor.run("docker.info")
    if probe.exit_code != 0 or "Server Version" not in probe.stdout:
        raise IsolationUnavailableError("Docker daemon 不可用，Worker 不提供 none 降级")
    resolved = controller.resolve_image(image, pull=False)
    return PlatformDatabase(platform), executor, HostSandboxController(executor, required_digest=resolved.image_id)


def build_unified_worker(
    *, workspace: tuple[str, str, str], worker_id: str, host_id: str, capacity_cpus: int,
    capacity_memory_mib: int, image: str, settings: EnterpriseSettings | None = None, runtime: str = 'docker',
    stage_kinds: tuple[str, ...] | None = None, max_job_seconds: int | None = None,
) -> UnifiedWorkerLoop:
    """显式作用域的独立装配；仅支持已准备的账本和已登记的受管 EDA 阶段。"""
    configured = settings or EnterpriseSettings.from_env()
    database, executor, controller = _worker_environment(image, runtime)
    require_unified_scratch_configuration(database.settings, configured.storage)
    artifacts = configured.storage.build_store(configured.artifacts_root)
    require_unified_scratch_storage(database, artifacts)
    ledger = RevisionLedgerStore(database)
    scope = SpaceAdminStore(database).resolve_workspace(*workspace)
    if not QuotaStore(database).host_registered(host_id):
        raise ConfigurationError("统一 Worker 的宿主容量未在配额中登记", host_id=host_id)
    objects = UnifiedArtifactBytes(artifacts)
    stages = StageScheduler(database, bindings=RunBindingService(
        designs=RevisionLedgerService(ledger, artifacts), bindings=BindingStore(database),
    ), objects=objects)
    log_root = Path(os.environ.get('CDA_JOB_LOG_ROOT') or configured.artifacts_root / 'execution-logs')
    gate = ExecutionGate(database, host_id, log_root, scope, artifacts)

    def managed_executor(selected_controller: HostSandboxController | ClusterWorkerController, selected_image: str) -> ManagedDockerExecutor:
        _install_gate(selected_controller, gate)
        return ManagedDockerExecutor(
            selected_controller, executor, image=selected_image, executions=ExecutionStore(database),
            metrics=MetricsStore(database), events=EventStore(database), verdict=lambda _: JobOutcome.BLOCKED,
            log_root=log_root,
            allow_image_pull=False, cleanup=False,
        )

    def optional_executor(image_id: str | None) -> ManagedDockerExecutor | None:
        if image_id is None:
            return None
        if runtime != 'docker':
            raise ConfigurationError('冻结和高级执行依赖 Docker 运行配置观测，不能切换到集群')
        selected = HostSandboxController(executor, required_digest=image_id)
        selected.resolve_image(image_id, pull=False)
        return managed_executor(selected, image_id)

    managed = managed_executor(controller, image)
    frozen = optional_executor(configured.unified_scratch_frozen_image_id)
    advanced = optional_executor(configured.unified_scratch_advanced_image_id)
    prior_image = configured.unified_scratch_netlist_retry_from_image_id
    current_image = configured.unified_scratch_advanced_image_id
    remote = RemoteExecutionService(
        store=RemoteExecutionStore(database),
        providers=EdaProviderService(
            EdaProviderStore(database), protocols=ProtocolStore(database), registry=RegistryStore(database),
        ),
    )
    return UnifiedWorkerLoop(
        database, scope=scope, worker_id=worker_id, host_id=host_id, capacity_cpus=capacity_cpus,
        capacity_memory_mib=capacity_memory_mib, stages=stages,
        runtime=ManagedEDARuntime(database, managed=managed, stages=stages, objects=objects,
                                  frozen_managed=frozen, advanced_managed=advanced, remote=remote,
                                  netlist_retry_images=(prior_image, current_image)
                                  if prior_image is not None and current_image is not None else None),
        recovery=UnifiedSandboxRecovery(database, controller, log_root=log_root),
        stage_kinds=stage_kinds, max_job_seconds=max_job_seconds,
        manifests=RunManifestStore(database, objects=objects),
    )


def main(argv: list[str] | None = None) -> int:
    env_path = env_file_path(repository_root() / ENV_FILE_NAME)
    if env_path is not None:
        load_env_file(env_path)
    parser = argparse.ArgumentParser(description="启动 ChipDesign 企业 Worker")
    parser.add_argument('--runtime', choices=('docker', 'kubernetes'), default='docker')
    parser.add_argument(
        "--worker-id", default=os.environ.get("CDA_WORKER_ID", f"worker-{os.getpid()}")
    )
    parser.add_argument("--host-id", default=os.environ.get("CDA_HOST_ID", socket.gethostname()))
    parser.add_argument(
        "--capacity-cpus", type=int, default=int(os.environ.get("CDA_HOST_CPUS", "1"))
    )
    parser.add_argument(
        "--capacity-memory-mib",
        type=int,
        default=int(os.environ.get("CDA_HOST_MEMORY_MIB", "2048")),
    )
    parser.add_argument("--image", default=os.environ.get("EDA_DOCKER_IMAGE", ""))
    parser.add_argument("--unified-workspace", nargs=3, metavar=("TENANT", "PROJECT", "WORKSPACE"),
                        help="使用独立统一 Worker；必须指定已准备的工作区")
    parser.add_argument("--poll-s", type=float, default=5.0)
    parser.add_argument("--once", action="store_true", help="领取并执行至多一个作业后退出")
    args = parser.parse_args(argv)
    if (
        not 1 <= args.capacity_cpus <= 8
        or not 512 <= args.capacity_memory_mib <= 24 * 1024 + 512
        or not 0 < args.poll_s <= 60
    ):
        raise ConfigurationError("Worker 容量或轮询参数超出范围")
    configure_logging(json_output=True)
    options = dict(worker_id=args.worker_id, host_id=args.host_id, capacity_cpus=args.capacity_cpus,
                   capacity_memory_mib=args.capacity_memory_mib, image=args.image, runtime=args.runtime)
    worker = (build_worker(**options) if args.unified_workspace is None
              else build_unified_worker(workspace=tuple(args.unified_workspace), **options))
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda _signal, _frame: stop.set())
    try:
        if args.once:
            worker.start()
            job = worker.run_once()
            print("无可领取作业" if job is None else f"{job.job_id}: {job.outcome}")
        else:
            worker.serve_forever(poll_s=args.poll_s, stop=stop)
    finally:
        worker.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
