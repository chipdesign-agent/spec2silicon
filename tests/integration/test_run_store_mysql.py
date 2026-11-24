"""真实 MySQL ``platform_runs`` 与 MinIO 报告正文的集成契约。

仅显式 ``storage_docker`` 运行；helper 强制 test profile，schema 或服务不可用抛
``InfrastructureFault``（退出码 69），不会 skip。每个用例使用唯一 run_id，不清理
历史数据，也不会触碰 main profile。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.errors import ConfigurationError, StorageBackendError, WorkflowStateError
from app.models.run_record import RunRecord
from app.persistence.run_store import MySqlRunStore, load_report
from tests.support.mysql_env import open_test_storage

pytestmark = pytest.mark.storage_docker


def _now() -> datetime:
    return datetime.now(UTC)


def _run_id() -> str:
    return "it-run-" + uuid.uuid4().hex[:16]


def test_mysql_run_roundtrip_conditional_writes_and_minio_report(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    records = MySqlRunStore(opened.platform)
    run_id = _run_id()
    now = _now()
    records.create(
        RunRecord(
            run_id=run_id,
            design="fifo",
            status="PENDING",
            request={"design": "fifo", "requirement": "integration test"},
            submitted_at=now,
        )
    )

    with pytest.raises(ConfigurationError, match="拒绝覆盖历史记录"):
        records.create(
            RunRecord(
                run_id=run_id,
                design="fifo",
                status="PENDING",
                request={},
                submitted_at=now,
            )
        )

    records.mark_running(run_id, started_at=now, isolation={"mode": "docker"})
    with pytest.raises(WorkflowStateError, match="拒绝标记为 RUNNING"):
        records.mark_running(run_id, started_at=now, isolation={})

    payload = {"run_id": run_id, "status": "PASSED", "tests": 7, "failures": 0}
    report_ref = opened.store.put_json(
        run_id=run_id,
        name="fifo_v2_report",
        payload=payload,
        filename="report.json",
    )
    records.finish(
        run_id,
        status="PASSED",
        finished_at=now,
        report_ref=report_ref.model_dump(mode="json"),
        counts="visible: tests=7 failures=0 skipped=0",
        history=("integration-finished",),
    )
    with pytest.raises(WorkflowStateError, match="拒绝二次写入"):
        records.finish(run_id, status="FAILED", finished_at=now)

    loaded = records.get(run_id)
    assert loaded is not None
    assert loaded.status == "PASSED"
    assert loaded.counts == "visible: tests=7 failures=0 skipped=0"
    assert loaded.report is None
    assert loaded.report_ref == report_ref.model_dump(mode="json")
    assert load_report(loaded, opened.store) == payload
    assert run_id in {item.run_id for item in records.records(limit=200)}
    assert records.stats()["total"] >= 1
    records.close()


def test_mysql_metadata_survives_minio_outage_but_report_returns_503(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    records = MySqlRunStore(opened.platform)
    run_id = _run_id()
    now = _now()
    records.create(
        RunRecord(
            run_id=run_id,
            design="fifo",
            status="PENDING",
            request={},
            submitted_at=now,
        )
    )
    records.mark_running(run_id, started_at=now, isolation={})
    report_ref = opened.store.put_json(
        run_id=run_id,
        name="fifo_v2_report",
        payload={"run_id": run_id, "status": "BLOCKED"},
        filename="report.json",
    )
    records.finish(
        run_id,
        status="BLOCKED",
        finished_at=now,
        report_ref=report_ref.model_dump(mode="json"),
        counts="visible: tests=7 failures=0 skipped=0",
    )

    def _unavailable(_key: str) -> bytes:
        raise StorageBackendError("MinIO test 桶不可用", detail="injected outage")

    backend = opened.store.backend
    assert backend is not None
    monkeypatch.setattr(backend, "get", _unavailable)

    loaded = records.get(run_id)
    assert loaded is not None and loaded.status == "BLOCKED"
    assert loaded.counts == "visible: tests=7 failures=0 skipped=0"
    assert records.stats()["BLOCKED"] >= 1
    assert run_id in {item.run_id for item in records.records(limit=200)}
    with pytest.raises(StorageBackendError) as excinfo:
        load_report(loaded, opened.store)
    assert excinfo.value.http_status == 503
    records.close()
