"""Phase 5：4 个固定缺陷样本的真实 Debug 实测驱动（record → replay）。

每个样本走一次完整链路：缺陷 RTL → Verilator lint → cocotb 真实仿真（真实失败）
→ 失败现场交给模型 → 修复写进 ``examples/fifo/generated/``（write-once）
→ 重新 lint + 仿真 → 结论只取本次 ``results.xml`` 计数。

两条模式都由本脚本显式设置子进程环境变量（``LLM_MODE`` / ``LLM_RECORD_DIR``），
凭据仍由子进程从项目 ``.env`` 读取（红线 7：不在命令行、不在本脚本里出现任何 Key）。

用法（WSL 内）：
    ~/.venvs/cda/bin/python scripts/run_debug_samples.py --mode record
    ~/.venvs/cda/bin/python scripts/run_debug_samples.py --mode replay
    ~/.venvs/cda/bin/python scripts/run_debug_samples.py --mode replay --only bug_fwft_dout

产物：
    out/p5-<mode>-<bug>.json      单样本运行摘要（run_workflow 的 --json 输出）
    out/p5/<mode>/artifacts/      Artifact 仓库（失败版与修复版各一份证据）
    examples/fifo/generated/      修复后的 RTL（write-once，不与历史冲突）

退出码：0 = 4 个样本全部"真实失败 → 修复 → 真实 PASS"；1 = 有样本未达标。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RUN_WORKFLOW = REPO_ROOT / "scripts" / "run_workflow.py"
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"
TESTBENCH = EXAMPLE_DIR / "verification" / "fifo_test.py"

#: AGENTS.md 规定的 4 个固定缺陷样本
BUGS = (
    "bug_full_off_by_one.sv",
    "bug_fwft_dout.sv",
    "bug_write_when_full.sv",
    "bug_reset_keeps_dout.sv",
)

EXPECTED_TESTS = 7
SEED = 20261112
TIMEOUT_S = 1800.0


@dataclass
class SampleOutcome:
    bug: str
    ok: bool
    status: str = "-"
    retries: int = -1
    tests: int = -1
    failures: int = -1
    llm_mode: str = "-"
    fixed_relpath: str = "-"
    fixed_sha256: str = "-"
    exit_code: int = -1
    note: str = ""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="4 个固定缺陷样本的真实 Debug 实测（记录 → 回放）"
    )
    parser.add_argument("--mode", choices=("record", "replay"), default="record")
    parser.add_argument(
        "--record-dir",
        type=Path,
        default=REPO_ROOT / "out" / "records-p5",
        help="record 写入 / replay 读取的录制目录",
    )
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out")
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument(
        "--only", action="append", default=None, help="只跑指定样本（可重复）"
    )
    return parser.parse_args(argv)


def _summary_from_payload(payload: dict) -> tuple[str, int, int, int, str, str]:
    """从 run_workflow 的 JSON 摘要里取出本脚本需要的字段。"""
    report = payload.get("report") or {}
    simulation = report.get("simulation") or {}
    counts = simulation.get("counts") or {}
    llm = payload.get("llm") or {}
    return (
        str(payload.get("status", "-")),
        int(report.get("debug_retries", -1)),
        int(counts.get("tests", -1)),
        int(counts.get("failures", -1)),
        str(llm.get("llm_mode", "-")),
        str(report.get("rtl_relpath", "-")),
    )


def _check_payload(payload: dict, *, mode: str) -> list[str]:
    """逐条核对"这次真的是修好了"，返回不达标原因（空表示通过）。"""
    problems: list[str] = []
    status, retries, tests, failures, llm_mode, relpath = _summary_from_payload(payload)
    if status != "PASSED":
        problems.append(f"status={status}")
    if retries < 1:
        problems.append(f"debug_retries={retries}（没有发生修复回归）")
    if tests != EXPECTED_TESTS:
        problems.append(f"tests={tests}（期望 {EXPECTED_TESTS}）")
    if failures != 0:
        problems.append(f"failures={failures}")
    if llm_mode != mode:
        problems.append(f"llm.mode={llm_mode}（期望 {mode}）")
    if not relpath.startswith("generated/"):
        problems.append(f"rtl_relpath={relpath}（修复产物应落在 generated/）")
    return problems


def _run_one(
    bug: str, *, args: argparse.Namespace
) -> tuple[SampleOutcome, list[str]]:
    stem = Path(bug).stem
    mode_dir = args.out_dir / "p5" / args.mode
    json_path = args.out_dir / f"p5-{args.mode}-{stem}.json"
    store_dir = mode_dir / "artifacts"

    argv = [
        sys.executable,
        str(RUN_WORKFLOW),
        "--rtl",
        f"bugs/{bug}",
        "--llm-debug",
        "--max-retries",
        str(args.max_retries),
        "--run-id",
        f"run-p5-{args.mode}-{stem}",
        "--json",
        str(json_path),
        "--store",
        str(store_dir),
        "--expected-tests",
        str(EXPECTED_TESTS),
        "--seed",
        str(SEED),
    ]
    env = dict(os.environ)
    env["LLM_MODE"] = args.mode
    env["LLM_RECORD_DIR"] = str(args.record_dir)
    # 子进程自己从 .env 读凭据；这里只保证模式与录制目录不被 .env 覆盖（不覆盖已存在变量）
    proc = subprocess.run(  # noqa: S603 - argv 数组、shell=False（红线 5）
        argv,
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )

    outcome = SampleOutcome(bug=bug, ok=False, exit_code=proc.returncode)
    if not json_path.is_file():
        outcome.note = "没有产出 JSON 摘要"
        return outcome, [f"exit={proc.returncode}；stderr_tail={proc.stderr[-600:]}"]

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    status, retries, tests, failures, llm_mode, relpath = _summary_from_payload(payload)
    outcome.status = status
    outcome.retries = retries
    outcome.tests = tests
    outcome.failures = failures
    outcome.llm_mode = llm_mode
    outcome.fixed_relpath = relpath

    problems = _check_payload(payload, mode=args.mode)
    if proc.returncode != 0:
        problems.append(f"exit={proc.returncode}")

    fixed_path = EXAMPLE_DIR / relpath if relpath.startswith("generated/") else None
    if fixed_path is not None and fixed_path.is_file():
        outcome.fixed_sha256 = _sha256(fixed_path)[:12]
        if _sha256(fixed_path) == _sha256(EXAMPLE_DIR / "bugs" / bug):
            problems.append("修复产物与缺陷样本逐字节相同（不是修复）")
    elif relpath.startswith("generated/"):
        problems.append(f"修复产物不存在：{relpath}")

    if problems:
        outcome.note = "；".join(problems)
        tail = (proc.stderr or "").strip().splitlines()[-3:]
        if tail:
            outcome.note += " | stderr: " + " / ".join(tail)
        return outcome, problems
    outcome.ok = True
    return outcome, []


def _print_table(outcomes: list[SampleOutcome]) -> None:
    header = (
        f"{'样本':32} {'状态':8} {'重试':4} {'tests':5} {'fail':4} "
        f"{'LLM':7} {'修复 RTL':40} sha256"
    )
    print(header)
    print("-" * len(header))
    for item in outcomes:
        print(
            f"{item.bug:32} {item.status:8} {item.retries:<4} {item.tests:<5} "
            f"{item.failures:<4} {item.llm_mode:7} {item.fixed_relpath:40} "
            f"{item.fixed_sha256}"
        )
        if item.note:
            print(f"{'':32} ↳ {item.note}")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    bugs = args.only or list(BUGS)
    unknown = [bug for bug in bugs if bug not in BUGS]
    if unknown:
        print(f"未知样本：{unknown}；可选：{list(BUGS)}", file=sys.stderr)
        return 1

    checksum_before = _sha256(TESTBENCH)
    print(f"模式：LLM_MODE={args.mode}；录制目录：{args.record_dir}")
    print(f"测试文件 checksum（开始）：sha256:{checksum_before}")

    outcomes: list[SampleOutcome] = []
    for bug in bugs:
        print(f"\n=== {bug} ===", flush=True)
        outcome, _ = _run_one(bug, args=args)
        outcomes.append(outcome)
        print(
            f"→ status={outcome.status} retries={outcome.retries} "
            f"tests={outcome.tests} failures={outcome.failures} "
            f"exit={outcome.exit_code}",
            flush=True,
        )

    checksum_after = _sha256(TESTBENCH)
    print()
    _print_table(outcomes)
    print(f"\n测试文件 checksum（结束）：sha256:{checksum_after}")
    if checksum_after != checksum_before:
        print("红线 4 违反：测试文件在 Debug 过程中被改动", file=sys.stderr)
        return 1

    failed = [item for item in outcomes if not item.ok]
    print(
        f"\n合计 {len(outcomes)} 个样本：{len(outcomes) - len(failed)} 通过、{len(failed)} 未达标"
    )
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
