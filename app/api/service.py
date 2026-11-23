"""API 服务层：任务编排、状态机与工件读取。

刻意不依赖 FastAPI：HTTP 只做编解码，业务状态在这层，单测可以直接驱动
:class:`RunManager`（不需要起服务器，也不需要真实 EDA）。

状态机::

    PENDING → RUNNING → PASSED / FAILED / BLOCKED / NOT_INSTALLED
                      ↘ ERROR（未预期异常，message 不回显堆栈）

进程重启后内存记录丢失：此时 ``GET /runs/{id}`` 回落为 ``UNKNOWN``（只列已落盘的
Artifact），**不猜**上次到底通过没有。
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.api.schemas import (
    ApiRunStatus,
    ArtifactView,
    RunDetail,
    RunList,
    RunRequest,
)
from app.errors import ArtifactNotFoundError, ChipDesignError, InvalidRequestError, TooManyRunsError
from app.models.artifacts import ArtifactRef
from app.models.enums import RunStatus
from app.observability.logging import get_logger
from app.state.main import new_run_id
from app.storage.artifact_store import ArtifactStore

logger = get_logger("api.service")

ACTIVE_STATUSES = (ApiRunStatus.PENDING, ApiRunStatus.RUNNING)


@dataclass(frozen=True)
class RunOutcome:
    """一次工作流运行的结构化产物（由 runner 返回，API 只搬运不改写）。"""

    status: RunStatus
    report: dict | None = None
    history: tuple[str, ...] = ()
    errors: tuple[dict, ...] = ()
    failure_kind: str | None = None
    isolation: dict = field(default_factory=dict)
    llm: dict | None = None


Runner = Callable[[RunRequest, str], RunOutcome]

_STATUS_MAP: dict[RunStatus, ApiRunStatus] = {
    RunStatus.PASSED: ApiRunStatus.PASSED,
    RunStatus.FAILED: ApiRunStatus.FAILED,
    RunStatus.BLOCKED: ApiRunStatus.BLOCKED,
    RunStatus.NOT_INSTALLED: ApiRunStatus.NOT_INSTALLED,
}


def _now() -> datetime:
    return datetime.now(UTC)


def _api_status(status: RunStatus) -> ApiRunStatus:
    mapped = _STATUS_MAP.get(status)
    if mapped is None:
        # PENDING/RUNNING 不应出现在终态；出现即视为异常，不把"未知"当成功
        raise ValueError(f"工作流返回了非终态：{status.value}")
    return mapped


@dataclass
class _Record:
    run_id: str
    request: RunRequest
    status: ApiRunStatus
    submitted_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    isolation: dict = field(default_factory=dict)
    report: dict | None = None
    history: list[str] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    failure_kind: str | None = None
    llm: dict | None = None

    def copy(self) -> _Record:
        return _Record(
            run_id=self.run_id,
            request=self.request,
            status=self.status,
            submitted_at=self.submitted_at,
            started_at=self.started_at,
            finished_at=self.finished_at,
            isolation=dict(self.isolation),
            report=None if self.report is None else dict(self.report),
            history=list(self.history),
            errors=[dict(item) for item in self.errors],
            failure_kind=self.failure_kind,
            llm=None if self.llm is None else dict(self.llm),
        )


class RunManager:
    """进程内任务管理器：提交 → 后台线程跑工作流 → 查询/下载。

    并发模型刻意保守：``workers`` 默认 1（同一时刻只允许一个仿真任务，避免多个
    Verilator 抢 CPU 导致超时），``max_pending`` 拒绝无限堆积。
    """

    def __init__(
        self,
        *,
        runner: Runner,
        store: ArtifactStore,
        example_dir: Path | str,
        workers: int = 1,
        max_pending: int = 8,
        max_records: int = 200,
    ) -> None:
        if workers < 1:
            raise ValueError("workers 至少为 1")
        if max_pending < 1:
            raise ValueError("max_pending 至少为 1")
        if max_records < 1:
            raise ValueError("max_records 至少为 1")
        self._runner = runner
        self._store = store
        self._example_dir = Path(example_dir).expanduser().resolve()
        self._max_pending = max_pending
        self._max_records = max_records
        self._lock = threading.RLock()
        self._records: dict[str, _Record] = {}
        self._futures: dict[str, Future[None]] = {}
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="cda-api")

    # ------------------------------------------------------------------ 提交

    def submit(self, request: RunRequest) -> RunDetail:
        """校验并排队；立即返回 ``PENDING`` 记录（真正执行在后台线程）。"""
        self._validate_request(request)
        with self._lock:
            active = sum(1 for rec in self._records.values() if rec.status in ACTIVE_STATUSES)
            if active >= self._max_pending:
                raise TooManyRunsError(
                    "排队任务已满，请稍后再试", active=active, limit=self._max_pending
                )
            run_id = new_run_id("api")
            record = _Record(
                run_id=run_id, request=request, status=ApiRunStatus.PENDING, submitted_at=_now()
            )
            self._records[run_id] = record
            self._futures[run_id] = self._pool.submit(self._execute, run_id, request)
            self._trim_locked()
            return self._render(record.copy(), artifacts=[])

    def _execute(self, run_id: str, request: RunRequest) -> None:
        self._patch(run_id, status=ApiRunStatus.RUNNING, started_at=_now())
        try:
            outcome = self._runner(request, run_id)
        except ChipDesignError as exc:
            logger.info("api run blocked", extra={"run_id": run_id, "code": exc.code})
            self._patch(
                run_id,
                status=ApiRunStatus.BLOCKED,
                finished_at=_now(),
                errors=[exc.to_dict()],
            )
            return
        except Exception as exc:  # noqa: BLE001 - 未预期异常必须落成 ERROR，不能静默吞掉
            logger.exception("api run crashed", extra={"run_id": run_id})
            self._patch(
                run_id,
                status=ApiRunStatus.ERROR,
                finished_at=_now(),
                errors=[{"code": "INTERNAL_ERROR", "message": f"{type(exc).__name__}: {exc}"}],
            )
            return

        try:
            status = _api_status(outcome.status)
        except ValueError as exc:
            status = ApiRunStatus.ERROR
            errors = [{"code": "INTERNAL_ERROR", "message": str(exc)}]
        else:
            errors = list(outcome.errors)
        self._patch(
            run_id,
            status=status,
            finished_at=_now(),
            report=outcome.report,
            history=list(outcome.history),
            errors=errors,
            failure_kind=outcome.failure_kind,
            isolation=dict(outcome.isolation),
            llm=outcome.llm,
        )

    def _patch(self, run_id: str, **fields: object) -> None:
        with self._lock:
            record = self._records.get(run_id)
            if record is None:  # pragma: no cover - 只有 close() 后才会发生
                logger.warning("api run record missing", extra={"run_id": run_id})
                return
            for key, value in fields.items():
                setattr(record, key, value)

    # ------------------------------------------------------------------ 查询

    @property
    def store(self) -> ArtifactStore:
        """本管理器使用的存储（供 API 下载路径复用，避免两套 store 指向不同根目录）。"""
        return self._store

    def get(self, run_id: str) -> RunDetail:
        if run_id.startswith("private-mutation-"):
            raise ArtifactNotFoundError("私有验证归档不通过普通 API 查询或下载")
        with self._lock:
            record = self._records.get(run_id)
            snapshot = None if record is None else record.copy()
        if snapshot is None:
            return self._recover(run_id)
        return self._render(snapshot, artifacts=self._artifact_views(run_id))

    def list(self, *, limit: int = 50) -> RunList:
        with self._lock:
            snapshots = [record.copy() for record in self._records.values()]
        snapshots.sort(key=lambda rec: rec.submitted_at, reverse=True)
        selected = snapshots[:limit]
        items = [self._render(rec, artifacts=self._artifact_views(rec.run_id)) for rec in selected]
        return RunList(items=items, total=len(snapshots))

    def stats(self) -> dict[str, int]:
        with self._lock:
            records = list(self._records.values())
        return {
            "total": len(records),
            "pending": sum(1 for rec in records if rec.status is ApiRunStatus.PENDING),
            "running": sum(1 for rec in records if rec.status is ApiRunStatus.RUNNING),
        }

    def artifacts(self, run_id: str) -> list[ArtifactView]:
        self.get(run_id)  # 存在性（不存在 → 404）
        return self._artifact_views(run_id)

    def artifact(self, run_id: str, name: str, version: int | None = None) -> ArtifactRef:
        self.get(run_id)
        refs = self._store.versions(run_id, name)
        if not refs:
            raise ArtifactNotFoundError("Artifact 不存在", run_id=run_id, name=name)
        if version is None:
            return refs[-1]
        for ref in refs:
            if ref.version == version:
                return ref
        raise ArtifactNotFoundError(
            "Artifact 版本不存在", run_id=run_id, name=name, version=version
        )

    # ------------------------------------------------------------------ 生命周期

    def close(self) -> None:
        """停止接受新任务；已排队的取消，已在跑的无法强杀（Python 线程限制）。"""
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------------ 内部

    def _artifact_views(self, run_id: str) -> list[ArtifactView]:
        return [ArtifactView.from_ref(ref) for ref in self._store.manifest(run_id)]

    def _render(self, record: _Record, *, artifacts: Sequence[ArtifactView]) -> RunDetail:
        report = record.report
        counts = None
        if report is not None:
            simulation = report.get("simulation") or {}
            raw = simulation.get("counts") or {}
            if raw:
                counts = (
                    f"tests={raw.get('tests')} failures={raw.get('failures')} "
                    f"skipped={raw.get('skipped')}"
                )
        return RunDetail(
            run_id=record.run_id,
            status=record.status,
            submitted_at=record.submitted_at,
            started_at=record.started_at,
            finished_at=record.finished_at,
            isolation=record.isolation,
            artifact_count=len(artifacts),
            counts=counts,
            failure_kind=record.failure_kind,
            request=record.request,
            report=report,
            errors=record.errors,
            history=record.history,
            artifacts=list(artifacts),
            llm=record.llm,
        )

    def _recover(self, run_id: str) -> RunDetail:
        """内存里没有该 run：若存储里也没有就 404，否则如实标记 ``UNKNOWN``。"""
        refs = self._store.manifest(run_id)
        if not refs:
            raise ArtifactNotFoundError(
                "run 不存在（进程内无记录，Artifact 存储也为空）", run_id=run_id
            )
        artifacts = [ArtifactView.from_ref(ref) for ref in refs]
        now = _now()
        return RunDetail(
            run_id=run_id,
            status=ApiRunStatus.UNKNOWN,
            submitted_at=now,
            artifact_count=len(artifacts),
            request=None,  # type: ignore[arg-type] - 恢复路径没有原始请求，保持 None
            history=[
                "进程内无该 run 的 API 记录（服务重启或由 CLI 产生）；"
                "状态未知，未做任何推断，已落盘工件仍可下载"
            ],
            artifacts=artifacts,
        )

    def _validate_request(self, request: RunRequest) -> None:
        llm = request.llm
        if llm is None or not llm.generate_rtl:
            self._checked_path(request.rtl, {".sv", ".v"}, "rtl")
        if llm is None or not llm.generate_spec:
            if request.spec is None:
                raise InvalidRequestError("必须提供 spec，或开启 llm.generate_spec", field="spec")
            self._checked_path(request.spec, {".yaml", ".yml", ".json"}, "spec")

    def _checked_path(self, relpath: str, suffixes: set[str], field_name: str) -> Path:
        candidate = (self._example_dir / relpath).resolve()
        if not candidate.is_relative_to(self._example_dir):
            raise InvalidRequestError(
                f"{field_name} 路径越出示例目录", field=field_name, path=relpath
            )
        if candidate.suffix.lower() not in suffixes:
            raise InvalidRequestError(
                f"{field_name} 扩展名不允许", field=field_name, allowed=sorted(suffixes)
            )
        if not candidate.is_file():
            raise InvalidRequestError(
                f"{field_name} 文件不存在", field=field_name, path=relpath
            )
        return candidate

    def _trim_locked(self) -> None:
        overflow = len(self._records) - self._max_records
        if overflow <= 0:
            return
        finished = [rec for rec in self._records.values() if rec.status not in ACTIVE_STATUSES]
        finished.sort(key=lambda rec: rec.submitted_at)
        for record in finished[:overflow]:
            self._records.pop(record.run_id, None)
            self._futures.pop(record.run_id, None)
