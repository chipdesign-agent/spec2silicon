"""汇总 examples/fifo/out/*/results.xml 的真实计数与 checksum（用于 PROGRESS 记录）。

不做任何 PASS/FAIL 推断之外的计算：所有数字都直接来自文件本身。
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.errors import SimulationResultError  # noqa: E402
from app.tools.eda.results_xml import parse_results_xml  # noqa: E402


def main() -> int:
    out_root = REPO_ROOT / "examples" / "fifo" / "out"
    files = sorted(out_root.glob("*/results.xml"))
    if not files:
        print(f"未找到任何 results.xml（{out_root}）")
        return 1

    print("| RTL(tag) | tests | failures | skipped | sha256(results.xml) |")
    print("|---|---|---|---|---|")
    for path in files:
        try:
            counts = parse_results_xml(path)
        except SimulationResultError as exc:
            print(f"| {path.parent.name} | 解析失败：{exc.message} | - | - | - |")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        print(
            f"| {path.parent.name} | {counts.tests} | {counts.failures} | "
            f"{counts.skipped} | {digest[:16]}… |"
        )

    trace_root = REPO_ROOT / "examples" / "fifo" / "sim_build"
    for trace in sorted(trace_root.glob("*/op_trace.log")):
        digest = hashlib.sha256(trace.read_bytes()).hexdigest()
        lines = len(trace.read_text(encoding="utf-8").splitlines())
        print(f"\ntrace {trace.parent.name}: {lines} 行, sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
