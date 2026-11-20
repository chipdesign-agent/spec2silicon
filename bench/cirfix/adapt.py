"""CirFix 子集适配器（Phase E1 A 项）：把上游缺陷样本转成本项目可跑工程。

每个 case 生成一个 ``examples/cirfix_<benchmark>_<variant>/`` 目录：:

    rtl/<module>_buggy.v                上游缺陷版（原样拷贝，不改一个字符）
    golden/<module>_golden.v            上游官方修复版（作为回归对照）
    verification/<design>_test.py       可见测试（来自 bench/cirfix/templates）
    verification_hidden/<design>_hidden_test.py   隐藏测试（独立参考模型）
    spec.yaml                           由 manifest 的端口/需求生成（不是从 RTL 反推）
    truth.json                          来源、sha256、逐行差异、用例数
    Makefile                            include examples/common.mk
    .cirfix_generated                   本目录由脚本生成的标记（覆盖保护用）

原则：
* 不覆盖任何非生成目录（缺 ``.cirfix_generated`` 标记即拒绝，红线 6）；
* 上游 RTL 逐字节拷贝，不做"顺手修一下"；
* ``EXPECTED_TESTS`` 由模板里 ``@cocotb.test()`` 个数统计，不手抄。

用法：:

    python -m bench.cirfix.adapt            # 生成 + 写 cases.json
    python -m bench.cirfix.adapt --check    # 只校验已生成内容与上游一致
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bench.cirfix.manifest import (  # noqa: E402
    BENCHMARKS,
    BENCHMARKS_DIR,
    CASES,
    CASES_OUT,
    SKIPPED,
    SOURCE_COMMIT,
    SOURCE_LICENSE,
    SOURCE_REPO,
    TEMPLATES_DIR,
    UPSTREAM_DIR,
    Case,
)

MARKER = ".cirfix_generated"

MAKEFILE_TEMPLATE = """\
# {design} 入口（CirFix 适配，Phase E1）
#
# 由 bench/cirfix/adapt.py 生成，请勿手改；改上游清单请改 manifest.py 后重跑。
#   make -C {example_rel}                 # 可见测试（缺陷版）
#   make -C {example_rel} verify          # 仿真 + results.xml 计数校验
#   make -C {example_rel} RTL=golden/{module}_golden.v verify
#   make -C {example_rel} TEST_MODULE={design}_hidden_test \\
#        VERIF_DIR=$(pwd)/{example_rel}/verification_hidden RTL=golden/{module}_golden.v

SIM ?= verilator
TOPLEVEL_LANG ?= verilog

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COCOTB_TOPLEVEL := {module}
DEFAULT_TEST_MODULE := {design}_test
TEST_MODULE ?= {design}_test
RTL ?= $(ROOT)/rtl/{module}_buggy.v
VERIF_DIR ?= $(ROOT)/verification
EXPECTED_TESTS ?= {visible_tests}

