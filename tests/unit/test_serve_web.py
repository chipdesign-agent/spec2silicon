"""同源反代（``scripts/serve_web.py``）：410 退役、路径保留、JSON 失败体、运行时配置。

关键回归：``/v2`` 已退役，任何方法都必须返回 JSON 410，**不能**反代上游、也不能
回退成 index.html；``/api/v3`` 未配置时是 JSON 503，上游不可达时是 JSON 502，
且错误体里不出现上游主机名与端口。
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from scripts.serve_web import create_app


def _dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    root.mkdir(exist_ok=True)
    (root / "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
    return root


def _client(tmp_path: Path, **kwargs: object) -> TestClient:
    options = {"v3_upstream": "", "api_base_url": ""}
    options.update(kwargs)
    return TestClient(create_app(_dist(tmp_path), **options))


def test_product_edge_requires_https_and_blocks_standalone_v2(tmp_path: Path) -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    app = create_app(_dist(tmp_path), product_origin="https://edge.example", v2_upstream="http://old.invalid",
                     v3_upstream="http://api.invalid", transport=httpx.MockTransport(handler))
    with TestClient(app, base_url="http://edge.example") as client:
        assert client.get("/api/v3/health", headers={"X-Forwarded-Proto": "https"}).status_code == 421
    with TestClient(app, base_url="https://edge.example") as client:
        assert client.get("/v2/runs").status_code == 410
        assert client.get("/openapi.json").status_code == 404
        assert client.post("/api/v3/internal/eda/http-cli-bridge").status_code == 404
        assert client.get("/api/v3/health", headers={"Host": "wrong.example"}).status_code == 421
        assert client.post("/api/v3/settings/acme/model-connections", content=b"0" * (128 * 1024 + 1)).status_code == 413
        assert not seen
        result = client.get("/api/v3/health", headers={"X-Forwarded-Host": "wrong.example"})
        assert result.status_code == 200 and "strict-transport-security" in result.headers
        assert seen[0].headers["x-forwarded-host"] == "edge.example"


def test_missing_index_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        create_app(tmp_path / "empty", v3_upstream="", api_base_url="")


def test_v2_is_proxied_when_configured_and_answers_json_503_when_absent(tmp_path: Path) -> None:
    """旧控制台恢复后 /v2 重新反代；未配置上游时仍是 JSON 503，不回退成 SPA。"""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    client = _client(tmp_path, v2_upstream="http://console.internal:8000",
                     transport=httpx.MockTransport(handler))
    response = client.get("/v2/health")
    assert response.status_code == 200
    assert seen[0].url.path == "/v2/health"

    unconfigured = _client(tmp_path)
    missing = unconfigured.get("/v2/health")
    assert missing.status_code == 503
    assert missing.json()["code"] == "CONSOLE_UNAVAILABLE"
    assert "<!doctype html>" not in missing.text.lower()


def test_enterprise_routes_answer_json_503_instead_of_the_spa(tmp_path: Path) -> None:
    client = _client(tmp_path)

    response = client.get("/api/v3/health")

    assert response.status_code == 503
    assert response.json()["code"] == "V3_UNAVAILABLE"


def test_v3_forwarding_keeps_path_query_and_body(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        echo = {"path": request.url.path, "query": request.url.query.decode()}
        return httpx.Response(201, json=echo)

    client = _client(
        tmp_path,
        v3_upstream="http://v3.internal:8001",
        transport=httpx.MockTransport(handler),
    )

    response = client.post("/api/v3/workspaces/t/p/w/runs?limit=5", json={"design": "fifo"})

    assert response.status_code == 201
    assert response.json() == {"path": "/api/v3/workspaces/t/p/w/runs", "query": "limit=5"}
    assert "authorization" not in seen[0].headers
    assert json.loads(seen[0].content) == {"design": "fifo"}


def test_v3_forwarding_preserves_repeated_query_parameters(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"query": request.url.query.decode()})

    client = _client(tmp_path, v3_upstream="http://v3.internal:8001",
                     transport=httpx.MockTransport(handler))
    response = client.get("/api/v3/reports/r/synthesis/netlist-slice?path=cluster&path=core&net=debug_pc")

    assert response.status_code == 200
    assert response.json()["query"] == "path=cluster&path=core&net=debug_pc"
    assert seen[0].url.params.get_list("path") == ["cluster", "core"]


def test_proxy_preserves_public_origin_and_overwrites_spoofed_forwarded_headers(
    tmp_path: Path,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    client = _client(
        tmp_path,
        v3_upstream="http://v3.internal:8001",
        transport=httpx.MockTransport(handler),
    )
    response = client.post(
        "http://127.0.0.1:8080/api/v3/auth/local/login",
        json={"username": "xtp111", "password": "fixture"},
        headers={
            "Origin": "http://127.0.0.1:8080",
            "X-Forwarded-Host": "evil.example",
            "X-Forwarded-Proto": "https",
            "Forwarded": "host=evil.example;proto=https",
        },
    )

    assert response.status_code == 200
    assert seen[0].headers["host"] == "127.0.0.1:8080"
    assert seen[0].headers["x-forwarded-host"] == "127.0.0.1:8080"
    assert seen[0].headers["x-forwarded-proto"] == "http"
    assert "forwarded" not in seen[0].headers


def test_proxy_preserves_multiple_set_cookie_headers(tmp_path: Path) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers=[
                ("set-cookie", "cda_session=session; Path=/api/v3; HttpOnly"),
                ("set-cookie", "cda_csrf=csrf; Path=/api/v3"),
            ],
        )

    client = _client(
        tmp_path,
        v3_upstream="http://v3.internal:8001",
        transport=httpx.MockTransport(handler),
    )
    response = client.get("/api/v3/auth/session")

    assert response.status_code == 200
    assert response.headers.get_list("set-cookie") == [
        "cda_session=session; Path=/api/v3; HttpOnly",
        "cda_csrf=csrf; Path=/api/v3",
    ]


def test_unreachable_upstream_is_json_502_without_internal_hostname(tmp_path: Path) -> None:
    def boom(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    client = _client(
        tmp_path,
        v3_upstream="http://v3.internal:8001",
        transport=httpx.MockTransport(boom),
    )

    response = client.get("/api/v3/health")

    assert response.status_code == 502
    payload = response.json()
    assert payload["code"] == "V3_UNREACHABLE"
    assert "v3.internal" not in response.text
    assert "8001" not in response.text


def test_runtime_config_defaults_to_same_origin(tmp_path: Path) -> None:
    client = _client(tmp_path)

    response = client.get("/config.json")

    assert response.status_code == 200
    assert response.json() == {"api_base_url": ""}
    assert response.headers["cache-control"] == "no-store"


def test_runtime_config_can_be_overridden_without_rebuilding(tmp_path: Path) -> None:
    client = _client(tmp_path, api_base_url="https://console.example.test/")

    assert client.get("/config.json").json() == {"api_base_url": "https://console.example.test"}


def test_runtime_config_rejects_unexpected_schemes(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        create_app(
            _dist(tmp_path),
            v3_upstream="",
            api_base_url="javascript:alert(1)",
        )


def test_spa_fallback_still_serves_deep_links(tmp_path: Path) -> None:
    client = _client(tmp_path)

    response = client.get("/runs/run-20260101-demo")

    assert response.status_code == 200
    assert "app" in response.text


def test_spa_fallback_sets_no_store_so_browser_always_fetches_fresh_index(tmp_path: Path) -> None:
    """index.html 用 no-store：构建后 asset 文件名变了，浏览器不刷新也能拿到新 bundle。"""
    client = _client(tmp_path)

    response = client.get("/some/deep/link")

    assert response.status_code == 200
    assert "no-store" in response.headers.get("cache-control", "")


def test_assets_are_served_with_immutable_cache_when_directory_exists(tmp_path: Path) -> None:
    """Vite 给 assets 文件加了内容哈希，可以长缓存 immutable。"""
    root = tmp_path / "dist"
    root.mkdir(exist_ok=True)
    (root / "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
    assets_dir = root / "assets"
    assets_dir.mkdir(exist_ok=True)
    (assets_dir / "main-abc123.js").write_text("console.log('app')", encoding="utf-8")

    client = TestClient(create_app(root, v3_upstream="", api_base_url=""))
    response = client.get("/assets/main-abc123.js")

    assert response.status_code == 200
    cache_control = response.headers.get("cache-control", "")
    assert "immutable" in cache_control


def test_nested_asset_also_gets_immutable_cache(tmp_path: Path) -> None:
    """子目录里的指纹文件同样长缓存：Vite 会按 chunk 拆出嵌套目录。"""
    root = tmp_path / "dist"
    root.mkdir(exist_ok=True)
    (root / "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
    nested = root / "assets" / "chunks"
    nested.mkdir(parents=True, exist_ok=True)
    (nested / "editor-9f8e7d.js").write_text("console.log('editor')", encoding="utf-8")

    client = TestClient(create_app(root, v3_upstream="", api_base_url=""))
    response = client.get("/assets/chunks/editor-9f8e7d.js")

    assert response.status_code == 200
    assert "immutable" in response.headers.get("cache-control", "")


def test_missing_asset_is_not_cached_as_immutable(tmp_path: Path) -> None:
    """不存在的指纹文件不能长缓存：否则一次 404 会被浏览器记住一年。"""
    root = tmp_path / "dist"
    root.mkdir(exist_ok=True)
    (root / "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
    (root / "assets").mkdir(exist_ok=True)

    client = TestClient(create_app(root, v3_upstream="", api_base_url=""))
    response = client.get("/assets/missing-deadbeef.js")

    assert response.status_code == 404
    assert "immutable" not in response.headers.get("cache-control", "")


def test_asset_cache_header_is_not_silently_dropped_by_starlette(tmp_path: Path) -> None:
    """回归：Starlette 1.x 的 StaticFiles 没有 headers 构造参数。

    旧实现靠 ``try/except TypeError`` 退回"无缓存头"的挂载，等于静默丢掉长缓存；
    这条钉住"头必须真的出现在响应里"，而不是"挂载没报错"。
    """
    root = tmp_path / "dist"
    root.mkdir(exist_ok=True)
    (root / "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
    assets_dir = root / "assets"
    assets_dir.mkdir(exist_ok=True)
    (assets_dir / "main-abc123.js").write_text("console.log('app')", encoding="utf-8")

    client = TestClient(create_app(root, v3_upstream="", api_base_url=""))
    response = client.get("/assets/main-abc123.js")

    assert response.headers.get("cache-control") == (
        "public, max-age=31536000, immutable"
    )
