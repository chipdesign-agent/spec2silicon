"""Phase 8b 突变战役：把候选突变体落盘、逐个跑可见/隐藏测试、产出 truth.json。

口径（写进 docs/mutation.md，与代码一致）
------------------------------------------
* ``generated``        mutate.py 产出的候选数（已去重、已排序）
* ``compile_failed``   仿真根本没跑起来（编译 / 展开失败）：丢弃
* ``other``            结果文件缺失但日志里没有编译错误（超时、cocotb 启动失败等）：丢弃
* ``equivalent``       仿真正常跑完、可见与隐藏测试都没失败：视为等价突变，丢弃
* ``killed_visible``   可见测试检出
* ``killed_hidden``    可见测试全过、隐藏测试检出（"仅隐藏测试检出"）
* ``runnable = killed + equivalent``  →  ``检出率 = killed / runnable``
  语料（truth.json）只收 killed，所以"语料内检出率"恒为 100%，必须同时看 runnable 口径。

用法
----
    python -m bench.mutants.campaign --jobs 6                 # 全量
    python -m bench.mutants.campaign --designs counter        # 只跑一个设计
    python -m bench.mutants.campaign --dry-run                # 只落盘不仿真
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from app.errors import SimulationResultError
from app.tools.eda.results_xml import parse_results_xml
from bench.mutants.mutate import (
    DEFAULT_SEED,
    DESIGNS,
    REPO_ROOT,
    Candidate,
    apply,
    generate,
    load_source,
)

MUTANTS_DIR = Path(__file__).resolve().parent
WORK_DIR = MUTANTS_DIR / "work"
PRIVATE_DIR = MUTANTS_DIR / "private"
TRUTH_PATH = MUTANTS_DIR / "truth.json"
REPORT_PATH = MUTANTS_DIR / "report.json"

KILLED = ("killed_visible", "killed_hidden")
DISCARD = ("compile_failed", "other", "equivalent")

#: 可选外层包装（docker_sample.py 注入 ``docker run``；默认不包装，直接在宿主执行）
ARGV_WRAPPER = None

_COMPILE_MARKERS = (
    "%Error",
    "%Error-",
    "error:",
    "Error:",
    "internal error",
    "make: *** ",
)


@dataclass
class RunResult:
    status: str  # killed / passed / no_results / count_mismatch / timeout
    detail: str
    seconds: float
    results_file: str


@dataclass
class Outcome:
    mutant_id: str
    design: str
    operator: str
    bug_line: int
    verdict: str
    detail: str
    seconds: float
    visible: dict[str, object]
    hidden: dict[str, object] | None

    @property
    def killed(self) -> bool:
        return self.verdict in KILLED


def _eda_env() -> str:
    return os.environ.get("EDA_ENV", str(Path.home() / ".local" / "eda"))


def _python() -> str:
    return os.environ.get("CDA_PYTHON", sys.executable)


def _results_path(design: str, rtl_stem: str, module: str) -> Path:
    spec = DESIGNS[design]
    tag = rtl_stem if module == spec.visible_module else f"{rtl_stem}__{module}"
    return spec.example_dir / "out" / tag / "results.xml"


def _parse_counts(results_file: Path) -> tuple[int, int, int]:
    """复用仓库唯一的证据入口（app/tools/eda/results_xml.py），不另写一套判定。"""
    counts = parse_results_xml(results_file)
    return counts.tests, counts.failures, counts.skipped


def _run_once(
    *, design: str, rtl_path: Path, module: str, expected: int, log_path: Path, timeout: float
) -> RunResult:
    spec = DESIGNS[design]
    verif_dir = (
        spec.example_dir / "verification"
        if module == spec.visible_module
        else spec.example_dir / "verification_hidden"
    )
    argv = [
        "make",
        "-C",
        str(spec.example_dir),
        "sim",
        f"PYTHON={_python()}",
        f"RTL={rtl_path}",
        f"TEST_MODULE={module}",
        f"VERIF_DIR={verif_dir}",
        f"EXPECTED_TESTS={expected}",
        f"EDA_ENV={_eda_env()}",
    ]
    if ARGV_WRAPPER is None:
        # 宿主直跑时显式钉住 none；进容器后让 common.mk 自己检测 /.dockerenv 得到 docker。
        argv.append("CDA_BUILD_ISOLATION=none")
    env = dict(os.environ)
    env["PATH"] = f"{_eda_env()}/bin:" + env.get("PATH", "")
    if ARGV_WRAPPER is not None:
        argv = list(ARGV_WRAPPER(argv, REPO_ROOT, timeout))
    started = time.time()
    try:
        proc = subprocess.run(
            argv, cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=timeout, env=env
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        timed_out = False
        exit_code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or "") + (exc.stderr or "")
        if isinstance(output, bytes):  # pragma: no cover - text=True 时不会发生
            output = output.decode("utf-8", "replace")
        timed_out = True
        exit_code = -9
    seconds = round(time.time() - started, 2)

    log_path.parent.mkdir(parents=True, exist_ok=True)
    tail = "\n".join(output.splitlines()[-120:])
    log_path.write_text(
        f"$ {' '.join(argv)}\nexit={exit_code} seconds={seconds}\n--- tail ---\n{tail}\n",
        encoding="utf-8",
    )

    results_file = _results_path(design, rtl_path.stem, module)
    if timed_out:
        return RunResult("timeout", f"超时 {timeout}s", seconds, str(results_file))
    if not results_file.is_file() or results_file.stat().st_size == 0:
        reason = "编译/展开失败" if any(m in output for m in _COMPILE_MARKERS) else "无 results.xml"
        return RunResult("no_results", f"{reason}（exit={exit_code}）", seconds, str(results_file))
    try:
        tests, failures, skipped = _parse_counts(results_file)
    except (SimulationResultError, OSError, ValueError) as exc:
        return RunResult("no_results", f"results.xml 不可信: {exc}", seconds, str(results_file))
    if failures > 0:
        return RunResult(
            "killed",
            f"tests={tests} failures={failures} skipped={skipped}",
            seconds,
            str(results_file),
        )
    if tests != expected:
        return RunResult(
            "count_mismatch", f"tests={tests} 期望 {expected}", seconds, str(results_file)
        )
    return RunResult("passed", f"tests={tests} failures=0", seconds, str(results_file))


def _classify(
    candidate: Candidate, mutant_path: Path, *, timeout: float, log_dir: Path | None = None
) -> Outcome:
    spec = DESIGNS[candidate.design]
    log_root = log_dir or (WORK_DIR / candidate.design)
    visible = _run_once(
        design=candidate.design,
        rtl_path=mutant_path,
        module=spec.visible_module,
        expected=spec.visible_tests,
        log_path=log_root / f"{candidate.mutant_id}.visible.log",
        timeout=timeout,
    )
    visible_payload = asdict(visible)
    if visible.status == "killed":
        return Outcome(
            candidate.mutant_id,
            candidate.design,
            candidate.operator,
            candidate.line,
            "killed_visible",
            visible.detail,
            visible.seconds,
            visible_payload,
            None,
        )
    if visible.status != "passed":
        verdict = (
            "compile_failed"
            if visible.status == "no_results" and "编译" in visible.detail
            else "other"
        )
        if visible.status == "count_mismatch":
            verdict = "other"
        return Outcome(
            candidate.mutant_id,
            candidate.design,
            candidate.operator,
            candidate.line,
            verdict,
            f"visible:{visible.status} {visible.detail}",
            visible.seconds,
            visible_payload,
            None,
        )

    hidden = _run_once(
        design=candidate.design,
        rtl_path=mutant_path,
        module=spec.hidden_module,
        expected=spec.hidden_tests,
        log_path=log_root / f"{candidate.mutant_id}.hidden.log",
        timeout=timeout,
    )
    hidden_payload = asdict(hidden)
    if hidden.status == "killed":
        verdict, detail = "killed_hidden", f"hidden {hidden.detail}"
    elif hidden.status == "passed":
        verdict, detail = "equivalent", "可见与隐藏测试均通过（判定为等价突变）"
    else:
        verdict = (
            "compile_failed"
            if hidden.status == "no_results" and "编译" in hidden.detail
            else "other"
        )
        if hidden.status == "count_mismatch":
            verdict = "other"
        detail = f"hidden:{hidden.status} {hidden.detail}"
    return Outcome(
        candidate.mutant_id,
        candidate.design,
        candidate.operator,
        candidate.line,
        verdict,
        detail,
        round(visible.seconds + hidden.seconds, 2),
        visible_payload,
        hidden_payload,
    )


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def _stats(outcomes: list[Outcome]) -> dict[str, object]:
    def bucket(items: list[Outcome]) -> dict[str, object]:
        counts = {key: 0 for key in (*KILLED, *DISCARD)}
        for item in items:
            counts[item.verdict] = counts.get(item.verdict, 0) + 1
        runnable = counts["killed_visible"] + counts["killed_hidden"] + counts["equivalent"]
        return {
            "generated": len(items),
            **counts,
            "runnable": runnable,
            "killed": counts["killed_visible"] + counts["killed_hidden"],
            "detection_rate_over_runnable": _rate(
                counts["killed_visible"] + counts["killed_hidden"], runnable
            ),
            "visible_only_detection_rate": _rate(counts["killed_visible"], runnable),
            "hidden_only_detection_rate": _rate(counts["killed_hidden"], runnable),
        }

    by_design = {name: bucket([o for o in outcomes if o.design == name]) for name in DESIGNS}
    by_operator = {
        name: bucket([o for o in outcomes if o.operator == name])
        for name in sorted({o.operator for o in outcomes})
    }
    return {"overall": bucket(outcomes), "by_design": by_design, "by_operator": by_operator}


def _write_private_corpus(
    killed: list[tuple[Outcome, Candidate]], sources: dict[str, str]
) -> dict[str, object]:
    """挑一批私有突变单独存放（不入库、文档不举例），用于后续回归时的"未见样本"。"""
    if PRIVATE_DIR.exists():
        shutil.rmtree(PRIVATE_DIR)
    selected: list[dict[str, object]] = []
    ordered = sorted(killed, key=lambda item: item[0].mutant_id)
    per_design: dict[str, list[tuple[Outcome, Candidate]]] = {}
    for outcome, candidate in ordered:
        per_design.setdefault(outcome.design, []).append((outcome, candidate))
    for name, items in per_design.items():
        step = max(1, len(items) // 3)
        for outcome, candidate in items[::step][:3]:
            target = PRIVATE_DIR / name / f"{candidate.mutant_id}.sv"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(apply(sources[name], candidate), encoding="utf-8")
            selected.append(
                {
                    "private_id": f"private::{candidate.mutant_id}",
                    "design": name,
                    "operator": candidate.operator,
                    "bug_line": outcome.bug_line,
                    "detected_by": "visible" if outcome.verdict == "killed_visible" else "hidden",
                    "path": str(target.relative_to(MUTANTS_DIR)),
                }
            )
    index = {
        "notice": (
            "私有突变：不入库（.gitignore 忽略）、不在文档与示例中引用，"
            "仅用于后续回归的未见样本。"
        ),
        "count": len(selected),
        "items": selected,
    }
    (PRIVATE_DIR / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 8b 突变战役")
    parser.add_argument("--designs", nargs="*", choices=sorted(DESIGNS), default=None)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--limit-per-design", type=int, default=None)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--dry-run", action="store_true", help="只落盘突变体，不跑仿真")
    parser.add_argument("--keep-work", action="store_true", help="保留原有 work 目录（增量重跑）")
    args = parser.parse_args(argv)

    names = args.designs or list(DESIGNS)
    sources = {name: load_source(name) for name in names}

    candidates: list[Candidate] = []
    for name in names:
        candidates.extend(
            generate(sources[name], design=name, seed=args.seed, limit=args.limit_per_design)
        )

    if not args.keep_work and WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    mutant_paths: dict[str, Path] = {}
    for candidate in candidates:
        target = WORK_DIR / candidate.design / f"{candidate.mutant_id}.sv"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(apply(sources[candidate.design], candidate), encoding="utf-8")
        mutant_paths[candidate.mutant_id] = target
    print(f"candidates={len(candidates)} written_to={WORK_DIR}", flush=True)

    if args.dry_run:
        return 0

    started = time.time()
    outcomes: list[Outcome] = []
    done = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {
            pool.submit(
                _classify, candidate, mutant_paths[candidate.mutant_id], timeout=args.timeout
            ): candidate
            for candidate in candidates
        }
        for future in futures:
            outcome = future.result()
            outcomes.append(outcome)
            done += 1
            print(
                f"[{done}/{len(candidates)}] {outcome.mutant_id} -> {outcome.verdict} "
                f"({outcome.detail}; {outcome.seconds}s)",
                flush=True,
            )
    elapsed = round(time.time() - started, 1)

    outcomes.sort(key=lambda item: item.mutant_id)
    stats = _stats(outcomes)
    by_id = {candidate.mutant_id: candidate for candidate in candidates}
    killed_pairs = [
        (outcome, by_id[outcome.mutant_id]) for outcome in outcomes if outcome.killed
    ]
    samples = [
        {
            "sample_id": outcome.mutant_id,
            "design": outcome.design,
            "design_kind": outcome.design,
            "operator": outcome.operator,
            "bug_line": outcome.bug_line,
            "detected_by": "visible" if outcome.verdict == "killed_visible" else "hidden",
            "visible_detail": outcome.visible["detail"],
            "hidden_detail": None if outcome.hidden is None else outcome.hidden["detail"],
            "mutant_file": str(mutant_paths[outcome.mutant_id].relative_to(REPO_ROOT)),
            "mutated_line": next(
                edit.new_line
                for candidate in candidates
                if candidate.mutant_id == outcome.mutant_id
                for edit in candidate.edits
                if edit.line == outcome.bug_line
            ).strip(),
        }
        for outcome in outcomes
        if outcome.killed
    ]
    truth = {
        "schema_version": 1,
        "generated_from": "bench/mutants/mutate.py + bench/mutants/campaign.py",
        "seed": args.seed,
        "operators": sorted({candidate.operator for candidate in candidates}),
        "designs": {
            name: {
                "rtl": DESIGNS[name].rtl,
                "visible_tests": DESIGNS[name].visible_tests,
                "hidden_tests": DESIGNS[name].hidden_tests,
            }
            for name in names
        },
        "sample_count": len(samples),
        "samples": samples,
    }
    TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")

    private = _write_private_corpus(killed_pairs, sources)
    report = {
        "schema_version": 1,
        "seed": args.seed,
        "jobs": args.jobs,
        "elapsed_s": elapsed,
        "work_dir": str(WORK_DIR.relative_to(REPO_ROOT)),
        "truth_path": str(TRUTH_PATH.relative_to(REPO_ROOT)),
        "private_corpus": private,
        **stats,
        "outcomes": [asdict(outcome) for outcome in outcomes],
    }
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"elapsed_s": elapsed, **stats["overall"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
