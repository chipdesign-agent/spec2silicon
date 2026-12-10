"""旧 v2 退役阶段 2 的部署与入口装配回归。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_compose_defaults_to_v3_and_removes_legacy_runtime() -> None:
    compose = _text("docker/app.compose.yml")

    assert "app.api.v2.app:create_v2_app" not in compose
    assert "docker.sock" not in compose
    assert 'profiles: ["enterprise"]' not in compose
    assert "CDA_V2_UPSTREAM" not in compose
    assert "CDA_PLATFORM_LEGACY_API: \"0\"" in compose
    assert compose.count("/api/v3/health") >= 2


def test_front_entrypoints_keep_v2_out_of_vite_and_allow_optional_server_proxy() -> None:
    """产品前端不反代 /v2；静态服务仅保留可选的旧消费者代理。"""
    vite = _text("web/vite.config.ts")
    serve_web = _text("scripts/serve_web.py")

    assert '"/v2"' not in vite
    assert '"/api": "http://127.0.0.1:8001"' in vite
    assert "V2_UPSTREAM_ENV" in serve_web
    assert 'V2_PREFIX = "/v2"' in serve_web


def test_makefile_keeps_only_scoped_history_targets() -> None:
    makefile = _text("Makefile")

    for retired in ("v2-run:", "v2-ladder:", "v2-serve:", "scratch/tools/workflow_v2.py"):
        assert retired not in makefile
    assert "-m scripts.read_v2_history" in makefile
    for variable in ("V2_TENANT", "V2_PROJECT", "V2_WORKSPACE", "V2_OWNER", "V2_OUTPUT"):
        assert variable in makefile
