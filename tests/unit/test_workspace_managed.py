"""系统临时工作区与受管自动清理（阶段 5）。

只验证 ``CDA_WORK_DIR`` / ``CDA_WORK_RETAIN_HOURS`` 的解析、候选白名单与自动
清理接线：全部在 ``tmp_path`` 下造受管目录，不碰仓库内 ``scratch`` 的历史证据。
"""

from __future__ import annotations

import json
import os
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.errors import ConfigurationError
from app.runtime import workspace as workspace_module
from app.runtime.workspace import (
    AUTO_CLEAN_INTERVAL_S,
    DEFAULT_RETAIN_HOURS,
    MANAGED_KINDS,
    OWNER,
    WORK_DIR_ENV,
    WORK_RETAIN_ENV,
    RunWorkspace,
    auto_clean,
    clean_scratch,
    cleanup_candidates,
    configured_work_dir,
    repository_root,
    retention_hours,
    scratch_root,
)


def _managed(
    root: Path,
    *,
    finished_at: datetime,
    state: str = "completed",
    owner: str = OWNER,
    kind: str = "simulation",
    keep: bool = False,
    extra_file: bool = False,
) -> Path:
    """造一个受管、已结束的运行工作区目录。"""

    run_id = f"run-{finished_at:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex}"
    path = root / run_id
    path.mkdir(parents=True)
    meta = {"owner": owner, "run_id": run_id, "kind": kind,
            "created_at": finished_at.isoformat(), "parent_run_id": ""}
    (path / "workspace.json").write_text(json.dumps(meta), encoding="utf-8")
    (path / "finished.json").write_text(
        json.dumps({"state": state, "finished_at": finished_at.isoformat()}),
        encoding="utf-8",
    )
    if keep:
        (path / "KEEP").write_text("", encoding="utf-8")
    if extra_file:
        (path / "results.xml").write_text("<testsuite/>", encoding="utf-8")
    return path


