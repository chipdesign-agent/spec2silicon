"""CirFix 适配双向验证（Phase E1 A 项）。

对每个 case 真跑 4 次仿真（全部走 ``make verify``，结论只来自 ``results.xml``）：

================  ==========================================
缺陷版 + 可见测试   必须失败（failures > 0）
缺陷版 + 隐藏测试   必须失败（failures > 0）
修复版 + 可见测试   必须通过（tests == 期望数 且 failures == 0）
修复版 + 隐藏测试   必须通过（同上）
================  ==========================================

判定口径（写进 validation.json，不含任何"估计"）：

* ``adapted``             —— 缺陷版被仿真抓到 + 修复版两套测试全过；
* ``adapted_compile_fail``—— 缺陷版编译不过（拿不到 results.xml），修复版全过；
* ``undetected``          —— 缺陷版两套测试都通过（缺陷等价或测试覆盖不到）；
* ``broken_golden``       —— 修复版未通过（说明适配出的测试本身有问题）。

用法：:

    ~/.venvs/cda/bin/python -m bench.cirfix.validate
    ~/.venvs/cda/bin/python -m bench.cirfix.validate --only decoder
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.runtime.env import with_eda_on_path  # noqa: E402
from app.tools.eda.results_xml import parse_results_xml  # noqa: E402
from bench.cirfix.manifest import CASES, SKIPPED, VALIDATION_OUT, Case  # noqa: E402

DEFAULT_TIMEOUT_S = 900.0


def _env(seed: int) -> dict[str, str]:
    env = with_eda_on_path(dict(os.environ))
    env["FIFO_SEED"] = str(seed)
    return env


def _tag(rtl_rel: str, test_module: str, default_module: str) -> str:
    tag = Path(rtl_rel).stem
    if test_module != default_module:
        tag = f"{tag}__{test_module}"
    return tag


def run_sim(
    case: Case,
    *,
    rtl_rel: str,
    testbench_rel: str | None,
    expected: int,
    seed: int,
) -> dict[str, object]:
    example_dir = case.example_dir
    default_module = f"{case.design}_test"
    argv = [
        "make",
        "-C",
        str(example_dir),
        f"RTL={rtl_rel}",
        f"EXPECTED_TESTS={expected}",
        f"PYTHON={sys.executable}",
    ]
    test_module = default_module
    if testbench_rel is not None:
        bench_path = (example_dir / testbench_rel).resolve()
        test_module = bench_path.stem
        argv += [f"TEST_MODULE={test_module}", f"VERIF_DIR={bench_path.parent}"]
    argv.append("verify")

    started = time.monotonic()
    try:
        proc = subprocess.run(  # noqa: S603 - argv 数组、shell=False（红线 5）
            argv,
            cwd=str(REPO_ROOT),
            env=_env(seed),
            capture_output=True,
            text=True,
            timeout=DEFAULT_TIMEOUT_S,
            check=False,
        )
        exit_code = proc.returncode
        stderr_tail = (proc.stderr or "")[-400:]
    except subprocess.TimeoutExpired:
        exit_code = -1
        stderr_tail = f"timeout > {DEFAULT_TIMEOUT_S}s"
    duration = round(time.monotonic() - started, 2)

    results_path = example_dir / "out" / _tag(rtl_rel, test_module, default_module) / "results.xml"
    counts = None
    if results_path.is_file():
        parsed = parse_results_xml(results_path)
        counts = {
            "tests": parsed.tests,
            "failures": parsed.failures,
            "skipped": parsed.skipped,
        }
    return {
        "rtl": rtl_rel,
        "testbench": testbench_rel,
        "expected_tests": expected,
        "command": argv,
        "exit_code": exit_code,
        "wall_seconds": duration,
        "counts": counts,
        "results_xml": str(results_path.relative_to(REPO_ROOT)),
        "stderr_tail": stderr_tail,
    }


def _passed(run: dict[str, object]) -> bool:
    counts = run.get("counts")
    return (
        run.get("exit_code") == 0
        and isinstance(counts, dict)
        and counts.get("tests") == run.get("expected_tests")
        and counts.get("failures") == 0
    )


def _failed_by_sim(run: dict[str, object]) -> bool:
    counts = run.get("counts")
    return isinstance(counts, dict) and (counts.get("failures") or 0) > 0


def _compiled(run: dict[str, object]) -> bool:
    counts = run.get("counts")
    return isinstance(counts, dict) and (counts.get("tests") or 0) > 0


def validate_case(case: Case, *, seed: int) -> dict[str, object]:
    buggy = f"rtl/{case.module}_buggy.v"
    golden = f"golden/{case.module}_golden.v"
    runs = {
        "buggy_visible": run_sim(
            case,
            rtl_rel=buggy,
            testbench_rel=case.visible_rel,
            expected=case.visible_tests,
            seed=seed,
        ),
        "buggy_hidden": run_sim(
            case,
            rtl_rel=buggy,
            testbench_rel=case.hidden_rel,
            expected=case.hidden_tests,
            seed=seed,
        ),
        "golden_visible": run_sim(
            case,
            rtl_rel=golden,
            testbench_rel=case.visible_rel,
            expected=case.visible_tests,
            seed=seed,
        ),
        "golden_hidden": run_sim(
            case,
            rtl_rel=golden,
            testbench_rel=case.hidden_rel,
            expected=case.hidden_tests,
            seed=seed,
        ),
    }

    golden_ok = _passed(runs["golden_visible"]) and _passed(runs["golden_hidden"])
    buggy_sim_fail = _failed_by_sim(runs["buggy_visible"]) or _failed_by_sim(runs["buggy_hidden"])
    buggy_compiles = _compiled(runs["buggy_visible"]) or _compiled(runs["buggy_hidden"])

    if not golden_ok:
        outcome = "broken_golden"
    elif buggy_sim_fail:
        outcome = "adapted"
    elif not buggy_compiles:
        outcome = "adapted_compile_fail"
    else:
        outcome = "undetected"

    detected_by = []
    if _failed_by_sim(runs["buggy_visible"]):
        detected_by.append("visible")
    if _failed_by_sim(runs["buggy_hidden"]):
        detected_by.append("hidden")

    return {
        "case_id": case.case_id,
        "design": case.design,
        "benchmark": case.benchmark,
        "variant": case.variant,
        "module": case.module,
        "defect_class": case.defect_class,
        "outcome": outcome,
        "detected_by": detected_by,
        "golden_passes": golden_ok,
        "counts": {name: run.get("counts") for name, run in runs.items()},
        "exit_codes": {name: run.get("exit_code") for name, run in runs.items()},
        "wall_seconds": {name: run.get("wall_seconds") for name, run in runs.items()},
        "runs": runs,
    }


def summarize(records: list[dict[str, object]], skipped: list[dict[str, object]]) -> dict[str, object]:
    total = len(records)
    adapted = [r for r in records if r["outcome"] == "adapted"]
    compile_fail = [r for r in records if r["outcome"] == "adapted_compile_fail"]
    undetected = [r for r in records if r["outcome"] == "undetected"]
    broken = [r for r in records if r["outcome"] == "broken_golden"]
    by_benchmark: dict[str, dict[str, int]] = {}
    for record in records:
        bucket = by_benchmark.setdefault(
            str(record["benchmark"]), {"cases": 0, "adapted": 0, "other": 0}
        )
        bucket["cases"] += 1
        if record["outcome"] == "adapted":
            bucket["adapted"] += 1
        else:
            bucket["other"] += 1
    return {
        "case_count": total,
        "adapted": len(adapted),
        "adapted_compile_fail": len(compile_fail),
        "undetected": len(undetected),
        "broken_golden": len(broken),
        "success_rate": round(len(adapted) / total, 4) if total else None,
        "detected_by_visible": sum(1 for r in adapted if "visible" in r["detected_by"]),
        "detected_by_hidden_only": sum(
            1 for r in adapted if r["detected_by"] == ["hidden"]
        ),
        "by_benchmark": by_benchmark,
        "skipped_count": len(skipped),
        "not_adapted": [
            {
                "case_id": r["case_id"],
                "outcome": r["outcome"],
                "counts": r["counts"],
                "exit_codes": r["exit_codes"],
            }
            for r in records
            if r["outcome"] != "adapted"
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CirFix 适配双向验证（真跑仿真）")
    parser.add_argument("--only", default=None, help="只跑 case_id 含该子串的题")
    parser.add_argument("--seed", type=int, default=20261112)
    parser.add_argument("--out", type=Path, default=VALIDATION_OUT)
    args = parser.parse_args(argv)

    cases = [case for case in CASES if args.only is None or args.only in case.case_id]
    if not cases:
        print(json.dumps({"error": "没有匹配的 case"}, ensure_ascii=False))
        return 2

    skipped = [
        {
            "benchmark": item.benchmark,
            "variant": item.variant,
            "category": item.category,
            "reason": item.reason,
        }
        for item in SKIPPED
    ]
    records: list[dict[str, object]] = []
    started = time.monotonic()
    for index, case in enumerate(cases, start=1):
        record = validate_case(case, seed=args.seed)
        records.append(record)
        print(
            f"[{index}/{len(cases)}] {case.case_id}: {record['outcome']} "
            f"detected_by={record['detected_by']} "
            f"buggy_visible={record['counts']['buggy_visible']} "
            f"golden_hidden={record['counts']['golden_hidden']}",
            flush=True,
        )

    if args.only is not None and args.out == VALIDATION_OUT:
        # 子集跑不许覆盖全量结果，避免把部分结论冒充完整结论
        print(json.dumps({"error": "--only 必须配合 --out 指向别的文件"}, ensure_ascii=False))
        return 2

    payload = {
        "schema_version": 1,
        "generated_from": "bench/cirfix/validate.py",
        "seed": args.seed,
        "wall_seconds": round(time.monotonic() - started, 1),
        "summary": summarize(records, skipped),
        "skipped": skipped,
        "cases": records,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=2))
    return 0 if payload["summary"]["adapted"] == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
