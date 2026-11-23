"""运行工作区、磁盘准入与显式保留策略；导入本模块没有副作用。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.errors import ConfigurationError

OWNER = "chipdesign-scratch-v1"
RUN_PATTERN = re.compile(r"run-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{32}\Z")
MANAGED_KINDS = frozenset({"lint", "simulation", "coverage", "formal", "regression", "batch",
                           "probe", "synthesis", "schematic", "backend"})
GIB = 1024 ** 3


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def scratch_root() -> Path:
    # 与源码同一挂载根，禁止通过环境变量把清理边界扩至任意目录。
    root = repository_root() / "scratch"
    if root.is_symlink() or (root.exists() and root.resolve() != root.absolute()):
        raise ConfigurationError("scratch 不允许是符号链接或重解析目录")
    return root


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


def cleanup_candidates(*, older_days: float = 7) -> list[dict[str, str]]:
    """只列受管、已结束且到期的直接子目录；未结束、工具目录与证据永不入选。"""
    if not math.isfinite(older_days) or older_days < 0:
        raise ConfigurationError("保留天数必须为非负有限数")
    root = scratch_root()
    if not root.is_dir():
        return []
    now = datetime.now(UTC)
    entries = []
    for path in sorted(root.iterdir()):
        if not RUN_PATTERN.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
            continue
        try:
            if any(
                p.is_symlink() or p.resolve().is_relative_to(root) is False
                for p in path.rglob("*")
            ):
                continue
            meta = json.loads((path / "workspace.json").read_text(encoding="utf-8"))
            end = json.loads((path / "finished.json").read_text(encoding="utf-8"))
            stamp = datetime.fromisoformat(end["finished_at"])
            if (meta["owner"] != OWNER or meta["run_id"] != path.name
                    or meta["kind"] not in MANAGED_KINDS
                    or end["state"] not in {"completed", "aborted"}
                    or stamp.tzinfo is None or (now - stamp).total_seconds() < older_days * 86400):
                continue
            if (path / "KEEP").exists():
                continue
            entries.append({"run_id": path.name, "kind": meta["kind"], "path": str(path)})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return entries


def clean_scratch(
    *, run_ids: list[str], older_days: float = 7, dry_run: bool = True
) -> list[dict[str, str]]:
    """删除能力只能由显式管理入口调用；默认只列清单，运行链不调用。"""
    candidates = {row["run_id"]: row for row in cleanup_candidates(older_days=older_days)}
    if len(run_ids) != len(set(run_ids)) or any(name not in candidates for name in run_ids):
        raise ConfigurationError("清理请求含非白名单、未结束、保留中或重复的 run_id")
    chosen = [candidates[name] for name in run_ids] if run_ids else list(candidates.values())
    if dry_run:
        return chosen
    if not run_ids:
        raise ConfigurationError("实际清理必须逐项指定 --run-id，禁止全量隐式删除")
    for item in chosen:
        with file_lease(scratch_root() / ".locks" / item["run_id"]):
            fresh = {row["run_id"] for row in cleanup_candidates(older_days=older_days)}
            if item["run_id"] not in fresh:
                raise ConfigurationError("工作区状态变化，停止清理")
            shutil.rmtree(Path(item["path"]))
    return chosen
