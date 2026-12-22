"""``OrfsRunManager`` 的编排契约（不连 docker/MySQL）。

覆盖的是**红线相关**的编排行为：

* 提交先占额度、再入 ArtifactStore、再落库、最后入队——任一步失败不留下"看似已排队"的行；
* 在飞数量满时直接 ``ConflictError``，绝不无界堆积；
* 执行结论只来自 Runner：``OK``→``succeeded``；非 OK / Runner 抛异常→``failed`` 且保留 reason；
* ``claim`` CAS 失败（已被别的领取者拿走）时不重复执行；
* 进程重启遗留的 ``running`` 由 ``sweep`` 判失败，不猜"还在跑"。

用 ``autostart=False`` + :meth:`drain` 同步消费，避免后台线程时序不确定。
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.errors import ChipDesignError, ConflictError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.persistence.orfs_run_store import OrfsRunStore
from app.security.scope import ResourceLevel, ResourceScope
from app.tools.eda.orfs import OrfsPPA, OrfsReport
from app.tools.eda.orfs_manager import (
    MAX_RTL_BYTES,
    RTL_ARTIFACT_NAME,
    OrfsRunManager,
)

RUN_ID = "a" * 32
NOW = datetime(2026, 12, 9, 7, 0, 0, tzinfo=UTC)


def scope(tenant: str = "acme") -> ResourceScope:
    return ResourceScope(
        level=ResourceLevel.WORKSPACE, tenant=tenant, project="chip",
        workspace="dev", owner="user:alice",
    )


def orfs_report(status: str = "OK") -> OrfsReport:
    return OrfsReport(
        status=status,  # type: ignore[arg-type]
        run_id="run-20261209T070000Z-abc", platform="sky130hd",
        design="fifo", isolation="docker", reason="" if status == "OK" else "工具缺失",
        ppa=OrfsPPA(instance_area_um2=6795.27, stdcell_count=582),
    )


class FakeDatabase:
    """最小列存：只实现 store 用到的 execute/fetch，够跑 submit/claim/finish/get 链。"""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    @contextmanager
    def transaction(self):  # noqa: ANN201
        yield self

    @contextmanager
    def connection(self, *, autocommit: bool = False):  # noqa: ANN201, ARG002
        yield self

    def execute(self, conn: Any, sql: str, params: Any = ()) -> int:  # noqa: ANN401
        head = sql.strip().upper()
        if head.startswith("INSERT"):
            run_id = params[0]
            if run_id in self.rows:
                import pymysql

                from app.errors import StorageBackendError  # noqa: F401  触发 duplicate 分支

                raise pymysql.err.IntegrityError(1062, "Duplicate entry")
            cols = (
                "run_id", "scope_key", "tenant_id", "design_id", "revision_id", "top_module",
                "platform", "status", "requested_by", "params_json", "runner_run_id",
                "report_json", "reason", "created_at", "started_at", "finished_at",
            )
            self.rows[run_id] = dict(zip(cols, params, strict=True))
            return 1
        if head.startswith("UPDATE"):
            return self._apply_update(sql, params)
        return 0

    def _apply_update(self, sql: str, params: Any) -> int:  # noqa: ANN401
        # abandon_running: SET status='failed' ... WHERE status='running' AND started_at < ?
        # 先判 abandon（它也在 WHERE 里带 status='running'，否则会被 claim 分支误吞）。
        if "started_at <" in sql:
            reason, finished_at, scope_key, older = params
            touched = 0
            for row in self.rows.values():
                if (
                    row["scope_key"] == scope_key and row["status"] == "running"
                    and row["started_at"] is not None and row["started_at"] < older
                ):
                    row.update(status="failed", reason=reason, finished_at=finished_at)
                    touched += 1
            return touched
        # claim: SET status='running', started_at=? WHERE run_id=? AND scope_key=? AND status='pending'
        if "SET status='running'" in sql:
            started_at, run_id, scope_key = params[0], params[1], params[2]
            row = self.rows.get(run_id)
            if row and row["scope_key"] == scope_key and row["status"] == "pending":
                row["status"] = "running"
                row["started_at"] = started_at
                return 1
            return 0
        # finish: SET status=?, report_json=?, runner_run_id=?, reason=?, finished_at=? WHERE ... status='running'
        if "report_json=%s" in sql:
            status, report_json, runner_run_id, reason, finished_at, run_id, scope_key = params
            row = self.rows.get(run_id)
            if row and row["scope_key"] == scope_key and row["status"] == "running":
                row.update(
                    status=status, report_json=report_json, runner_run_id=runner_run_id,
                    reason=reason, finished_at=finished_at,
                )
                return 1
            return 0
        return 0

    def fetch_one(self, conn: Any, sql: str, params: Any = ()) -> dict[str, Any] | None:  # noqa: ANN401
        if "status='pending'" in sql:
            return None  # next_pending 不在本测覆盖路径
        run_id, scope_key = params
        row = self.rows.get(run_id)
        if row is None or row["scope_key"] != scope_key:
            return None
        return dict(row)

    def fetch_all(self, conn: Any, sql: str, params: Any = ()) -> list[dict[str, Any]]:  # noqa: ANN401
        scope_key = params[0]
        return [dict(r) for r in self.rows.values() if r["scope_key"] == scope_key]


class FakeArtifacts:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def put_bytes(self, *, run_id: str, name: str, data: bytes, kind: ArtifactKind, **_: Any) -> ArtifactRef:
        self.blobs[f"{run_id}/{name}"] = data
        return ArtifactRef(
            run_id=run_id, name=name, version=1, filename=name,
            checksum="sha256:" + "0" * 64, size_bytes=len(data),
            media_type="text/plain", kind=kind,
        )

    def read_bytes(self, ref: ArtifactRef, *, verify: bool = True) -> bytes:
        return self.blobs[f"{ref.run_id}/{ref.name}"]


class FakeRunner:
    def __init__(self, *, report: OrfsReport | None = None, raises: bool = False) -> None:
        self._report = report or orfs_report("OK")
        self._raises = raises
        self.calls: list[dict[str, Any]] = []

    def run(self, **kwargs: Any) -> OrfsReport:
        self.calls.append(kwargs)
        if self._raises:
            raise ChipDesignError("runner 崩溃")
        return self._report


def manager(
    *, report: OrfsReport | None = None, raises: bool = False, max_inflight: int = 1,
    runner_raises_on_factory: bool = False,
) -> tuple[OrfsRunManager, FakeDatabase, FakeArtifacts, list[FakeRunner]]:
    db, artifacts, made = FakeDatabase(), FakeArtifacts(), []

    def _factory() -> FakeRunner:
        if runner_raises_on_factory:
            raise ChipDesignError("装配失败")
        runner = FakeRunner(report=report, raises=raises)
        made.append(runner)
        return runner

    mgr = OrfsRunManager(
        store=OrfsRunStore(db), artifacts=artifacts, runner_factory=_factory,
        max_inflight=max_inflight, autostart=False,
    )
    return mgr, db, artifacts, made


def submit(mgr: OrfsRunManager, **over: Any) -> Any:  # noqa: ANN401
    kwargs: dict[str, Any] = {
        "scope": scope(), "run_id": RUN_ID, "design_id": "d" * 32,
        "revision_id": "r" * 32, "requested_by": "user:alice",
        "rtl_source": b"module fifo; endmodule", "top": "fifo",
    }
    kwargs.update(over)
    return mgr.submit(**kwargs)


# ---------------------------------------------------------------------------
# 提交
# ---------------------------------------------------------------------------


class TestSubmit:
    def test_persists_pending_and_stores_rtl(self) -> None:
        mgr, db, artifacts, _ = manager()
        sub = submit(mgr)
        assert sub.queued is True
        assert sub.record.status == "pending"
        assert db.rows[RUN_ID]["status"] == "pending"
        assert artifacts.blobs[f"{RUN_ID}/{RTL_ARTIFACT_NAME}"] == b"module fifo; endmodule"

    def test_empty_rtl_rejected_before_any_side_effect(self) -> None:
        mgr, db, artifacts, _ = manager()
        with pytest.raises(ConflictError, match="为空"):
            submit(mgr, rtl_source=b"")
        assert db.rows == {}
        assert artifacts.blobs == {}

    def test_oversize_rtl_rejected(self) -> None:
        mgr, db, artifacts, _ = manager()
        with pytest.raises(ConflictError, match="上界"):
            submit(mgr, rtl_source=b"x" * (MAX_RTL_BYTES + 1))
        assert db.rows == {}

    def test_inflight_full_returns_conflict_and_releases(self) -> None:
        mgr, db, _, _ = manager(max_inflight=1)
        submit(mgr)
        with pytest.raises(ConflictError, match="上限"):
            submit(mgr, run_id="b" * 32)
        # 第二个 run_id 不应落库（额度已满，先拒）。
        assert "b" * 32 not in db.rows
        # 排空第一条后额度归还，可再提交。
        assert mgr.drain(limit=1) == 1
        submit(mgr, run_id="b" * 32)
        assert "b" * 32 in db.rows

    def test_duplicate_run_id_not_requeued(self) -> None:
        mgr, _, _, _ = manager()
        submit(mgr)
        assert mgr.drain(limit=1) == 1
        second = submit(mgr)  # 同 run_id 命中既有行
        assert second.queued is False

    def test_restarted_manager_requeues_a_persisted_trial_only_once(self) -> None:
        before, db, artifacts, _ = manager()
        submit(before, experiment_id="e" * 32)
        runner = FakeRunner()
        restarted = OrfsRunManager(
            store=OrfsRunStore(db), artifacts=artifacts, runner_factory=lambda: runner,
            max_inflight=2, autostart=False,
        )
        restarted.resume_pending(scope=scope(), run_id=RUN_ID)
        restarted.resume_pending(scope=scope(), run_id=RUN_ID)
        assert restarted.drain(limit=2) == 1
        restarted.resume_pending(scope=scope(), run_id=RUN_ID)
        assert restarted.drain() == 0
        assert len(runner.calls) == 1


# ---------------------------------------------------------------------------
# 执行 → 终态
# ---------------------------------------------------------------------------


class TestExecution:
    def test_ok_report_marks_succeeded(self) -> None:
        mgr, db, _, made = manager(report=orfs_report("OK"))
        submit(mgr)
        assert mgr.drain(limit=1) == 1
        assert db.rows[RUN_ID]["status"] == "succeeded"
        assert db.rows[RUN_ID]["report_json"] is not None
        # Runner 收到的是入队时登记的 RTL 字节
        assert made[0].calls[0]["rtl_source"] == b"module fifo; endmodule"

    def test_non_ok_report_marks_failed_keeps_reason(self) -> None:
        mgr, db, _, _ = manager(report=orfs_report("NOT_INSTALLED"))
        submit(mgr)
        mgr.drain(limit=1)
        assert db.rows[RUN_ID]["status"] == "failed"
        assert "工具缺失" in db.rows[RUN_ID]["reason"]

    def test_runner_exception_marks_failed(self) -> None:
        mgr, db, _, _ = manager(raises=True)
        submit(mgr)
        mgr.drain(limit=1)
        assert db.rows[RUN_ID]["status"] == "failed"
        assert "CHIPDESIGN_ERROR" in db.rows[RUN_ID]["reason"]

    def test_factory_exception_marks_failed_not_stuck_running(self) -> None:
        mgr, db, _, _ = manager(runner_raises_on_factory=True)
        submit(mgr)
        mgr.drain(limit=1)
        assert db.rows[RUN_ID]["status"] == "failed"
        assert "runner_unavailable" in db.rows[RUN_ID]["reason"]

    def test_claim_lost_skips_execution(self) -> None:
        mgr, db, _, made = manager()
        submit(mgr)
        # 预先把行改成 running，模拟被别的领取者拿走：claim 的 CAS 失败 → 不跑 Runner
        db.rows[RUN_ID]["status"] = "running"
        assert mgr.drain(limit=1) == 1
        assert made == []

    def test_missing_rtl_ref_fails_cleanly(self) -> None:
        mgr, db, artifacts, _ = manager()
        submit(mgr)
        # 抹掉已存的 RTL blob，模拟权威副本丢失
        artifacts.blobs.clear()
        mgr.drain(limit=1)
        assert db.rows[RUN_ID]["status"] == "failed"


# ---------------------------------------------------------------------------
# 回收
# ---------------------------------------------------------------------------


class TestSweep:
    def test_stale_running_becomes_failed(self) -> None:
        mgr, db, _, _ = manager()
        submit(mgr)
        # store 落库的 started_at 恒为 naive（_naive 处理过），测试保持一致。
        db.rows[RUN_ID].update(status="running", started_at=datetime(2026, 1, 1))
        affected = mgr.sweep(scope=scope(), stale_before=datetime.now(UTC))
        assert affected == 1
        assert db.rows[RUN_ID]["status"] == "failed"
        assert db.rows[RUN_ID]["reason"] == "worker_lost"

    def test_fresh_running_not_touched(self) -> None:
        mgr, db, _, _ = manager()
        submit(mgr)
        db.rows[RUN_ID].update(
            status="running", started_at=datetime.now(UTC).replace(tzinfo=None)
        )
        # cutoff 取“一天前”，刚起的 running 不早于它 → 不该被判失败。
        assert mgr.sweep(scope=scope(), stale_before=datetime.now(UTC) - timedelta(days=1)) == 0
        assert db.rows[RUN_ID]["status"] == "running"


# ---------------------------------------------------------------------------
# 读接口
# ---------------------------------------------------------------------------


class TestReadApi:
    def test_get_and_list_scoped(self) -> None:
        mgr, _, _, _ = manager()
        submit(mgr)
        mgr.drain(limit=1)
        assert mgr.get_run(scope=scope(), run_id=RUN_ID) is not None
        assert mgr.get_run(scope=scope("other"), run_id=RUN_ID) is None
        assert len(mgr.list_runs(scope=scope())) == 1
