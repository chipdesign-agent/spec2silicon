"""Verify 预检路由：两种 Plan 形状都能过 DTO、永不创建 Run、门槛按 CREATE_RUN 判。

预检本身的判定（clamp、assets、仿真证据守卫）在
``tests/unit/test_verification_preflight.py`` 里盯——这里直接复用它的真实服务，
只补控制器这一层：媒体类型、无副作用、无 ETag、越权与输入形状。
"""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

from fastapi import FastAPI

from app.api.v3.ide_previews import register_ide_preview_routes
from app.errors import ConflictError
from app.security.authorization import Action, AuditOutcome
from app.security.scope import Role
from app.verification.preflight_service import VerificationPreflightService
from tests.support.ide_api import BASE, ide_client

# 复用领域单测的真实服务装配，保证这里的报告不是手搓的字典。
from tests.unit.test_verification_preflight import (  # noqa: PLC2701
    DESIGN,
    PLAN,
    REVISION,
    TASK,
    PreflightState,
    build,
)

PREVIEWS = f"{BASE}/designs/{DESIGN}/verification-previews"
BODY: dict[str, Any] = {"schema": 1, "task_id": TASK, "plan_version_id": PLAN,
                        "design_revision_id": REVISION}


def service_app(service: VerificationPreflightService) -> FastAPI:
    app = FastAPI()
    register_ide_preview_routes(app, preflight=service)
    return app


def test_new_chain_preview_projects_full_input_and_never_creates_a_run() -> None:
    app = service_app(build(simulators=lambda: ["verilator"], stages=lambda: {"simulation"}))
    with ide_client(app) as (client, directory):
        got = client.post(PREVIEWS, json=BODY)
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["created_run"] is False, "预检不是提交，这个字段是给人看的证据"
        assert body["state"] in {state.value for state in PreflightState}
        assert body["task_id"] == TASK and body["plan_version_id"] == PLAN
        assert body["revision_id"] == REVISION
        assert body["workflow"]["workflow_version_id"]
        assert body["stages"], "阶段能力必须逐条展开，不能只给一个总结论"
        # 无 ETag：结论来自当下这次探测，缓存它等于缓存过期判定。
        assert "etag" not in got.headers
        assert got.headers["cache-control"] == "no-store" and got.headers["vary"] == "Accept"
        assert got.headers["content-type"].startswith("application/vnd.chipdesign.ide.v1+json")
        # 门槛与真实提交一致，而且留痕。
        assert directory.actions()[-1] is Action.CREATE_RUN
        assert directory.events[-1].outcome is AuditOutcome.ALLOWED
        assert directory.events[-1].target_type == "design"


def test_legacy_plan_preview_returns_blockers_instead_of_404() -> None:
    """旧 Plan 没有旁表行：照样给完整解释，不伪造 Revision，也不当成不存在。"""

    app = service_app(build(legacy=True, simulators=lambda: ["verilator"]))
    with ide_client(app) as (client, _):
        got = client.post(PREVIEWS, json=BODY)
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["state"] == PreflightState.BLOCKED.value
        assert body["revision_id"] == "", "无从确定的 Revision 保持空串，不编一个"
        assert "plan_input_missing" in {item["code"] for item in body["blockers"]}
        assert body["resources"]["legacy"] is True
        assert body["workflow"]["legacy_workflow_profile"] == "fifo-v1"
        assert body["created_run"] is False


def test_unprobed_environment_never_reports_ready() -> None:
    """没注入探测函数时只能给 unknown：页面显示「可以跑」必须有真实依据。"""

    app = service_app(build())
    with ide_client(app) as (client, _):
        body = client.post(PREVIEWS, json=BODY).json()
        assert body["state"] != PreflightState.READY.value
        assert {item["state"] for item in body["stages"]} <= {"ready", "unknown", "not_ready"}
        assert any(item["state"] == "unknown" for item in body["stages"])


def test_preview_forbidden_for_viewer() -> None:
    app = service_app(build())
    with ide_client(app, role=Role.VIEWER) as (client, directory):
        denied = client.post(PREVIEWS, json=BODY)
        assert denied.status_code == 403, denied.text
        assert directory.actions()[-1] is Action.CREATE_RUN
        assert directory.events[-1].outcome is AuditOutcome.DENIED


def test_preview_rejects_malformed_entity_ids() -> None:
    app = service_app(build())
    with ide_client(app) as (client, _):
        for bad in ("not-an-id", "A" * 32, ""):
            got = client.post(PREVIEWS, json={**BODY, "task_id": bad})
            assert got.status_code == 422, (bad, got.text)


def test_revision_mismatch_surfaces_as_conflict_not_500() -> None:
    service = Mock(spec=VerificationPreflightService)
    service.preview.side_effect = ConflictError("Revision 与 Plan 固定值不一致")
    app = service_app(service)
    with ide_client(app) as (client, _):
        got = client.post(PREVIEWS, json=BODY)
        assert got.status_code == 409, got.text
        assert got.json()["code"] == "CONFLICT"


def test_preview_without_ide_accept_is_refused() -> None:
    app = service_app(build())
    with ide_client(app) as (client, _):
        assert client.post(PREVIEWS, json=BODY,
                           headers={"Accept": "application/json"}).status_code == 406
