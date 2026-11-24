"""FastAPI 应用（薄控制器）：HTTP 编解码、鉴权与错误映射。

刻意保持"薄"：所有业务状态在 :class:`~app.api.service.RunManager`，
所有 EDA 调用在 ``app/tools/eda``，本文件不碰仿真、不拼命令（AGENTS.md）。

安全约定：
* 默认只监听回环地址（``CHIPDESIGN_API_HOST`` 可改，见 ``scripts/serve_api.py``）；
* 设置 ``CHIPDESIGN_API_TOKEN`` 后除 ``/health`` 外全部要求 ``Bearer`` Token；
* 请求里的路径只能是**相对示例目录**的文件名，服务层再做越界校验；
* 不提供"取消/删除"接口：Python 线程无法安全中断仿真，宁可不给假能力。
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.agent.provenance import probe_llm_configuration
from app.api.schemas import HealthView, RunDetail, RunList, RunRequest, ToolView
from app.api.service import RunManager
from app.api.workers import build_runner
from app.errors import (
    ArtifactNotFoundError,
    ChipDesignError,
    ConfigurationError,
    ToolNotInstalledError,
    UnauthorizedError,
)
from app.models.enums import ToolStatus
from app.observability.logging import get_logger
from app.runtime.env import with_eda_on_path
from app.runtime.isolation import (
    DockerProbe,
    allow_unsafe_none,
    probe_docker,
    requested_isolation,
    resolve_sandbox,
    sandbox_mount_plan,
)
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.runtime.whitelist import CommandRegistry
from app.storage.factory import StorageSettings

logger = get_logger("api.app")

API_VERSION = "0.1.0"

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"
DEFAULT_ARTIFACTS_ROOT = REPO_ROOT / "artifacts"

TOKEN_ENV = "CHIPDESIGN_API_TOKEN"
EXAMPLE_DIR_ENV = "CHIPDESIGN_EXAMPLE_DIR"
ARTIFACTS_DIR_ENV = "CHIPDESIGN_ARTIFACTS_DIR"
WORKERS_ENV = "CHIPDESIGN_API_WORKERS"
MAX_PENDING_ENV = "CHIPDESIGN_API_MAX_PENDING"

DEFAULT_WORKERS = 1
DEFAULT_MAX_PENDING = 8
DEFAULT_PROBE_TTL_S = 30.0


@dataclass(frozen=True)
class ApiSettings:
    token: str = ""
    example_dir: Path = DEFAULT_EXAMPLE_DIR
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT
    workers: int = DEFAULT_WORKERS
    max_pending: int = DEFAULT_MAX_PENDING
    probe_ttl_s: float = DEFAULT_PROBE_TTL_S

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ApiSettings:
        source = os.environ if env is None else env

        def _int(key: str, default: int, low: int, high: int) -> int:
            raw = (source.get(key) or "").strip()
            if not raw:
                return default
            if not raw.isdigit() or not low <= int(raw) <= high:
                raise ConfigurationError(
                    f"{key} 必须是 {low}..{high} 的整数", env=key, value=raw
                )
            return int(raw)

        return cls(
            token=(source.get(TOKEN_ENV) or "").strip(),
            example_dir=Path(source.get(EXAMPLE_DIR_ENV) or DEFAULT_EXAMPLE_DIR),
            artifacts_root=Path(source.get(ARTIFACTS_DIR_ENV) or DEFAULT_ARTIFACTS_ROOT),
            workers=_int(WORKERS_ENV, DEFAULT_WORKERS, 1, 4),
            max_pending=_int(MAX_PENDING_ENV, DEFAULT_MAX_PENDING, 1, 64),
        )


def _first_line(text: str, limit: int = 160) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:limit]
    return ""


def _probe_executor() -> ProcessExecutor:
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    return ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=REPO_ROOT
    )


def _version_view(executor: ProcessExecutor, key: str) -> ToolView:
    """真实执行 ``<tool> --version``；缺失/失败如实返回状态，不猜版本。"""
    try:
        result = executor.run(key, timeout_s=15)
    except ToolNotInstalledError as exc:
        return ToolView(status=ToolStatus.NOT_INSTALLED.value, detail=exc.message)
    except ChipDesignError as exc:
        return ToolView(status=ToolStatus.ERROR.value, detail=exc.message)
    if result.exit_code != 0 or result.timed_out:
        detail = _first_line(result.combined_output) or f"exit={result.exit_code}"
        return ToolView(status=ToolStatus.ERROR.value, detail=detail)
    line = _first_line(result.combined_output)
    tokens = line.split()
    version = tokens[1] if len(tokens) > 1 else (tokens[0] if tokens else "")
    return ToolView(status=ToolStatus.OK.value, detail=line, version=version)


class _ProbeCache:
    """``/health`` 的工具探测缓存：避免每次探活都起一堆子进程。"""

    def __init__(self, ttl_s: float) -> None:
        self._ttl = ttl_s
        self._lock = threading.Lock()
        self._tools: dict[str, tuple[float, ToolView]] = {}
        self._docker: tuple[float, DockerProbe] | None = None

    def tool(self, key: str, factory: Callable[[], ToolView]) -> ToolView:
        now = time.monotonic()
        with self._lock:
            hit = self._tools.get(key)
            if hit is not None and now - hit[0] < self._ttl:
                return hit[1]
        view = factory()
        with self._lock:
            self._tools[key] = (now, view)
        return view

    def docker(self, factory: Callable[[], DockerProbe]) -> DockerProbe:
        now = time.monotonic()
        with self._lock:
            if self._docker is not None and now - self._docker[0] < self._ttl:
                return self._docker[1]
        probe = factory()
        with self._lock:
            self._docker = (now, probe)
        return probe


def create_app(
    *,
    manager: RunManager | None = None,
    settings: ApiSettings | None = None,
) -> FastAPI:
    """构造应用。``manager`` 可注入（测试用假 runner，不起真实仿真）。"""
    cfg = settings or ApiSettings.from_env()
    if manager is None:
        # runner 与 manager 必须共用同一个 store 实例（同一把写锁）
        # 存储分层与 v2 同源：CDA_STORAGE_BACKEND=minio+mysql 时元信息进 MySQL、字节进 MinIO。
        shared_store = StorageSettings.from_env().build_store(cfg.artifacts_root)
        mgr = RunManager(
            runner=build_runner(
                store=shared_store, example_dir=cfg.example_dir, repo_root=REPO_ROOT
            ),
            store=shared_store,
            example_dir=cfg.example_dir,
            workers=cfg.workers,
            max_pending=cfg.max_pending,
        )
    else:
        mgr = manager
    # 下载必须与 RunManager 用同一个存储（注入 manager 时尤其重要）
    store = mgr.store
    cache = _ProbeCache(cfg.probe_ttl_s)

    @asynccontextmanager
    async def _lifespan(_: FastAPI):
        yield
        mgr.close()

    app = FastAPI(
        title="ChipDesign Agent API",
        version=API_VERSION,
        description="提交 RTL 设计与验证任务，查询状态并下载带 checksum 的工件。",
        lifespan=_lifespan,
    )
    app.state.manager = mgr
    app.state.store = store
    app.state.settings = cfg

    # ------------------------------------------------------------------ 鉴权

    def _auth(request: Request) -> None:
        if not cfg.token:
            return
        header = request.headers.get("authorization", "")
        scheme, _, value = header.partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(
            value.strip(), cfg.token
        ):
            raise UnauthorizedError("缺少或错误的 Bearer Token")

    protected = [Depends(_auth)]

    # ------------------------------------------------------------------ 健康检查

    @app.get("/health", response_model=HealthView)
    def health() -> HealthView:
        executor = _probe_executor()
        tools = {
            "verilator": cache.tool(
                "verilator", lambda: _version_view(executor, "verilator.version")
            ),
            "make": cache.tool("make", lambda: _version_view(executor, "make.version")),
        }
        docker = cache.docker(lambda: probe_docker(executor))
        tools["docker"] = ToolView(
            status=docker.status.value,
            detail=docker.detail,
            version=docker.client_version,
        )
        plan = resolve_sandbox(
            executor,
            requested=requested_isolation(),
            env=os.environ,
            probe=docker,
            require=False,
        )
        if plan.sandboxed:
            # /health 必须呈现**真实**挂载布局（与运行时的 plan 同源）
            plan = sandbox_mount_plan(plan, repo_root=REPO_ROOT, example_dir=cfg.example_dir)
        elif allow_unsafe_none(os.environ):
            # 开关打开 = 配置层面允许不可信输入无隔离运行，必须让外部看得见
            plan = plan.mark_unsafe()
        llm_probe = probe_llm_configuration(os.environ)
        return HealthView(
            version=API_VERSION,
            isolation=plan.describe(),
            tools=tools,
            auth="token" if cfg.token else "none",
            llm={
                "mode": None if llm_probe.mode is None else llm_probe.mode.value,
                "config_status": llm_probe.status.value,
                "detail": llm_probe.detail,
            },
            runs=mgr.stats(),
        )

    # ------------------------------------------------------------------ 运行

    @app.post("/runs", response_model=RunDetail, status_code=202, dependencies=protected)
    def create_run(payload: RunRequest) -> RunDetail:
        # 提交前先做 fail-closed 判定：API 提交与 LLM 生成的补丁都不可信，拿不到
        # Docker 隔离就当场 503（ISOLATION_UNAVAILABLE，带 reason），而不是先收下
        # 再在 worker 里静默降级为 none。
        resolve_sandbox(
            _probe_executor(),
            requested=payload.isolation,
            env=os.environ,
            untrusted=True,
        )
        return mgr.submit(payload)

    @app.get("/runs", response_model=RunList, dependencies=protected)
    def list_runs(limit: int = Query(default=50, ge=1, le=200)) -> RunList:
        return mgr.list(limit=limit)

    @app.get("/runs/{run_id}", response_model=RunDetail, dependencies=protected)
    def get_run(run_id: str) -> RunDetail:
        return mgr.get(run_id)

    @app.get("/runs/{run_id}/report", dependencies=protected)
    def get_report(run_id: str) -> dict[str, Any]:
        detail = mgr.get(run_id)
        if detail.report is None:
            raise ArtifactNotFoundError(
                "该运行尚未产出 RunReport（未收口或规格阶段即中止）", run_id=run_id
            )
        return detail.report

    @app.get("/runs/{run_id}/artifacts", dependencies=protected)
    def list_artifacts(run_id: str) -> dict[str, Any]:
        items = [view.model_dump(mode="json") for view in mgr.artifacts(run_id)]
        return {"items": items, "total": len(items)}

    @app.get("/runs/{run_id}/artifacts/{name}", dependencies=protected)
    def download_artifact(
        run_id: str, name: str, version: int | None = Query(default=None, ge=1)
    ) -> Response:
        ref = mgr.artifact(run_id, name, version)
        data = store.read_bytes(ref)  # 读取时校验 checksum（红线：内容不得被篡改）
        return Response(
            content=data,
            media_type=ref.media_type,
            headers={
                "X-Artifact-Checksum": ref.checksum,
                "X-Artifact-Version": str(ref.version),
                "ETag": f'"{ref.checksum}"',
                "Content-Disposition": f'inline; filename="{ref.filename}"',
            },
        )

    # ------------------------------------------------------------------ 错误映射

    @app.exception_handler(ChipDesignError)
    async def _on_chipdesign_error(_: Request, exc: ChipDesignError) -> JSONResponse:
        # 内部语义保留在 to_dict()；HTTP 只输出脱敏后的公开投影。
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    @app.exception_handler(RequestValidationError)
    async def _on_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "loc": [str(part) for part in error.get("loc", ())],
                "msg": str(error.get("msg", "")),
                "type": str(error.get("type", "")),
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "code": "INVALID_REQUEST",
                "message": "请求体校验失败",
                "context": {"errors": details},
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def _on_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": "HTTP_ERROR", "message": str(exc.detail)},
        )

    return app


__all__ = ["API_VERSION", "ApiSettings", "create_app"]
