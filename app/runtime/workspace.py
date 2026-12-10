"""运行工作区、磁盘准入与显式保留策略；导入本模块没有副作用。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.errors import ConfigurationError
from app.observability.logging import get_logger

logger = get_logger("runtime.workspace")

OWNER = "chipdesign-scratch-v1"
RUN_PATTERN = re.compile(r"run-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{32}\Z")
MANAGED_KINDS = frozenset({"lint", "simulation", "coverage", "formal", "regression", "batch",
                           "probe", "synthesis", "schematic", "backend",
                           "fpga-impl", "asic-impl", "orfs"})
GIB = 1024 ** 3

#: 系统临时工作区根目录；未配置时仍用 ``<repo>/scratch``（保持历史行为）。
WORK_DIR_ENV = "CDA_WORK_DIR"
#: 受管工作区保留小时数；仅在配置了 ``CDA_WORK_DIR`` 时自动生效。
WORK_RETAIN_ENV = "CDA_WORK_RETAIN_HOURS"
DEFAULT_RETAIN_HOURS = 24.0
#: 仓库内 ``scratch`` 的默认保留天数（仍只由显式 ``clean_scratch`` 删除）。
DEFAULT_RETAIN_DAYS = 7.0
#: 自动清理的节流间隔：新建工作区时才触发，且不频繁扫描。
AUTO_CLEAN_INTERVAL_S = 600.0
_last_auto_clean: float | None = None


# --------------------------------------------------------------------------- 根


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def configured_work_dir(env: Mapping[str, str] | None = None) -> Path | None:
    """解析 ``CDA_WORK_DIR``：必须是绝对路径，不接受符号链接/重解析。"""

    source = os.environ if env is None else env
    raw = (source.get(WORK_DIR_ENV) or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ConfigurationError(f"{WORK_DIR_ENV} 必须是绝对路径", env=WORK_DIR_ENV, value=raw)
    if path.is_symlink():
        raise ConfigurationError(
            f"{WORK_DIR_ENV} 不允许是符号链接或重解析目录", env=WORK_DIR_ENV
        )
    return path


def scratch_root() -> Path:
    """受管工作区根：``CDA_WORK_DIR`` 优先，否则为仓库内 ``scratch``。"""

    root = configured_work_dir() or (repository_root() / "scratch")
    if root.is_symlink() or (root.exists() and root.resolve() != root.absolute()):
        raise ConfigurationError("工作区不允许是符号链接或重解析目录")
    return root


def retention_hours(env: Mapping[str, str] | None = None) -> float:
    source = os.environ if env is None else env
    raw = (source.get(WORK_RETAIN_ENV) or "").strip()
    if not raw:
        return DEFAULT_RETAIN_HOURS
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(
            f"{WORK_RETAIN_ENV} 必须是非负有限数（小时）", env=WORK_RETAIN_ENV, value=raw
        ) from exc
    if not math.isfinite(value) or value < 0:
        raise ConfigurationError(
            f"{WORK_RETAIN_ENV} 必须是非负有限数（小时）", env=WORK_RETAIN_ENV, value=raw
        )
    return value


def require_space(*, jobs: int = 1, path: Path | None = None) -> dict[str, int]:
    """批量开跑前及每次领任务前检查；不清理、不预分配、不启动工具。"""
    if jobs < 1:
        raise ConfigurationError("jobs 必须为正整数")
    try:
        reserve = int(os.environ.get("CDA_MIN_FREE_BYTES", str(5 * GIB)))
        per_job = int(os.environ.get("CDA_JOB_ESTIMATE_BYTES", str(256 * 1024 ** 2)))
    except ValueError as exc:
        raise ConfigurationError("磁盘预算必须为整数 byte") from exc
    if reserve < 0 or per_job <= 0:
        raise ConfigurationError("磁盘保留量不得为负，任务预算必须为正")
    target = (path or scratch_root()).absolute()
    while not target.exists():
        target = target.parent
    free = shutil.disk_usage(target).free
    required = reserve + per_job * jobs
    if free < required:
        raise ConfigurationError("磁盘余量不足，拒绝启动批次", free=free, required=required)
    return {"free_bytes": free, "required_bytes": required, "jobs": jobs}


@dataclass(frozen=True)
class BuildKey:
    trace: str
    coverage: bool
    isolation: str
    tool_versions: tuple[tuple[str, str], ...]
    source_digest: str
    recipe_digest: str
    image: str = ""

    @property
    def digest(self) -> str:
        if self.trace not in {"none", "vcd", "fst"} or self.isolation not in {"none", "docker"}:
            raise ConfigurationError("构建模式非法")
        if not self.tool_versions or any(not value for _, value in self.tool_versions):
            raise ConfigurationError("构建键缺少工具版本，禁止复用未知工具缓存")
        payload = asdict(self)
        payload["tool_versions"] = sorted(self.tool_versions)
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def file_digest(*paths: Path) -> str:
    digest = hashlib.sha256()
    for path in paths:
        data = path.read_bytes()
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


@contextmanager
def file_lease(path: Path) -> Iterator[None]:
    """进程级非阻塞租约；锁文件保留，不用 PID 存活猜测，也不终止进程。"""
    if path.is_symlink():
        raise ConfigurationError("租约路径不得为符号链接")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0, 2)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ConfigurationError("工作区正在使用") from exc
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ConfigurationError("工作区正在使用") from exc
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


@dataclass(frozen=True)
class RunWorkspace:
    run_id: str
    path: Path

    @classmethod
    def create(cls, kind: str, *, parent_run_id: str = "") -> RunWorkspace:
        if kind not in MANAGED_KINDS:
            raise ConfigurationError("未知工作区类型", kind=kind)
        require_space()
        root = scratch_root()
        root.mkdir(parents=True, exist_ok=True)
        _maybe_auto_clean()
        now = datetime.now(UTC)
        run_id = f"run-{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex}"
        path = root / run_id
        path.mkdir(exist_ok=False)
        with (path / "workspace.json").open("x", encoding="utf-8") as handle:
            json.dump({"owner": OWNER, "run_id": run_id, "kind": kind,
                       "created_at": now.isoformat(), "parent_run_id": parent_run_id}, handle)
        return cls(run_id, path)

    @contextmanager
    def active(self) -> Iterator[RunWorkspace]:
        with file_lease(self.path.parent / ".locks" / self.run_id):
            if (self.path / "finished.json").exists():
                raise ConfigurationError("已结束工作区不得再次运行", run_id=self.run_id)
            state = "aborted"
            try:
                yield self
                state = "completed"
            finally:
                with (self.path / "finished.json").open("x", encoding="utf-8") as handle:
                    payload = {"state": state, "finished_at": datetime.now(UTC).isoformat()}
                    json.dump(payload, handle)

    def build_dir(self, key: BuildKey) -> Path:
        path = self.path / "build" / key.digest
        path.mkdir(parents=True, exist_ok=False)
        text = json.dumps(asdict(key), sort_keys=True)
        (path / "build-key.json").write_text(text, encoding="utf-8")
        return path


def _cleanup_entry(
    path: Path, *, root: Path, days: float, now: datetime
) -> dict[str, str] | None:
    """复核单个直接子目录；清单枚举与实际删除共用同一白名单。"""

    if not RUN_PATTERN.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
        return None
    try:
        if any(
            p.is_symlink() or p.resolve().is_relative_to(root) is False
            for p in path.rglob("*")
        ):
            return None
        meta = json.loads((path / "workspace.json").read_text(encoding="utf-8"))
        end = json.loads((path / "finished.json").read_text(encoding="utf-8"))
        stamp = datetime.fromisoformat(end["finished_at"])
        if (meta["owner"] != OWNER or meta["run_id"] != path.name
                or meta["kind"] not in MANAGED_KINDS
                or end["state"] not in {"completed", "aborted"}
                or stamp.tzinfo is None or (now - stamp).total_seconds() < days * 86400):
            return None
        if (path / "KEEP").exists():
            return None
        return {"run_id": path.name, "kind": meta["kind"], "path": str(path)}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def cleanup_candidates(
    *, older_days: float | None = None, older_hours: float | None = None
) -> list[dict[str, str]]:
    """只列受管、已结束且到期的直接子目录；未结束、工具目录与证据永不入选。"""

    if older_days is None and older_hours is None:
        older_days = (
            retention_hours() / 24 if configured_work_dir() is not None
            else DEFAULT_RETAIN_DAYS
        )
    days = older_days if older_days is not None else float(older_hours or 0) / 24
    if not math.isfinite(days) or days < 0:
        raise ConfigurationError("保留天数必须为非负有限数")
    root = scratch_root()
    if not root.is_dir():
        return []
    now = datetime.now(UTC)
    entries = []
    for path in sorted(root.iterdir()):
        entry = _cleanup_entry(path, root=root, days=days, now=now)
        if entry is not None:
            entries.append(entry)
    return entries


def auto_clean(*, env: Mapping[str, str] | None = None) -> list[dict[str, str]]:
    """系统临时工作区的受管自动清理。

    只在显式配置 ``CDA_WORK_DIR`` 时生效：仓库内 ``scratch`` 保存历史证据，
    自动清理会让“可复查”失效，因此仍只允许显式 ``clean_scratch``。
    删除范围与显式清理完全一致（受管 owner、已结束、无 ``KEEP``、非符号链接），
    并且每项都在租约下复核一次。
    """

    if configured_work_dir(env) is None:
        return []
    candidates = cleanup_candidates(older_hours=retention_hours(env))
    removed: list[dict[str, str]] = []
    root = scratch_root()
    days = retention_hours(env) / 24
    for item in candidates:
        path = Path(item["path"])
        try:
            with file_lease(root / ".locks" / item["run_id"]):
                fresh = _cleanup_entry(path, root=root, days=days, now=datetime.now(UTC))
                if fresh is None:
                    continue
                shutil.rmtree(path)
                removed.append(item)
        except (OSError, ConfigurationError):
            logger.warning("work dir cleanup skipped", extra={"run_id": item["run_id"]})
    if removed:
        logger.info("work dir auto cleaned", extra={"count": len(removed)})
    return removed


def _maybe_auto_clean() -> None:
    """新建工作区时按 ``AUTO_CLEAN_INTERVAL_S`` 节流跑一次受管清理。

    只在配置了 ``CDA_WORK_DIR`` 时才有实际动作（:func:`auto_clean` 自己判定）；
    清理失败不得阻断新建工作区，只记一条告警。
    """

    global _last_auto_clean
    now = time.monotonic()
    if _last_auto_clean is not None and now - _last_auto_clean < AUTO_CLEAN_INTERVAL_S:
        return
    _last_auto_clean = now
    try:
        auto_clean()
    except (OSError, ConfigurationError):
        logger.warning("work dir auto clean failed")


def clean_scratch(
    *, run_ids: list[str], older_days: float = 7, dry_run: bool = True
) -> list[dict[str, str]]:
    """删除能力只能由显式管理入口调用；默认只列清单，运行链不调用。"""
    if not math.isfinite(older_days) or older_days < 0:
        raise ConfigurationError("保留天数必须为非负有限数")
    if len(run_ids) != len(set(run_ids)):
        raise ConfigurationError("清理请求含重复的 run_id")
    if any(not isinstance(name, str) or not RUN_PATTERN.fullmatch(name) for name in run_ids):
        raise ConfigurationError("清理请求含非法 run_id")
    if not run_ids:
        if not dry_run:
            raise ConfigurationError("实际清理必须逐项指定 --run-id，禁止全量隐式删除")
        return cleanup_candidates(older_days=older_days)

    root = scratch_root()
    if dry_run:
        chosen = []
        now = datetime.now(UTC)
        for name in run_ids:
            entry = _cleanup_entry(root / name, root=root, days=older_days, now=now)
            if entry is None:
                raise ConfigurationError("清理请求含非白名单、未结束或保留中的 run_id")
            chosen.append(entry)
        return chosen

    chosen = []
    for name in run_ids:
        path = root / name
        with file_lease(root / ".locks" / name):
            entry = _cleanup_entry(path, root=root, days=older_days, now=datetime.now(UTC))
            if entry is None:
                raise ConfigurationError("工作区状态变化或非白名单，停止清理")
            shutil.rmtree(path)
            chosen.append(entry)
    return chosen
