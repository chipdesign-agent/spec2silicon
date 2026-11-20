"""读一份真实的 ``results.xml`` 并给出结论（``make -C examples/fifo verify`` 的落地入口）。

规则（AGENTS.md 红线 1）：
* 结论**只能**由 :func:`app.tools.eda.results_xml.parse_results_xml` 的计数推导；
* 本脚本不采信 make / cocotb 的退出码，也不采信日志里的 "PASS" 字样；
* 只有 ``tests == --expected-tests`` 且 ``failures == 0`` 且 ``skipped == 0`` 才退出 0，
  其余一律非 0（结论写进 ``verdict:`` 行，供 CI 直接 grep）。

退出码：0=通过，1=不通过，2=结果证据缺失/不可解析，3=运行环境缺少项目依赖。

用法（WSL 内）：
    ~/.venvs/cda/bin/python scripts/check_results.py \
        --results examples/fifo/out/fifo/results.xml --expected-tests 7
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_BAD_EVIDENCE = 2
EXIT_BAD_ENV = 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="解析 results.xml 的真实计数并给出结论（不看退出码）"
    )
    parser.add_argument("--results", type=Path, required=True, help="results.xml 路径")
    parser.add_argument(
        "--expected-tests",
        type=int,
        default=None,
        help="期望的用例数；给出时必须完全一致，否则判不通过",
    )
    args = parser.parse_args(argv)

    try:
        from app.errors import ResultEvidenceError
        from app.tools.eda.results_xml import parse_results_xml
    except ModuleNotFoundError as exc:  # 依赖没装齐：明确报错，不静默跳过
        print(
            f"运行环境缺少项目依赖（{exc.name}）；请用装了依赖的 Python，"
            "例如 make verify PYTHON=~/.venvs/cda/bin/python",
            file=sys.stderr,
        )
        return EXIT_BAD_ENV

    try:
        counts = parse_results_xml(args.results)
    except ResultEvidenceError as exc:
        print(f"结果证据不可用: {exc.to_dict()}", file=sys.stderr)
        return EXIT_BAD_EVIDENCE

    problems: list[str] = []
    if args.expected_tests is not None and counts.tests != args.expected_tests:
        problems.append(f"tests={counts.tests} 与期望 {args.expected_tests} 不一致")
    if counts.failures:
        problems.append(f"failures={counts.failures}")
    if counts.skipped:
        problems.append(f"skipped={counts.skipped}（跳过的用例不算通过）")

    print(f"results: {args.results}")
    print(f"counts: tests={counts.tests} failures={counts.failures} skipped={counts.skipped}")
    if problems:
        print("verdict: FAIL —— " + "；".join(problems))
        return EXIT_FAIL
    print("verdict: PASS —— 计数与预期一致（证据来自 results.xml）")
    return EXIT_PASS


if __name__ == "__main__":
    raise SystemExit(main())