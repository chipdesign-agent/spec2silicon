"""同源反代（``scripts/serve_web.py``）：路径保留、JSON 失败体、运行时配置。

关键回归：``/v2`` 与 ``/api/v3`` 未配置时必须是 JSON 503，**不能**回退成 index.html；
上游不可达时是 JSON 502，且错误体里不出现上游主机名与端口。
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
    root.mkdir()
    (root / "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
    return root


def _client(tmp_path: Path, **kwargs: object) -> TestClient:
    options = {"v2_upstream": "", "v3_upstream": "", "api_base_url": ""}
    options.update(kwargs)
    return TestClient(create_app(_dist(tmp_path), **options))


def test_missing_index_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        create_app(tmp_path / "empty", v2_upstream="", v3_upstream="", api_base_url="")


def test_console_routes_answer_json_503_instead_of_the_spa(tmp_path: Path) -> None:
    client = _client(tmp_path)

    for path in ("/v2/health", "/v2/runs/none/artifacts"):
        response = client.get(path)
        assert response.status_code == 503
        assert response.headers["content-type"].startswith("application/json")
        assert response.json()["code"] == "CONSOLE_UNAVAILABLE"
        assert "<!doctype html>" not in response.text.lower()


def test_enterprise_routes_answer_json_503_instead_of_the_spa(tmp_path: Path) -> None:
    client = _client(tmp_path)

    response = client.get("/api/v3/health")

    assert response.status_code == 503
    assert response.json()["code"] == "V3_UNAVAILABLE"


def test_forwarding_keeps_path_query_and_body(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        echo = {"path": request.url.path, "query": request.url.query.decode()}
        return httpx.Response(201, json=echo)

    client = _client(
        tmp_path,
        v2_upstream="http://console.internal:8000",
        transport=httpx.MockTransport(handler),
    )

    response = client.post("/v2/runs?limit=5", json={"design": "fifo"})

    assert response.status_code == 201
    assert response.json() == {"path": "/v2/runs", "query": "limit=5"}
    assert "authorization" not in seen[0].headers
    assert json.loads(seen[0].content) == {"design": "fifo"}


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
            v2_upstream="",
            v3_upstream="",
            api_base_url="javascript:alert(1)",
        )


def test_spa_fallback_still_serves_deep_links(tmp_path: Path) -> None:
    client = _client(tmp_path)

    response = client.get("/runs/run-20260101-demo")

    assert response.status_code == 200
    assert "app" in response.text
