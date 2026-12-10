"""``OrfsRunStore`` 的存储契约（不连真实 MySQL，用记录型假库）。

覆盖的是**红线相关**的行为，而不是 SQL 文本：

* 每个读写都带 ``scope_key``——跨租户读取必须当成不存在；
* 状态跃迁是 CAS：``claim`` 只在 ``pending`` 上生效，``finish`` 只在 ``running`` 上生效；
* 没有任何 DEFAULT 兜底：插入必须写满全部 NOT NULL 列（表形状核验禁止 DEFAULT）；
* 读回复核：``report_json`` 必须能还原成 :class:`OrfsReport`；``succeeded`` 缺报告、
  未知状态、非法 JSON 一律 ``ArtifactIntegrityError``，不"尽力显示"。
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pymysql
import pytest

from app.errors import ArtifactIntegrityError, ConflictError, StorageBackendError
from app.persistence.orfs_run_store import MAX_PARAMS_CHARS, OrfsRunStore
from app.security.scope import ResourceLevel, ResourceScope
from app.tools.eda.orfs import OrfsPPA, OrfsReport

NOW = datetime(2026, 12, 9, 7, 0, 0, tzinfo=UTC)


def scope(tenant: str = "acme") -> ResourceScope:
    return ResourceScope(
        level=ResourceLevel.WORKSPACE, tenant=tenant, project="chip",
        workspace="dev", owner="user:alice",
    )


def report(status: str = "OK") -> OrfsReport:
    return OrfsReport(
        status=status, run_id="run-20261209T070000Z-abc", platform="sky130hd",  # type: ignore[arg-type]
        design="fifo", isolation="docker", reason="",
        ppa=OrfsPPA(instance_area_um2=6795.27, stdcell_count=582),
    )


class FakeDatabase:
    """记录 SQL 与参数；返回值按脚本预设。"""

    def __init__(
        self, *, rows: list[dict[str, Any]] | None = None, rowcount: int = 1,
        duplicate_insert: bool = False,
    ) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.rows = rows if rows is not None else []
        self.rowcount = rowcount
        self._duplicate_insert = duplicate_insert

    @contextmanager
    def transaction(self):  # noqa: ANN201 - 假库
        yield self

    @contextmanager
    def connection(self, *, autocommit: bool = False):  # noqa: ANN201, ARG002 - 假库
        yield self

    def execute(self, conn: Any, sql: str, params: Any = ()) -> int:
        if self._duplicate_insert and sql.strip().upper().startswith("INSERT"):
            raise pymysql.err.IntegrityError(1062, "Duplicate entry")
        self.calls.append((sql, tuple(params)))
        return self.rowcount

    def fetch_one(self, conn: Any, sql: str, params: Any = ()) -> dict[str, Any] | None:
        self.calls.append((sql, tuple(params)))
        return self.rows[0] if self.rows else None

    def fetch_all(self, conn: Any, sql: str, params: Any = ()) -> list[dict[str, Any]]:
        self.calls.append((sql, tuple(params)))
        return self.rows


def row(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "run_id": "a" * 32, "scope_key": "acme/chip/dev", "tenant_id": "acme",
        "design_id": "d" * 32, "revision_id": "r" * 32, "top_module": "fifo",
        "platform": "sky130hd", "status": "pending", "requested_by": "user:alice",
        "params_json": json.dumps({"top": "fifo"}), "runner_run_id": None,
        "report_json": None, "reason": "", "created_at": NOW.replace(tzinfo=None),
        "started_at": None, "finished_at": None,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# submit
# ---------------------------------------------------------------------------


class TestSubmit:
    def test_writes_every_not_null_column(self) -> None:
        db = FakeDatabase()
        OrfsRunStore(db).submit(
            scope=scope(), run_id="a" * 32, design_id="d" * 32, revision_id="r" * 32,
            top_module="fifo", platform="sky130hd", requested_by="user:alice",
            params={"top": "fifo"}, created_at=NOW,
        )
        sql, params = db.calls[0]
        assert sql.startswith("INSERT INTO platform_orfs_runs")
        # 表列无 DEFAULT：16 列必须全部出现在 INSERT 里，否则 MySQL 严格模式直接报错。
        for column in ("reason", "status", "params_json", "tenant_id", "requested_by"):
            assert f"`{column}`" in sql
        assert len(params) == 16
        assert params[7] == "pending"

    def test_scoped_and_utc_naive(self) -> None:
        db = FakeDatabase()
        OrfsRunStore(db).submit(
            scope=scope("other"), run_id="b" * 32, design_id="d" * 32, revision_id="r" * 32,
            top_module="fifo", platform="sky130hd", requested_by="user:alice", params={},
            created_at=NOW,
        )
        params = db.calls[0][1]
        assert params[1] == "other/chip/dev"
        assert params[13].tzinfo is None

    def test_duplicate_returns_existing_row(self) -> None:
        db = FakeDatabase(rows=[row()], duplicate_insert=True)
        record = OrfsRunStore(db).submit(
            scope=scope(), run_id="a" * 32, design_id="d" * 32, revision_id="r" * 32,
            top_module="fifo", platform="sky130hd", requested_by="user:alice", params={},
        )
        assert record.run_id == "a" * 32
        assert record.status == "pending"

    def test_duplicate_without_existing_row_is_storage_error(self) -> None:
        db = FakeDatabase(rows=[], duplicate_insert=True)
        with pytest.raises(StorageBackendError, match="读不到既有行"):
            OrfsRunStore(db).submit(
                scope=scope(), run_id="a" * 32, design_id="d" * 32, revision_id="r" * 32,
                top_module="fifo", platform="sky130hd", requested_by="user:alice", params={},
            )

    def test_rejects_oversize_params(self) -> None:
        db = FakeDatabase()
        with pytest.raises(ConflictError, match="上界"):
            OrfsRunStore(db).submit(
                scope=scope(), run_id="a" * 32, design_id="d" * 32, revision_id="r" * 32,
                top_module="fifo", platform="sky130hd", requested_by="user:alice",
                params={"blob": "x" * (MAX_PARAMS_CHARS + 1)},
            )
        assert db.calls == []


# ---------------------------------------------------------------------------
# CAS 跃迁
# ---------------------------------------------------------------------------


class TestTransitions:
    def test_claim_guards_pending_state(self) -> None:
        db = FakeDatabase(rowcount=1)
        assert OrfsRunStore(db).claim(scope=scope(), run_id="a" * 32, started_at=NOW) is True
        sql, params = db.calls[0]
        assert "status='pending'" in sql
        assert params[1] == "a" * 32 and params[2] == "acme/chip/dev"

    def test_claim_lost_returns_false(self) -> None:
        assert OrfsRunStore(FakeDatabase(rowcount=0)).claim(scope=scope(), run_id="a" * 32) is False

    def test_finish_requires_report_for_success(self) -> None:
        with pytest.raises(ConflictError, match="报告"):
            OrfsRunStore(FakeDatabase()).finish(scope=scope(), run_id="a" * 32, status="succeeded")

    def test_finish_is_cas_on_running(self) -> None:
        db = FakeDatabase(rowcount=1)
        ok = report("OK")
        assert OrfsRunStore(db).finish(
            scope=scope(), run_id="a" * 32, status="succeeded", report=ok, finished_at=NOW
        ) is True
        sql, params = db.calls[0]
        assert "status='running'" in sql
        assert params[0] == "succeeded"
        assert json.loads(params[1])["run_id"] == ok.run_id
        assert params[2] == ok.run_id  # runner_run_id 来自报告，不由调用方拼

    def test_failed_keeps_partial_report_but_not_success(self) -> None:
        db = FakeDatabase(rowcount=1)
        partial = report("NOT_INSTALLED")
        assert OrfsRunStore(db).finish(
            scope=scope(), run_id="a" * 32, status="failed", report=partial,
            reason="ORFS 工具缺失", finished_at=NOW,
        ) is True
        params = db.calls[0][1]
        assert params[0] == "failed"
        assert json.loads(params[1])["status"] == "NOT_INSTALLED"

    def test_reason_truncated_to_column_bound(self) -> None:
        db = FakeDatabase(rowcount=1)
        OrfsRunStore(db).finish(
            scope=scope(), run_id="a" * 32, status="failed", reason="y" * 900, finished_at=NOW
        )
        assert len(db.calls[0][1][3]) == 500

    def test_abandon_running_targets_stale_rows(self) -> None:
        db = FakeDatabase(rowcount=2)
        assert OrfsRunStore(db).abandon_running(
            scope=scope(), older_than=NOW - __import__("datetime").timedelta(hours=1)
        ) == 2
        sql, params = db.calls[0]
        assert "status='running'" in sql and "started_at <" in sql
        assert params[2] == "acme/chip/dev"


# ---------------------------------------------------------------------------
# 读回与复核
# ---------------------------------------------------------------------------


class TestReadBack:
    def test_get_returns_record(self) -> None:
        payload = report("OK")
        db = FakeDatabase(rows=[row(
            status="succeeded", runner_run_id=payload.run_id,
            report_json=payload.model_dump_json(), started_at=NOW.replace(tzinfo=None),
            finished_at=NOW.replace(tzinfo=None),
        )])
        record = OrfsRunStore(db).get(scope=scope(), run_id="a" * 32)
        assert record is not None and record.terminal
        assert record.report is not None and record.report.signoff is False
        assert record.report.ppa is not None and record.report.ppa.stdcell_count == 582
        # 读回必须带 scope 过滤，否则跨租户可见。
        assert "scope_key=%s" in db.calls[0][0]
        assert db.calls[0][1] == ("a" * 32, "acme/chip/dev")

    def test_missing_row_is_none_not_error(self) -> None:
        assert OrfsRunStore(FakeDatabase(rows=[])).get(scope=scope(), run_id="f" * 32) is None

    def test_succeeded_without_report_rejected(self) -> None:
        db = FakeDatabase(rows=[row(status="succeeded", report_json=None)])
        with pytest.raises(ArtifactIntegrityError, match="report_json"):
            OrfsRunStore(db).get(scope=scope(), run_id="a" * 32)

    def test_failed_row_with_ok_report_rejected(self) -> None:
        db = FakeDatabase(rows=[row(
            status="failed", report_json=report("OK").model_dump_json(),
        )])
        with pytest.raises(ArtifactIntegrityError, match="OK"):
            OrfsRunStore(db).get(scope=scope(), run_id="a" * 32)

    def test_unknown_status_rejected(self) -> None:
        db = FakeDatabase(rows=[row(status="zombie")])
        with pytest.raises(ArtifactIntegrityError, match="状态"):
            OrfsRunStore(db).get(scope=scope(), run_id="a" * 32)

    def test_corrupt_params_json_rejected(self) -> None:
        db = FakeDatabase(rows=[row(params_json="{not json")])
        with pytest.raises(ArtifactIntegrityError, match="JSON"):
            OrfsRunStore(db).get(scope=scope(), run_id="a" * 32)

    def test_params_array_rejected(self) -> None:
        db = FakeDatabase(rows=[row(params_json="[]")])
        with pytest.raises(ArtifactIntegrityError, match="对象"):
            OrfsRunStore(db).get(scope=scope(), run_id="a" * 32)

    def test_tampered_report_rejected(self) -> None:
        db = FakeDatabase(rows=[row(status="failed", report_json='{"status":"OK"}')])
        with pytest.raises(ArtifactIntegrityError, match="复核"):
            OrfsRunStore(db).get(scope=scope(), run_id="a" * 32)

    def test_list_recent_clamps_limit(self) -> None:
        db = FakeDatabase(rows=[])
        store = OrfsRunStore(db)
        store.list_recent(scope=scope(), limit=5000)
        assert db.calls[0][1] == ("acme/chip/dev", 200)
        store.list_recent(scope=scope(), limit=0)
        assert db.calls[-1][1] == ("acme/chip/dev", 1)

    def test_next_pending_only_reads_pending(self) -> None:
        db = FakeDatabase(rows=[row()])
        record = OrfsRunStore(db).next_pending(scope=scope())
        assert record is not None and record.status == "pending"
        assert "status='pending'" in db.calls[0][0]