def _make_symlink(link: Path, target: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        return False
    return True


@pytest.fixture(autouse=True)
def _clean_work_dir_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(WORK_DIR_ENV, raising=False)
    monkeypatch.delenv(WORK_RETAIN_ENV, raising=False)


# --------------------------------------------------------------------------- 解析


def test_work_dir_is_unset_by_default() -> None:
    assert configured_work_dir({}) is None
    assert configured_work_dir({WORK_DIR_ENV: "   "}) is None


def test_work_dir_accepts_absolute_path(tmp_path: Path) -> None:
    target = tmp_path / "cda-work"
    assert configured_work_dir({WORK_DIR_ENV: str(target)}) == target


def test_relative_work_dir_is_rejected() -> None:
    with pytest.raises(ConfigurationError):
        configured_work_dir({WORK_DIR_ENV: "relative/work"})


def test_symlink_work_dir_is_rejected(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    if not _make_symlink(link, real):
        pytest.fail("当前平台无法创建符号链接，无法验证 CDA_WORK_DIR 拒绝重解析目录")
    with pytest.raises(ConfigurationError):
        configured_work_dir({WORK_DIR_ENV: str(link)})


def test_scratch_root_falls_back_to_repository_scratch() -> None:
    assert configured_work_dir({}) is None
    assert scratch_root() == repository_root() / "scratch"


def test_scratch_root_prefers_configured_work_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "cda-work"
    monkeypatch.setenv(WORK_DIR_ENV, str(target))
    assert scratch_root() == target


def test_retention_hours_defaults_to_24() -> None:
    assert retention_hours({}) == DEFAULT_RETAIN_HOURS == 24.0


def test_retention_hours_accepts_non_negative_numbers() -> None:
    assert retention_hours({WORK_RETAIN_ENV: "6"}) == 6.0
    assert retention_hours({WORK_RETAIN_ENV: "0.5"}) == 0.5
    assert retention_hours({WORK_RETAIN_ENV: "0"}) == 0.0


@pytest.mark.parametrize("raw", ["abc", "-1", "inf", "nan"])
def test_retention_hours_rejects_invalid_values(raw: str) -> None:
    with pytest.raises(ConfigurationError):
        retention_hours({WORK_RETAIN_ENV: raw})


# --------------------------------------------------------------------------- 候选


def test_cleanup_candidates_select_only_managed_expired_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cda-work"
    monkeypatch.setenv(WORK_DIR_ENV, str(root))
    old = datetime.now(UTC) - timedelta(hours=48)
    fresh = datetime.now(UTC) - timedelta(minutes=5)

    expired = _managed(root, finished_at=old, extra_file=True)
    _managed(root, finished_at=fresh)                       # 未到期
    _managed(root, finished_at=old, state="running")         # 未结束
    _managed(root, finished_at=old, keep=True)               # 显式保留
    _managed(root, finished_at=old, owner="someone-else")    # 非本系统管理
    _managed(root, finished_at=old, kind="unmanaged")        # 未知类型
    (root / "tool-cache").mkdir()                            # 非 run 目录名

    selected = {item["run_id"] for item in cleanup_candidates(older_hours=24)}
    assert selected == {expired.name}
    assert cleanup_candidates(older_hours=72) == []


def test_cleanup_candidates_default_uses_retention_hours(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cda-work"
    monkeypatch.setenv(WORK_DIR_ENV, str(root))
    monkeypatch.setenv(WORK_RETAIN_ENV, "1")
    recent = _managed(root, finished_at=datetime.now(UTC) - timedelta(minutes=30))
    assert cleanup_candidates() == []  # 1 小时保留期内的 recent 除外

    monkeypatch.setenv(WORK_RETAIN_ENV, "0")
    assert {item["run_id"] for item in cleanup_candidates()} == {recent.name}


def test_cleanup_candidates_missing_root_is_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(WORK_DIR_ENV, str(tmp_path / "not-created"))
    assert cleanup_candidates(older_hours=0) == []


def test_clean_scratch_dry_run_and_explicit_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cda-work"
    monkeypatch.setenv(WORK_DIR_ENV, str(root))
    old = datetime.now(UTC) - timedelta(hours=48)
    first = _managed(root, finished_at=old, extra_file=True)
    second = _managed(root, finished_at=old, extra_file=True)

    listed = clean_scratch(run_ids=[], older_days=1, dry_run=True)
    assert {item["run_id"] for item in listed} == {first.name, second.name}
    assert first.exists() and second.exists()

    with pytest.raises(ConfigurationError):
        clean_scratch(run_ids=[], older_days=1, dry_run=False)
    with pytest.raises(ConfigurationError):
        clean_scratch(run_ids=[first.name, first.name], older_days=1, dry_run=False)
    with pytest.raises(ConfigurationError):
        clean_scratch(run_ids=["run-invalid"], older_days=1, dry_run=False)

    removed = clean_scratch(run_ids=[first.name], older_days=1, dry_run=False)
    assert [item["run_id"] for item in removed] == [first.name]
    assert not first.exists()
    assert second.exists()


def test_clean_scratch_explicit_batch_skips_full_candidate_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cda-work"
    monkeypatch.setenv(WORK_DIR_ENV, str(root))
    old = datetime.now(UTC) - timedelta(hours=48)
    paths = [_managed(root, finished_at=old) for _ in range(3)]
    original = workspace_module.cleanup_candidates
    calls = 0

    def counted(**kwargs: object) -> list[dict[str, str]]:
        nonlocal calls
        calls += 1
        return original(**kwargs)

    monkeypatch.setattr(workspace_module, "cleanup_candidates", counted)
    clean_scratch(run_ids=[path.name for path in paths], older_days=1, dry_run=False)
    assert calls == 0
    assert all(not path.exists() for path in paths)


def test_clean_scratch_rechecks_each_candidate_under_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cda-work"
    monkeypatch.setenv(WORK_DIR_ENV, str(root))
    path = _managed(root, finished_at=datetime.now(UTC) - timedelta(hours=48))

    @contextmanager
    def add_keep_before_check(_lock_path: Path):
        (path / "KEEP").write_text("", encoding="utf-8")
        yield

    monkeypatch.setattr(workspace_module, "file_lease", add_keep_before_check)
    with pytest.raises(ConfigurationError, match="状态变化或非白名单"):
        clean_scratch(run_ids=[path.name], older_days=1, dry_run=False)
    assert path.exists()


def test_managed_kinds_cover_every_real_workspace_kind() -> None:
    # RunWorkspace.create 只接受这些类型；候选清单必须与此保持一致
    assert {"simulation", "coverage", "formal", "regression"} <= MANAGED_KINDS


# --------------------------------------------------------------------------- 自动清理


def test_auto_clean_is_noop_without_work_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "repo-scratch"
    monkeypatch.setattr(workspace_module, "scratch_root", lambda: root)
    root.mkdir()
    old = datetime.now(UTC) - timedelta(hours=48)
    path = _managed(root, finished_at=old)
    before = set(root.iterdir())

    assert auto_clean() == []
    assert path.exists()
    assert set(root.iterdir()) == before


def test_auto_clean_removes_expired_managed_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cda-work"
    monkeypatch.setenv(WORK_DIR_ENV, str(root))
    monkeypatch.setenv(WORK_RETAIN_ENV, "24")
    old = datetime.now(UTC) - timedelta(hours=48)
    expired = _managed(root, finished_at=old, extra_file=True)
    kept = _managed(root, finished_at=old, keep=True)
    fresh = _managed(root, finished_at=datetime.now(UTC))

    removed = auto_clean()
    assert {item["run_id"] for item in removed} == {expired.name}
    assert not expired.exists()
    assert kept.exists()
    assert fresh.exists()


@pytest.mark.parametrize("started_at", [0.0, 1.0, AUTO_CLEAN_INTERVAL_S + 1])
def test_maybe_auto_clean_is_throttled(
    monkeypatch: pytest.MonkeyPatch, started_at: float,
) -> None:
    monkeypatch.setattr(workspace_module.time, "monotonic", lambda: started_at)
    calls: list[str] = []
    monkeypatch.setattr(workspace_module, "auto_clean", lambda: calls.append("run"))
    monkeypatch.setattr(workspace_module, "_last_auto_clean", None)

    workspace_module._maybe_auto_clean()
    workspace_module._maybe_auto_clean()  # 节流窗口内不再执行
    assert calls == ["run"]

    monkeypatch.setattr(
        workspace_module, "_last_auto_clean",
        workspace_module.time.monotonic() - AUTO_CLEAN_INTERVAL_S - 1,
    )
    workspace_module._maybe_auto_clean()
    assert calls == ["run", "run"]
    monkeypatch.setattr(workspace_module.time, "monotonic", lambda: started_at + AUTO_CLEAN_INTERVAL_S)
    workspace_module._maybe_auto_clean()
    workspace_module._maybe_auto_clean()
    assert calls == ["run", "run", "run"]


def test_maybe_auto_clean_never_blocks_workspace_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom() -> None:
        raise OSError("清理失败")

    monkeypatch.setattr(workspace_module, "auto_clean", boom)
    monkeypatch.setattr(workspace_module, "_last_auto_clean", None)
    workspace_module._maybe_auto_clean()  # 只记告警，不抛给调用方


def test_create_workspace_triggers_managed_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cda-work"
    monkeypatch.setenv(WORK_DIR_ENV, str(root))
    monkeypatch.setenv("CDA_MIN_FREE_BYTES", "0")
    monkeypatch.setenv("CDA_JOB_ESTIMATE_BYTES", "1")
    calls: list[str] = []
    monkeypatch.setattr(workspace_module, "auto_clean", lambda: calls.append("run"))
    monkeypatch.setattr(workspace_module, "_last_auto_clean", None)

    created = RunWorkspace.create("simulation")
    try:
        assert calls == ["run"]
        assert created.path.is_relative_to(root)
        meta = json.loads((created.path / "workspace.json").read_text(encoding="utf-8"))
        assert meta["owner"] == OWNER
        assert meta["kind"] == "simulation"
    finally:
        # 不污染仓库 scratch：tmp_path 由 pytest 清理
        assert created.path.is_relative_to(tmp_path)
