"""静态托管前端构建产物 + 同源反代（控制台与企业的接口）。

用法::

    python scripts/serve_web.py --dist web/dist --host 0.0.0.0 --port 8080
    CDA_V2_UPSTREAM=http://api:8000 CDA_V3_UPSTREAM=http://v3:8001 \
        python scripts/serve_web.py ...

前端只使用相对路径：``/v2/*`` 由本服务反代到控制台 API，``/api/v3/*`` 反代到企业服务。
两类路由都**保留请求路径**（不重写前缀），所以既有路由与 run ID 格式都不变。
未配置 upstream 时返回 **JSON 503**，上游不可达时返回 **JSON 502**；两者都不回退成
``index.html``，也不假装服务可用。

``GET /config.json`` 返回运行时配置：``api_base_url`` 默认空串（= 同源），
可用 ``CDA_API_BASE_URL`` 在不重新构建前端的情况下指向别的控制台。
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

DEFAULT_DIST = Path("web/dist")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080

#: Vite 给 assets 里的文件名加了内容哈希：文件名变了内容一定变，可以长缓存。
ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"

V2_UPSTREAM_ENV = "CDA_V2_UPSTREAM"
V3_UPSTREAM_ENV = "CDA_V3_UPSTREAM"
API_BASE_URL_ENV = "CDA_API_BASE_URL"

V2_PREFIX = "/v2"
V3_PREFIX = "/api/v3"
CONFIG_PATH = "/config.json"

_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]

_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


class _ImmutableAssetFiles(StaticFiles):
    """给 ``/assets`` 下的指纹化文件固定长缓存头。

    Starlette 1.x 的 ``StaticFiles.__init__`` 已经移除 ``headers`` 参数（实测 1.10.0 签名只含
    directory/packages/html/check_dir/follow_symlink），构造时传 headers 会抛 ``TypeError``。
    因此改为覆盖 ``get_response``：只给成功响应（200/206/304）加缓存头，404/405 保持
    不可长缓存，避免把一次"文件不存在"记住一年。
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 206, 304):
            response.headers["cache-control"] = ASSET_CACHE_CONTROL
        return response


def _resolve_upstream(value: str | None, env_name: str) -> str:
    raw = value if value is not None else os.environ.get(env_name, "")
    return raw.strip().rstrip("/")


def _resolve_api_base_url(value: str | None) -> str:
    """运行时 API 地址：空串表示同源；其它值只接受相对路径或 http(s) 绝对地址。"""
    raw = (value if value is not None else os.environ.get(API_BASE_URL_ENV, "")).strip()
    raw = raw.rstrip("/")
    if raw == "" or raw.startswith("/") or raw.startswith("http://") or raw.startswith("https://"):
        return raw
    raise SystemExit(
        f"{API_BASE_URL_ENV} 只接受空串、以 / 开头的相对路径或 http(s) 地址：{raw!r}"
    )


