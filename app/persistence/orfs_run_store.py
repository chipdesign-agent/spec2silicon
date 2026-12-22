"""``platform_orfs_runs``（unified_18）的写入与读回。

这条表是 ORFS 提交-执行-取回链路的**唯一持久真相**：进程重启后仍能回答"那次
提交最终是什么结论"。因此这里只做存取与 CAS，不做任何 EDA 判定，也不在读取时
重算指标：

* ``report_json`` 是 :class:`app.tools.eda.orfs.OrfsReport` 的原样序列化，读回时
  重新按模型校验——字段对不上就是存储完整性事故（``ArtifactIntegrityError``），
  不当成用户请求错误，也不"尽力解析出能看的部分"；
* 状态跃迁一律 CAS（``WHERE status=%s``），并发提交/重复领取不会把终态改回运行中；
* 所有读写都带 ``scope_key``，跨租户读取一律当作不存在；
* ``status='succeeded'`` 必须带 ``report_json``：没有工具产物的"成功"不允许落库。

红线口径：``succeeded`` 只表示 ORFS 正常收尾并产出完整 PPA，**不表示设计被验证
通过**；``signoff`` / ``simulation_pass`` 恒为 ``False`` 由 OrfsReport 自己保证，
本模块不覆写、不补全任何字段。
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

import pymysql

from app.errors import ArtifactIntegrityError, ConflictError, StorageBackendError
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.tools.eda.orfs import OrfsReport

#: 落库状态。与 OrfsReport.status（工具结论）不同源：这里描述"这次提交走到哪一步"。
OrfsRunState = Literal["pending", "running", "succeeded", "failed"]

_TERMINAL: frozenset[str] = frozenset({"succeeded", "failed"})

_COLUMNS = (
    "run_id", "scope_key", "tenant_id", "design_id", "revision_id", "top_module",
    "platform", "status", "requested_by", "params_json", "runner_run_id",
    "report_json", "reason", "created_at", "started_at", "finished_at",
)

#: params_json 上界：提交参数只有 handful 个标量，超界即视为滥用而非截断。
MAX_PARAMS_CHARS = 4096
MAX_REASON_CHARS = 500


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _is_duplicate(exc: BaseException) -> bool:
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, pymysql.err.IntegrityError) and current.args and current.args[0] == 1062:
            return True
        current = current.__cause__
    return False


class OrfsRunRecord:
    """一次 ORFS 提交的可变载体：只用 :meth:`from_row` 构造，避免手拼漏字段。"""

    __slots__ = (
        "run_id", "scope_key", "tenant_id", "design_id", "revision_id", "top_module",
        "platform", "status", "requested_by", "params", "runner_run_id", "report",
        "reason", "created_at", "started_at", "finished_at",
    )

    def __init__(self, **values: Any) -> None:  # noqa: ANN401 - 由 from_row 全量给值
        for slot in self.__slots__:
            setattr(self, slot, values[slot])

    @property
    def terminal(self) -> bool:
        return self.status in _TERMINAL

    def as_dict(self) -> dict[str, Any]:
        return {slot: getattr(self, slot) for slot in self.__slots__}


def _row_to_record(row: dict[str, Any]) -> OrfsRunRecord:
    status = str(row["status"])
    if status not in {"pending", "running", "succeeded", "failed"}:
        raise ArtifactIntegrityError("ORFS 运行状态不在登记范围内", status=status)

    raw_params = str(row["params_json"])
    raw_report = row["report_json"]
    try:
        params = json.loads(raw_params)
    except json.JSONDecodeError as exc:
        raise ArtifactIntegrityError("ORFS 提交参数不是合法 JSON") from exc
    if not isinstance(params, dict):
        raise ArtifactIntegrityError("ORFS 提交参数顶层必须是对象")

    report: OrfsReport | None = None
    if raw_report:
        try:
            report = OrfsReport.model_validate_json(str(raw_report))
        except ValueError as exc:
            raise ArtifactIntegrityError("ORFS 报告读回复核失败") from exc
    # 反向不变量：任何"成功"都必须能被工具报告支撑，否则视为存储被改写。
    if status == "succeeded" and report is None:
        raise ArtifactIntegrityError("succeeded 行缺少 report_json", run_id=str(row["run_id"]))
    if status != "succeeded" and report is not None and report.status == "OK":
        raise ArtifactIntegrityError("非成功状态却携带 OK 报告", run_id=str(row["run_id"]))

    return OrfsRunRecord(
        run_id=str(row["run_id"]),
        scope_key=str(row["scope_key"]),
        tenant_id=str(row["tenant_id"]),
        design_id=str(row["design_id"]),
        revision_id=str(row["revision_id"]),
        top_module=str(row["top_module"]),
        platform=str(row["platform"]),
        status=status,  # type: ignore[arg-type]
        requested_by=str(row["requested_by"]),
        params=params,
        runner_run_id=None if row["runner_run_id"] is None else str(row["runner_run_id"]),
        report=report,
        reason=str(row["reason"]),
        created_at=_aware(row["created_at"]),
        started_at=_aware(row["started_at"]),
        finished_at=_aware(row["finished_at"]),
    )


class OrfsRunStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database

    # ------------------------------------------------------------------ 写入

    def submit(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        design_id: str,
        revision_id: str,
        top_module: str,
        platform: str,
        requested_by: str,
        params: dict[str, Any],
        created_at: datetime | None = None,
    ) -> OrfsRunRecord:
        """落一行 ``pending``。同一 ``run_id`` 重复提交返回既有行（幂等提交）。"""
        moment = _naive(created_at or datetime.now(UTC))
        payload = json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(payload) > MAX_PARAMS_CHARS:
            raise ConflictError("ORFS 提交参数超出上界", limit=MAX_PARAMS_CHARS, actual=len(payload))
        columns = ", ".join(f"`{name}`" for name in _COLUMNS)
        placeholders = ", ".join(["%s"] * len(_COLUMNS))
        values = (
            run_id, scope.scope_key, scope.tenant, design_id, revision_id, top_module,
            platform, "pending", requested_by, payload, None, None, "", moment, None, None,
        )
        if len(values) != len(_COLUMNS):  # 列/值错位到 MySQL 侧只剩难懂的 1136，这里就地拒绝
            raise StorageBackendError("ORFS 插入列数与值数不一致", columns=len(_COLUMNS), values=len(values))
        with self._db.transaction() as conn:
            try:
                self._db.execute(
                    conn, f"INSERT INTO platform_orfs_runs ({columns}) VALUES ({placeholders})", values
                )
            except pymysql.err.IntegrityError as exc:
                if not _is_duplicate(exc):
                    raise
                existing = self.get(scope=scope, run_id=run_id)
                if existing is None:
                    raise StorageBackendError("主键冲突却读不到既有行", run_id=run_id) from exc
                return existing
        return OrfsRunRecord(
            run_id=run_id, scope_key=scope.scope_key, tenant_id=scope.tenant,
            design_id=design_id, revision_id=revision_id, top_module=top_module,
            platform=platform, status="pending", requested_by=requested_by,
            params=params, runner_run_id=None, report=None, reason="",
            created_at=moment.replace(tzinfo=UTC), started_at=None, finished_at=None,
        )

    def claim(self, *, scope: ResourceScope, run_id: str, started_at: datetime | None = None) -> bool:
        """``pending`` → ``running`` 的唯一入口；已被别人领走时返回 ``False``。"""
        moment = _naive(started_at or datetime.now(UTC))
        with self._db.transaction() as conn:
            rows = self._db.execute(
                conn,
                "UPDATE platform_orfs_runs SET status='running', started_at=%s "
                "WHERE run_id=%s AND scope_key=%s AND status='pending'",
                (moment, run_id, scope.scope_key),
            )
        return bool(rows)

    def finish(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        status: Literal["succeeded", "failed"],
        report: OrfsReport | None = None,
        reason: str = "",
        finished_at: datetime | None = None,
    ) -> bool:
        """``running`` → 终态。只允许一次：重复提交终态返回 ``False``（红线 6，不覆盖历史）。"""
        moment = _naive(finished_at or datetime.now(UTC))
        if status == "succeeded":
            if report is None:
                raise ConflictError("succeeded 必须携带 ORFS 报告")
            report_json: str | None = report.model_dump_json()
            runner_run_id = report.run_id
        else:
            # 失败也保留 Runner 已产出的部分报告（若有），但绝不写成 succeeded。
            report_json = report.model_dump_json() if report is not None else None
            runner_run_id = report.run_id if report is not None else None
        text = (reason or "")[:MAX_REASON_CHARS]
        with self._db.transaction() as conn:
            rows = self._db.execute(
                conn,
                "UPDATE platform_orfs_runs SET status=%s, report_json=%s, runner_run_id=%s, "
                "reason=%s, finished_at=%s WHERE run_id=%s AND scope_key=%s AND status='running'",
                (status, report_json, runner_run_id, text, moment, run_id, scope.scope_key),
            )
        return bool(rows)

    def abandon_running(
        self, *, scope: ResourceScope, older_than: datetime, reason: str = "worker_lost"
    ) -> int:
        """把领了但再没心跳的行判为失败：进程重启后 ``running`` 不是"还在跑"的证据。"""
        with self._db.transaction() as conn:
            return int(self._db.execute(
                conn,
                "UPDATE platform_orfs_runs SET status='failed', reason=%s, finished_at=%s "
                "WHERE scope_key=%s AND status='running' AND started_at < %s",
                ((reason or "")[:MAX_REASON_CHARS], _naive(datetime.now(UTC)),
                 scope.scope_key, _naive(older_than)),
            ))

    # ------------------------------------------------------------------ 读取

    def get(self, *, scope: ResourceScope, run_id: str) -> OrfsRunRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {', '.join(f'`{name}`' for name in _COLUMNS)} FROM platform_orfs_runs "
                "WHERE run_id=%s AND scope_key=%s",
                (run_id, scope.scope_key),
            )
        return None if row is None else _row_to_record(row)

    def list_recent(
        self, *, scope: ResourceScope, limit: int = 20, design_id: str | None = None,
    ) -> list[OrfsRunRecord]:
        bounded = max(1, min(int(limit), 200))
        design_clause = " AND design_id=%s" if design_id is not None else ""
        params = (scope.scope_key, bounded) if design_id is None else (scope.scope_key, design_id, bounded)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {', '.join(f'`{name}`' for name in _COLUMNS)} FROM platform_orfs_runs "
                f"WHERE scope_key=%s{design_clause} ORDER BY created_at DESC, run_id DESC LIMIT %s",
                params,
            )
        return [_row_to_record(row) for row in rows]

    def next_pending(self, *, scope: ResourceScope) -> OrfsRunRecord | None:
        """按提交顺序取最早一条待执行；只读，不改状态（领取由 :meth:`claim` 做）。"""
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {', '.join(f'`{name}`' for name in _COLUMNS)} FROM platform_orfs_runs "
                "WHERE scope_key=%s AND status='pending' ORDER BY created_at, run_id LIMIT 1",
                (scope.scope_key,),
            )
        return None if row is None else _row_to_record(row)


__all__ = ["MAX_PARAMS_CHARS", "OrfsRunRecord", "OrfsRunState", "OrfsRunStore"]
