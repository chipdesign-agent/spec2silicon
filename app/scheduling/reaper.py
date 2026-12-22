"""独立回收进程：默认只预览一次；按宿主或集群分别部署。"""
from __future__ import annotations

import argparse
import json
import os
import signal
import threading
from pathlib import Path

from app.api.v3.config import EnterpriseSettings
from app.errors import ConfigurationError
from app.k8s.cluster_client import ClusterClient
from app.k8s.job_controller import K8sJobController
from app.k8s.runtime_adapter import K8sRuntimeAdapter
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import repository_root
from app.sandbox.controller import HostSandboxController
from app.sandbox.runtime_adapter import DockerRuntimeAdapter, RuntimeAdapter
from app.sandbox.runtime_gc import ExecutionGate, RuntimeGC


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--runtime', required=True, choices=('docker', 'kubernetes'))
    parser.add_argument('--host-id', required=True, help='与资源租约一致的宿主或集群标识')
    parser.add_argument('--interval', type=int, help='循环间隔秒数（15–3600）')
    parser.add_argument('--apply', action='store_true', help='执行已复核的回收操作')
    args = parser.parse_args(argv)
    if args.interval is not None and not 15 <= args.interval <= 3600:
        parser.error('扫描周期必须为 15–3600 秒')
    env = env_file_path(repository_root() / ENV_FILE_NAME)
    if env is not None:
        load_env_file(env)
    try:
        runtime: RuntimeAdapter
        if args.runtime == 'kubernetes':
            runtime = K8sRuntimeAdapter(K8sJobController(ClusterClient()))
        else:
            runtime = DockerRuntimeAdapter(HostSandboxController(ProcessExecutor(default_cwd=repository_root())))
        settings = PlatformSettings.from_env()
        if settings is None:
            raise ConfigurationError('缺少平台数据库配置')
        configured = EnterpriseSettings.from_env()
        root = os.environ.get('CDA_JOB_LOG_ROOT') or configured.artifacts_root / 'execution-logs'
        artifacts = configured.storage.build_store(configured.artifacts_root)
        gc = RuntimeGC(runtime, ExecutionGate(PlatformDatabase(settings), args.host_id, Path(root), artifacts=artifacts))
    except Exception as exc:
        print(json.dumps({'runtime': args.runtime, 'error': type(exc).__name__, 'status': 'UNSUPPORTED'}))
        return 2
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        try:
            results = gc.scan(apply=args.apply)
            failed = any(item['result'].startswith('unconfirmed:') for item in results)
            print(json.dumps({'runtime': args.runtime, 'apply': args.apply, 'items': results}), flush=True)
        except Exception as exc:
            failed = True
            print(json.dumps({'runtime': args.runtime, 'error': type(exc).__name__}), flush=True)
        if args.interval is None:
            return int(failed)
        stop.wait(args.interval)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