include $(ROOT)/../common.mk
"""


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _yaml_quote(value: str) -> str:
    escaped = value.replace('"', '\\"')
    return f'"{escaped}"'


def build_spec_yaml(case: Case) -> str:
    bench = BENCHMARKS[case.benchmark]
    lines = [
        f"design: {case.design}",
        f"title: {_yaml_quote(f'{bench.summary}（CirFix 变体 {case.variant}）')}",
        "version: 1",
        "parameters: {}",
        "ports:",
    ]
    for port in bench.ports:
        lines += [
            f"  - name: {port.name}",
            f"    direction: {port.direction}",
            f"    width: {port.width}",
            f"    description: {_yaml_quote(port.description)}",
        ]
    lines.append("functional_requirements:")
    for req_id, statement in bench.requirements:
        lines += [
            f"  - id: {req_id}",
            f"    statement: {_yaml_quote(statement)}",
            "    source: golden",
        ]
    lines.append("corner_cases:")
    for cc_id, condition, expected in bench.corners:
        lines += [
            f"  - id: {cc_id}",
            f"    condition: {_yaml_quote(condition)}",
            f"    expected: {_yaml_quote(expected)}",
        ]
    lines += [
        f"reset_strategy: {_yaml_quote(bench.reset_strategy)}",
        f"clocking: {_yaml_quote(bench.clocking)}",
        "",
    ]
    return "\n".join(lines)


def diff_info(buggy: str, golden: str) -> dict[str, object]:
    """逐行差异统计（只报事实，不做语义判断）。"""
    buggy_lines = buggy.splitlines()
    golden_lines = golden.splitlines()
    removed: list[int] = []
    added: list[int] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
        None, buggy_lines, golden_lines
    ).get_opcodes():
        if tag in ("replace", "delete"):
            removed += list(range(i1 + 1, i2 + 1))
        if tag in ("replace", "insert"):
            added += list(range(j1 + 1, j2 + 1))
    return {
        "changed_lines_buggy": removed,
        "changed_lines_golden": added,
        "changed_line_count": max(len(removed), len(added)),
        "first_diff_line": (removed or added or [None])[0],
    }


def _git(*args: str) -> str:
    proc = subprocess.run(  # noqa: S603 - argv 数组、shell=False
        ["git", "-C", str(UPSTREAM_DIR), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    return (proc.stdout or "").strip() if proc.returncode == 0 else ""


def upstream_info() -> dict[str, object]:
    license_text = _read(UPSTREAM_DIR / "LICENSE")
    return {
        "repo": SOURCE_REPO,
        "remote_origin": _git("remote", "get-url", "origin"),
        "commit": _git("rev-parse", "HEAD"),
        "commit_subject": _git("log", "-1", "--format=%s"),
        "commit_author": _git("log", "-1", "--format=%an <%ae>"),
        "commit_date": _git("log", "-1", "--format=%ad", "--date=short"),
        "license": SOURCE_LICENSE,
        "license_sha256": sha256_text(license_text),
        "license_first_line": license_text.splitlines()[0],
        "expected_commit": SOURCE_COMMIT,
        "commit_matches_manifest": _git("rev-parse", "HEAD") == SOURCE_COMMIT,
    }


def _assert_clean_target(target: Path) -> None:
    if not target.exists():
        return
    if not (target / MARKER).is_file():
        raise SystemExit(
            f"拒绝覆盖 {target}：该目录不是本脚本生成的（缺少 {MARKER}），请人工确认"
        )
    shutil.rmtree(target)


def _copy_template(template: Path, dest: Path, *, expected_name: str) -> int:
    text = _read(template)
    count = text.count("@cocotb.test()")
    if count <= 0:
        raise SystemExit(f"模板 {template} 里没有 @cocotb.test()，无法确定 {expected_name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    return count


def _assert_upstream_ready() -> None:
    if not (BENCHMARKS_DIR).is_dir():
        raise SystemExit(
            f"缺少上游 benchmarks 目录 {BENCHMARKS_DIR}：先克隆 CirFix（见 bench/cirfix/README 记录）"
        )
    head = _git("rev-parse", "HEAD")
    if head != SOURCE_COMMIT:
        raise SystemExit(
            f"上游 commit 与清单不一致：仓库 {head or '(未知)'} != manifest {SOURCE_COMMIT}"
        )


def build_case(case: Case) -> dict[str, object]:
    bench_dir = BENCHMARKS_DIR / case.benchmark
    buggy_src = bench_dir / case.buggy_file
    golden_src = bench_dir / case.fixed_file
    for path in (buggy_src, golden_src):
        if not path.is_file():
            raise SystemExit(f"缺少上游文件 {path}")

    target = case.example_dir
    _assert_clean_target(target)
    target.mkdir(parents=True, exist_ok=True)
    (target / MARKER).write_text(f"{case.case_id}\n", encoding="utf-8")

    buggy_text = _read(buggy_src)
    golden_text = _read(golden_src)
    module = case.module
    (target / "rtl").mkdir(parents=True, exist_ok=True)
    (target / "golden").mkdir(parents=True, exist_ok=True)
    buggy_rel = f"rtl/{module}_buggy.v"
    golden_rel = f"golden/{module}_golden.v"
    (target / buggy_rel).write_text(buggy_text, encoding="utf-8")
    (target / golden_rel).write_text(golden_text, encoding="utf-8")

    template_dir = TEMPLATES_DIR / case.benchmark
    visible_tests = _copy_template(
        template_dir / "visible.py",
        target / case.visible_rel,
        expected_name="可见测试",
    )
    hidden_tests = _copy_template(
        template_dir / "hidden.py",
        target / case.hidden_rel,
        expected_name="隐藏测试",
    )

    (target / "spec.yaml").write_text(build_spec_yaml(case), encoding="utf-8")
    example_rel = f"examples/{case.design}"
    (target / "Makefile").write_text(
        MAKEFILE_TEMPLATE.format(
            design=case.design,
            example_rel=example_rel,
            module=module,
            visible_tests=visible_tests,
        ),
        encoding="utf-8",
    )

    diff = diff_info(buggy_text, golden_text)
    truth = {
        "schema_version": 1,
        "dataset": "cirfix",
        "case_id": case.case_id,
        "design": case.design,
        "benchmark": case.benchmark,
        "module": module,
        "variant": case.variant,
        "defect_class": case.defect_class,
        "defect_note": case.note,
        "source": {
            "repo": SOURCE_REPO,
            "commit": SOURCE_COMMIT,
            "license": SOURCE_LICENSE,
            "benchmark_dir": f"benchmarks/{case.benchmark}",
            "buggy_path": f"benchmarks/{case.benchmark}/{case.buggy_file}",
            "golden_path": f"benchmarks/{case.benchmark}/{case.fixed_file}",
        },
        "buggy": {
            "path": buggy_rel,
            "sha256": sha256_text(buggy_text),
            "line_count": len(buggy_text.splitlines()),
        },
        "golden": {
            "path": golden_rel,
            "sha256": sha256_text(golden_text),
            "line_count": len(golden_text.splitlines()),
        },
        "diff": diff,
        "expected_tests": {"visible": visible_tests, "hidden": hidden_tests},
        "spec": "spec.yaml",
        "visible_test": case.visible_rel,
        "hidden_test": case.hidden_rel,
    }
    (target / "truth.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "case_id": case.case_id,
        "design": case.design,
        "benchmark": case.benchmark,
        "example_dir": example_rel,
        "buggy": buggy_rel,
        "golden": golden_rel,
        "module": module,
        "defect_class": case.defect_class,
        "expected_tests": {"visible": visible_tests, "hidden": hidden_tests},
        "diff": diff,
    }


def check_case(case: Case) -> list[str]:
    """校验磁盘内容与上游/manifest 一致（不写文件）。"""
    problems: list[str] = []
    target = case.example_dir
    if not (target / MARKER).is_file():
        return [f"{case.example_dir} 缺少生成标记"]
    bench_dir = BENCHMARKS_DIR / case.benchmark
    pairs = (
        (bench_dir / case.buggy_file, target / f"rtl/{case.module}_buggy.v"),
        (bench_dir / case.fixed_file, target / f"golden/{case.module}_golden.v"),
        (TEMPLATES_DIR / case.benchmark / "visible.py", target / case.visible_rel),
        (TEMPLATES_DIR / case.benchmark / "hidden.py", target / case.hidden_rel),
    )
    for src, dest in pairs:
        if not dest.is_file():
            problems.append(f"{dest} 不存在")
        elif sha256_text(_read(src)) != sha256_text(_read(dest)):
            problems.append(f"{dest} 与 {src.name} 内容不一致")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CirFix 子集适配（生成 examples/cirfix_*）")
    parser.add_argument("--check", action="store_true", help="只校验，不写文件")
    args = parser.parse_args(argv)

    _assert_upstream_ready()
    info = upstream_info()

    if args.check:
        problems = [problem for case in CASES for problem in check_case(case)]
        print(json.dumps({"checked": len(CASES), "problems": problems}, ensure_ascii=False))
        return 0 if not problems else 1

    (UPSTREAM_DIR / "upstream_info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    entries = [build_case(case) for case in CASES]
    payload = {
        "schema_version": 1,
        "generated_from": "bench/cirfix/adapt.py",
        "source": info,
        "case_count": len(entries),
        "benchmark_count": len({case.benchmark for case in CASES}),
        "skipped": [
            {
                "benchmark": item.benchmark,
                "variant": item.variant,
                "category": item.category,
                "reason": item.reason,
            }
            for item in SKIPPED
        ],
        "cases": entries,
    }
    CASES_OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "generated": len(entries),
                "skipped": len(SKIPPED),
                "cases_json": str(CASES_OUT.relative_to(REPO_ROOT)),
                "commit": info["commit"],
                "license": info["license"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
