"""Verification Task / Plan 领域、作用域与只追加存储契约。"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import Mock

import pymysql
import pytest
from pydantic import ValidationError

from app.design.models import DesignRecord
from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.verification.task_models import (
    VerificationContext,
    VerificationPlanBody,
    VerificationPlanVersionRecord,
    VerificationTaskRecord,
    VerificationTaskStatus,
)
from app.verification.task_service import VerificationTaskService
from app.verification.task_store import VerificationTaskStore
from app.workflow.unified.models import LogicalRun, RunState

ACTOR = "user:alice"
NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
RESOURCES = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300)


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


def _body(**updates: object) -> VerificationPlanBody:
    payload: dict[str, object] = {
        "profile": "managed-simulation",
        "profile_version": 1,
        "resources": RESOURCES,
        "top_module": "fifo",
        "accept_clamp": False,
    }
    payload.update(updates)
    return VerificationPlanBody.model_validate(payload)


def _task_row(**updates: object) -> dict[str, object]:
    row: dict[str, object] = {
        "task_id": "a" * 32,
        "scope_key": _scope().scope_key,
        "scope_json": _scope().model_dump_json(),
        "design_id": "b" * 32,
        "task_key": "fifo-main",
        "name": "FIFO main",
        "description": "main verification",
        "status": "open",
        "version": 1,
        "checksum": text_bundle_digest({
            "task_key": "fifo-main", "name": "FIFO main",
            "description": "main verification", "status": "open",
        }),
        "created_by": ACTOR,
        "created_at": NOW.replace(tzinfo=None),
        "updated_by": ACTOR,
        "updated_at": NOW.replace(tzinfo=None),
    }
    row.update(updates)
    return row


def _plan_row(body: VerificationPlanBody | None = None, **updates: object) -> dict[str, object]:
    selected = body or _body()
    row: dict[str, object] = {
        "plan_version_id": "c" * 32,
        "task_id": "a" * 32,
        "scope_key": _scope().scope_key,
        "scope_json": _scope().model_dump_json(),
        "design_id": "b" * 32,
        "version": 1,
        "body_json": selected.model_dump_json(),
        "checksum": selected.checksum,
        "message": "initial",
        "created_by": ACTOR,
        "created_at": NOW.replace(tzinfo=None),
    }
    row.update(updates)
    return row


def _store() -> tuple[VerificationTaskStore, Mock]:
    database = Mock(spec=PlatformDatabase)
    database.ensure_unified_schema.return_value = None
    database.connection.return_value = nullcontext(object())
    database.transaction.return_value = nullcontext(object())
    return VerificationTaskStore(database), database


def _service(store: Mock, designs: Mock) -> VerificationTaskService:
    return VerificationTaskService(store, designs, workflow_keys={("managed-simulation", 1)})


def _design(status: str = "active") -> DesignRecord:
    return DesignRecord(
        design_id="b" * 32, scope=_scope(), design_key="fifo", source="user", status=status,
        display_name="FIFO", top_module="fifo", head_revision_id=None, head_seq=0,
        draft_version=0, draft_checksum=None, created_by=ACTOR, created_at=NOW, updated_at=NOW,
    )


def _plan_record(body: VerificationPlanBody | None = None) -> VerificationPlanVersionRecord:
    selected = body or _body()
    return VerificationPlanVersionRecord(
        plan_version_id="c" * 32, task_id="a" * 32, scope=_scope(), design_id="b" * 32,
        version=1, body=selected, checksum=selected.checksum, message="initial",
        created_by=ACTOR, created_at=NOW,
    )


def test_plan_checksum_is_canonical_and_message_is_not_content() -> None:
    first = _body()
    second = VerificationPlanBody.model_validate({
        "accept_clamp": False, "top_module": "fifo",
        "resources": {"timeout_s": 300, "memory_mib": 2048, "cpus": 1},
        "profile_version": 1, "profile": "managed-simulation",
    })
    assert first.checksum == second.checksum
    assert _body(accept_clamp=True).checksum != first.checksum
    assert _plan_record().checksum == first.checksum


def test_plan_record_rejects_checksum_tampering() -> None:
    with pytest.raises(ValueError, match="checksum"):
        VerificationPlanVersionRecord(
            plan_version_id="c" * 32, task_id="a" * 32, scope=_scope(), design_id="b" * 32,
            version=1, body=_body(), checksum="sha256:" + "0" * 64, message="",
            created_by=ACTOR, created_at=NOW,
        )


def test_task_checksum_covers_mutable_business_fields() -> None:
    row = _task_row()
    record = VerificationTaskRecord(
        task_id=str(row["task_id"]), scope=_scope(), design_id=str(row["design_id"]),
        task_key=str(row["task_key"]), name=str(row["name"]), description=str(row["description"]),
        status=VerificationTaskStatus.OPEN, version=1, checksum=str(row["checksum"]),
        created_by=ACTOR, created_at=NOW, updated_by=ACTOR, updated_at=NOW,
    )
    assert record.expected_checksum == record.checksum
    changed = VerificationTaskRecord(
        **{**record.__dict__, "name": "renamed", "checksum": text_bundle_digest({
            "task_key": record.task_key, "name": "renamed",
            "description": record.description, "status": "open",
        })}
    )
    assert changed.expected_checksum == changed.checksum != record.checksum


def test_plan_read_joins_task_scope_and_detects_integrity_errors() -> None:
    store, database = _store()
    database.fetch_one.return_value = _plan_row()
    plan = store.get_plan(
        scope=_scope(), design_id="b" * 32, task_id="a" * 32, plan_version_id="c" * 32
    )
    assert plan is not None and plan.scope == _scope()
    sql = database.fetch_one.call_args.args[1]
    assert "JOIN platform_verification_tasks" in sql and "t.scope_json" in sql

    database.fetch_one.return_value = _plan_row(checksum="sha256:" + "0" * 64)
    with pytest.raises(ArtifactIntegrityError, match="checksum"):
        store.get_plan(scope=_scope(), design_id="b" * 32, task_id="a" * 32, plan_version_id="c" * 32)

    other = ResourceScope.workspace_scope("acme", "chip", "other", ACTOR)
    database.fetch_one.return_value = _plan_row(scope_json=other.model_dump_json())
    with pytest.raises(ArtifactIntegrityError, match="作用域"):
        store.get_plan(scope=_scope(), design_id="b" * 32, task_id="a" * 32, plan_version_id="c" * 32)


def test_append_plan_reuses_equal_content_without_insert() -> None:
    store, database = _store()
    database.fetch_one.side_effect = [
        {"task_id": "a" * 32, "status": "open"}, _plan_row(),
    ]
    plan, created = store.append_plan(
        scope=_scope(), design_id="b" * 32, task_id="a" * 32, body=_body(),
        message="different message", actor=ACTOR, now=NOW,
    )
    assert created is False and plan.message == "initial"
    database.execute.assert_not_called()
    assert "JOIN platform_verification_tasks" in database.fetch_one.call_args_list[1].args[1]


def test_append_plan_rejects_archived_task_before_reading_or_writing_plan() -> None:
    store, database = _store()
    database.fetch_one.return_value = {"task_id": "a" * 32, "status": "archived"}
    with pytest.raises(ConflictError, match="归档"):
        store.append_plan(
            scope=_scope(), design_id="b" * 32, task_id="a" * 32, body=_body(),
            message="", actor=ACTOR, now=NOW,
        )
    assert database.fetch_one.call_count == 1
    database.execute.assert_not_called()


def test_task_update_uses_version_cas_and_does_not_write_on_conflict() -> None:
    store, database = _store()
    database.fetch_one.return_value = _task_row(version=2)
    with pytest.raises(ConflictError) as caught:
        store.update(
            scope=_scope(), design_id="b" * 32, task_id="a" * 32, expected_version=1,
            name="renamed", description="", status=VerificationTaskStatus.ARCHIVED,
            actor=ACTOR, now=NOW,
        )
    assert caught.value.context == {"expected": 1, "actual": 2}
    database.execute.assert_not_called()


def test_duplicate_task_key_maps_to_conflict() -> None:
    store, database = _store()
    database.fetch_one.return_value = {"design_id": "b" * 32, "status": "active"}
    duplicate = StorageBackendError("duplicate")
    duplicate.__cause__ = pymysql.err.IntegrityError(1062, "duplicate")
    database.execute.side_effect = duplicate
    with pytest.raises(ConflictError, match="标识已存在"):
        store.create(
            scope=_scope(), design_id="b" * 32, task_key="fifo-main", name="FIFO",
            description="", actor=ACTOR, now=NOW,
        )


def test_run_context_lock_rejects_archived_task_and_changed_plan_identity() -> None:
    store, database = _store()
    context = VerificationContext(
        task_id="a" * 32, plan_version_id="c" * 32, plan_version=1,
        plan_checksum=_body().checksum,
    )
    database.fetch_one.return_value = {
        "task_id": "a" * 32, "scope_key": _scope().scope_key,
        "scope_json": _scope().model_dump_json(), "design_id": "b" * 32, "status": "archived",
    }
    with pytest.raises(ConflictError, match="归档"):
        store.lock_context(object(), scope=_scope(), design_id="b" * 32, context=context)
    assert database.fetch_one.call_count == 1

    database.reset_mock()
    database.fetch_one.side_effect = [
        {"task_id": "a" * 32, "scope_key": _scope().scope_key,
         "scope_json": _scope().model_dump_json(), "design_id": "b" * 32, "status": "open"},
        _plan_row(version=2),
    ]
    with pytest.raises(ArtifactIntegrityError, match="身份已变化"):
        store.lock_context(object(), scope=_scope(), design_id="b" * 32, context=context)


def test_service_enforces_design_scope_and_enabled_profile() -> None:
    store, designs = Mock(), Mock()
    designs.get.return_value = None
    service = _service(store, designs)
    with pytest.raises(ResourceNotFoundError):
        service.create(
            scope=_scope(), design_id="b" * 32, task_key="fifo", name="FIFO", description="",
            actor=ACTOR, now=NOW, initial_plan=_body(),
        )
    store.create.assert_not_called()

    designs.get.return_value = _design()
    with pytest.raises(InvalidRequestError, match="未登记"):
        service.create(
            scope=_scope(), design_id="b" * 32, task_key="fifo", name="FIFO", description="",
            actor=ACTOR, now=NOW, initial_plan=_body(profile="disabled"),
        )
    store.create.assert_not_called()

    designs.get.return_value = _design(status="archived")
    with pytest.raises(ConflictError, match="归档"):
        service.create(
            scope=_scope(), design_id="b" * 32, task_key="fifo", name="FIFO", description="",
            actor=ACTOR, now=NOW,
        )
    store.create.assert_not_called()


def test_service_rejects_each_run_field_that_differs_from_plan() -> None:
    service = _service(Mock(), Mock())
    plan = _plan_record()
    baseline = {
        "profile": plan.body.profile, "profile_version": plan.body.profile_version,
        "resources": plan.body.resources, "top_module": plan.body.top_module,
        "accept_clamp": plan.body.accept_clamp,
    }
    service.assert_request_matches_plan(plan, **baseline)
    for field, value in (
        ("profile", "another"), ("profile_version", 2), ("top_module", "uart"),
        ("accept_clamp", True), ("resources", ResourceRequest(cpus=2, memory_mib=2048, timeout_s=300)),
    ):
        with pytest.raises(ConflictError, match="不一致"):
            service.assert_request_matches_plan(plan, **{**baseline, field: value})


def test_logical_run_requires_complete_or_empty_verification_context() -> None:
    base = {
        "run_id": "d" * 32, "scope": _scope(), "design_id": "b" * 32,
        "design_revision_id": "e" * 32, "snapshot_hash": "sha256:" + "1" * 64,
        "binding_checksum": "sha256:" + "2" * 64, "workflow_id": "managed-simulation",
        "workflow_version": 1, "workflow_sha256": "sha256:" + "3" * 64,
        "spec": {
            "runtime_profile": "managed-simulation", "runtime_profile_version": 1,
            "approved_toolchain": {}, "requested_resources": RESOURCES.model_dump(),
            "approved_resources": RESOURCES.model_dump(),
        },
        "actor": ACTOR, "state": RunState.QUEUED, "generation": 0, "created_at": NOW,
    }
    assert LogicalRun.model_validate(base).verification_task_id is None
    complete = {
        **base, "verification_task_id": "a" * 32, "verification_plan_version_id": "c" * 32,
        "verification_plan_version": 1, "verification_plan_checksum": _body().checksum,
    }
    assert LogicalRun.model_validate(complete).verification_plan_version == 1
    for field in (
        "verification_task_id", "verification_plan_version_id",
        "verification_plan_version", "verification_plan_checksum",
    ):
        with pytest.raises(ValidationError, match="四字段"):
            LogicalRun.model_validate({**complete, field: None})


def test_workspace_task_page_uses_scope_filter_keyset_and_exact_total() -> None:
    store, database = _store()
    database.fetch_one.return_value = {"total": 4}
    database.fetch_all.return_value = [
        _task_row(latest_plan_version_id="c" * 32, latest_plan_version=2, run_count=3,
                  latest_run_id="d" * 32, latest_run_state="PASSED"),
        _task_row(task_id="f" * 32, latest_plan_version_id=None, latest_plan_version=None,
                  run_count=0, latest_run_id=None, latest_run_state=None),
    ]

    items, total, has_more = store.list_workspace_summaries(
        scope=_scope(), limit=1, include_archived=True,
        after_updated_at=NOW, after_task_id="e" * 32,
    )

    assert total == 4 and has_more is True
    assert len(items) == 1 and items[0].task.task_id == "a" * 32
    assert items[0].latest_plan_version == 2 and items[0].latest_run_state == "PASSED"
    count_query = database.fetch_one.call_args.args[1]
    count_args = database.fetch_one.call_args.args[2]
    assert "t.scope_key=%s" in count_query and "t.status='open'" not in count_query
    assert count_args == (_scope().scope_key,)
    page_query = database.fetch_all.call_args.args[1]
    page_args = database.fetch_all.call_args.args[2]
    assert "t.scope_key=%s" in page_query and "t.design_id=%s" not in page_query
    assert "t.updated_at<%s OR (t.updated_at=%s AND t.task_id<%s)" in page_query
    assert page_args == (_scope().scope_key, NOW.replace(tzinfo=None), NOW.replace(tzinfo=None), "e" * 32, 2)


def test_workspace_task_page_rejects_partial_keyset_position() -> None:
    store, _ = _store()
    with pytest.raises(InvalidRequestError, match="游标位置不完整"):
        store.list_workspace_summaries(
            scope=_scope(), limit=10, include_archived=False, after_task_id="a" * 32,
        )
