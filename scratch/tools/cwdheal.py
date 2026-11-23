"""临时 pytest 插件：CWD 失效时尝试 chdir 自愈（诊断 BLOCKER-007 遗留 3 例）。"""

from __future__ import annotations

import os
import sys

ROOT = "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent"
_events = 0


def _ensure(tag: str) -> None:
    global _events
    try:
        os.getcwd()
        return
    except OSError as exc:
        _events += 1
        if _events > 4:
            return
        try:
            mode = oct(os.stat(ROOT).st_mode)
        except OSError as stat_exc:
            mode = f"stat-fail {stat_exc!r}"
        print(f"\n[CWDHEAL] {tag}: getcwd fail {exc!r}; stat(ROOT)={mode}", file=sys.stderr, flush=True)
        try:
            os.chdir("/")
            os.chdir(ROOT)
        except OSError as chdir_exc:
            print(f"[CWDHEAL] heal chdir failed: {chdir_exc!r}", file=sys.stderr, flush=True)
            return
        try:
            print(f"[CWDHEAL] heal ok, getcwd={os.getcwd()}", file=sys.stderr, flush=True)
        except OSError as again:
            print(f"[CWDHEAL] chdir ok but getcwd still ENOENT: {again!r}", file=sys.stderr, flush=True)


def pytest_runtest_setup(item):  # noqa: ANN001
    _ensure("setup")


def pytest_runtest_teardown(item, nextitem):  # noqa: ANN001
    _ensure("teardown")


def pytest_sessionfinish(session, exitstatus):  # noqa: ANN001
    print(f"[CWDHEAL] session end; heal events seen={_events}", file=sys.stderr, flush=True)
