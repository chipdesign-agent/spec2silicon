"""Verification Task v3 路由：权限、审计、ETag、幂等与 Run 绑定。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, cast
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.unified_runs import register_unified_run_routes
from app.api.v3.verification_tasks import register_verification_task_routes
from app.design.models import DesignRecord
from app.errors import ChipDesignError, ConflictError, ResourceNotFoundError
from app.models.design_snapshot import ToolchainProfile
from app.security.authorization import (
    Action,
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.verification.task_models import (
    VerificationPlanBody,
    VerificationPlanVersionRecord,
    VerificationTaskRecord,
    VerificationTaskStatus,
    VerificationTaskSummary,
)
from app.verification.task_service import VerificationTaskService
from app.workflow.unified.models import LaunchSpec, LogicalRun, RunState
from app.workflow.unified.profiles import DEFAULT_RESOURCES, SIMULATION_PROFILE, ManagedRunSubmission
from app.workflow.unified.runs import LogicalRunStore, Submission

ACTOR = "user:alice"
NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
BASE = "/api/v3/workspaces/acme/chip/main"
DESIGNS = f"{BASE}/designs"
DESIGN_ID = "b" * 32
TASK_ID = "a" * 32
PLAN_ID = "c" * 32
REVISION_ID = "e" * 32
RUN_ID = "d" * 32


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


def _task() -> VerificationTaskRecord:
    return VerificationTaskRecord(
        task_id=TASK_ID, scope=_scope(), design_id=DESIGN_ID, task_key="fifo-main",
        name="FIFO main", description="", status=VerificationTaskStatus.OPEN, version=1,
        checksum="sha256:" + "1" * 64, created_by=ACTOR, created_at=NOW,
        updated_by=ACTOR, updated_at=NOW,
    )


def _plan() -> VerificationPlanVersionRecord:
    body = VerificationPlanBody(
        profile=SIMULATION_PROFILE, profile_version=1, resources=DEFAULT_RESOURCES,
        top_module="fifo", accept_clamp=False,
    )
    return VerificationPlanVersionRecord(
        plan_version_id=PLAN_ID, task_id=TASK_ID, scope=_scope(), design_id=DESIGN_ID,
        version=1, body=body, checksum=body.checksum, message="initial",
        created_by=ACTOR, created_at=NOW,
    )


def _summary() -> VerificationTaskSummary:
    return VerificationTaskSummary(task=_task(), latest_plan_version_id=PLAN_ID, latest_plan_version=1)


def _run() -> LogicalRun:
    plan = _plan()
    return LogicalRun(
        run_id=RUN_ID, scope=_scope(), design_id=DESIGN_ID, design_revision_id=REVISION_ID,
        snapshot_hash="sha256:" + "2" * 64, binding_checksum="sha256:" + "3" * 64,
        workflow_id=SIMULATION_PROFILE, workflow_version=1, workflow_sha256="sha256:" + "4" * 64,
        spec=LaunchSpec(
            runtime_profile=SIMULATION_PROFILE, runtime_profile_version=1,
            approved_toolchain=ToolchainProfile(), requested_resources=DEFAULT_RESOURCES,
            approved_resources=DEFAULT_RESOURCES, top_module="fifo",
        ),
        actor=ACTOR, state=RunState.QUEUED, generation=0, created_at=NOW,
        verification_task_id=TASK_ID, verification_plan_version_id=PLAN_ID,
        verification_plan_version=1, verification_plan_checksum=plan.checksum,
    )


class _Directory:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return (RoleBinding(scope=_scope(), role=Role.DEVELOPER),) if subject == ACTOR else ()

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return WorkspaceVisibility.PRIVATE if scope == _scope() else None

    def scope_exists(self, scope: ResourceScope) -> bool:
        return scope == _scope()

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


class _Spaces:
    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        assert (tenant, project, workspace) == ("acme", "chip", "main")
        return _scope()


@contextmanager
def _client(*, role: Role = Role.DEVELOPER, with_runs: bool = False,
            cursor_key: bytes | None = None) -> Iterator[
    tuple[TestClient, Mock, Mock, _Directory, Mock]
]:
    scope = _scope()
    binding = RoleBinding(scope=scope, role=role)
    principal = Principal(
        subject=ACTOR, kind=PrincipalKind.USER, issuer="https://idp", bindings=(binding,)
    )
    directory = _Directory()
    context = EnterpriseContext(
        settings=EnterpriseSettings(), database=cast(Any, None), directory=cast(Any, directory),
        spaces=cast(Any, _Spaces()), sessions=cast(Any, None), authz=AuthorizationService(directory),
        tokens=cast(Any, None), artifacts=cast(Any, None), legacy=cast(Any, None), oidc=None,
        local_tokens=cast(Any, None),
    )
    service = Mock(spec=VerificationTaskService)
    runs = Mock(spec=LogicalRunStore)
    submissions = Mock(spec=ManagedRunSubmission)
    service.get_for_scope.return_value = _task()
    service.summary.return_value = _summary()
    service.list.return_value = (_summary(),)
    service.list_workspace.return_value = ((_summary(),), 1, False)
    service.get_plan.return_value = _plan()
    service.list_plans.return_value = (_plan(),)
    app = FastAPI()
    register_verification_task_routes(app, service=service, runs=runs, cursor_key=cursor_key)
    if with_runs:
        register_unified_run_routes(
            app, runs=runs, submissions=submissions, orchestrator=Mock(), attempts=Mock(),
            manifests=Mock(), executions=Mock(),
        )

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="local")
    with TestClient(app) as client:
        yield client, service, runs, directory, submissions


def _plan_payload(**updates: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "profile": SIMULATION_PROFILE, "profile_version": 1,
        "resources": DEFAULT_RESOURCES.model_dump(), "top_module": "fifo",
        "accept_clamp": False, "message": "initial",
    }
    payload.update(updates)
    return payload


def test_task_create_list_detail_and_audit() -> None:
    with _client() as (client, service, _, directory, _):
        service.create.return_value = (_task(), _plan())
        created = client.post(
            f"{DESIGNS}/{DESIGN_ID}/tasks",
            json={
                "task_key": "fifo-main", "name": "FIFO main", "initial_message": "initial",
                "initial_plan": {key: value for key, value in _plan_payload().items() if key != "message"},
            },
            headers={"X-Request-ID": "task-create"},
        )
        assert created.status_code == 201, created.text
        assert created.headers["etag"] == '"1"'
        assert created.json()["initial_plan"]["plan_version_id"] == PLAN_ID
        assert created.json()["task"]["latest_run_href"] is None
        assert service.create.call_args.kwargs["initial_plan"] == _plan().body
        assert client.get(f"{DESIGNS}/{DESIGN_ID}/tasks").json()["total"] == 1
        detail = client.get(f"{DESIGNS}/{DESIGN_ID}/tasks/{TASK_ID}")
        assert detail.status_code == 200 and detail.headers["etag"] == '"1"'
        assert any(
            event.action is Action.MANAGE_VERIFICATION_TASK and event.outcome.value == "allowed"
            and event.request_id == "task-create" for event in directory.events
        )


def test_workspace_task_index_is_scope_wide_filtered_and_signed_paginated() -> None:
    with _client(cursor_key=b"c" * 32) as (client, service, _, _, _):
        service.list_workspace.return_value = ((_summary(),), 2, True)
        first = client.get(
            f"{BASE}/tasks?design_id={DESIGN_ID}&include_archived=true&limit=1"
        )
        assert first.status_code == 200, first.text
        payload = first.json()
        assert payload["total"] == 2
        assert payload["has_more"] is True and payload["complete"] is False
        assert payload["filters"] == {
            "design_id": DESIGN_ID, "include_archived": True, "limit": 1,
        }
        assert service.list_workspace.call_args.kwargs["design_id"] == DESIGN_ID

        cursor = payload["next_cursor"]
        service.list_workspace.return_value = ((_summary(),), 2, False)
        second = client.get(
            f"{BASE}/tasks?design_id={DESIGN_ID}&include_archived=true&limit=1&cursor={cursor}"
        )
        assert second.status_code == 200, second.text
        position = service.list_workspace.call_args.kwargs
        assert position["after_task_id"] == TASK_ID
        assert position["after_updated_at"] == NOW
        assert second.json()["complete"] is True

        mismatched_filters = client.get(
            f"{BASE}/tasks?design_id={DESIGN_ID}&include_archived=false&limit=1&cursor={cursor}"
        )
        assert mismatched_filters.status_code == 422


def test_workspace_task_index_without_cursor_key_reports_truncated_first_page() -> None:
    with _client() as (client, service, _, _, _):
        service.list_workspace.return_value = ((_summary(),), 2, True)
        response = client.get(f"{BASE}/tasks?limit=1")

        assert response.status_code == 200, response.text
        assert response.json()["next_cursor"] is None
        assert response.json()["has_more"] is False
        assert response.json()["complete"] is False
        assert response.json()["total"] == 2

        rejected_cursor = client.get(f"{BASE}/tasks?limit=1&cursor=unsigned")
        assert rejected_cursor.status_code == 500
        service.list_workspace.assert_called_once()


def test_task_patch_requires_if_match_and_returns_new_etag() -> None:
    with _client() as (client, service, _, _, _):
        missing = client.patch(
            f"{DESIGNS}/{DESIGN_ID}/tasks/{TASK_ID}",
            json={"name": "FIFO", "description": "", "status": "open"},
        )
        assert missing.status_code == 422 and "If-Match" in missing.json()["message"]
        service.update.assert_not_called()

        service.update.side_effect = ConflictError("stale", expected=1, actual=2)
        stale = client.patch(
            f"{DESIGNS}/{DESIGN_ID}/tasks/{TASK_ID}",
            json={"name": "FIFO", "description": "", "status": "archived"},
            headers={"If-Match": '"1"'},
        )
        assert stale.status_code == 409 and stale.json()["context"]["actual"] == 2

        service.update.side_effect = None
        service.summary.return_value = VerificationTaskSummary(
            task=VerificationTaskRecord(
                **{**_task().__dict__, "status": VerificationTaskStatus.ARCHIVED, "version": 2}
            )
        )
        archived = client.patch(
            f"{DESIGNS}/{DESIGN_ID}/tasks/{TASK_ID}",
            json={"name": "FIFO", "description": "", "status": "archived"},
            headers={"If-Match": "1"},
        )
        assert archived.status_code == 200 and archived.headers["etag"] == '"2"'
        assert archived.json()["status"] == "archived"


def test_viewer_can_read_but_cannot_create_update_or_append_plan() -> None:
    with _client(role=Role.VIEWER) as (client, service, _, directory, _):
        assert client.get(f"{DESIGNS}/{DESIGN_ID}/tasks").status_code == 200
        assert client.get(f"{BASE}/tasks").status_code == 200
        assert client.get(f"{BASE}/tasks/{TASK_ID}/plan-versions").status_code == 200
        denied = client.post(
            f"{DESIGNS}/{DESIGN_ID}/tasks", json={"task_key": "fifo", "name": "FIFO"}
        )
        assert denied.status_code == 403 and denied.json()["code"] == "ACCESS_DENIED"
        assert client.patch(
            f"{DESIGNS}/{DESIGN_ID}/tasks/{TASK_ID}",
            json={"name": "FIFO", "description": "", "status": "open"}, headers={"If-Match": "1"},
        ).status_code == 403
        assert client.post(
            f"{BASE}/tasks/{TASK_ID}/plan-versions", json=_plan_payload()
        ).status_code == 403
        service.create.assert_not_called()
        service.update.assert_not_called()
        service.append_plan.assert_not_called()
        assert directory.events[-1].action is Action.MANAGE_VERIFICATION_TASK
        assert directory.events[-1].outcome.value == "denied"


def test_cross_design_scope_and_plan_references_are_404_without_probing() -> None:
    with _client() as (client, service, runs, _, _):
        service.summary.side_effect = ResourceNotFoundError("Verification Task 不存在")
        assert client.get(f"{DESIGNS}/{DESIGN_ID}/tasks/{TASK_ID}").status_code == 404
        other_design = client.get(f"{DESIGNS}/{'0' * 32}/tasks/{TASK_ID}")
        assert other_design.status_code == 404

        service.summary.side_effect = None
        service.get_for_scope.side_effect = ResourceNotFoundError("Verification Task 不存在")
        assert client.get(f"{BASE}/tasks/{TASK_ID}/plan-versions").status_code == 404
        service.get_plan.assert_not_called()
        runs.list_for_task.assert_not_called()

        foreign = client.get("/api/v3/workspaces/other/chip/main/designs")
        assert foreign.status_code == 404


def test_plan_append_reports_content_idempotency_and_rejects_extra_fields() -> None:
    with _client() as (client, service, _, _, _):
        service.append_plan.return_value = (_plan(), True)
        created = client.post(f"{BASE}/tasks/{TASK_ID}/plan-versions", json=_plan_payload())
        assert created.status_code == 201 and created.json()["created"] is True
        service.append_plan.return_value = (_plan(), False)
        replay = client.post(
            f"{BASE}/tasks/{TASK_ID}/plan-versions", json=_plan_payload(message="another")
        )
        assert replay.status_code == 200 and replay.json()["created"] is False
        assert replay.json()["plan"]["plan_version_id"] == PLAN_ID
        assert client.post(
            f"{BASE}/tasks/{TASK_ID}/plan-versions", json=_plan_payload(version=99)
        ).status_code == 422
        assert service.append_plan.call_count == 2


def test_task_run_history_uses_exact_task_design_scope_query() -> None:
    with _client() as (client, _, runs, _, _):
        runs.list_for_task.return_value = (_run(),)
        response = client.get(f"{BASE}/tasks/{TASK_ID}/runs", params={"limit": 7})
        assert response.status_code == 200, response.text
        assert response.json()[0]["verification_plan_version"] == 1
        runs.list_for_task.assert_called_once_with(
            scope=_scope(), design_id=DESIGN_ID, task_id=TASK_ID, limit=7
        )


def test_run_submit_requires_paired_revision_and_verification_references() -> None:
    with _client(with_runs=True) as (client, _, _, _, submissions):
        base = _plan_payload()
        base.pop("message")
        base["design_revision_id"] = REVISION_ID
        headers = {"Idempotency-Key": "task-run-1"}
        incomplete = client.post(
            f"{DESIGNS}/{DESIGN_ID}/runs", json={**base, "verification_task_id": TASK_ID},
            headers=headers,
        )
        assert incomplete.status_code == 422
        submissions.submit.assert_not_called()

        missing_revision = client.post(
            f"{DESIGNS}/{DESIGN_ID}/runs",
            json={key: value for key, value in base.items() if key != "design_revision_id"},
            headers=headers,
        )
        assert missing_revision.status_code == 409
        submissions.submit.assert_not_called()

        submissions.submit.return_value = Submission(_run(), True)
        created = client.post(
            f"{DESIGNS}/{DESIGN_ID}/runs",
            json={**base, "verification_task_id": TASK_ID, "verification_plan_version_id": PLAN_ID},
            headers=headers,
        )
        assert created.status_code == 202, created.text
        assert created.json()["run"]["verification_task_id"] == TASK_ID
        assert submissions.submit.call_args.kwargs["verification_plan_version_id"] == PLAN_ID

        submissions.submit.side_effect = ConflictError("Run 参数与 Verification Plan 不一致")
        conflict = client.post(
            f"{DESIGNS}/{DESIGN_ID}/runs",
            json={**base, "verification_task_id": TASK_ID, "verification_plan_version_id": PLAN_ID,
                  "accept_clamp": True},
            headers={"Idempotency-Key": "task-run-2"},
        )
        assert conflict.status_code == 409


def test_viewer_cannot_create_task_bound_run() -> None:
    with _client(role=Role.VIEWER, with_runs=True) as (client, _, _, _, submissions):
        payload = {
            **_plan_payload(), "design_revision_id": REVISION_ID,
            "verification_task_id": TASK_ID, "verification_plan_version_id": PLAN_ID,
        }
        payload.pop("message")
        denied = client.post(
            f"{DESIGNS}/{DESIGN_ID}/runs", json=payload, headers={"Idempotency-Key": "denied"}
        )
        assert denied.status_code == 403
        submissions.submit.assert_not_called()


def test_design_fixture_is_workspace_scoped() -> None:
    # 锁定测试数据的归属，避免路由测试意外把 Task 挂到别的 Design。
    design = DesignRecord(
        design_id=DESIGN_ID, scope=_scope(), design_key="fifo", source="user", status="active",
        display_name="FIFO", top_module="fifo", head_revision_id=None, head_seq=0,
        draft_version=0, draft_checksum=None, created_by=ACTOR, created_at=NOW, updated_at=NOW,
    )
    assert design.scope == _scope()
