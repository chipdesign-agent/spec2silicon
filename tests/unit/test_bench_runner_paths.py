"""基准运行器的路径与超时口径回归测试。

两条历史缺陷：

1. ``--record-dir`` 传**相对路径**时，``run_dataset`` 末尾的
   ``ctx.record_subdir.relative_to(REPO_ROOT)`` 抛
   ``ValueError: 'out/records-x/m' is not in the subpath of '/mnt/c/...'``。
   根因是 ``relative_to`` 不接受“相对 vs 绝对”混用；修法是先 ``resolve()``。
2. ``LLM_TIMEOUT_S`` 曾不可配（120s 硬编码）。现在非法值必须在开跑前报
   ``ConfigurationError``，而不是悄悄退回默认值——否则日志/结果里的超时口径
   与实际不一致。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.llm_transport import DEFAULT_TIMEOUT_S
from app.errors import ConfigurationError
from bench.e1.runner import REPO_ROOT, RunContext, declared_timeout_s, repo_relative


def test_repo_relative_accepts_absolute_path_inside_repo() -> None:
    assert repo_relative(REPO_ROOT / "out" / "records") == "out/records"


def test_repo_relative_accepts_relative_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """回归：相对 record-dir 曾让 relative_to(REPO_ROOT) 直接抛 ValueError。"""
    monkeypatch.chdir(REPO_ROOT)
    assert repo_relative(Path("out") / "records-rel") == "out/records-rel"


def test_repo_relative_falls_back_to_absolute_outside_repo(tmp_path: Path) -> None:
    outside = tmp_path / "records-outside"
    assert repo_relative(outside) == str(outside.resolve())


def test_run_context_relative_record_dir_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    """端到端复现：RunContext(record_dir=相对路径) + repo_relative 不得抛异常。"""
    monkeypatch.chdir(REPO_ROOT)
    ctx = RunContext(
        dataset="cirfix",
        model="m1",
        mode="replay",
        record_dir=Path("out/records-rel"),
        out_dir=Path("out"),
        session="regression",
    )
    assert repo_relative(ctx.record_subdir) == "out/records-rel/m1"


def test_declared_timeout_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_TIMEOUT_S", raising=False)
    assert declared_timeout_s() == DEFAULT_TIMEOUT_S


def test_declared_timeout_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_TIMEOUT_S", "300")
    assert declared_timeout_s() == 300.0


def test_declared_timeout_rejects_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    """非法值必须开跑前失败，不能写成默认值继续跑（口径会失真）。"""
    for bad in ("soon", "0", "-1", "nan"):
        monkeypatch.setenv("LLM_TIMEOUT_S", bad)
        with pytest.raises(ConfigurationError, match="LLM_TIMEOUT_S"):
            declared_timeout_s()
