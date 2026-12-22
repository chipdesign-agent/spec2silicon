"""独立统一执行实例（隔离演练）：一次性 MySQL + MinIO + v3 API + 统一 Worker。

为什么需要独立实例：``require_unified_scratch_configuration`` 走 ``restore=True``
分支，要求**平台库本身**叫 ``cda_unified_scratch_<12hex>``、桶叫
``cda-unified-scratch-<同 12 位>``。``CDA_MYSQL_PROFILE`` 同时决定平台库、Artifact
索引表与桶，所以统一执行链无法叠加在实时 ``cda_test`` / ``cda_main`` 上；本脚本
按仓库既有做法另起一次性容器，实时存储一个字节都不碰。

与 ``verify_v2_retirement_phase0_runtime.py`` 的区别：那个跑完即拆、只出证据；
本脚本常驻，供浏览器走完整流程（设计 → 画布 → 生成候选 → 提交 Run → 结果）。

用法（WSL）::

    /home/aw/.venvs/cda/bin/python scratch/tools/serve_unified_isolated.py --port 8101

退出（Ctrl-C）只停并删除自己那两个基础设施容器；不用全局 prune。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MYSQL_IMAGE = "mysql:8.4"
MINIO_IMAGE = "bitnamilegacy/minio:latest"
SCRATCH_IMAGE_TAG = "cda-eda:unified-scratch-yaml603"
FROZEN_IMAGE_TAG = "cda-eda:unified-frozen-fifo-v6"
#: 基础设施容器（MySQL/MinIO）**绝不能**打 ``cda.managed`` 标签：
#: :meth:`app.sandbox.controller.HostSandboxController.list_managed` 正是按该标签统计
#: 受管 EDA 沙箱数量，而 ``_ensure_capacity`` 在 ``CDA_SANDBOX_MAX_CONTAINERS``（默认 3）
#: 打满时直接抛 ConflictError 拒绝创建。实测 P15 起栈时两个 infra 容器加一个孤儿就占满
#: 名额，Run 停在 RUNNING、阶段永不发布（``platform_unified_tool_executions`` 为 0 行）。
#: 隔离栈的可回收性不受影响：``app/sandbox/reclaim.py`` 的 ``OWNED_NAME_PREFIXES``
#: 已含 ``cda-uni-``，孤儿仍会被 scripts/reclaim_containers.py 认出。
MANAGED_LABEL_ARGS = ("--label", "cda.infra=1", "--label", "cda.stack=unified-isolated")


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _isolated_cursor_key(state_dir: Path, env: dict[str, str]) -> None:
    """Provision a stable signing key only for this local, isolated development stack."""
    if env.get("CDA_IDE_CURSOR_KEY"):
        return
    path = state_dir / "ide-cursor.key"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        fd = None
    if fd is not None:
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(secrets.token_hex(32))
    env["CDA_IDE_CURSOR_KEY"] = path.read_text(encoding="ascii").strip()


def _docker(*argv: str, env: dict[str, str] | None = None, timeout: float = 120.0) -> str:
    """docker CLI 一律参数数组（红线 5：禁止 shell=True）。"""
    completed = subprocess.run(
        ["docker", *argv],
        cwd="/",
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"docker {argv[0]} 失败（退出码 {completed.returncode}）：{completed.stderr.strip()}"
        )
    return completed.stdout.strip()


def _stop_and_remove(name: str) -> None:
    for argv in (("stop", name), ("rm", "-f", "-v", name)):
        try:
            _docker(*argv, timeout=90.0)
        except (RuntimeError, subprocess.TimeoutExpired):
            continue


def _free_port() -> int:
    """挑一个可被 docker 映射的宿主端口。

    不能用 ``bind(0)`` 拿到的临时端口：WSL2 的 ephemeral 区间会落进 Windows 的
    动态/保留端口段（49152–65535），Docker Desktop 的 localhost 转发已在 Hyper-V
    侧占走同名端口，`docker run -p` 会以退出码 125 报
    ``ports are not available: exposing port TCP 127.0.0.1:<p>``。
    实测 P15 起栈时 49265 就是这样失败的，因此固定在低位区间挑选并校验未被监听。
    """
    import random

    listening = set()
    try:
        out = subprocess.run(  # noqa: S603, PLW1510
            ["ss", "-ltn", "--numeric"], capture_output=True, text=True, check=False
        ).stdout
        for line in out.splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 4 and ":" in fields[3]:
                tail = fields[3].rsplit(":", 1)[-1]
                if tail.isdigit():
                    listening.add(int(tail))
    except OSError:
        pass

    for _ in range(400):
        port = random.randint(21000, 45000)  # noqa: S311 - 仅为避让，不作密码用途
        if port in listening:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise RuntimeError("低位区间内找不到可映射的空闲端口")


def _published_port(name: str, private: str) -> int:
    """复用容器时端口以实际映射为准：重新挑一个空闲端口会连不到任何东西。"""
    for line in _docker("port", name, private).splitlines():
        host_port = line.rsplit(":", 1)[-1].strip()
        if host_port.isdigit():
            return int(host_port)
    raise RuntimeError(f"{name} 没有 {private} 的宿主端口映射")


def _container_env(name: str, key: str) -> str:
    """读回容器创建时的凭据；复用路径下口令还是首次那一份，另生成会连不上。"""
    out = _docker("inspect", "--type", "container", "--format",
                  "{{range .Config.Env}}{{println .}}{{end}}", name)
    for line in out.splitlines():
        head, _, value = line.partition("=")
        if head == key:
            return value
    raise RuntimeError(f"{name} 的容器环境里没有 {key}")


def _wait_mysql(cfg: dict[str, object], timeout: float = 240.0) -> None:
    import pymysql

    deadline = time.monotonic() + timeout
    last: BaseException | None = None
    while time.monotonic() < deadline:
        try:
            with pymysql.connect(**cfg, connect_timeout=2, read_timeout=3, write_timeout=3):
                return
        except Exception as exc:  # noqa: BLE001 - 启动窗口内只关心"还没好"
            last = exc
        time.sleep(1.0)
    raise TimeoutError("隔离 MySQL 未在限定时间内就绪") from last


def _wait_minio(endpoint: str, timeout: float = 180.0) -> None:
    import httpx

    deadline = time.monotonic() + timeout
    last: BaseException | None = None
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"http://{endpoint}/minio/health/live", timeout=3).status_code == 200:
                return
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(1.0)
    raise TimeoutError("隔离 MinIO 未在限定时间内就绪") from last


def _use_existing_local_dev_credentials(env: dict[str, str]) -> Path:
    """复用用户指定的本地开发者账号；不读取明文、不输出密码或哈希。"""
    from app.runtime.env import load_env_file
    from app.security.local_account import (
        DEFAULT_LOCAL_DEV_ENV_FILE,
        PASSWORD_HASH_ENV,
        USERNAME_ENV,
    )

    path = DEFAULT_LOCAL_DEV_ENV_FILE
    if not path.is_file():
        raise RuntimeError(f"缺少本地开发者凭据文件：{path}")
    load_env_file(path, env=env, override=True)
    username = env.get(USERNAME_ENV, "").strip()
    if username != "xtp111" or not env.get(PASSWORD_HASH_ENV, "").strip():
        raise RuntimeError("本地开发者凭据必须是已配置的 xtp111 账号")
    _say("本地开发者账号: xtp111（复用仓库外凭据；不输出密码或哈希）")
    return path


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="启动独立统一执行实例（隔离 scratch）")
    parser.add_argument("--host", default="127.0.0.1", help="只允许回环地址")
    parser.add_argument("--port", type=int, default=8101, help="v3 API 监听端口")
    parser.add_argument(
        "--suffix",
        default=None,
        help="复用已有隔离环境时给出 12 位编号；默认随机新建",
    )
    parser.add_argument(
        "--keep-containers",
        action="store_true",
        help="退出时不停止基础设施容器（下次用同一 --suffix 复用）",
    )
    parser.add_argument("--cpus", type=int, default=2)
    parser.add_argument("--memory-mib", type=int, default=3072)
    parser.add_argument(
        "--driver",
        default=None,
        help="栈就绪后在进程内调用的驱动（module:func）；跑完即收口退出，不常驻",
    )
    parser.add_argument(
        "--keep-live",
        action="store_true",
        help="与 --driver 连用：驱动跑完后不自动收口，栈常驻到 Ctrl-C（供浏览器走审批/子 Run）",
    )
    return parser.parse_args(argv)


def _invoke_driver(spec: str, ctx: dict) -> int:
    """按 ``module:callable`` 动态加载驱动并在进程内执行；返回其退出码。"""
    import importlib

    module_name, _, func_name = spec.partition(":")
    if not module_name or not func_name:
        raise SystemExit("--driver 必须形如 module:callable")
    module = importlib.import_module(module_name)
    entry = getattr(module, func_name)
    return int(entry(ctx))


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.host not in {"127.0.0.1", "::1", "localhost"}:
        raise SystemExit("local_token 模式只允许绑定回环地址")
    if args.suffix is not None and len(args.suffix) != 12:
        raise SystemExit("--suffix 必须是 12 位小写十六进制")

    from app.api.v3.app import create_v3_app
    from app.api.v3.config import EnterpriseSettings
    from app.api.v3.serve import announce_local_bootstrap
    from app.observability.logging import configure_logging
    from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings
    from app.persistence.db_profiles import DatabaseProfile
    from app.persistence.platform_db import PlatformDatabase, PlatformSettings
    from app.persistence.unified_backfill import prepare_unified_inventory
    from app.persistence.unified_backup import backup
    from app.runtime.env import load_env_file
    from app.runtime.process import ProcessExecutor
    from app.sandbox.controller import HostSandboxController
    from app.scheduling.quota import QuotaStore
    from app.scheduling.serve import build_unified_worker
    from app.storage.artifact_store import ArtifactStore
    from app.storage.factory import MINIO_MYSQL
    from app.storage.minio_backend import MinioArtifactBackend, MinioSettings

    configure_logging()
    suffix = args.suffix or uuid4().hex[:12]
    schema = f"cda_unified_scratch_{suffix}"
    bucket = f"cda-unified-scratch-{suffix}"
    mysql_name = f"cda-uni-mysql-{suffix}"
    minio_name = f"cda-uni-minio-{suffix}"
    state_dir = ROOT / "scratch" / f"unified-live-{suffix}"
    artifacts_root = state_dir / "artifacts"
    password = secrets.token_urlsafe(30)
    minio_user = f"scratch-{suffix}"
    minio_secret = secrets.token_urlsafe(30)
    profile = DatabaseProfile.SCRATCH

    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    artifacts_root.mkdir(mode=0o700, exist_ok=True)

    # 仓库 .env 提供 MinIO/EDA 等公共项；隔离目标随后逐项覆盖，绝不复用实时库。
    env = dict(os.environ)
    load_env_file(ROOT / ".env", env=env)
    _isolated_cursor_key(state_dir, env)
    env["CDA_MYSQL_PROFILE"] = "scratch"
    env["CDA_STORAGE_BACKEND"] = MINIO_MYSQL
    env["CDA_PLATFORM_LEGACY_API"] = "0"
    env["CDA_AUTH_MODE"] = "local_token"
    env["CHIPDESIGN_ARTIFACTS_DIR"] = str(artifacts_root)
    env["CDA_JOB_LOG_ROOT"] = str(state_dir / "logs")
    env["EDA_DOCKER_DIGEST"] = ""
    env["CDA_MINIO_SECURE"] = "0"
    _use_existing_local_dev_credentials(env)

    sql_port = _free_port()
    minio_port = _free_port()

    existing = set(_docker("ps", "-a", "--format", "{{.Names}}").splitlines())
    started: list[str] = []
    if mysql_name in existing:
        _docker("start", mysql_name)
        sql_port = _published_port(mysql_name, "3306/tcp")
        password = _container_env(mysql_name, "MYSQL_ROOT_PASSWORD")
        _say(f"复用已存在的 MySQL 容器 {mysql_name}（宿主端口 {sql_port}，沿用创建时凭据）")
    else:
        _docker(
            "run", "--pull=never", "--detach", "--name", mysql_name,
            *MANAGED_LABEL_ARGS,
            "-p", f"127.0.0.1:{sql_port}:3306",
            "-e", "MYSQL_ROOT_PASSWORD", "-e", "MYSQL_ROOT_HOST=%",
            "-e", f"MYSQL_DATABASE={schema}",
            MYSQL_IMAGE,
            env={**env, "MYSQL_ROOT_PASSWORD": password},
        )
        started.append(mysql_name)
    if minio_name in existing:
        _docker("start", minio_name)
        minio_port = _published_port(minio_name, "9000/tcp")
        minio_user = _container_env(minio_name, "MINIO_ROOT_USER")
        minio_secret = _container_env(minio_name, "MINIO_ROOT_PASSWORD")
        _say(f"复用已存在的 MinIO 容器 {minio_name}（宿主端口 {minio_port}，沿用创建时凭据）")
    else:
        _docker(
            "run", "--pull=never", "--detach", "--name", minio_name,
            *MANAGED_LABEL_ARGS,
            "-p", f"127.0.0.1:{minio_port}:9000",
            "--entrypoint", "/opt/bitnami/minio/bin/minio",
            "-e", "MINIO_ROOT_USER", "-e", "MINIO_ROOT_PASSWORD",
            MINIO_IMAGE, "server", "/bitnami/minio/data", "--address", ":9000",
            env={**env, "MINIO_ROOT_USER": minio_user, "MINIO_ROOT_PASSWORD": minio_secret},
        )
        started.append(minio_name)

    # 连接参数必须在容器就绪分支之后再算：复用路径会改写端口与凭据。
    minio_endpoint = f"127.0.0.1:{minio_port}"
    cfg = dict(host="127.0.0.1", port=sql_port, user="root", password=password, database=schema)

    def cleanup() -> None:
        if args.keep_containers:
            _say("按要求保留基础设施容器；下次用同一 --suffix 复用")
            return
        for name in started:
            _stop_and_remove(name)
        if started:
            _say(f"已停止并删除基础设施容器：{', '.join(started)}")

    try:
        _wait_mysql(cfg)
        _wait_minio(minio_endpoint)

        db = PlatformDatabase(PlatformSettings(**cfg, profile=profile))
        index = MySQLArtifactIndex(MySQLSettings(**cfg, table="artifacts", profile=profile))
        remote = MinioArtifactBackend(MinioSettings(
            minio_endpoint, minio_user, minio_secret, bucket, profile=profile,
        ))
        base = db.apply_schema()
        index_base = index.apply_schema()
        remote.create_bucket()
        _say(f"隔离库 {schema} 基础 schema 就绪（本次新追加平台迁移 {len(base)} 项、"
             f"索引迁移 {len(index_base)} 项）；桶 {bucket} 可用")

        artifacts = ArtifactStore(artifacts_root / "cache", index=index, backend=remote)
        # 复用同一 suffix 时库里已带 unified_* 迁移标记：切换前备份与回填只做一次，
        # 再备一份会让 prepare_unified_inventory 因基线含新表而拒绝（且基线目录不允许重建）。
        checkpoint = artifacts_root / "baseline"
        if checkpoint.exists():
            unified = db.apply_unified_schema()
            _say(f"复用已准备过的隔离库：跳过切换前备份与回填；本次新追加统一 DDL {len(unified)} 项")
        else:
            # 回填要求一份"切换前"的备份检查点：必须在追加统一 DDL 之前备份，
            # 否则 prepare_unified_inventory 会因为 manifest 里带 unified_* 迁移标记而拒绝。
            baseline = backup(db, index, remote, checkpoint)
            unified = db.apply_unified_schema()
            # RevisionLedgerStore 构造时要求账本已完成验证回填，否则拒绝装配。
            # 全新隔离库没有任何历史 Artifact：回填只写标记与空清单，原表全部保留。
            prepare_unified_inventory(
                db, index, remote, checkpoint, baseline.manifest_sha256,
                artifacts=artifacts,
            )
            _say(f"统一 DDL 追加 {len(unified)} 项；回填完成：对象 {baseline.object_count} 个，"
                 f"manifest {baseline.manifest_sha256}")

        controller = HostSandboxController(ProcessExecutor())
        simulation = env.get("CDA_LOCAL_SIMULATION_IMAGE_ID", SCRATCH_IMAGE_TAG)
        image = controller.resolve_image(simulation, pull=False).image_id
        if "CDA_LOCAL_SIMULATION_IMAGE_ID" in env and image != simulation:
            raise RuntimeError("Simulation Worker image did not resolve to the Compose image ID")
        frozen = controller.resolve_image(FROZEN_IMAGE_TAG, pull=False).image_id
        advanced = env.get("CDA_LOCAL_ADVANCED_IMAGE_ID", image)
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", advanced):
            raise RuntimeError("Advanced Worker image must be pinned to a local image ID")
        if controller.resolve_image(advanced, pull=False).image_id != advanced:
            raise RuntimeError("Advanced Worker image ID did not resolve to the approved image")

        # 覆盖隔离目标：这三组变量决定平台库、索引表与桶，必须在装配前生效。
        env.update({
            "CDA_MYSQL_SCRATCH_HOST": cfg["host"],
            "CDA_MYSQL_SCRATCH_PORT": str(sql_port),
            "CDA_MYSQL_SCRATCH_USER": cfg["user"],
            "CDA_MYSQL_SCRATCH_PASSWORD": password,
            "CDA_MYSQL_SCRATCH_DATABASE": schema,
            "CDA_MYSQL_TABLE": "artifacts",
            "CDA_MINIO_ENDPOINT": minio_endpoint,
            "CDA_MINIO_ACCESS_KEY": minio_user,
            "CDA_MINIO_SECRET_KEY": minio_secret,
            "CDA_MINIO_SCRATCH_BUCKET": bucket,
            "CDA_UNIFIED_SCRATCH_IMAGE_ID": image,
            "CDA_UNIFIED_SCRATCH_FROZEN_IMAGE_ID": frozen,
            "CDA_UNIFIED_SCRATCH_ADVANCED_IMAGE_ID": advanced,
        })
        os.environ.update(env)

        settings = EnterpriseSettings.from_env()
        assert settings.storage.remote and settings.storage.mysql is not None
        assert settings.unified_scratch_image_id == image

        # 先建应用：ensure_local_access 会幂等创建 local/default/dev 与角色绑定，
        # Worker 的 scope 解析依赖这一行存在。
        api = create_v3_app(settings=settings, database=db, artifacts=artifacts,
                            bind_host=args.host)

        host_id = f"unified-live-{suffix}"
        QuotaStore(db).register_host(
            host_id, capacity_cpus=args.cpus, capacity_memory_mib=args.memory_mib,
            # In this isolated runner these flags are the complete EDA budget. Do not
            # subtract the generic host reserve again, or an exact-fit Run stays queued.
            reserved_cpus=0, reserved_memory_mib=0,
        )
        scope = ("local", "default", "dev")

        def workspace_worker(workspace: tuple[str, str, str], worker_id: str):
            return build_unified_worker(
                workspace=workspace, worker_id=worker_id, host_id=host_id,
                capacity_cpus=args.cpus, capacity_memory_mib=args.memory_mib,
                image=image, settings=settings,
            )

        if not args.driver and env.get("CDA_DEV_SHARE_WORKSPACE_TOOLCHAIN") == "1":
            from app.scheduling.workspace_pool import WorkspaceWorkerPool

            worker = WorkspaceWorkerPool(db, tenant=scope[0], host_id=host_id, build_worker=workspace_worker)
        else:
            worker = workspace_worker(scope, f"worker-{suffix}")

        worker_errors: list[str] = []
        worker_errors_lock = threading.Lock()
        worker_error_path = state_dir / "worker-errors.log"
        stop = threading.Event()

        def run_worker() -> None:
            while not stop.is_set():
                try:
                    if worker.run_once() is None:
                        stop.wait(0.3)
                except BaseException:  # noqa: BLE001 - Worker 循环不得因单作业异常退出
                    detail = traceback.format_exc()
                    with worker_errors_lock:
                        worker_errors.append(detail)
                    try:
                        with worker_error_path.open("a", encoding="utf-8") as stream:
                            stream.write(detail)
                            stream.write("\n")
                    except OSError:
                        _say("Worker 异常无法写入诊断日志")
                    stop.wait(1.0)

        worker_thread = threading.Thread(target=run_worker, daemon=True, name="unified-worker")
        worker_thread.start()

        import uvicorn

        config = uvicorn.Config(
            api, host=args.host, port=args.port, log_level="info",
            ws="none", proxy_headers=False,
        )
        server = uvicorn.Server(config)

        def serve() -> None:
            try:
                server.run()
            except BaseException:  # noqa: BLE001
                worker_errors.append(traceback.format_exc())

        api_thread = threading.Thread(target=serve, daemon=True, name="unified-api")
        api_thread.start()

        deadline = time.monotonic() + 30
        while not server.started:
            if time.monotonic() > deadline or not api_thread.is_alive():
                raise RuntimeError("隔离 API 未开始监听")
            time.sleep(0.1)

        announce_local_bootstrap(api)
        state = {
            "suffix": suffix,
            "schema": schema,
            "bucket": bucket,
            "containers": {"mysql": mysql_name, "minio": minio_name},
            "mysql_port": sql_port,
            "minio_endpoint": minio_endpoint,
            "api": f"http://{args.host}:{args.port}",
            "scope": list(scope),
            "images": {"managed": image, "frozen": frozen},
            "host_id": host_id,
        }
        state_path = state_dir / "instance.json"
        state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        # 凭据不写进 state：库口令与 MinIO 密钥只活在本进程环境里。
        _say("")
        _say("=== 独立统一执行实例已就绪 ===")
        _say(f"  v3 API      : http://{args.host}:{args.port}/api/v3/health")
        _say(f"  隔离库      : {schema}（127.0.0.1:{sql_port}）")
        _say(f"  隔离桶      : {bucket}（{minio_endpoint}）")
        _say(f"  工作区      : /{'/'.join(scope)}")
        _say(f"  受管镜像    : {image}")
        _say(f"  状态文件    : {state_path}")
        _say("  前端同源入口（另开一个终端）：")
        _say(f"    CDA_V3_UPSTREAM=http://{args.host}:{args.port} \\")
        _say("      python scripts/serve_web.py --dist web/dist --host 127.0.0.1 --port 8100")
        _say("  说明：本实例不含 v2 控制台（/v2 已 410），Legacy 分组链接会返回 503。")
        _say("  Ctrl-C 退出：只停并删除上面两个基础设施容器，实时存储不受影响。")
        _say("")

        driver_rc: int | None = None
        if args.driver:
            _say(f"栈就绪，运行进程内驱动：{args.driver}")
            ctx = {
                "database": db, "artifacts": artifacts, "settings": settings,
                "image": image, "frozen": frozen, "scope": scope, "worker": worker,
                "host_id": host_id, "api": f"http://{args.host}:{args.port}",
                # 驱动若需在已监听的实例上挂回环测试夹具（如一次性会话票据），
                # 必须拿到 app 对象本身而不是只能重开一个进程。
                "app": api,
                "mysql_container": mysql_name, "minio_container": minio_name,
            }
            try:
                driver_rc = _invoke_driver(args.driver, ctx)
            except BaseException:  # noqa: BLE001 - 驱动异常也必须收口拆容器
                traceback.print_exc()
                driver_rc = 1
            _say(f"驱动退出码 = {driver_rc}")

        stopping = threading.Event()

        def handle_signal(signum: int, _frame: object) -> None:
            if not stopping.is_set():
                stopping.set()
                _say(f"收到信号 {signum}，开始收口…")

        signal.signal(signal.SIGINT, handle_signal)
        signal.signal(signal.SIGTERM, handle_signal)

        if args.driver and not args.keep_live:
            stopping.set()  # 一次性驱动：跑完立即收口，不常驻
        elif args.driver and args.keep_live:
            _say("驱动已跑完，--keep-live 生效：栈常驻，Ctrl-C 才收口（供浏览器走审批/子 Run）")

        while not stopping.is_set():
            if not api_thread.is_alive():
                raise RuntimeError("隔离 API 线程已退出")
            if worker_errors:
                _say("Worker 出现异常（继续运行，异常已记录到状态目录）：")
                with worker_errors_lock:
                    worker_errors.clear()
            stopping.wait(1.0)

        server.should_exit = True
        api_thread.join(15)
        stop.set()
        worker.stop()
        worker_thread.join(30)
        _say("隔离实例已停止")
        return 0 if driver_rc is None else driver_rc
    except BaseException:
        traceback.print_exc()
        return 1
    finally:
        cleanup()


if __name__ == "__main__":
    try:
        os.chdir("/")
        os.chdir(ROOT)
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130) from None
