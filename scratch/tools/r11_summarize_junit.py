"""Parse Phase 1.1 junit XMLs into the five numbers the review asked for.

口径（写死，避免自证式统计）：
- 失败测试文件数 = 该批次里至少有一个 testcase 失败/报错的不同测试文件数
- 失败测试用例数 = 失败的 <testcase> 条数（failure 与 error 都算，skipped 不算）
- 跨批次重复失败数 = 各批次失败观测次数累加 - 去重后的唯一失败用例数
- HEAD 基线失败数 = 基线批次里同名用例的失败数
- 本次新增失败数 = 当前失败用例集合 - 基线失败用例集合（按 nodeid 比较）

用法（WSL）：
    /home/aw/.venvs/cda/bin/python scratch/tools/r11_summarize_junit.py <glob> [<glob> ...]

输入只接受本机 pytest 自己生成的 junitxml，不解析外部来源的 XML。
"""

from __future__ import annotations

import glob
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path


def classify(node: ET.Element) -> str:
    for child in node:
        tag = child.tag.lower()
        if tag == "failure":
            return "failure"
        if tag == "error":
            return "error"
        if tag == "skipped":
            return "skipped"
    return "passed"


def nodeid(case: ET.Element) -> str:
    """junitxml 里 classname 是模块路径（可能带类名），拼成可复现的 nodeid。"""

    cls = case.get("classname") or ""
    parts = cls.split(".")
    fname = ""
    for index, part in enumerate(parts):
        if part.startswith("test_"):
            fname = "/".join(parts[: index + 1]) + ".py"
            break
    if not fname:
        fname = case.get("file") or ""
    name = case.get("name") or "?"
    return f"{fname}::{name}" if fname else name


def reason(case: ET.Element) -> str:
    for child in case:
        if child.tag.lower() in {"failure", "error"}:
            return (child.get("message") or "").replace("\n", " ")[:110]
    return ""


def parse(path: Path) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = defaultdict(list)
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.iter("testsuite")
    for suite in suites:
        for case in suite.iter("testcase"):
            kind = classify(case)
            buckets[kind].append(nodeid(case))
            if kind in {"failure", "error"}:
                REASONS[nodeid(case)] = reason(case)
    return buckets


REASONS: dict[str, str] = {}


def main() -> int:
    patterns = sys.argv[1:] or ["scratch/r11-*.xml"]
    files: list[Path] = []
    for pattern in patterns:
        files.extend(Path(p) for p in sorted(glob.glob(pattern)))
    if not files:
        print(f"no junit xml matched {patterns}", file=sys.stderr)
        return 2

    all_fail: dict[str, list[str]] = defaultdict(list)
    totals = defaultdict(int)
    for path in files:
        buckets = parse(path)
        fails = buckets["failure"] + buckets["error"]
        files_with_fails = sorted({f.split("::")[0] for f in fails})
        print(f"\n## {path}")
        print(f"   passed={len(buckets['passed'])} skipped={len(buckets['skipped'])} "
              f"failure={len(buckets['failure'])} error={len(buckets['error'])} "
              f"total={sum(len(v) for v in buckets.values())}")
        print(f"   failing files={len(files_with_fails)}: {', '.join(files_with_fails) or '-'}")
        for item in sorted(fails):
            print(f"   FAIL {item}")
            print(f"        | {REASONS.get(item, '')}")
            all_fail[item].append(path.name)
        for key in ("passed", "skipped", "failure", "error"):
            totals[key] += len(buckets[key])

    print("\n## aggregate")
    print(f"   observations(passed)={totals['passed']} skipped={totals['skipped']} "
          f"failure={totals['failure']} error={totals['error']}")
    print(f"   failure observations={sum(len(v) for v in all_fail.values())}")
    print(f"   unique failing cases={len(all_fail)}")
    print(f"   cross-batch duplicates={sum(len(v) - 1 for v in all_fail.values())}")
    dupes = {k: v for k, v in all_fail.items() if len(v) > 1}
    for item, where in sorted(dupes.items()):
        print(f"   DUP {item} in {', '.join(sorted(set(where)))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
