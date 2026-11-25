"""独立 v2 FastAPI 应用（``/v2`` 前缀）：薄控制器 + 错误映射。

* 不改旧 ``app.api.app`` 的 ``/runs`` 字段与执行语义；v2 运行元数据只落 MySQL；
* 请求里的 RTL 只接受受控三态（inline / registered / generate），不接受宿主路径；
  请求体没有 ``trusted`` / ``isolation``：API 提交恒为不可信输入，服务端决定隔离；
* 提交前 fail-closed 预检，worker 内再确认一次；单 worker 有界队列；
* 启动时把遗留活动记录标 ``INTERRUPTED``（不推断成功、不自动重跑）；
* 关闭只停线程池，不终止 EDA 子进程；
* 跨域默认关闭：只有显式配置 ``CHIPDESIGN_V2_CORS_ORIGINS`` 才挂 CORS 中间件，
  不接受通配符，也不允许浏览器带上凭据。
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
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from app.api.v2.runner import build_v2_runner, preflight_isolation
from app.api.v2.schemas import (
    ApiRunStatusV2,
    ArtifactSearchPageV2,
    CapabilitiesViewV2,
    DesignConfigurationV2,
    DesignListV2,
    DesignViewV2,
    HealthViewV2,
    RegressionBaselineRequestV2,
    RegressionBaselineViewV2,
    RegressionCompareRequestV2,
    RegressionCompareViewV2,
    RunDetailV2,
    RunListV2,
    V2RerunRequest,
    V2RunRequest,
)
from app.api.v2.service import V2RunManager
from app.canvas.advice import CanvasAdviceRequest, CanvasAdviceView, advise
from app.errors import ChipDesignError, ConfigurationError, InvalidRequestError, UnauthorizedError
from app.models.enums import ArtifactKind
from app.observability.logging import get_logger
from app.persistence.db_profiles import require_same_mysql_target
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.persistence.run_store import MySqlRunStore
from app.runtime.isolation import (
    DockerProbe,
    allow_unsafe_none,
    probe_docker,
    resolve_sandbox,
    sandbox_mount_plan,
)
from app.security.public_view import (
    public_isolation,
    public_state,
    public_storage_health,
)
from app.storage.artifact_store import ArtifactStore
from app.storage.factory import StorageSettings
from app.verification.packages.catalog import PARAMETER_VALUES, VerificationPackage
from app.workflow.v2.registry import get_design_profile, load_registered_spec, supported_designs
from app.workflow.v2.sandbox import base_executor

logger = get_logger("api.v2.app")

API_V2_VERSION = "0.2.0"

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ARTIFACTS_ROOT = REPO_ROOT / "artifacts"

TOKEN_ENV = "CHIPDESIGN_API_TOKEN"
ARTIFACTS_DIR_ENV = "CHIPDESIGN_ARTIFACTS_DIR"
MAX_PENDING_ENV = "CHIPDESIGN_V2_MAX_PENDING"
CORS_ORIGINS_ENV = "CHIPDESIGN_V2_CORS_ORIGINS"

DEFAULT_MAX_PENDING = 8
DEFAULT_PROBE_TTL_S = 30.0

#: 允许浏览器读取的响应头：下载与导出要靠它们区分版本、校验和与包类型
CORS_EXPOSE_HEADERS: tuple[str, ...] = (
    "X-Artifact-Checksum",
    "X-Artifact-Version",
    "X-Export-Package",
)


def _parse_cors_origins(raw: str) -> tuple[str, ...]:
    """解析 ``CHIPDESIGN_V2_CORS_ORIGINS``：逗号分隔的 origin 白名单。

    只接受 ``http(s)://host[:port]`` 形式的 origin：通配符、带 path/query/片段
    或带用户信息的条目一律拒绝，避免"看起来配了白名单、实际放行了整个站点"。
    空字符串表示不配置跨域（默认，前后端分离时须显式填写）。
    """
    origins: list[str] = []
    for item in raw.split(","):
        candidate = item.strip()
        if not candidate:
            continue
        if candidate == "*":
            raise ConfigurationError(
                f"{CORS_ORIGINS_ENV} 不接受通配符，必须逐条列出 origin",
                env=CORS_ORIGINS_ENV,
                value=candidate,
            )
        parts = urlsplit(candidate)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.netloc
            or parts.path not in {"", "/"}
            or parts.query
            or parts.fragment
            or parts.username is not None
            or parts.password is not None
        ):
            raise ConfigurationError(
                f"{CORS_ORIGINS_ENV} 的每一项都必须是 http(s)://host[:port] 形式的 origin",
                env=CORS_ORIGINS_ENV,
                value=candidate,
            )
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in origins:
            origins.append(origin)
    return tuple(origins)


@dataclass(frozen=True)
class ApiV2Settings:
    token: str = ""
    artifacts_root: Path = DEFAULT_ARTIFACTS_ROOT
    max_pending: int = DEFAULT_MAX_PENDING
    probe_ttl_s: float = DEFAULT_PROBE_TTL_S
    cors_origins: tuple[str, ...] = ()
    storage: StorageSettings = StorageSettings()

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
            max_pending=max_pending,
            cors_origins=_parse_cors_origins(source.get(CORS_ORIGINS_ENV) or ""),
            storage=StorageSettings.from_env(source),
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


def _storage_health(store: ArtifactStore, cfg: ApiV2Settings) -> dict:
    """存储构成 + 实时探测。探测失败只降级成 ``available: false``，不让 /health 崩。"""
    payload: dict = cfg.storage.describe()
    payload.update(store.storage_summary())
    try:
        if store.backend is not None:
            payload["minio"] = store.backend.probe()
        if store.index is not None:
            payload["mysql"] = store.index.probe()
    except Exception as exc:  # noqa: BLE001 - health 必须始终可返回
        payload["probe_error"] = str(exc)
    return payload


def create_v2_app(
    *,
    manager: V2RunManager | None = None,
    settings: ApiV2Settings | None = None,
) -> FastAPI:
    """构造 v2 应用；``manager`` 可注入（测试用假 runner，不起真实仿真）。"""
    cfg = settings or ApiV2Settings.from_env()
    if manager is None:
        if not cfg.storage.remote:
            raise ConfigurationError(
                "v2 运行服务要求 CDA_STORAGE_BACKEND=minio+mysql；"
                "local 仅用于显式注入 manager 的单元测试"
            )
        # 启动只校验已应用的 schema；未迁移直接失败，不在运行路径隐式建表。
        platform_settings = PlatformSettings.from_env()
        if platform_settings is None:
            raise ConfigurationError(
                "v2 运行记录需要 MySQL 平台库配置；请先配置 profile 并执行 make db-init"
            )
        if cfg.storage.mysql is None:
            raise ConfigurationError("v2 远程存储缺少 Artifact 索引配置")
        require_same_mysql_target(
            platform_settings, cfg.storage.mysql, mode="v2"
        )
        database = PlatformDatabase(platform_settings)
        database.ensure_schema()
        records = MySqlRunStore(database)
        artifacts = cfg.storage.build_store(cfg.artifacts_root)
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

    # ------------------------------------------------------------------ 跨域
    # 空白名单 = 不挂中间件：前后端分离时必须显式配置来源，不用通配符兜底。
    if cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cfg.cors_origins),
            allow_credentials=False,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=list(CORS_EXPOSE_HEADERS),
            max_age=600,
        )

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
            # 对外只给白名单字段：宿主路径、端点、库名、桶名、引擎版本都不出现。
            isolation=public_isolation(plan.describe()),
            designs=list(supported_designs()),
            runs=mgr.stats(),
            state=public_state(
                mgr.records.describe(),
                schema_version=mgr.records.schema_version,
                cors_origins=cfg.cors_origins,
            ),
            storage=public_storage_health(_storage_health(mgr.artifacts, cfg)),
        )

    @app.get("/v2/capabilities", response_model=CapabilitiesViewV2, dependencies=protected)
    def capabilities() -> CapabilitiesViewV2:
        return mgr.capabilities()

    # ------------------------------------------------------------------ 设计

    @app.get("/v2/designs", response_model=DesignListV2, dependencies=protected)
    def list_designs() -> DesignListV2:
        items = [
            DesignViewV2.from_profile(get_design_profile(design, root=REPO_ROOT))
            for design in supported_designs()
        ]
        return DesignListV2(items=items, total=len(items))

    @app.get("/v2/designs/{design}", response_model=DesignConfigurationV2, dependencies=protected)
    def design_configuration(
        design: str,
        request: Request,
        verification_package: VerificationPackage = Query(default="legacy"),
        DATA_WIDTH: int | None = Query(default=None),
        DEPTH: int | None = Query(default=None),
        BIT_CYCLES: int | None = Query(default=None),
    ) -> DesignConfigurationV2:
        allowed = {"verification_package", "DATA_WIDTH", "DEPTH", "BIT_CYCLES"}
        if set(request.query_params) - allowed or any(len(request.query_params.getlist(key)) > 1 for key in allowed):
            raise InvalidRequestError("规格查询含未登记或重复参数")
        parameters = {key: value for key, value in (
            ("DATA_WIDTH", DATA_WIDTH), ("DEPTH", DEPTH), ("BIT_CYCLES", BIT_CYCLES),
        ) if value is not None}
        profile = get_design_profile(
            design, root=REPO_ROOT, verification_package=verification_package,
            parameters=parameters or None,
        )
        choices = (PARAMETER_VALUES[design] if verification_package == "enhanced-v1"
                   else {key: (value,) for key, value in profile.parameter_values.items()})
        from app.verification.packages.scenes import load_scene_manifest
        matrix = (None if profile.scene_manifest is None else load_scene_manifest(REPO_ROOT / profile.scene_manifest))
        if matrix is not None:
            matrix.check_parameters(profile.parameter_values)
        return DesignConfigurationV2(
            profile=DesignViewV2.from_profile(profile),
            specification=load_registered_spec(profile, root=REPO_ROOT),
            parameter_values={key: list(values) for key, values in choices.items()},
            scene_matrix=matrix,
        )

    # ------------------------------------------------------------------ 画布建议

    @app.post("/v2/canvas/advice", response_model=CanvasAdviceView, dependencies=protected)
    def canvas_advice(payload: CanvasAdviceRequest) -> CanvasAdviceView:
        # 建议只是模型输出；未配置 LLM 时 LLMUnavailableError → 503，不返回占位文本
        return advise(payload, env=os.environ, root=REPO_ROOT)

    # ------------------------------------------------------------------ 运行

    @app.post("/v2/runs", response_model=RunDetailV2, status_code=202, dependencies=protected)
    def create_run(payload: V2RunRequest) -> RunDetailV2:
        # 提交前 fail-closed：API 输入不可信，拿不到 Docker 隔离就当场 503
        preflight_isolation(root=REPO_ROOT, env=os.environ)
        return mgr.submit(payload)

    @app.post(
        "/v2/runs/{run_id}/rerun",
        response_model=RunDetailV2,
        status_code=202,
        dependencies=protected,
    )
    def rerun_run(run_id: str, payload: V2RerunRequest) -> RunDetailV2:
        # 续跑也会真实执行 EDA 工具：与首次提交同一套隔离预检，不降级
        preflight_isolation(root=REPO_ROOT, env=os.environ)
        return mgr.rerun(run_id, payload)

    @app.get("/v2/runs", response_model=RunListV2, dependencies=protected)
    def list_runs(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        q: str = Query(default="", max_length=200),
        status: ApiRunStatusV2 | None = Query(default=None),
        sort: Literal["newest", "oldest"] = Query(default="newest"),
    ) -> RunListV2:
        return mgr.list(limit=limit, offset=offset, q=q, status=status, sort=sort)

    @app.get("/v2/runs/stats", dependencies=protected)
    def run_stats() -> dict[str, int]:
        # 静态路径必须放在 /v2/runs/{run_id} 之前，否则 "stats" 会被当成 run_id。
        return mgr.stats()

    @app.get("/v2/runs/{run_id}", response_model=RunDetailV2, dependencies=protected)
    def get_run(run_id: str) -> RunDetailV2:
        return mgr.get(run_id)

    @app.get("/v2/runs/{run_id}/report", dependencies=protected)
    def get_report(run_id: str) -> dict:
        return mgr.report(run_id)

    @app.get("/v2/artifacts", response_model=ArtifactSearchPageV2, dependencies=protected)
    def search_artifacts(
        q: str = Query(default="", max_length=128),
        kind: ArtifactKind | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        runs: int = Query(default=50, ge=1, le=200),
    ) -> ArtifactSearchPageV2:
        # 只扫最近 runs 个 run：不建全局二级索引，也不把“取前 N 条”说成全量搜索
        return mgr.search_artifacts(query=q, kind=kind, limit=limit, runs=runs)

    @app.get("/v2/runs/{run_id}/artifacts", dependencies=protected)
    def list_artifacts(run_id: str) -> dict:
        items = [view.model_dump(mode="json") for view in mgr.artifacts_of(run_id)]
        return {"items": items, "total": len(items)}

    @app.get("/v2/runs/{run_id}/artifacts/{name}", dependencies=protected)
    def download_artifact(
        run_id: str, name: str, version: int | None = Query(default=None, ge=1)
    ) -> Response:
        ref = mgr.artifact(run_id, name, version)
        data = mgr.artifacts.read_authoritative_bytes(ref)  # 远程模式不回退缓存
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
        data = mgr.artifacts.read_authoritative_bytes(result.ref)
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


__all__ = [
    "API_V2_VERSION",
    "CORS_EXPOSE_HEADERS",
    "CORS_ORIGINS_ENV",
    "ApiV2Settings",
    "create_v2_app",
]
