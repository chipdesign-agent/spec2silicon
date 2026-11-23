"""独立企业 Worker 装配根：租约循环 + HostSandboxController + 受管执行器。"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import threading
from pathlib import Path

from app.api.v3.config import EnterpriseSettings
from app.errors import ConfigurationError, IsolationUnavailableError
from app.events.store import EventStore
from app.observability.logging import bind_run_id, configure_logging
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root
from app.sandbox.controller import HostSandboxController
from app.sandbox.executor import ManagedDockerExecutor
from app.sandbox.storage import ExecutionStore, MetricsStore, SimulationResultStore
from app.scheduling.commands import JobCommandPolicy
from app.scheduling.models import ClaimResult
from app.scheduling.worker import ExecutionResult, WorkerLoop
from app.tools.eda.job_verdict import EnterpriseSimulationVerdict


class PreparedJobExecutor:
    """从批准命令派生独占 scratch；不挂载凭据、宿主 socket 或其他作业目录。"""

    def __init__(self, managed: ManagedDockerExecutor, policy: JobCommandPolicy) -> None:
        self.managed = managed
        self.policy = policy

    def prepare(self, claim: ClaimResult, workspace: RunWorkspace) -> ClaimResult:
        request = claim.job.request
        approved = self.policy.approved_payload(
            str(request.get("command", "")),
            stage=str(request.get("stage", "run")),
            params=request.get("params", {}),
        )
        if request != approved:
            raise ConfigurationError("批准负载与当前命令登记不一致，拒绝执行")
        root = repository_root()
        mounts = [
            {"host_path": str(root / name), "container_path": f"/src/{name}", "read_only": True}
            for name in ("app", "examples")
        ]
        mounts.append(
            {
                "host_path": str(workspace.path),
                "container_path": "/src/scratch",
                "read_only": False,
            }
        )
        prepared = dict(approved, workdir="/src", mounts=mounts, evidence_root=str(workspace.path))
        return claim.model_copy(update={"job": claim.job.model_copy(update={"request": prepared})})

    def __call__(self, claim: ClaimResult) -> ExecutionResult:
        workspace = RunWorkspace.create("batch", parent_run_id=claim.job.job_id)
        with workspace.active(), bind_run_id(claim.job.job_id):
            return self.managed(self.prepare(claim, workspace))


def build_worker(
    *,
    worker_id: str,
    host_id: str,
    capacity_cpus: int,
    capacity_memory_mib: int,
    image: str,
    settings: EnterpriseSettings | None = None,
) -> WorkerLoop:
    """先真实探测 Docker/镜像/存储，再登记 Worker；缺失不降级，不拉取外网镜像。"""
    if not image:
        raise ConfigurationError("必须用 EDA_DOCKER_IMAGE 批准本地镜像")
    configured = settings or EnterpriseSettings.from_env()
    platform = PlatformSettings.from_env()
    if platform is None:
        raise ConfigurationError("未配置平台数据库")
    executor = ProcessExecutor(default_cwd=repository_root())
    controller = HostSandboxController(
        executor,
        required_digest=os.environ.get("EDA_DOCKER_DIGEST") or None,
    )
    probe = executor.run("docker.info")
    if probe.exit_code != 0 or "Server Version" not in probe.stdout:
        raise IsolationUnavailableError("Docker daemon 不可用，Worker 不提供 none 降级")
    resolved = controller.resolve_image(image, pull=False)
    # 同一进程内标签重指向也不能切换镜像。
    controller = HostSandboxController(executor, required_digest=resolved.image_id)
    policy = JobCommandPolicy.from_env()
    if not policy.names():
        raise ConfigurationError("CDA_JOB_COMMANDS 未登记任何命令")
    database = PlatformDatabase(platform)
    database.ensure_schema()
    artifacts = configured.storage.build_store(configured.artifacts_root)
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
        cleanup=False,
        allow_image_pull=False,
    )
    return WorkerLoop(
        database,
        worker_id=worker_id,
        host_id=host_id,
        capacity_cpus=capacity_cpus,
        capacity_memory_mib=capacity_memory_mib,
        executor=PreparedJobExecutor(managed, policy),
    )


def main(argv: list[str] | None = None) -> int:
    env_path = env_file_path(repository_root() / ENV_FILE_NAME)
    if env_path is not None:
        load_env_file(env_path)
    parser = argparse.ArgumentParser(description="启动 ChipDesign 企业 Worker（仅 Docker）")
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
    parser.add_argument("--poll-s", type=float, default=5.0)
    parser.add_argument("--once", action="store_true", help="领取并执行至多一个作业后退出")
    args = parser.parse_args(argv)
    if (
        not 1 <= args.capacity_cpus <= 8
        or not 512 <= args.capacity_memory_mib <= 16384
        or not 0 < args.poll_s <= 60
    ):
        raise ConfigurationError("Worker 容量或轮询参数超出范围")
    configure_logging(json_output=True)
    worker = build_worker(
        worker_id=args.worker_id,
        host_id=args.host_id,
        capacity_cpus=args.capacity_cpus,
        capacity_memory_mib=args.capacity_memory_mib,
        image=args.image,
    )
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