def create_app(
    dist: Path,
    *,
    v2_upstream: str | None = None,
    v3_upstream: str | None = None,
    api_base_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    product_origin: str | None = None,
) -> FastAPI:
    """按构建目录构造静态应用与两类反代；目录缺失直接失败，不返回空白页。"""
    root = dist.expanduser().resolve()
    index = root / "index.html"
    if not index.is_file():
        raise SystemExit(f"{index} 不存在：先在 web/ 执行 npm run build")

    product = product_origin is not None
    public_host = ""
    if product:
        try:
            raw_origin = product_origin or ""
            if any(ord(char) <= 32 or ord(char) == 127 for char in raw_origin) or any(char in raw_origin for char in "\\?#"):
                raise ValueError
            origin = urlsplit(raw_origin)
            if (origin.scheme != "https" or not origin.hostname or origin.username is not None
                    or origin.path not in {"", "/"} or origin.query or origin.fragment):
                raise ValueError
            _ = origin.port
            public_host = origin.netloc.lower()
        except ValueError:
            raise SystemExit("产品入口需要明确的 HTTPS 公共 origin") from None
    v2_target = "" if product else _resolve_upstream(v2_upstream, V2_UPSTREAM_ENV)
    v3_target = _resolve_upstream(v3_upstream, V3_UPSTREAM_ENV)
    api_base = "" if product else _resolve_api_base_url(api_base_url)

    app = FastAPI(
        title="ChipDesign Agent web",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    counters: dict[str, int] = {}
    window = -1

    @app.middleware("http")
    async def protect_product(request: Request, call_next):
        if not product:
            return await call_next(request)
        if (request.url.scheme != "https" or len(request.headers.getlist("host")) != 1
                or request.headers.get("host", "").lower() != public_host):
            return JSONResponse(status_code=421, content={"code": "INVALID_PUBLIC_ORIGIN"})
        path = request.url.path
        if "\\" in path or "//" in path or any(segment in {".", ".."} for segment in path.split("/")) or any(ord(char) < 32 for char in path):
            return JSONResponse(status_code=400, content={"code": "INVALID_PUBLIC_PATH"})
        if path.rstrip("/") in {"/docs", "/redoc", "/openapi.json", "/api/v3/internal"} or path.startswith("/api/v3/internal/"):
            return JSONResponse(status_code=404, content={"code": "NOT_FOUND"})
        response = await call_next(request)
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    async def _forward(
        request: Request,
        upstream: str,
        *,
        unavailable_code: str,
        unreachable_code: str,
        service_label: str,
    ) -> Response:
        if request.url.path.startswith(("/api/v3/auth/recovery", "/api/v3/settings/identity/recovery")):
            return JSONResponse(status_code=403, content={"code": "RECOVERY_DIRECT_ONLY", "message": "Recovery is not exposed through the public edge"})
        limit = 16 * 1024 * 1024
        if product and any(len(request.headers.getlist(name)) > 1 for name in ("x-cda-model-selection", "x-cda-model-subject")):
            return JSONResponse(status_code=400, content={"code": "INVALID_MODEL_SELECTION"})
        if product and request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.url.path.startswith(("/api/v3/settings/", "/api/v3/auth/")):
                limit = 128 * 1024
            nonlocal window
            current = int(time.monotonic()) // 60
            if current != window:
                counters.clear()
                window = current
            peer = request.client.host if request.client else "unknown"
            if (len(counters) >= 1024 and peer not in counters) or counters.get(peer, 0) >= 180:
                return JSONResponse(status_code=429, content={"code": "EDGE_RATE_LIMIT"}, headers={"Retry-After": "60"})
            counters[peer] = counters.get(peer, 0) + 1
        if not upstream:
            return JSONResponse(
                status_code=503,
                content={
                    "code": unavailable_code,
                    "message": (
                        f"{service_label}未部署：设置对应的 upstream 环境变量指向该服务；"
                        "本服务不会把接口路径回退成前端页面"
                    ),
                },
            )
        # 保留原路径（含 /v2 或 /api/v3 前缀），既有路由与 run ID 格式不变。
        url = f"{upstream}{request.url.path}"
        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in _HOP_BY_HOP
        }
        # 公共来源由本进程决定：客户端自带的 Forwarded / X-Forwarded-* 一律丢弃，
        # 再用真实的公共 Host 覆盖，避免上游把攻击者可控的主机名写进重定向或 Cookie 域。
        public_host = request.headers.get("host", "")
        for key in [name for name in headers if name.lower().startswith("x-forwarded-")]:
            headers.pop(key, None)
        headers.pop("forwarded", None)
        headers["host"] = public_host
        headers["x-forwarded-host"] = public_host
        headers["x-forwarded-proto"] = request.url.scheme
        if request.client:
            headers["x-forwarded-for"] = request.client.host
        client_kwargs: dict[str, object] = {"timeout": 180.0 if product else 30.0, "follow_redirects": False, "trust_env": False}
        if transport is not None:
            client_kwargs["transport"] = transport
        try:
            if product:
                body = bytearray()
                async for chunk in request.stream():
                    if len(body) + len(chunk) > limit:
                        return JSONResponse(status_code=413, content={"code": "REQUEST_TOO_LARGE"})
                    body.extend(chunk)
                content = bytes(body)
                headers.pop("content-length", None)
            else:
                content = await request.body()
            async with httpx.AsyncClient(**client_kwargs) as client:
                proxied = await client.request(
                    request.method,
                    url,
                    # Starlette QueryParams is a MultiDict, but httpx treats a
                    # generic mapping as one value per key. Preserve repeated
                    # query keys (for example hierarchical RTL path segments).
                    params=list(request.query_params.multi_items()),
                    headers=headers,
                    content=content,
                )
        except httpx.HTTPError:
            # 错误体里不出现上游主机名/端口：这类信息只属于运维侧。
            return JSONResponse(
                status_code=502,
                content={
                    "code": unreachable_code,
                    "message": f"无法连接{service_label}；请检查该服务是否已启动",
                },
            )

        response = Response(content=proxied.content, status_code=proxied.status_code)
        for key, value in proxied.headers.multi_items():
            # Set-Cookie 由下面的循环单独逐条追加，避免重复下发导致会话/CSRF Cookie 失效。
            if key.lower() not in _HOP_BY_HOP and key.lower() != "set-cookie":
                response.headers.append(key, value)
        # 多个 Set-Cookie 必须逐条转发；合并会破坏会话与 CSRF Cookie。
        for cookie in proxied.headers.get_list("set-cookie"):
            response.headers.append("set-cookie", cookie)
        return response

    async def flow_v2(request: Request) -> Response:
        return await _forward(
            request,
            v2_target,
            unavailable_code="CONSOLE_UNAVAILABLE",
            unreachable_code="CONSOLE_UNREACHABLE",
            service_label="控制台 API",
        )

    async def flow_v3(request: Request) -> Response:
        return await _forward(
            request,
            v3_target,
            unavailable_code="V3_UNAVAILABLE",
            unreachable_code="V3_UNREACHABLE",
            service_label="企业服务",
        )

    @app.api_route(V2_PREFIX, methods=_METHODS, include_in_schema=False)
    @app.api_route(V2_PREFIX + "/{path:path}", methods=_METHODS, include_in_schema=False)
    async def proxy_v2(request: Request) -> Response:
        if product:
            return JSONResponse(status_code=410, content={"code": "V2_API_RETIRED"})
        return await flow_v2(request)

    @app.api_route(V3_PREFIX, methods=_METHODS, include_in_schema=False)
    @app.api_route(V3_PREFIX + "/{path:path}", methods=_METHODS, include_in_schema=False)
    async def proxy_v3(request: Request) -> Response:
        return await flow_v3(request)

    @app.get(CONFIG_PATH, include_in_schema=False)
    def runtime_config() -> JSONResponse:
        return JSONResponse(
            {"api_base_url": api_base},
            headers={"Cache-Control": "no-store"},
        )

    assets = root / "assets"
    if assets.is_dir():
        # 不做"构造参数不被支持就静默退回无缓存头"的降级：缺头等于让浏览器每次回源，
        # 必须显式生效；Starlette 版本差异由 _ImmutableAssetFiles 自己吸收。
        app.mount("/assets", _ImmutableAssetFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        candidate = (root / path).resolve()
        # 只放行构建目录内的真实文件；其余一律回退 index.html。
        if candidate.is_file() and root in candidate.parents:
            return FileResponse(candidate)
        # index.html 必须 no-store：构建后文件名变了，浏览器不刷新就拿不到新 bundle。
        return FileResponse(index, headers={"Cache-Control": "no-store"})

    return app


def _port(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"端口必须是整数：{raw!r}") from exc
    if not 1 <= value <= 65535:
        raise argparse.ArgumentTypeError(f"端口必须在 1..65535：{value}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="静态托管 ChipDesign Agent 前端 + 同源反代")
    parser.add_argument("--dist", type=Path, default=DEFAULT_DIST)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=_port, default=DEFAULT_PORT)
    parser.add_argument(
        "--v2-upstream",
        default=None,
        help=f"控制台 API 上游（默认读 ${V2_UPSTREAM_ENV}；留空则 /v2 返回 JSON 503）",
    )
    parser.add_argument(
        "--v3-upstream",
        default=None,
        help=f"企业服务上游（默认读 ${V3_UPSTREAM_ENV}；留空则 /api/v3 返回 JSON 503）",
    )
    parser.add_argument(
        "--api-base-url",
        default=None,
        help=f"运行时 API 地址（默认读 ${API_BASE_URL_ENV}；留空 = 同源）",
    )
    parser.add_argument("--log-level", default="info", choices=["debug", "info", "warning"])
    parser.add_argument("--product", action="store_true", help="强制 HTTPS 公共入口并关闭独立 v2")
    parser.add_argument("--tls-cert", default=os.environ.get("CDA_WEB_TLS_CERT"))
    parser.add_argument("--tls-key", default=os.environ.get("CDA_WEB_TLS_KEY"))
    args = parser.parse_args(argv)
    try:
        loopback = ipaddress.ip_address(args.host).is_loopback
    except ValueError:
        loopback = args.host == "localhost"
    if not args.product and not loopback:
        parser.error("开发 Web 入口只允许绑定回环；非回环监听必须使用 --product")
    if args.product and not (args.tls_cert and args.tls_key):
        parser.error("产品入口必须配置 HTTPS 证书和私钥")
    app = create_app(
        args.dist,
        v2_upstream=args.v2_upstream,
        v3_upstream=args.v3_upstream,
        api_base_url=args.api_base_url,
        product_origin=os.environ.get("CDA_WEB_PUBLIC_ORIGIN", "") if args.product else None,
    )
    # 目标地址只写"已配置/未配置"，具体主机名与端口留在部署配置里。
    v2_state = "已退役（410）" if args.product else ("已配置" if args.v2_upstream or os.environ.get(V2_UPSTREAM_ENV) else "未配置（503）")
    v3_state = "已配置" if args.v3_upstream or os.environ.get(V3_UPSTREAM_ENV) else "未配置（503）"
    scheme = "https" if args.tls_cert and args.tls_key else "http"
    print(
        f"前端静态资源 {args.dist.resolve()} 监听 {scheme}://{args.host}:{args.port}；"
        f"/v2 → {v2_state}；/api/v3 → {v3_state}",
        file=sys.stderr,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level, proxy_headers=False, access_log=False,
                ssl_certfile=args.tls_cert, ssl_keyfile=args.tls_key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
