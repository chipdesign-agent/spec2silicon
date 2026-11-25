"""控制台新增契约：分页、展示元数据、请求档位与失败摘要，不产生仿真结论。"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v2.app import ApiV2Settings, create_v2_app
from app.api.v2.schemas import V2RunRequest
from app.api.v2.service import V2RunManager, V2RunOutcome
from app.models.run_record import RunRecord
from app.persistence.run_store import MySqlRunStore, RunQuery, query_runs
from app.runtime.workspace import repository_root
from app.security.public_view import public_environment, public_failure_reason
from app.storage.artifact_store import ArtifactStore
from tests.support.memory_run_store import MemoryRunStore

ROOT = repository_root()


@pytest.fixture
def console_client(tmp_path: Path):
    records = MemoryRunStore()
    # 同时间戳保证以 run_id 为确定性第二排序键；不放报告或假仿真结果。
    for index in range(200):
        run_id = f"v2-console-{index:04d}"
        records.create(RunRecord(run_id=run_id, design="fifo" if index % 2 == 0 else "uart",
            status="PENDING", request={}, submitted_at=datetime(2026, 1, 1, tzinfo=UTC)))
        records.finish(run_id, status="BLOCKED" if index % 2 == 0 else "FAILED",
            finished_at=datetime(2026, 1, 2, tzinfo=UTC),
            errors=({"code": "TOOL_MISSING", "message": "Simulation tool is not installed."},))
    manager = V2RunManager(runner=lambda *_: V2RunOutcome(status="BLOCKED"),
        artifacts=ArtifactStore(tmp_path / "artifacts"), records=records, repo_root=ROOT)
    app = create_v2_app(manager=manager, settings=ApiV2Settings(artifacts_root=tmp_path / "artifacts"))
    with TestClient(app) as client:
        yield client, manager


def test_paginated_search_and_old_limit_contract(console_client) -> None:
    client, _ = console_client
    default = client.get("/v2/runs").json()
    assert default["total"] == 200 and len(default["items"]) == 50 and default["has_more"]
    assert default["items"][0]["run_id"] == "v2-console-0199"
    assert len(client.get("/v2/runs?limit=200").json()["items"]) == 200
    page = client.get("/v2/runs", params={"q": "FiFo", "status": "BLOCKED", "limit": 7, "offset": 14}).json()
    assert page["total"] == 100 and page["offset"] == 14 and page["limit"] == 7
    assert page["status_counts"]["BLOCKED"] == 100 and page["status_counts"].get("FAILED", 0) == 0
    assert page["items"][0]["run_id"] == "v2-console-0170" and page["has_more"]
    assert page["items"][0]["reason"] == "Simulation tool is not installed."
    end = client.get("/v2/runs?offset=999").json()
    assert end["items"] == [] and end["total"] == 200 and not end["has_more"]
    exact = client.get("/v2/runs?q=CONSOLE-0001&sort=oldest").json()
    assert [item["run_id"] for item in exact["items"]] == ["v2-console-0001"]
    assert client.get("/v2/runs?q=missing").json()["total"] == 0
    filtered = client.get("/v2/runs?status=FAILED&sort=oldest").json()
    assert filtered["status_counts"]["BLOCKED"] == 100
    assert filtered["items"][0]["run_id"] == "v2-console-0001"


@pytest.mark.parametrize("query", ["limit=201", "limit=0", "offset=-1", "status=NOPE", "sort=DROP", "q=" + "x" * 201])
def test_invalid_query_rejected(console_client, query: str) -> None:
    client, _ = console_client
    assert client.get("/v2/runs?" + query).status_code == 422


def test_capabilities_are_built_once_per_instance(console_client, monkeypatch: pytest.MonkeyPatch) -> None:
    # 登记组合是静态的：二次构建会让每次页面加载重新校验全部 profile（本机 3–5 秒）。
    _, manager = console_client
    builds: list[str] = []
    original = manager._build_capabilities
    monkeypatch.setattr(manager, "_build_capabilities", lambda: builds.append("build") or original())
    first = manager.capabilities()
    second = manager.capabilities()
    assert builds == ["build"]
    assert first is second and first.features["console_wizard"] is True


def test_query_uses_sql_binding_and_literal_like_escaping() -> None:
    calls: list[tuple[str, tuple]] = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, sql, values):
            calls.append((sql, values))

        def fetchall(self):
            return [{"status": "FAILED", "total": 3}] if len(calls) == 1 else []

    class Connection:
        def cursor(self):
            return Cursor()

    class Database:
        def ensure_schema(self):
            return None

        @contextmanager
        def connection(self):
            yield Connection()

    store = MySqlRunStore(Database())  # type: ignore[arg-type]
    text = "x_%=' OR 1=1 --"
    page = store.query(RunQuery(q=text, status="FAILED", limit=2, offset=1, sort="oldest"))
    expected = "%x=_=%==' or 1==1 --%"
    assert calls[0][1] == (expected, expected)
    assert calls[1][1] == (expected, expected, "FAILED", 2, 1)
    assert text not in calls[0][0] and "ESCAPE '='" in calls[0][0]
    assert "ORDER BY submitted_at ASC, run_id ASC LIMIT %s OFFSET %s" in calls[1][0]
    assert page.total == 3 and page.items == []
    assert query_runs(store, RunQuery()).total == 0  # 第二次游标只返回空列表。


@pytest.mark.parametrize("profile", ["small", "medium", "large"])
def test_request_accepts_only_registered_resource_names(profile: str) -> None:
    assert V2RunRequest(design="fifo", requirement="Verify FIFO semantics.", resource_profile=profile).resource_profile == profile


@pytest.mark.parametrize("extra", [{"resource_profile": "custom"}, {"privileged": True}, {"cpus": 8}, {"trust_level": "trusted"}])
def test_request_rejects_raw_resource_and_trust_fields(extra: dict) -> None:
    with pytest.raises(ValidationError):
        V2RunRequest.model_validate({"design": "fifo", "requirement": "Verify FIFO semantics.", **extra})


def test_display_metadata_is_not_in_profile_digest(console_client, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workflow.v2 import registry

    before = registry.get_design_profile("fifo", root=ROOT).digest()
    changed = dict(registry._REGISTRY)
    changed["fifo"] = replace(changed["fifo"], display_name="FIFO display", summary="Display only.", difficulty="basic")
    monkeypatch.setattr(registry, "_REGISTRY", changed)
    assert registry.get_design_profile("fifo", root=ROOT).digest() == before
    client, _ = console_client
    view = client.get("/v2/designs").json()["items"][0]
    assert (view["display_name"], view["summary"], view["difficulty"]) == ("FIFO display", "Display only.", "basic")
    assert all(set(item) == {"label", "kind"} for item in view["assets"])
    assert "hidden_test" not in view and "examples/" not in str(view)
    assert registry.design_display_metadata("not_registered")["display_name"] == "not_registered"


def test_failure_reason_is_private_and_location_redacted() -> None:
    assert public_failure_reason([]) is None
    assert public_failure_reason([{"message": "Secret assertion", "context": {"visibility": "hidden"}}]) == "Hidden verification failed; details are private."
    reason = public_failure_reason([{"message": "Failed at /home/user/private/design.sv\n" + "x" * 300}])
    assert reason and "/home/user" not in reason and "\n" not in reason and len(reason) <= 240
    assert public_environment(None) is None
    assert public_environment({"backend_type": {}, "trust_level": "arbitrary"}) is None
    assert public_environment({"backend_type": "external", "trust_level": "untrusted"}) == {"backend_type": "external", "trust_level": "untrusted"}


def test_runner_applies_requested_tier_without_mutating_server_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.v2 import runner
    from app.errors import ConfigurationError
    from app.models.enums import IsolationMode
    from app.runtime.isolation import SandboxPlan
    from app.runtime.resources import PROFILE_ENV, resolve_resources

    captured: list[dict] = []
    source = {PROFILE_ENV: "small", "CDA_MAX_CPUS": "1.5"}

    def prepare(**kwargs):
        assert kwargs["trusted"] is False
        captured.append(dict(kwargs["env"]))
        resource = resolve_resources(kwargs["env"])
        return object(), SandboxPlan(requested=IsolationMode.DOCKER, effective=IsolationMode.DOCKER,
            resource_profile=resource.profile, cpus=resource.cpus_text, memory=resource.memory_text,
            pids_limit=resource.pids_limit, memory_mib=resource.memory_mib, timeout_s=resource.timeout_s,
            clamped_by=resource.clamped_by)

    def workflow(request, **kwargs):
        assert request.options.timeout_s <= 1800
        assert kwargs["env"][PROFILE_ENV] == captured[-1][PROFILE_ENV]
        raise ConfigurationError("Stopped before any simulation; contract test only.")

    monkeypatch.setattr(runner, "prepare_executor", prepare)
    monkeypatch.setattr(runner, "run_workflow_v2", workflow)
    execute = runner.build_v2_runner(store=ArtifactStore(tmp_path / "artifacts"), repo_root=ROOT, env=source)
    outcome = execute(V2RunRequest(design="fifo", requirement="Verify FIFO semantics.", resource_profile="medium"), "v2-console-medium")
    assert outcome.status == "BLOCKED" and captured[-1][PROFILE_ENV] == "medium"
    assert outcome.environment["resource_profile"] == "medium"
    assert outcome.environment["cpus"] == "1.5"
    assert outcome.environment["trust_level"] == "untrusted"
    execute(V2RunRequest(design="fifo", requirement="Verify FIFO semantics."), "v2-console-default")
    assert captured[-1][PROFILE_ENV] == "small" and source[PROFILE_ENV] == "small"
