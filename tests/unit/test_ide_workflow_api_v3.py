"""IDE 工作流路由：CAS 前置条件、结构/环境分栏、发布只读草稿 head、绑定 bootstrap。

域语义（图校验、指针复核、去重）在 ``tests/unit/test_verification_workflow_models.py``
与 ``tests/integration/test_verification_plan_mysql.py`` 里盯；这里只盯控制器不该越过的
边界：客户端传不进 DAG（红线 3）、空头也能拿到合法 ETag（不需要初始化端点）、
越权与跨作用域不泄露存在性、审计真的落了下来。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock

from fastapi import FastAPI

from app.api.v3.ide_contract import IDE_MEDIA_TYPE
from app.api.v3.ide_previews import register_ide_preview_routes
from app.api.v3.ide_profiles import register_ide_profile_routes
from app.api.v3.ide_workflows import register_ide_workflow_routes
from app.api.v3.verification_tasks import register_verification_task_routes
from app.errors import ConflictError, ResourceNotFoundError
from app.security.authorization import Action, AuditOutcome
from app.security.scope import Role
from app.verification.plan_models import PlanInputPin
from app.verification.preflight_service import VerificationPreflightService
from app.verification.profile_service import SimulatorProfileService
from app.verification.task_models import VerificationTaskRecord, VerificationTaskStatus
from app.verification.task_service import VerificationTaskService
from app.verification.workflow_models import (
    COMPILER_VERSION,
    Diagnostic,
    TaskBindingRecord,
    WorkflowDraftRecord,
    WorkflowGraph,
    capability_catalogue,
)
from app.verification.workflow_service import (
    VerificationWorkflowService,
    WorkflowValidationReport,
)
from app.workflow.unified.runs import LogicalRunStore
from tests.support.ide_api import ACTOR, BASE, CURSOR_KEY, ide_client, workspace_scope

# 复用领域单测的图与旁表夹具，避免同一份正文在两个文件里各写一遍。
from tests.unit.test_verification_preflight import _binding, _pin, _workflow  # noqa: PLC2701

TASK_ID = "a" * 32
OTHER_TASK = "1" * 32
DESIGN_ID = "b" * 32
PLAN_ID = "c" * 32
REVISION_ID = "d" * 32
WVER_ID = "e" * 32
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
ETAG = re.compile(r'^"ide-v1-[0-9a-f]{64}"$')
ROOT = "/api/v3/workspaces/{tenant}/{project}/{workspace}"
TASK_TEMPLATE = f"{ROOT}/tasks/{{task_id}}"
TASK = f"{BASE}/tasks/{TASK_ID}"
DRAFT = f"{TASK}/workflow/draft"
VERSIONS = f"{TASK}/workflow/versions"
PLANS = f"{TASK}/plan-versions"
STALE = '"ide-v1-' + "0" * 64 + '"'


def _scope() -> Any:
    return workspace_scope()


def _task() -> VerificationTaskRecord:
    return VerificationTaskRecord(
        task_id=TASK_ID, scope=_scope(), design_id=DESIGN_ID, task_key="fifo-main",
        name="FIFO main", description="", status=VerificationTaskStatus.OPEN, version=1,
        checksum="sha256:" + "1" * 64, created_by=ACTOR, created_at=NOW,
        updated_by=ACTOR, updated_at=NOW,
    )


def _graph(kinds: tuple[str, ...] = ("lint", "simulation")) -> WorkflowGraph:
    return WorkflowGraph.model_validate(
        {"nodes": [{"id": kind, "kind": kind} for kind in kinds], "data_edges": []}
    )


def _draft(kinds: tuple[str, ...] = ("lint", "simulation"), *, version: int = 3
           ) -> WorkflowDraftRecord:
    graph = _graph(kinds)
    return WorkflowDraftRecord(
        task_id=TASK_ID, scope=_scope(), design_id=DESIGN_ID, version=version, graph=graph,
        checksum=graph.checksum, base_version=version - 1, message="wip", created_by=ACTOR,
        created_at=NOW,
    )


def _report(*, valid: bool = True, blocked: tuple[dict[str, str], ...] = ()
            ) -> WorkflowValidationReport:
    return WorkflowValidationReport(
        valid=valid,
        errors=() if valid else (Diagnostic("missing_simulation", "error", "缺少 simulation 节点"),),
        warnings=(Diagnostic("no_formal", "warning", "没有形式验证节点"),),
        blocked=blocked, node_count=2, edge_count=0,
        dag_checksum="sha256:" + "7" * 64, batches=(("lint", "simulation"),),
    )


def _record(**updates: object) -> TaskBindingRecord:
    fields: dict[str, object] = {
        "task_id": TASK_ID, "scope": _scope(), "design_id": DESIGN_ID,
        "revision_id": REVISION_ID, "plan_version_id": PLAN_ID,
        "workflow_version_id": WVER_ID, "simulator_profile_id": None, "binding_version": 2,
        "checksum": "sha256:" + "9" * 64, "updated_by": ACTOR, "updated_at": NOW,
    }
    fields.update(updates)
    return TaskBindingRecord(**fields)  # type: ignore[arg-type]


def build(*, cursor_key: bytes | None = CURSOR_KEY, evolution=None) -> tuple[FastAPI, Mock, Mock]:
    app = FastAPI()
    workflows = Mock(spec=VerificationWorkflowService)
    tasks = Mock(spec=VerificationTaskService)
    tasks.get_for_scope.return_value = _task()
    workflows.validate.return_value = _report()
    register_ide_workflow_routes(app, workflows=workflows, tasks=tasks, cursor_key=cursor_key, evolution=evolution)
    return app, workflows, tasks


def _head_tag(client: Any, workflows: Mock, head: WorkflowDraftRecord) -> str:
    """读一次草稿拿 ETag：前置条件必须由服务端算，测试不许自己拼摘要。"""

    workflows.get_draft.return_value = head
    return client.get(DRAFT).headers["etag"]


# ---------------------------------------------------------------------- 草稿


def test_draft_absent_still_carries_usable_etag() -> None:
    app, workflows, _ = build()
    workflows.get_draft.return_value = None
    with ide_client(app) as (client, directory):
        got = client.get(DRAFT, headers={"X-Request-ID": "draft-absent"})
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["version"] == 0 and body["graph"] is None
        assert body["validation"] is None, "没有草稿就不该编出一份校验结论"
        assert ETAG.match(got.headers["etag"]), got.headers.get("etag")
        assert got.headers["content-type"].startswith("application/vnd.chipdesign.ide.v1+json")
        # 审计只覆盖 AUDITED_ACTIONS：私有工作区内的普通读不属于其中，不能编造一条「已留痕」。
        assert directory.actions() == []


def test_draft_read_projects_graph_and_splits_structure_from_environment() -> None:
    app, workflows, _ = build()
    blocked = ({"node_id": "formal", "kind": "formal", "reason": "capability_unknown",
                "message": "尚未探测"},)
    workflows.get_draft.return_value = _draft(("lint", "simulation", "formal"))
    workflows.validate.return_value = _report(valid=True, blocked=blocked)
    with ide_client(app) as (client, _):
        body = client.get(DRAFT).json()
        assert {node["id"] for node in body["graph"]["nodes"]} == {"lint", "simulation", "formal"}
        validation = body["validation"]
        assert validation["valid"] is True, "环境没接通不能把用户的图判红"
        assert validation["warnings"][0]["code"] == "no_formal"
        assert validation["blocked"] and validation["blocked"][0]["reason"] == "capability_unknown"


def test_draft_write_requires_if_match_and_forwards_empty_head_checksum() -> None:
    app, workflows, _ = build()
    workflows.get_draft.return_value = None
    workflows.save_draft.return_value = (_draft(), True)
    with ide_client(app) as (client, directory):
        payload = {"schema": 1, "graph": {"nodes": [{"id": "lint", "kind": "lint"}]}}
        assert client.put(DRAFT, json=payload).status_code == 428
        assert client.put(DRAFT, json=payload, headers={"If-Match": STALE}).status_code == 412
        workflows.save_draft.assert_not_called(), "前置条件没过就不能落库"
        saved = client.put(DRAFT, json=payload,
                           headers={"If-Match": client.get(DRAFT).headers["etag"]})
        assert saved.status_code == 200, saved.text
        # 空 head 的真实 CAS 前置条件是存储里的空串，不是 DTO 用来算 ETag 的占位摘要。
        assert workflows.save_draft.call_args.kwargs["expected_checksum"] == ""
        assert workflows.save_draft.call_args.kwargs["expected_version"] == 0
        assert workflows.save_draft.call_args.kwargs["actor"] == ACTOR
        assert [event.action for event in directory.events][-1] is Action.MANAGE_VERIFICATION_TASK


def test_draft_write_rejects_malformed_graph_shape() -> None:
    app, workflows, _ = build()
    workflows.get_draft.return_value = None
    with ide_client(app) as (client, _):
        bad = client.put(DRAFT, json={"schema": 1, "graph": {"nodes": [{"kind": "lint"}]}},
                         headers={"If-Match": client.get(DRAFT).headers["etag"]})
        assert bad.status_code == 422, bad.text
        workflows.save_draft.assert_not_called()


def test_draft_write_forbidden_for_viewer() -> None:
    app, workflows, _ = build()
    workflows.get_draft.return_value = None
    with ide_client(app, role=Role.VIEWER) as (client, directory):
        denied = client.put(DRAFT, json={"schema": 1,
                                        "graph": {"nodes": [{"id": "lint", "kind": "lint"}]}},
                            headers={"If-Match": client.get(DRAFT).headers["etag"]})
        assert denied.status_code == 403, denied.text
        workflows.save_draft.assert_not_called()
        # 拒绝记录只能来自审计过的写动作：读不会替它顶包。
        assert directory.actions()[-1] is Action.MANAGE_VERIFICATION_TASK
        assert directory.events[-1].outcome is AuditOutcome.DENIED


# ---------------------------------------------------------------- 校验与发布


def test_evolution_preview_requires_current_head_and_does_not_publish(monkeypatch) -> None:
    evolution = Mock()
    evolution.propose.return_value = {
        "base_checksum": _draft().checksum, "history": [], "generator_policy": "conservative",
        "ranking_policy": "smallest-extension", "candidates": [], "rejected": 1,
    }
    app, workflows, _ = build(evolution=evolution)
    monkeypatch.setattr("app.api.v3.ide_workflows.build_llm", Mock())
    url = DRAFT.removesuffix("/draft") + "/evolve"
    payload = {"revision_id": REVISION_ID, "history_run_ids": ["a" * 32], "objective": "Add diagnostics"}
    with ide_client(app) as (client, _):
        tag = _head_tag(client, workflows, _draft())
        assert client.post(url, json=payload, headers={"If-Match": STALE}).status_code == 412
        evolution.propose.assert_not_called()
        response = client.post(url, json=payload, headers={"If-Match": tag})
        assert response.status_code == 200, response.text
        assert response.json()["ranking_policy"] == "smallest-extension"
    workflows.save_draft.assert_not_called()
    workflows.publish.assert_not_called()


def test_validate_without_graph_uses_stored_head_and_writes_nothing() -> None:
    app, workflows, _ = build()
    head = _draft()
    workflows.require_draft.return_value = head
    workflows.validate.return_value = _report(valid=False)
    with ide_client(app) as (client, _):
        got = client.post(f"{TASK}/workflow/validate", json={"schema": 1})
        assert got.status_code == 200, got.text
        assert got.json()["valid"] is False
        assert got.json()["errors"][0]["code"] == "missing_simulation"
        workflows.validate.assert_called_once_with(head.graph)
        workflows.save_draft.assert_not_called()
        workflows.publish.assert_not_called()


def test_publish_only_uses_server_head_and_maps_replay_to_200() -> None:
    app, workflows, _ = build()
    head = _draft()
    version = _workflow(("lint", "simulation"))
    workflows.require_draft.return_value = head
    workflows.publish.return_value = (version, True, _report())
    with ide_client(app) as (client, _):
        tag = _head_tag(client, workflows, head)
        ok = client.post(VERSIONS, json={"schema": 1, "message": "v1"}, headers={"If-Match": tag})
        assert ok.status_code == 201, ok.text
        assert workflows.publish.call_args.kwargs["graph"] is head.graph
        assert workflows.publish.call_args.kwargs["expected_checksum"] == head.checksum
        body = ok.json()
        assert body["created"] is True
        assert body["version"]["workflow_version_id"] == WVER_ID
        assert set(body["version"]["stages"]) == {"lint", "simulation"}
        assert body["version"]["graph"]["nodes"]

        workflows.publish.return_value = (version, False, _report())
        replay = client.post(VERSIONS, json={"schema": 1, "message": "v1"}, headers={"If-Match": tag})
        assert replay.status_code == 200, replay.text
        assert replay.json()["created"] is False, "语义相同的重放不能伪装成新版本"


def test_publish_conflict_is_409_and_stale_match_is_412() -> None:
    app, workflows, _ = build()
    head = _draft()
    workflows.require_draft.return_value = head
    workflows.publish.side_effect = ConflictError("已经有更新的草稿")
    with ide_client(app) as (client, _):
        tag = _head_tag(client, workflows, head)
        assert client.post(VERSIONS, json={"schema": 1}, headers={"If-Match": tag}).status_code == 409
        assert client.post(VERSIONS, json={"schema": 1}, headers={"If-Match": STALE}).status_code == 412


def test_publish_forbidden_for_viewer() -> None:
    app, workflows, _ = build()
    with ide_client(app, role=Role.VIEWER) as (client, _):
        denied = client.post(VERSIONS, json={"schema": 1})
        assert denied.status_code == 403, denied.text
        workflows.publish.assert_not_called()


# ------------------------------------------------------------------ 版本列表


def test_version_page_signs_cursor_and_binds_it_to_task() -> None:
    app, workflows, _ = build()
    first = _workflow(("lint", "simulation"))
    second = _workflow(("simulation", "synthesis"))
    workflows.list_versions.return_value = (first, second, first)
    with ide_client(app) as (client, _):
        page = client.get(f"{VERSIONS}?limit=2")
        assert page.status_code == 200, page.text
        body = page.json()
        assert body["has_more"] is True and len(body["items"]) == 2
        assert body["items"][0]["node_count"] == 2
        assert "graph" not in body["items"][0], "列表不搬 DAG 正文"
        cursor = body["next_cursor"]
        assert client.get(f"{VERSIONS}?limit=2&cursor={cursor}").status_code == 200
        # 游标绑定了 Task 身份：换 Task 继续翻必须重来，不能跨集合续翻。
        hijacked = client.get(f"{BASE}/tasks/{OTHER_TASK}/workflow/versions"
                              f"?limit=2&cursor={cursor}")
        assert hijacked.status_code == 422, hijacked.text


def test_version_list_without_cursor_key_is_configuration_error() -> None:
    app, workflows, _ = build(cursor_key=None)
    workflows.list_versions.return_value = ()
    with ide_client(app) as (client, _):
        got = client.get(VERSIONS)
        assert got.status_code == 500, got.text
        assert got.json()["code"] == "CONFIGURATION_ERROR"
        workflows.list_versions.assert_not_called()


def test_version_detail_and_missing_version() -> None:
    app, workflows, _ = build()
    workflows.get_version.return_value = _workflow(("lint", "simulation"))
    with ide_client(app) as (client, _):
        got = client.get(f"{VERSIONS}/{WVER_ID}")
        assert got.status_code == 200, got.text
        assert got.json()["compiler_version"] == COMPILER_VERSION
        assert got.json()["dag_checksum"].startswith("sha256:")
        workflows.get_version.side_effect = ResourceNotFoundError("版本不存在")
        assert client.get(f"{VERSIONS}/{'9' * 32}").status_code == 404


def test_capabilities_expose_readiness_from_probe() -> None:
    app, workflows, _ = build()
    ready = {"lint", "simulation"}
    workflows.capabilities.return_value = tuple(
        {**item, "readiness": "ready" if item["kind"] in ready else "unknown"}
        for item in capability_catalogue()
    )
    with ide_client(app) as (client, _):
        body = client.get(f"{TASK}/workflow/capabilities").json()
        assert body["compiler_version"] == COMPILER_VERSION
        assert len(body["items"]) == len(capability_catalogue())
        assert {item["kind"] for item in body["items"] if item["readiness"] == "ready"} == ready
        assert any(item["readiness"] == "unknown" for item in body["items"]), "没探测过不能报 ready"


# -------------------------------------------------------- Task 绑定与完整输入


def test_binding_bootstrap_etag_allows_first_put_without_initialization() -> None:
    app, workflows, _ = build()
    # 两次读（GET 投影、PUT 前置校验）都看到空指针，才能证明「第一次 PUT 不需初始化端点」。
    workflows.get_binding.return_value = None
    workflows.set_binding.return_value = _record()
    with ide_client(app) as (client, _):
        empty = client.get(f"{TASK}/binding")
        assert empty.status_code == 200, empty.text
        assert empty.json()["binding_version"] == 0
        assert all(empty.json()[key] is None for key in
                   ("revision_id", "plan_version_id", "workflow_version_id",
                    "simulator_profile_id"))
        payload = {"schema": 1, "revision_id": REVISION_ID, "plan_version_id": PLAN_ID,
                   "workflow_version_id": WVER_ID}
        put = client.put(f"{TASK}/binding", json=payload, headers={"If-Match": empty.headers["etag"]})
        assert put.status_code == 200, put.text
        assert workflows.set_binding.call_args.kwargs["expected_version"] == 0
        assert put.json()["revision_id"] == REVISION_ID
        assert put.headers["etag"] != empty.headers["etag"], "绑定变了 ETag 必须跟着变"


def test_binding_put_requires_revision_and_rejects_stale_version() -> None:
    app, workflows, _ = build()
    workflows.get_binding.return_value = _record()
    with ide_client(app) as (client, _):
        tag = client.get(f"{TASK}/binding").headers["etag"]
        assert client.put(f"{TASK}/binding", json={"schema": 1},
                          headers={"If-Match": tag}).status_code == 422, "revision_id 必填"
        assert client.put(f"{TASK}/binding", json={"schema": 1, "revision_id": REVISION_ID},
                          headers={"If-Match": STALE}).status_code == 412
        workflows.set_binding.assert_not_called()


def test_plan_full_input_absent_is_404_not_invented() -> None:
    app, workflows, _ = build()
    workflows.get_plan_pin.return_value = None
    with ide_client(app) as (client, _):
        got = client.get(f"{PLANS}/{PLAN_ID}/full-input")
        assert got.status_code == 404, got.text
        assert got.json()["code"] == "RESOURCE_NOT_FOUND"


def test_plan_full_input_put_replays_without_second_row() -> None:
    app, workflows, _ = build()
    pin: PlanInputPin = _pin()
    record = _binding(pin)
    workflows.get_plan_pin.return_value = record
    payload = {"schema": 2, "pin": pin.model_dump(mode="json", by_alias=True)}
    with ide_client(app) as (client, _):
        workflows.pin_plan.return_value = (record.plan_binding_id, True)
        created = client.put(f"{PLANS}/{PLAN_ID}/full-input", json=payload)
        assert created.status_code == 201, created.text
        assert created.json()["created"] is True
        assert created.json()["binding"]["pin"]["revision_id"] == pin.revision_id
        assert created.json()["binding"]["checksum"] == record.checksum
        workflows.pin_plan.return_value = (record.plan_binding_id, False)
        replay = client.put(f"{PLANS}/{PLAN_ID}/full-input", json=payload)
        assert replay.status_code == 200, replay.text
        assert replay.json()["created"] is False


def test_cross_scope_task_is_404_without_leaking_or_writing() -> None:
    app, workflows, tasks = build()
    tasks.get_for_scope.side_effect = ResourceNotFoundError("Task 不在当前作用域")
    workflows.get_draft.return_value = None
    with ide_client(app) as (client, directory):
        got = client.get(DRAFT)
        assert got.status_code == 404, got.text
        assert got.json()["code"] == "RESOURCE_NOT_FOUND"
        # 跨作用域只说「不存在」，也不干读以外的事；未审计的读不进审计记录。
        assert directory.actions() == []
        workflows.save_draft.assert_not_called()


def test_ide_only_path_refuses_legacy_accept_without_inventing_a_contract() -> None:
    """这些 URL 上没有旧契约：不带 IDE Accept 只能 406，不得静默降级成通用 JSON。"""

    app, workflows, _ = build()
    workflows.get_draft.return_value = None
    with ide_client(app) as (client, _):
        for accept in ("application/json", "application/vnd.chipdesign.ide.v99+json"):
            rejected = client.get(DRAFT, headers={"Accept": accept})
            assert rejected.status_code == 406, (accept, rejected.text)
            assert rejected.headers["Vary"] == "Accept"
        workflows.get_draft.assert_not_called()


def test_legacy_v3_and_all_ide_routes_share_one_openapi_document() -> None:
    """四拨路由装进同一个 app：OpenAPI 组件名不得互相顶掉。"""

    app = FastAPI()
    tasks = Mock(spec=VerificationTaskService)
    register_verification_task_routes(app, service=tasks, runs=Mock(spec=LogicalRunStore))
    register_ide_workflow_routes(app, workflows=Mock(spec=VerificationWorkflowService),
                                 tasks=tasks, cursor_key=CURSOR_KEY)
    register_ide_profile_routes(app, profiles=Mock(spec=SimulatorProfileService),
                                operations=Mock(), cursor_key=CURSOR_KEY)
    register_ide_preview_routes(app, preflight=Mock(spec=VerificationPreflightService))
    document = app.openapi()
    # OpenAPI 的键是路径模板，不是测试里展开后的具体 id。
    for path in (f"{TASK_TEMPLATE}/workflow/draft", f"{TASK_TEMPLATE}/workflow/versions",
                 f"{TASK_TEMPLATE}/binding",
                 f"{TASK_TEMPLATE}/plan-versions/{{plan_version_id}}/full-input",
                 f"{ROOT}/simulator-profiles", f"{ROOT}/simulator-catalogue",
                 f"{ROOT}/designs/{{design_id}}/verification-previews"):
        assert path in document["paths"], path
    schemas = document["components"]["schemas"]
    assert "DiagnosticView" in schemas and "WorkflowDraftView" in schemas
    assert "SimulatorProfileCreateRequest" in schemas
    assert document["x-chipdesign-ide-media-type"] == IDE_MEDIA_TYPE
