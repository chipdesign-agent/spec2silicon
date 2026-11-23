"""临时 pytest 插件：探测进程 CWD 何时失效（诊断 BLOCKER-007 遗留 3 例）。"""

from __future__ import annotations

import os
import sys

_last_ok: str | None = None
_first_bad: str | None = None
_reported = False


def _probe(nodeid: str) -> None:
    global _last_ok, _first_bad, _reported
    try:
        os.getcwd()
    except OSError as exc:  # pragma: no cover - 诊断用
        if not _reported:
            _reported = True
            print(
                f"\n[CWDPROBE] cwd invalid after {nodeid}; last valid: {_last_ok}; err={exc!r}",
                file=sys.stderr,
                flush=True,
            )
            _first_bad = nodeid
    else:
        _last_ok = nodeid


def pytest_runtest_teardown(item, nextitem):  # noqa: ANN001
    _probe(item.nodeid)


def pytest_sessionfinish(session, exitstatus):  # noqa: ANN001
    try:
        os.getcwd()
    except OSError as exc:
        print(f"[CWDPROBE] session end cwd invalid: {exc!r}", file=sys.stderr, flush=True)
    else:
        print(f"[CWDPROBE] session end cwd ok: {os.getcwd()}", file=sys.stderr, flush=True)
    print(f"[CWDPROBE] first_bad={_first_bad} last_ok={_last_ok}", file=sys.stderr, flush=True)
