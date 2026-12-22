"""P13 只读取证：本次改动的文件是否落在各设计的 verification_digest 闭包里。

不修改任何文件；只调用既有 ``_snapshot_files`` 打印闭包成员，用于如实登记指纹漂移范围。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.verification.registry import get_design_profile, supported_designs  # noqa: E402
from app.workflow.v2.dependencies import _snapshot_files  # noqa: E402

#: 本轮改动、且可能在闭包内的文件
CHANGED = (
    "examples/fifo/verification/fifo_test.py",
    "app/verification/drivers.py",
    "app/verification/cycle_recorder.py",
    "app/tools/eda/cycle_trace.py",
    "app/tools/eda/failure_window.py",
    "scripts/p55_gate.py",
)


def main() -> int:
    for name in supported_designs():
        try:
            profile = get_design_profile(name, root=ROOT)
            files = _snapshot_files(profile, ROOT)
        except Exception as exc:  # noqa: BLE001 - 取证要看到真实失败
            print(f"{name:12s} SKIP {type(exc).__name__}: {str(exc)[:80]}")
            continue
        paths = {item.path for item in files}
        hit = [path for path in CHANGED if path in paths]
        print(f"{name:12s} files={len(files):3d} 命中本轮改动={hit or '无'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
