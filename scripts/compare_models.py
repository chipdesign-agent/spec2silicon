"""把 ``out/BENCH_<dataset>_<model>.json`` 汇总成 Markdown 对照表（Phase E1）。

用法（WSL 内）：:

    ~/.venvs/cda/bin/python scripts/compare_models.py
    ~/.venvs/cda/bin/python scripts/compare_models.py --inputs out/BENCH_mutants_*.json
    ~/.venvs/cda/bin/python scripts/compare_models.py --out out/E1_COMPARE.md

只读结果文件，不重跑、不重算结论；缺某个数据集就不出现在表里（并在 stderr 提示）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.e1.compare import compare, discover, load_result  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="E1 多模型对照表（Markdown）")
    parser.add_argument("--inputs", nargs="*", type=Path, default=None,
                        help="结果文件；不给则扫描 --dir 下所有 BENCH_*.json")
    parser.add_argument("--dir", type=Path, default=REPO_ROOT / "out")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "out" / "E1_COMPARE.md")
    args = parser.parse_args(argv)

    paths = discover(args.inputs, args.dir)
    if not paths:
        print(f"没有找到结果文件（扫描 {args.dir} 下的 BENCH_*.json）", file=sys.stderr)
        return 2
    missing = [path for path in paths if not path.is_file()]
    if missing:
        print(f"结果文件不存在：{missing}", file=sys.stderr)
        return 2

    results = [load_result(path) for path in paths]
    text = compare(results)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"已写入 {args.out}（{len(results)} 份结果）")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
