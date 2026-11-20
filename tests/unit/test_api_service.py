"""Phase 6 单元测试：``RunManager`` 的任务状态机（不依赖 FastAPI 与真实 EDA）。

覆盖：状态流转、错误分类、路径校验、队列上限、工件读取、重启后的 UNKNOWN 回落。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from app.api.schemas import ApiRunStatus, RunDetail, RunRequest
from app.api.service import RunManager, RunOutcome
from app.errors import (
    ArtifactNameError,
    ArtifactNotFoundError,
    ConfigurationError,
    InvalidRequestError,
    TooManyRunsError,
)
from app.models.enums import ArtifactKind, RunStatus
from app.storage.artifact_store import ArtifactStore

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"

REPORT = {"simulation": {"counts": {"tests": 7, "failures": 0, "skipped": 0}}}


def _request(**overrides) -> RunRequest:
    payload = {
        "requirement": "设计一个同步 FIFO：DATA_WIDTH=8，DEPTH=16，同步高有效复位",
        "spec": "spec.yaml",
        "rtl": "rtl/fifo.sv",
    }
    payload.update(overrides)
    return RunRequest(**payload)


def _passing(request: RunRequest, run_id: str) -> RunOutcome:
    return RunOutcome(
        status=RunStatus.PASSED,
        report=REPORT,
        history=("stub: 仿真通过",),
        isolation={"requested": "none", "effective": "none"},
    )


def _wait(manager: RunManager, run_id: str, *, timeout: float = 10.0) -> RunDetail:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = manager.get(run_id)
        if detail.status not in (ApiRunStatus.PENDING, ApiRunStatus.RUNNING):
            return detail
        time.sleep(0.01)
    raise AssertionError(f"run 未在 {timeout}s 内收口：{manager.get(run_id).status}")


@pytest.fixture()
def make_manager(store: ArtifactStore):
    created: list[RunManager] = []

    def _factory(runner=_passing, **kwargs) -> RunManager:
        manager = RunManager(
            runner=runner, store=store, example_dir=EXAMPLE_DIR, **kwargs
        )
        created.append(manager)
        return manager

    yield _factory
    for manager in created:
        manager.close()


# --------------------------------------------------------------------------- 状态机


def test_submit_is_pending_then_passed(make_manager) -> None:
    manager = make_manager()
    submitted = manager.submit(_request())

    assert submitted.status is ApiRunStatus.PENDING
    assert submitted.run_id.startswith("api-")

    detail = _wait(manager, submitted.run_id)
    assert detail.status is ApiRunStatus.PASSED
    assert detail.counts == "tests=7 failures=0 skipped=0"
    assert detail.history == ["stub: 仿真通过"]
    assert detail.started_at is not None and detail.finished_at is not None
    assert detail.isolation["effective"] == "none"


def test_chipdesign_error_becomes_blocked(make_manager) -> None:
    def runner(request, run_id):
        raise ConfigurationError("LLM 未配置", missing=["LLM_API_KEY"])

    manager = make_manager(runner=runner)
    detail = _wait(manager, manager.submit(_request()).run_id)

    assert detail.status is ApiRunStatus.BLOCKED
    assert detail.errors and detail.errors[0]["code"] == "CONFIGURATION_ERROR"
    assert detail.report is None


def test_unexpected_error_becomes_error_without_traceback(make_manager) -> None:
    def runner(request, run_id):
        raise RuntimeError("boom")

    manager = make_manager(runner=runner)
    detail = _wait(manager, manager.submit(_request()).run_id)

    assert detail.status is ApiRunStatus.ERROR
    assert detail.errors[0]["code"] == "INTERNAL_ERROR"
    assert "RuntimeError: boom" in detail.errors[0]["message"]
    assert "Traceback" not in detail.errors[0]["message"]


def test_not_installed_status_is_preserved(make_manager) -> None:
    def runner(request, run_id):
        return RunOutcome(status=RunStatus.NOT_INSTALLED)

    manager = make_manager(runner=runner)
    detail = _wait(manager, manager.submit(_request()).run_id)
    assert detail.status is ApiRunStatus.NOT_INSTALLED


def test_non_terminal_status_becomes_error(make_manager) -> None:
    def runner(request, run_id):
        return RunOutcome(status=RunStatus.RUNNING)

    manager = make_manager(runner=runner)
    detail = _wait(manager, manager.submit(_request()).run_id)
    assert detail.status is ApiRunStatus.ERROR
    assert "非终态" in detail.errors[0]["message"]


# --------------------------------------------------------------------------- 请求校验


@pytest.mark.parametrize(
    "overrides",
    [
        {"rtl": "../fifo.sv"},
        {"rtl": "/etc/passwd"},
        {"rtl": "spec.yaml"},
        {"rtl": "rtl/nope.sv"},
        {"spec": "nope.yaml"},
        {"spec": None},
    ],
)
def test_submit_rejects_invalid_paths(make_manager, overrides: dict) -> None:
    manager = make_manager()
    with pytest.raises(InvalidRequestError):
        manager.submit(_request(**overrides))


def test_llm_flags_relax_path_checks(make_manager) -> None:
    manager = make_manager()
    # generate_spec：允许不提供 spec 文件
    assert manager.submit(_request(spec=None, llm={"generate_spec": True})).run_id
    # generate_rtl：允许 RTL 不存在（模型会生成）
    assert manager.submit(_request(rtl="rtl/generated.sv", llm={"generate_rtl": True})).run_id


def test_queue_limit_rejects_instead_of_piling_up(make_manager) -> None:
    gate = threading.Event()
    started = threading.Event()

    def blocking(request, run_id):
        started.set()
        gate.wait(timeout=5)
        return RunOutcome(status=RunStatus.PASSED)

    manager = make_manager(runner=blocking, max_pending=1)
    first = manager.submit(_request())
    assert started.wait(timeout=5)
    with pytest.raises(TooManyRunsError):
        manager.submit(_request())
    gate.set()
    assert _wait(manager, first.run_id).status is ApiRunStatus.PASSED


# --------------------------------------------------------------------------- 工件


def test_artifact_listing_and_versions(store: ArtifactStore, make_manager) -> None:
    def runner(request, run_id):
        store.put_text(
            run_id=run_id,
            name="fifo_results",
            text="<testsuite/>",
            kind=ArtifactKind.RESULTS_XML,
            media_type="application/xml",
            filename="results.xml",
        )
        return RunOutcome(status=RunStatus.PASSED)

    manager = make_manager(runner=runner)
    detail = _wait(manager, manager.submit(_request()).run_id)

    assert detail.artifact_count == 1
    assert detail.artifacts[0].filename == "results.xml"
    latest = manager.artifact(detail.run_id, "fifo_results")
    assert latest.version == 1
    assert manager.artifact(detail.run_id, "fifo_results", 1).checksum == latest.checksum


def test_artifact_unknown_name_and_version(make_manager) -> None:
    manager = make_manager()
    run_id = manager.submit(_request()).run_id
    _wait(manager, run_id)

    with pytest.raises(ArtifactNotFoundError):
        manager.artifact(run_id, "nope")
    with pytest.raises(ArtifactNotFoundError):
        manager.artifacts("api-does-not-exist")


def test_unknown_run_id_is_rejected_before_filesystem(make_manager) -> None:
    manager = make_manager()
    with pytest.raises(ArtifactNameError):
        manager.get("../escape")


def test_recovered_run_is_unknown_not_guessed(store: ArtifactStore, make_manager) -> None:
    store.put_json(run_id="cli-run-0001", name="fifo_results", payload={"tests": 7})
    manager = make_manager()

    detail = manager.get("cli-run-0001")
    assert detail.status is ApiRunStatus.UNKNOWN
    assert detail.request is None
    assert detail.artifact_count == 1
    assert "状态未知" in detail.history[0]


# --------------------------------------------------------------------------- 列表


def test_list_orders_by_submit_time_and_limits(store: ArtifactStore, make_manager) -> None:
    manager = make_manager()
    first = manager.submit(_request()).run_id
    _wait(manager, first)
    time.sleep(0.01)
    second = manager.submit(_request()).run_id
    _wait(manager, second)

    listing = manager.list(limit=1)
    assert listing.total == 2
    assert [item.run_id for item in listing.items] == [second]

    assert manager.stats()["total"] == 2
