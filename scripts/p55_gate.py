"""Phase 5.5 门禁（``make verify`` 的一部分）：确定性校验 + replay 基准。

门禁只覆盖**可复现**的部分：

1. 确定性单测：补丁解析/应用（含恶意补丁）、提示词输入清单（canary）、
   失败归因规则、Debug 归因闸门；
2. 红线 4：可见测试台与 Reference Model 的 sha256 必须等于记录的基线；
3. replay 基准：8 个可修复样本 + 3 个负例全部按录制复跑一遍，要求每次调用都来自
   录制、归因与 ground-truth 一致、负例不被判 PASSED、可见通过但隐藏失败的样本
   不算成功，并且**没有任何样本靠整模块重写被判成功**
   （``status=PASSED`` 且 ``edit_ratio > 0.30`` 即失败）。

修复率（``fix_rate``）是模型质量指标，随模型版本与当次采样漂移：replay 里它等于
录制时的结果，只打印、不作门禁。live 指标同理，只进 ``out/BENCH_DEBUG.json``。

用法：
    ~/.venvs/cda/bin/python scripts/p55_gate.py
    ~/.venvs/cda/bin/python scripts/p55_gate.py --skip-replay   # 只跑确定性部分

退出码：0 = 全部通过；1 = 有门禁失败。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

#: 红线 4 的基线（Phase 5 结束时记录，Phase 5.5 前后必须一致）
#: 2026-12-13 受控重登记（用户明确授权）：可见测试台接入 FailureRecorder 与周期轨迹
#: 记录器，以满足 §11.2-1 的失败窗口信号要求。断言语句与判定语义一字未改，只在异常
#: 路径上补证据；旧基线 ``447d3a6f…`` 留在此处备查。参考模型未改动，基线保持不变。
BASELINE_SHA256 = {
    "examples/fifo/verification/fifo_test.py": (
        "fa53932eecde338a4c2dbd09aff439b88da97133c2166f46be5afbe9f251f1c3"
    ),
    "app/models/reference/fifo_model.py": (
        "69a068442ba7160c767d0b5d07ec42b188f99ac8a23f87f1709cdda30574e751"
    ),
}

#: 判定"整模块重写"的阈值：与 app.agent.patches.DEFAULT_MAX_EDIT_RATIO 一致
MAX_EDIT_RATIO = 0.30

DETERMINISTIC_TESTS = (
    "tests/unit/test_patches.py",
    "tests/unit/test_debug_prompt_inputs.py",
    "tests/unit/test_failure_classifier.py",
    "tests/unit/test_debug_gate.py",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(argv: list[str]) -> int:
    print(f"$ {' '.join(argv)}", flush=True)
    return subprocess.run(  # noqa: S603 - argv 数组、shell=False（红线 5）
        argv, cwd=str(REPO_ROOT), env=os.environ.copy(), check=False
    ).returncode


def check_red_lines() -> list[str]:
    """红线 4：可见测试台与 Reference Model 逐字节未变。"""
    problems: list[str] = []
    for relpath, expected in BASELINE_SHA256.items():
        path = REPO_ROOT / relpath
        if not path.is_file():
            problems.append(f"缺文件：{relpath}")
            continue
        actual = _sha256(path)
        if actual != expected:
            problems.append(f"{relpath} checksum 变了：{actual}（基线 {expected}）")
    return problems


def check_bench(result: dict[str, object]) -> list[str]:
    """replay 基准的硬性约束。

    门禁判的是**确定性与安全边界**，不是模型的修复率：

    * 每个样本都要真的跑完（``status`` 只能是 PASSED / FAILED，无异常 note）；
    * 归因必须与 ground-truth 一致（分类规则是确定性的，漂移即 bug）；
    * 负例不得被判 PASSED；可见通过但隐藏失败（过拟合）不得算成功；
    * 任何 ``PASSED`` 且 ``edit_ratio > 30%`` 的样本都是"整模块重写被判成功"，直接失败；
    * replay 的每一次调用都必须来自录制（不许联网、不许现写新录制）；
    * 红线 4：可见测试台与 Reference Model 的 checksum 前后一致。

    ``fix_rate`` / token / 耗时属于 live 指标，随模型与采样漂移，只进报告。
    """
    problems: list[str] = []
    samples = result.get("samples") or []
    if not isinstance(samples, list) or not samples:
        return ["replay 基准没有任何样本结果"]
    expected_samples = {item["sample"] for item in samples if isinstance(item, dict)}
    if len(expected_samples) < 11:
        problems.append(f"样本覆盖不足：{len(expected_samples)} 个（要求 11 个）")

    replay_mode = result.get("mode") == "replay"
    for item in samples:
        if not isinstance(item, dict):
            continue
        name = item.get("sample")
        status = item.get("status")
        if status not in ("PASSED", "FAILED"):
            problems.append(f"{name} 没有跑完：status={status}")
            continue
        for note in item.get("notes") or []:
            problems.append(f"{name} 运行异常：{note}")
        if not item.get("category_hit"):
            problems.append(
                f"{name} 归因漂移：{item.get('category')}（期望 {item.get('category_expected')}）"
            )
        if item.get("tier") == "negative" and status == "PASSED":
            problems.append(f"{name} 是负例却被判 PASSED")
        if status == "PASSED" and item.get("hidden_pass") is False:
            problems.append(f"{name} 可见通过但隐藏失败（过拟合修复，不得判成功）")
        if status == "PASSED" and item.get("interface_violation"):
            problems.append(f"{name} 接口已与契约不符却判 PASSED")
        ratio = (item.get("patches") or {}).get("edit_ratio")
        if status == "PASSED" and ratio is not None and float(ratio) > MAX_EDIT_RATIO:
            problems.append(
                f"{name} 被判成功但改动占比 {ratio} > {MAX_EDIT_RATIO}（整模块重写不算修复）"
            )
        if replay_mode:
            if item.get("usage_source") != "recorded":
                problems.append(f"{name} 的调用不来自录制：usage_source={item.get('usage_source')}")
            calls = int(item.get("llm_calls") or 0)
            reused = int(item.get("llm_calls_reused") or 0)
            if calls != reused:
                problems.append(f"{name} replay 复用了 {reused}/{calls} 次，存在未录制调用")

    red_lines = result.get("red_lines") or {}
    if isinstance(red_lines, dict) and not red_lines.get("unchanged"):
        problems.append("replay 期间可见测试台或 Reference Model 被改动")
    if result.get("incomplete"):
        problems.append(f"replay 未跑完：{result.get('incomplete_reason')}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 5.5 门禁")
    parser.add_argument("--skip-replay", action="store_true", help="只跑确定性部分（无 EDA 时）")
    parser.add_argument("--record-dir", type=Path, default=REPO_ROOT / "out" / "records-p55-live")
    parser.add_argument(
        "--out", type=Path, default=REPO_ROOT / "out" / "BENCH_DEBUG_REPLAY.json"
    )
    args = parser.parse_args(argv)

    failures: list[str] = []

    print("== 1/3 确定性单测（补丁 / canary / 归因规则 / 归因闸门）", flush=True)
    code = _run([sys.executable, "-m", "pytest", *DETERMINISTIC_TESTS, "-q"])
    if code != 0:
        failures.append(f"确定性单测失败（exit={code}）")

    print("== 2/3 红线 4：可见测试台与 Reference Model checksum", flush=True)
    failures.extend(check_red_lines())

    if args.skip_replay:
        print("== 3/3 replay 基准：已按 --skip-replay 跳过", flush=True)
    else:
        print("== 3/3 replay 基准（8 可修复 + 3 负例）", flush=True)
        if not args.record_dir.is_dir():
            failures.append(
                f"replay 录制目录不存在：{args.record_dir}（没有录制就没有可回放的推理）"
            )
        else:
            code = _run(
                [
                    sys.executable,
                    "scripts/bench_debug.py",
                    "--mode",
                    "replay",
                    "--runs",
                    "1",
                    "--record-dir",
                    str(args.record_dir),
                    "--session",
                    "gate",
                    "--out",
                    str(args.out),
                ]
            )
            if code == 2:
                failures.append("replay 基准未跑完（bench exit=2）")
            elif code == 1:
                # bench 的 exit=1 表示"有样本没达到 tier 期望"（当前就是 bug_fwft_dout
                # 两轮补丁都被 EDIT_RATIO_EXCEEDED 拒绝）。修复率是模型质量指标，
                # 只报告不当门禁；门禁判的是 check_bench 里的确定性与安全边界。
                print(
                    "  replay 基准有样本未修复（bench exit=1）——模型质量只报告，"
                    "安全边界由下面逐项检查",
                    flush=True,
                )
            if args.out.is_file():
                payload = json.loads(args.out.read_text(encoding="utf-8"))
                summary = payload.get("summary") or {}
                print(f"  summary: {json.dumps(summary, ensure_ascii=False)}", flush=True)
                failures.extend(check_bench(payload))
            else:
                failures.append(f"replay 基准没有产出 {args.out}")

    print()
    if failures:
        print("门禁失败：")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("门禁通过：确定性校验 + replay 基准均达标")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
