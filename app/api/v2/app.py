"""独立 v2 FastAPI 应用（``/v2`` 前缀）：薄控制器 + 错误映射。

* 不改旧 ``app.api.app`` 的 ``/runs`` 字段与执行语义；两套应用用不同 state 库；
* 请求里的 RTL 只接受受控三态（inline / registered / generate），不接受宿主路径；
  请求体没有 ``trusted`` / ``isolation``：API 提交恒为不可信输入，服务端决定隔离；
* 提交前 fail-closed 预检，worker 内再确认一次；单 worker 有界队列；
* 启动时把遗留活动记录标 ``INTERRUPTED``（不推断成功、不自动重跑）；
* 关闭只停线程池，不终止 EDA 子进程。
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

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v2.runner import build_v2_runner, preflight_isolation
from app.api.v2.schemas import (
    DesignListV2,
    DesignViewV2,
    HealthViewV2,
    RegressionBaselineRequestV2,
    RegressionBaselineViewV2,
    RegressionCompareRequestV2,
    RegressionCompareViewV2,
    RunDetailV2,
    RunListV2,
    V2RunRequest,
)
from app.api.v2.service import V2RunManager
from app.api.v2.store import V2RunStore
from app.errors import ChipDesignError, ConfigurationError, UnauthorizedError
from app.observability.logging import get_logger
from app.runtime.isolation import (
    DockerProbe,
    allow_unsafe_none,
    probe_docker,
    resolve_sandbox,
    sandbox_mount_plan,
)
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.registry import get_design_profile, supported_designs
from app.workflow.v2.sandbox import base_executor

logger = get_logger("api.v2.app")

API_V2_VERSION = "0.2.0"

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ARTIFACTS_ROOT = REPO_ROOT / "artifacts"
DEFAULT_STATE_DB = REPO_ROOT / "runs" / "v2" / "api.sqlite3"

TOKEN_ENV = "CHIPDESIGN_API_TOKEN"
ARTIFACTS_DIR_ENV = "CHIPDESIGN_ARTIFACTS_DIR"
STATE_DB_ENV = "CHIPDESIGN_V2_STATE_DB"
MAX_PENDING_ENV = "CHIPDESIGN_V2_MAX_PENDING"

DEFAULT_MAX_PENDING = 8
DEFAULT_PROBE_TTL_S = 30.0


@dataclass(frozen=True)
class ApiV2Settings:
    token: str = ""
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT
    state_db: Path = DEFAULT_STATE_DB
    max_pending: int = DEFAULT_MAX_PENDING
    probe_ttl_s: float = DEFAULT_PROBE_TTL_S

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ApiV2Settings:
        source = os.environ if env is None else env
        raw = (source.get(MAX_PENDING_ENV) or "").strip()
        if not raw:
            max_pending = DEFAULT_MAX_PENDING
        elif not raw.isdigit() or not 1 <= int(raw) <= 64:
            raise ConfigurationError(
                f"{MAX_PENDING_ENV} 必须是 1..64 的整数", env=MAX_PENDING_ENV, value=raw
            )
        else:
            max_pending = int(raw)
        return cls(
            token=(source.get(TOKEN_ENV) or "").strip(),
            artifacts_root=Path(source.get(ARTIFACTS_DIR_ENV) or DEFAULT_ARTIFACTS_ROOT),
            state_db=Path(source.get(STATE_DB_ENV) or DEFAULT_STATE_DB),
            max_pending=max_pending,
        )


class _ProbeCache:
    """``/v2/health`` 的 docker 探测缓存：避免每次探活都起子进程。"""

    def __init__(self, ttl_s: float) -> None:
        self._ttl = ttl_s
        self._lock = threading.Lock()
        self._docker: tuple[float, DockerProbe] | None = None

    def docker(self, factory: Callable[[], DockerProbe]) -> DockerProbe:
        now = time.monotonic()
        with self._lock:
            if self._docker is not None and now - self._docker[0] < self._ttl:
                return self._docker[1]
        probe = factory()
        with self._lock:
            self._docker = (now, probe)
        return probe


def create_v2_app(
    *,
    manager: V2RunManager | None = None,
    settings: ApiV2Settings | None = None,
) -> FastAPI:
    """构造 v2 应用；``manager`` 可注入（测试用假 runner，不起真实仿真）。"""
    cfg = settings or ApiV2Settings.from_env()
    if manager is None:
        artifacts = ArtifactStore(cfg.artifacts_root)
        records = V2RunStore(cfg.state_db)
        interrupted = records.mark_interrupted(
            "服务重启：该运行被中断，状态未知；未重跑，也未推断成功"
        )
        if interrupted:
            logger.warning("v2 runs marked interrupted", extra={"count": interrupted})
        mgr = V2RunManager(
            runner=build_v2_runner(store=artifacts, repo_root=REPO_ROOT),
            artifacts=artifacts,
            records=records,
            repo_root=REPO_ROOT,
            max_pending=cfg.max_pending,
        )
    else:
        mgr = manager
    cache = _ProbeCache(cfg.probe_ttl_s)

    @asynccontextmanager
    async def _lifespan(_: FastAPI):
        yield
        mgr.close()

    app = FastAPI(
        title="ChipDesign Agent v2 API",
        version=API_V2_VERSION,
        description="v2：六设计注册表 + 受控 RTL 输入 + 隔离执行 + 回归/导出。",
        lifespan=_lifespan,
    )
    app.state.manager = mgr
    app.state.artifacts = mgr.artifacts
    app.state.records = mgr.records
    app.state.settings = cfg

    # ------------------------------------------------------------------ 鉴权

    def _auth(request: Request) -> None:
        if not cfg.token:
            return
        header = request.headers.get("authorization", "")
        scheme, _, value = header.partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(value.strip(), cfg.token):
            raise UnauthorizedError("缺少或错误的 Bearer Token")

    protected = [Depends(_auth)]

    # ------------------------------------------------------------------ 健康检查

    @app.get("/v2/health", response_model=HealthViewV2)
    def health() -> HealthViewV2:
        executor = base_executor(root=REPO_ROOT)
        docker = cache.docker(lambda: probe_docker(executor))
        plan = resolve_sandbox(
            executor, env=os.environ, probe=docker, require=False
        )
        if plan.sandboxed:
            # 用 fifo 示例展示真实挂载布局；每个设计运行期各自派生
            plan = sandbox_mount_plan(
                plan, repo_root=REPO_ROOT, example_dir=REPO_ROOT / "examples" / "fifo"
            )
        elif allow_unsafe_none(os.environ):
            plan = plan.mark_unsafe()
        return HealthViewV2(
            version=API_V2_VERSION,
            auth="token" if cfg.token else "none",
            isolation=plan.describe(),
            designs=list(supported_designs()),
            runs=mgr.stats(),
            state={
                "schema_version": mgr.records.schema_version,
                "path": str(mgr.records.path),
            },
        )

    # ------------------------------------------------------------------ 设计

    @app.get("/v2/designs", response_model=DesignListV2, dependencies=protected)
    def list_designs() -> DesignListV2:
        items = [
            DesignViewV2.from_profile(get_design_profile(design, root=REPO_ROOT))
            for design in supported_designs()
        ]
        return DesignListV2(items=items, total=len(items))

    # ------------------------------------------------------------------ 运行

    @app.post("/v2/runs", response_model=RunDetailV2, status_code=202, dependencies=protected)
    def create_run(payload: V2RunRequest) -> RunDetailV2:
        # 提交前 fail-closed：API 输入不可信，拿不到 Docker 隔离就当场 503
        preflight_isolation(root=REPO_ROOT, env=os.environ)
        return mgr.submit(payload)

    @app.get("/v2/runs", response_model=RunListV2, dependencies=protected)
    def list_runs(limit: int = Query(default=50, ge=1, le=200)) -> RunListV2:
        return mgr.list(limit=limit)

    @app.get("/v2/runs/{run_id}", response_model=RunDetailV2, dependencies=protected)
    def get_run(run_id: str) -> RunDetailV2:
        return mgr.get(run_id)

    @app.get("/v2/runs/{run_id}/report", dependencies=protected)
    def get_report(run_id: str) -> dict:
        return mgr.report(run_id)

    @app.get("/v2/runs/{run_id}/artifacts", dependencies=protected)
    def list_artifacts(run_id: str) -> dict:
        items = [view.model_dump(mode="json") for view in mgr.artifacts_of(run_id)]
        return {"items": items, "total": len(items)}

    @app.get("/v2/runs/{run_id}/artifacts/{name}", dependencies=protected)
    def download_artifact(
        run_id: str, name: str, version: int | None = Query(default=None, ge=1)
    ) -> Response:
        ref = mgr.artifact(run_id, name, version)
        data = mgr.artifacts.read_bytes(ref)  # 读取时校验 checksum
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

    @app.get("/v2/runs/{run_id}/export", dependencies=protected)
    def export_run(run_id: str) -> Response:
        result = mgr.export(run_id)
        data = mgr.artifacts.read_bytes(result.ref)
        return Response(
            content=data,
            media_type="application/zip",
            headers={
                "X-Artifact-Checksum": result.ref.checksum,
                "X-Artifact-Version": str(result.ref.version),
                "X-Export-Package": result.package,
                "ETag": f'"{result.ref.checksum}"',
                "Content-Disposition": f'attachment; filename="{result.ref.filename}"',
            },
        )

    # ------------------------------------------------------------------ 回归

    @app.post(
        "/v2/regression/compare",
        response_model=RegressionCompareViewV2,
        dependencies=protected,
    )
    def compare_regression(payload: RegressionCompareRequestV2) -> RegressionCompareViewV2:
        return mgr.compare(payload.report, payload.baseline)

    @app.post(
        "/v2/regression/baseline",
        response_model=RegressionBaselineViewV2,
        dependencies=protected,
    )
    def promote_baseline(payload: RegressionBaselineRequestV2) -> RegressionBaselineViewV2:
        return mgr.promote_baseline(payload.report)

    # ------------------------------------------------------------------ 错误映射

    @app.exception_handler(ChipDesignError)
    async def _on_chipdesign_error(_: Request, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.to_dict())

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


__all__ = ["API_V2_VERSION", "ApiV2Settings", "create_v2_app"]
