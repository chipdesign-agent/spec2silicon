"""静态托管前端构建产物 + 同源反代企业 v3 API（容器部署用）。

用法::

    python scripts/serve_web.py --dist web/dist --host 0.0.0.0 --port 8080
    CDA_V3_UPSTREAM=http://cda-app-v3:8001 python scripts/serve_web.py ...

前端使用 ``BrowserRouter``：未命中静态文件时回退 ``index.html``，深链刷新才不会 404。

``/api/v3/*`` 由本服务反代到 ``CDA_V3_UPSTREAM``（v3 会话 Cookie 的 SameSite 要求
同源，所以不能让浏览器跨域直连 v3）。未配置 upstream 时返回 **JSON 503**，
不会回退成 HTML 空白页，也不会假装 v3 可用。

``/v2/*`` 不走本服务：浏览器按 ``VITE_API_BASE_URL`` 直连 v2 API，需在 API 侧显式
配置 ``CHIPDESIGN_V2_CORS_ORIGINS``，不做通配符兜底。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

DEFAULT_DIST = Path("web/dist")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080

V3_UPSTREAM_ENV = "CDA_V3_UPSTREAM"
V3_PREFIX = "/api/v3"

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


def create_app(dist: Path, *, v3_upstream: str | None = None) -> FastAPI:
    """按构建目录构造静态应用 + v3 反代；目录缺失直接失败，不返回空白页。"""
    root = dist.expanduser().resolve()
    index = root / "index.html"
    if not index.is_file():
        raise SystemExit(f"{index} 不存在：先在 web/ 执行 npm run build")
    upstream = (v3_upstream if v3_upstream is not None else os.environ.get(V3_UPSTREAM_ENV, ""))
    upstream = upstream.strip().rstrip("/")

    app = FastAPI(
        title="ChipDesign Agent web",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    async def _forward(request: Request, path: str) -> Response:
        if not upstream:
            return JSONResponse(
                status_code=503,
                content={
                    "code": "V3_UNAVAILABLE",
                    "message": (
                        f"企业 v3 服务未部署：设置 {V3_UPSTREAM_ENV} 指向 v3 容器；"
                        "本服务不会把 /api/v3 回退成前端页面"
                    ),
                },
            )
        url = f"{upstream}{V3_PREFIX}/{path}" if path else f"{upstream}{V3_PREFIX}"
        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in _HOP_BY_HOP
        }
        try:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
                proxied = await client.request(
                    request.method,
                    url,
                    params=request.query_params,
                    headers=headers,
                    content=await request.body(),
                )
        except httpx.HTTPError as exc:
            return JSONResponse(
                status_code=502,
                content={
                    "code": "V3_UNREACHABLE",
                    "message": f"无法连接 v3 上游 {upstream}：{exc}",
                },
            )

        response = Response(content=proxied.content, status_code=proxied.status_code)
        for key, value in proxied.headers.multi_items():
            if key.lower() not in _HOP_BY_HOP:
                response.headers.append(key, value)
        # 多个 Set-Cookie 必须逐条转发；合并会破坏会话与 CSRF Cookie。
        for cookie in proxied.headers.get_list("set-cookie"):
            response.headers.append("set-cookie", cookie)
        return response

    _METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]

    @app.api_route(V3_PREFIX, methods=_METHODS, include_in_schema=False)
    async def proxy_v3_root(request: Request) -> Response:
        return await _forward(request, "")

    @app.api_route(V3_PREFIX + "/{path:path}", methods=_METHODS, include_in_schema=False)
    async def proxy_v3(path: str, request: Request) -> Response:
        return await _forward(request, path)

    assets = root / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        candidate = (root / path).resolve()
        # 只放行构建目录内的真实文件；其余一律回退 index.html。
        if candidate.is_file() and root in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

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
    parser = argparse.ArgumentParser(description="静态托管 ChipDesign Agent 前端 + v3 反代")
    parser.add_argument("--dist", type=Path, default=DEFAULT_DIST)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=_port, default=DEFAULT_PORT)
    parser.add_argument(
        "--v3-upstream",
        default=None,
        help=f"企业 v3 上游（默认读 ${V3_UPSTREAM_ENV}；留空则 /api/v3 返回 JSON 503）",
    )
    parser.add_argument("--log-level", default="info", choices=["debug", "info", "warning"])
    args = parser.parse_args(argv)
    app = create_app(args.dist, v3_upstream=args.v3_upstream)
    upstream = args.v3_upstream or os.environ.get(V3_UPSTREAM_ENV, "")
    print(
        f"前端静态资源 {args.dist.resolve()} 监听 http://{args.host}:{args.port}；"
        f"/api/v3 → {upstream.strip() or '未配置（503）'}",
        file=sys.stderr,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
