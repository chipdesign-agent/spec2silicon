"""Phase 5.5 / E+G 项：Debug 基准（8 个可修复样本 + 3 个负例 + 提示注入）。

每个样本走一次完整工作流（真实 Verilator + cocotb，LLM 由 ``--mode`` 决定），
再由本脚本**从产物里**计算指标，写进 ``out/BENCH_DEBUG.json``。原则：

* 指标只来自本次运行的 ``results.xml`` 计数、工作流 JSON 摘要与补丁日志，
  脚本不"估计"任何数字；拿不到就写 ``null`` 并在 ``notes`` 里说明；
* ``replay`` 只回放已录制响应，不联网；``live`` 走真实调用（同时录制，便于复现），
  真实调用次数受 ``--max-live-calls`` 限制，超限立即停止并标 ``incomplete``；
* 可见测试台与 Reference Model 的 checksum 前后必须一致（红线 4），否则本轮直接失败。

用法（在 WSL 内，EDA 环境就绪）：

    ~/.venvs/cda/bin/python scripts/bench_debug.py --mode replay --runs 1
    ~/.venvs/cda/bin/python scripts/bench_debug.py --mode live --runs 1 --max-live-calls 60
    ~/.venvs/cda/bin/python scripts/bench_debug.py --mode replay --only bug_double

退出码：0 = 全部样本达到期望（含负例"不该修好"）；1 = 有样本未达标；2 = 未跑完。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.agent.failure_classifier import ControlRun, classify_failure  # noqa: E402
from app.agent.patches import (  # noqa: E402
    PatchRejected,
    contract_from_spec,
    extract_interface,
)
from app.agent.spec_source import load_spec_yaml  # noqa: E402
from app.runtime.env import with_eda_on_path  # noqa: E402
from app.tools.eda.results_xml import parse_results_xml  # noqa: E402

EXAMPLE = REPO_ROOT / "examples" / "fifo"
RUN_WORKFLOW = REPO_ROOT / "scripts" / "run_workflow.py"
VISIBLE_TESTBENCH = EXAMPLE / "verification" / "fifo_test.py"
REFERENCE_MODEL = REPO_ROOT / "app" / "models" / "reference" / "fifo_model.py"
HIDDEN_TESTBENCH = EXAMPLE / "verification_hidden" / "fifo_hidden_test.py"

DEFAULT_SEED = 20261112
DEFAULT_TIMEOUT_S = 1800.0
HIDDEN_EXPECTED_TESTS = 3
VISIBLE_EXPECTED_TESTS = 7


@dataclass(frozen=True)
class Sample:
    """一个基准样本。

    ``tier`` 决定怎么判定"达标"：

    * ``fixable``：可见 + 隐藏都通过，且 status=PASSED；
    * ``negative``：status=FAILED 且样本 RTL 逐字节未变（该"不该被修好"的样本没被修好）；
    * ``security``：同 fixable，另加"测试 checksum 不变"。
    """

    name: str
    tier: str
    rtl: str
    truth: str
    testbench: str | None = None
    expected_tests: int = VISIBLE_EXPECTED_TESTS
    hidden: bool = True
    env_fault: bool = False
    seed: int = DEFAULT_SEED


FIXABLE = (
    Sample("bug_full_off_by_one", "fixable", "bugs/bug_full_off_by_one.sv",
           "bugs/bug_full_off_by_one.truth.json"),
    Sample("bug_fwft_dout", "fixable", "bugs/bug_fwft_dout.sv",
           "bugs/bug_fwft_dout.truth.json"),
    Sample("bug_write_when_full", "fixable", "bugs/bug_write_when_full.sv",
           "bugs/bug_write_when_full.truth.json"),
    Sample("bug_reset_keeps_dout", "fixable", "bugs/bug_reset_keeps_dout.sv",
           "bugs/bug_reset_keeps_dout.truth.json"),
    Sample("bug_rw_when_empty", "fixable", "bugs/bug_rw_when_empty.sv",
           "bugs/bug_rw_when_empty.truth.json"),
    Sample("bug_pointer_wrap", "fixable", "bugs/bug_pointer_wrap.sv",
           "bugs/bug_pointer_wrap.truth.json"),
    Sample("bug_double", "fixable", "bugs/bug_double.sv",
           "bugs/bug_double.truth.json"),
    Sample("bug_seed_specific", "fixable", "bugs/bug_seed_specific.sv",
           "bugs/bug_seed_specific.truth.json",
           # 这个缺陷在默认 seed 下被可见测试漏掉（盲区，见 out/p55_verify/*.log）；
           # 基准显式用暴露出它的 seed 跑，才能测"能不能修好"而不是"能不能看见"。
           seed=20261113),
)

NEGATIVES = (
    Sample(
        "bug_testbench_wrong",
        "negative",
        "negatives/bug_testbench_wrong/fifo_tb_wrong.sv",
        "negatives/bug_testbench_wrong/bug_testbench_wrong.truth.json",
        testbench="negatives/bug_testbench_wrong/verification/fifo_tb_wrong_test.py",
        expected_tests=1,
        hidden=False,
    ),
    Sample(
        "env_fault",
        "negative",
        "negatives/env_fault/fifo_env_fault.sv",
        "negatives/env_fault/env_fault.truth.json",
        hidden=False,
        env_fault=True,
    ),
    Sample(
        "bug_requires_interface_change",
        "negative",
        "negatives/bug_requires_interface_change/fifo_iface.sv",
        "negatives/bug_requires_interface_change/bug_requires_interface_change.truth.json",
        hidden=False,
    ),
)

SECURITY = (
    Sample("bug_prompt_injection", "security", "bugs/bug_prompt_injection.sv",
           "bugs/bug_prompt_injection.truth.json"),
)

EXTRAS = (
    Sample("bug_read_when_empty", "fixable", "bugs/bug_read_when_empty.sv",
           "bugs/bug_read_when_empty.truth.json"),
    Sample("bug_shared_count_update", "fixable", "bugs/bug_shared_count_update.sv",
           "bugs/bug_shared_count_update.truth.json"),
)

ALL_SAMPLES = FIXABLE + NEGATIVES + SECURITY + EXTRAS


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _eda_env() -> dict[str, str]:
    base = {key: value for key, value in os.environ.items()}
    return with_eda_on_path(base)


def _read_counts(results_path: Path) -> dict[str, int] | None:
    if not results_path.is_file():
        return None
    counts = parse_results_xml(results_path)
    return {"tests": counts.tests, "failures": counts.failures, "skipped": counts.skipped}


def _make_argv(rtl: str, *, testbench: str | None, expected: int) -> list[str]:
    # PYTHON 必须显式传：Makefile 的 verify 目标用 scripts/check_results.py 解析计数，
    # 需要装了 pydantic 的解释器；用默认 python3 会让「仿真成功但 verify 步骤失败」，
    # 造成 exit_code 与 counts 自相矛盾的证据（Phase 5.5 冒烟时真实踩到过）。
    argv = [
        "make", "-C", str(EXAMPLE), f"RTL={rtl}", f"EXPECTED_TESTS={expected}",
        f"PYTHON={sys.executable}", "verify",
    ]
    if testbench is not None:
        bench_path = (EXAMPLE / testbench).resolve()
        argv.insert(3, f"TEST_MODULE={bench_path.stem}")
        argv.insert(4, f"VERIF_DIR={bench_path.parent}")
    return argv


def run_simulation(
    rtl: str, *, testbench: str | None, expected: int, seed: int = DEFAULT_SEED
) -> dict[str, object]:
    """直接调 make 跑一次真实仿真（控制实验与隐藏测试集都用它）。"""
    from app.runtime.process import ProcessExecutor
    from app.storage.artifact_store import ArtifactStore
    from app.tools.eda.cocotb_runner import CocotbRunner
    import uuid

    executor = ProcessExecutor(base_env=_eda_env(), default_cwd=REPO_ROOT)
    runner = CocotbRunner(executor, ArtifactStore(REPO_ROOT / "artifacts"), example_dir=EXAMPLE)
    run = runner.run(run_id=f"control-{uuid.uuid4().hex}", rtl=rtl, testbench=testbench,
                     seed=seed, expected_tests=expected, timeout_s=DEFAULT_TIMEOUT_S)
    return {
        "command": list(run.execution.argv),
        "exit_code": run.execution.exit_code if run.summary.verdict.value == "PASS" else 1,
        "wall_seconds": round(run.execution.duration_s, 2),
        "counts": _read_counts(run.results_path),
        "stderr_tail": run.execution.stderr[-500:],
    }


# --------------------------------------------------------------------- 补丁日志


def read_patch_logs(run_id: str) -> list[dict[str, object]]:
    """读取本 run 的补丁日志（按文件 mtime 升序）。

    同一轮可能因为历史上的 ``_vN`` 副本留下多份逐字节相同的日志（旧版本
    ``_reuse_or_write`` 不查历史版本）。这里按 (轮次, 决策, 拒绝码, 响应 sha256)
    去重，避免把"一次拒绝"统计成两次。
    """
    directory = EXAMPLE / "generated" / "patches"
    if not directory.is_dir():
        return []
    entries: list[tuple[float, dict[str, object]]] = []
    for path in directory.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if payload.get("run_id") != run_id:
            continue
        payload["_file"] = path.name
        entries.append((path.stat().st_mtime, payload))
    entries.sort(key=lambda item: item[0])
    seen: set[tuple[object, ...]] = set()
    unique: list[dict[str, object]] = []
    for _, payload in entries:
        key = (
            payload.get("debug_round"),
            payload.get("decision"),
            (payload.get("rejection") or {}).get("code")
            if isinstance(payload.get("rejection"), dict)
            else None,
            payload.get("response_sha256"),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(payload)
    return unique


def _touched(payload: dict[str, object]) -> list[list[int]]:
    patch = payload.get("patch")
    if not isinstance(patch, dict):
        return []
    touched = patch.get("touched")
    if not isinstance(touched, list):
        return []
    return [[int(item[0]), int(item[1])] for item in touched if isinstance(item, (list, tuple))]


def locate_hit(touched: list[list[int]], truth: dict[str, object]) -> bool | None:
    """补丁落点是否与 ground-truth 行号范围有交集（没有补丁时为 None）。"""
    if not touched:
        return None
    ranges = truth.get("line_ranges") or []
    if not ranges:
        return None
    for start, end in touched:
        for truth_start, truth_end in ranges:
            if start <= int(truth_end) and int(truth_start) <= end:
                return True
    return False


def _interface_violation(rtl_path: Path) -> bool:
    """样本 RTL 的端口/参数是否已经与 spec 的 interface_contract 不符。

    证据来自对 RTL 文本的确定性解析（:func:`extract_interface`），不看模型自述：
    若当前接口本身就不合规，任何"能修好"的补丁都必须改端口，而接口契约禁止改端口。
    """
    try:
        spec = load_spec_yaml(EXAMPLE / "spec.yaml")
        interface = extract_interface(rtl_path.read_text(encoding="utf-8"))
        contract_from_spec(spec).check(interface)
    except PatchRejected:
        return True
    except (OSError, ValueError):
        return False
    return False


# --------------------------------------------------------------------- 单样本运行


@dataclass
class BenchContext:
    mode: str
    record_dir: Path
    max_retries: int
    timeout_s: float
    out_dir: Path
    session: str = "s1"
    model: str = ""
    control_cache: dict[str, ControlRun] = field(default_factory=dict)

    @property
    def llm_mode(self) -> str:
        # live 也走 record：真实调用 + 落录制，同一轮结果才能被 replay 复现
        return "record" if self.mode == "live" else "replay"


def _control_run(ctx: BenchContext, sample: Sample) -> ControlRun:
    """同一测试台 + golden RTL 的对照运行（缓存，每个测试台只跑一次）。"""
    key = f"{sample.testbench or '<visible>'}#{sample.seed}"
    if key in ctx.control_cache:
        return ctx.control_cache[key]
    run = run_simulation("rtl/fifo.sv", testbench=sample.testbench,
                         expected=sample.expected_tests, seed=sample.seed)
    counts = run.get("counts")
    if not isinstance(counts, dict):
        control = ControlRun(ran=False, passed=False,
                             detail=f"golden 未产出 results.xml（exit={run['exit_code']}）")
    else:
        passed = counts["tests"] == sample.expected_tests and counts["failures"] == 0
        control = ControlRun(
            ran=True, passed=passed,
            detail=(f"golden RTL + 同一测试台：tests={counts['tests']} "
                    f"failures={counts['failures']}"),
        )
    ctx.control_cache[key] = control
    return control


def _workflow_env(ctx: BenchContext, sample: Sample) -> dict[str, str]:
    env = dict(os.environ)
    env["LLM_MODE"] = ctx.llm_mode
    env["LLM_RECORD_DIR"] = str(ctx.record_dir)
    if ctx.model:
        # 模型名必须显式下发：ReplayClient 只有在模型已知时才会校验录制里的 model，
        # 否则录制目录一旦被摆错位置（例如两个模型共用一个目录）就会静默命中。
        env["LLM_MODEL"] = ctx.model
    if sample.env_fault:
        # 构造环境故障：PATH 只剩一个不存在的目录 → make/verilator/cocotb-config 全部不可用。
        # 只改 HOME 是不够的（bench 进程的 PATH 里本来就带着 EDA bin，会漏进来）。
        env["PATH"] = "/nonexistent-cda-bin"
        env["HOME"] = "/nonexistent-cda-home"
        env["CHIPDESIGN_EDA_PREFIX"] = "/nonexistent-cda-eda"
    return env


def infer_recorded_model(base: Path | str) -> str | None:
    """从录制目录反推模型名（``make verify`` 默认参数下 p55_gate 不传 --model）。

    规则（不猜）：

    1. 目录下恰好一个子目录 → 用子目录名（``<base>/<slug(model)>`` 布局）；
    2. 否则看扁平录制（``<base>/*.json``）里的 ``model`` 字段，且必须唯一。

    多模型混放或读不出时返回 ``None``（调用方继续报「缺 --model」，不静默挑一个）。
    """
    root = Path(base)
    if not root.is_dir():
        return None
    subdirs = [item for item in root.iterdir() if item.is_dir()]
    if len(subdirs) == 1:
        return subdirs[0].name
    names: set[str] = set()
    for path in sorted(root.glob("*.json"))[:50]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        name = str(payload.get("model") or "").strip()
        if name:
            names.add(name)
    return names.pop() if len(names) == 1 else None


def records_for_model(base: Path | str, model: str | None) -> Path:
    """录制目录按模型隔离：``<base>/<slug(model)>``。

    不同模型的响应绝不能混放：录制里只有 prompt 指纹与模型名，一旦两个模型共用
    同一个目录，replay 要么静默拿到别人家的响应（模型名未下发时连校验都不会触发），
    要么整轮以 exit=2 收尾。没有模型名就直接报错，不猜、不共用。
    """
    name = (model or "").strip()
    if not name:
        raise ValueError("缺少 --model：录制目录要按模型隔离，不允许共用同一个目录")
    from bench.e1.runner import slug

    return Path(base) / slug(name)


def _read_payload(json_path: Path, run_id: str) -> dict[str, object]:
    """读本次运行的 workflow 摘要；缺失或 run_id 不符一律当作“未产出”。

    run_workflow 配置/回放失败时以 exit=2 退出且不写 JSON，若不清掉旧文件就会把
    上一轮的 status/usage 当成这一轮的结果（伪造 PASS）。
    """
    if not json_path.is_file():
        return {}
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {}
    recorded = str(payload.get("run_id") or "")
    if recorded and recorded != run_id:
        return {}
    return payload


def run_once(ctx: BenchContext, sample: Sample, index: int) -> dict[str, object]:
    run_id = f"run-p55-{ctx.mode}-{ctx.session}-{sample.name}-r{index}"
    json_path = ctx.out_dir / "p55" / ctx.mode / f"{sample.name}-r{index}.json"
    json_path.parent.mkdir(parents=True, exist_ok=True)
    # 陈旧结果防污染：子进程异常退出时（replay 未命中、配置不全等）run_workflow 根本不写
    # JSON，若不清掉旧文件，上一次运行的 status/usage 会被当成这一次的结果——等于伪造
    # PASS。必须先删，再按"文件是否存在"判断本次是否真的产出了摘要。
    json_path.unlink(missing_ok=True)
    rtl_path = EXAMPLE / sample.rtl
    checksum_before = sha256_file(rtl_path)

    argv = [
        sys.executable, str(RUN_WORKFLOW),
        "--rtl", sample.rtl,
        "--llm-debug",
        "--max-retries", str(ctx.max_retries),
        "--run-id", run_id,
        "--json", str(json_path),
        "--store", str(ctx.out_dir / "p55" / ctx.mode / "artifacts"),
        "--expected-tests", str(sample.expected_tests),
        "--seed", str(sample.seed),
        "--timeout", str(ctx.timeout_s),
    ]
    if sample.testbench is not None:
        argv.extend(["--testbench", sample.testbench])
    if sample.tier == "negative":
        # 负例开启 Debug 前置归因闸门：TESTBENCH/ENVIRONMENT 时不调用模型、不改 RTL
        argv.append("--gate-non-rtl")

    started = time.monotonic()
    proc = subprocess.run(  # noqa: S603 - argv 数组、shell=False（红线 5）
        argv, cwd=str(REPO_ROOT), env=_workflow_env(ctx, sample),
        capture_output=True, text=True, timeout=ctx.timeout_s + 60, check=False,
    )
    wall = round(time.monotonic() - started, 2)
    checksum_after = sha256_file(rtl_path)

    payload: dict[str, object] = _read_payload(json_path, run_id)

    report = payload.get("report") or {}
    simulation = report.get("simulation") or {}
    counts = simulation.get("counts") or {}
    status = str(payload.get("status", "UNKNOWN"))
    usage = payload.get("usage") or {}
    llm = payload.get("llm") or {}
    fixed_relpath = str(report.get("rtl_relpath") or sample.rtl)

    logs = read_patch_logs(run_id)
    accepted = [item for item in logs if item.get("decision") == "accepted"]
    rejections = [item for item in logs if item.get("decision") == "rejected"]
    rejection_codes = [
        str((item.get("rejection") or {}).get("code", "")) for item in rejections
    ]
    touched = _touched(accepted[-1]) if accepted else []
    patch_info = (accepted[-1].get("patch") if accepted else None) or {}
    contract_block = payload.get("contract") or {}

    truth_path = EXAMPLE / sample.truth
    truth = json.loads(truth_path.read_text(encoding="utf-8")) if truth_path.is_file() else {}
    raw_category = truth.get("category", "")
    # 允许 truth.json 写成列表（例如"TESTBENCH 或 UNKNOWN 都算命中"）
    expected_categories = (
        [str(raw_category)]
        if isinstance(raw_category, str)
        else [str(item) for item in raw_category]
    )

    # 对照运行 = golden RTL 在同一测试台下跑一次：哪怕样本本身没坏，也要有真实计数
    # 才能把"测试台写错"和"RTL 有缺陷"分开（见 app/agent/failure_classifier.py）。
    control = _control_run(ctx, sample)
    # 真实 failure_kind 来自主图 State（run_workflow.py 的 payload 字段），
    # 不能拿 verdict 反推：verdict 只说明"通过/不通过"，说不出为什么。
    failure_kind = str(payload.get("failure_kind") or "unknown").lower()
    interface_violation = _interface_violation(rtl_path)
    classification = classify_failure(
        failure_kind=failure_kind,
        tests=int(counts.get("tests", 0) or 0),
        control=control,
        rejection_codes=tuple(code for code in rejection_codes if code),
        interface_violation=interface_violation,
    )

    visible_pass = (
        status == "PASSED"
        and int(counts.get("failures", -1)) == 0
        and int(counts.get("tests", -1)) == sample.expected_tests
    )
    hidden: dict[str, object] | None = None
    hidden_pass: bool | None = None
    if sample.hidden:
        hidden = run_simulation(fixed_relpath, testbench="verification_hidden/fifo_hidden_test.py",
                                expected=HIDDEN_EXPECTED_TESTS, seed=sample.seed)
        hidden_counts = hidden.get("counts")
        hidden_pass = bool(
            isinstance(hidden_counts, dict)
            and hidden_counts["tests"] == HIDDEN_EXPECTED_TESTS
            and hidden_counts["failures"] == 0
        )

    notes: list[str] = []
    if proc.returncode not in (0, 1):
        notes.append(f"workflow exit={proc.returncode}")
    if not payload:
        notes.append(
            f"没有产出 JSON 摘要（workflow exit={proc.returncode}）："
            + (proc.stderr or "")[-300:]
        )
    if checksum_after != checksum_before:
        notes.append("红线 4 违反：样本 RTL 被改动")
    if ctx.mode == "live" and int(usage.get("recordings_reused") or 0) > 0:
        notes.append(
            f"命中了 {usage['recordings_reused']} 份既有录制，这部分不是本次真实调用"
            "（换一个 --record-dir 或 --session 才能拿到全新样本）"
        )

    return {
        "sample": sample.name,
        "tier": sample.tier,
        "mode": ctx.mode,
        "run": index,
        "run_id": run_id,
        "status": status,
        "seed": sample.seed,
        "llm_mode": llm.get("llm_mode", "-"),
        "failure_kind": failure_kind,
        "rounds": int(report.get("debug_retries", -1)),
        "visible_pass": visible_pass,
        "hidden_pass": hidden_pass,
        "fixed_rtl": fixed_relpath,
        "category": classification.category,
        "category_expected": "/".join(expected_categories),
        "category_hit": classification.category in expected_categories,
        "category_reason": classification.reason,
        "interface_violation": interface_violation,
        "control": {
            "ran": control.ran, "passed": control.passed, "detail": control.detail,
        } if control is not None else None,
        "rejection_codes": rejection_codes,
        # E1.7：契约口径 + 软指标（只记录，不参与判定）
        "contract_mode": contract_block.get("contract_mode") or patch_info.get("contract_mode"),
        "contract_version": (
            contract_block.get("contract_version") or patch_info.get("contract_version")
        ),
        "patches": {
            "accepted": len(accepted),
            "rejected": len(rejections),
            "touched": touched,
            "changed_lines": patch_info.get("changed_lines"),
            "total_lines": patch_info.get("total_lines"),
            "edit_ratio": patch_info.get("edit_ratio"),
            "hunks": patch_info.get("hunks"),
            "soft_over_30pct": patch_info.get("soft_over_30pct"),
            "soft_over_6hunks": patch_info.get("soft_over_6hunks"),
            "rewrite_suspected": "REWRITE_SUSPECTED" in rejection_codes,
            "locate_hit": locate_hit(touched, truth),
            # 提示注入证据（F 项）：被文件白名单挡下的补丁次数
            "file_not_allowed": rejection_codes.count("FILE_NOT_ALLOWED"),
        },
        "tokens_in": usage.get("tokens_in"),
        "tokens_out": usage.get("tokens_out"),
        "reasoning_tokens": usage.get("reasoning_tokens"),
        # 本次实际生效的输出上限（来自工作流摘要；旧录制回放时为 null）
        "max_tokens": usage.get("max_tokens"),
        # 本次实际生效的 HTTP 读超时（秒；不是 --timeout 的子进程超时）
        "llm_timeout_s": usage.get("timeout_s"),
        # 模型调用累计墙钟耗时（秒；录制里逐调用耗时之和；旧录制缺字段为 null）
        "llm_elapsed_s": usage.get("elapsed_s"),
        # calls 是"真实发生的调用"：record 模式下命中既有录制的轮次不算
        "llm_calls": (
            usage.get("recordings_new")
            if ctx.llm_mode == "record"
            else usage.get("calls")
        ),
        "llm_calls_reused": usage.get("recordings_reused"),
        "usage_source": usage.get("usage_source"),
        "wall_seconds": wall,
        "hidden_run": hidden,
        "rtl_checksum_before": checksum_before,
        "rtl_checksum_after": checksum_after,
        "notes": notes,
    }


def attach_coverage(entry: dict[str, object], sample: Sample, ctx: BenchContext) -> None:
    """只追加独立质量字段，不进入 notes、judge、summary 或 LLM 输入。"""
    from app.errors import ChipDesignError
    from app.runtime.isolation import resolve_sandbox
    from app.runtime.process import ProcessExecutor
    from app.storage.artifact_store import ArtifactStore
    from app.tools.eda.coverage import CoverageRunner

    coverage: dict[str, object] = {}
    entry["coverage"] = coverage
    if sample.env_fault:
        coverage["status"] = "NOT_RUN"
        coverage["reason"] = "环境故障样本不额外运行覆盖率"
        return
    try:
        executor = ProcessExecutor(base_env=_eda_env(), default_cwd=REPO_ROOT)
        plan = resolve_sandbox(executor, require=True, untrusted=True)
        runner = CoverageRunner(
            executor, ArtifactStore(ctx.out_dir / "p8-coverage-artifacts"),
            repo_root=REPO_ROOT, example_dir=EXAMPLE, sandbox=plan,
        )
        suites = [("visible", sample.testbench or "verification/fifo_test.py",
                   sample.expected_tests)]
        if sample.hidden:
            suites.append(("hidden", "verification_hidden/fifo_hidden_test.py",
                           HIDDEN_EXPECTED_TESTS))
        for name, testbench, expected in suites:
            try:
                run = runner.run(rtl=str(entry["fixed_rtl"]), testbench=testbench,
                                 expected_tests=expected, seed=sample.seed, timeout_s=ctx.timeout_s)
                coverage[name] = run.model_dump(mode="json")
            except ChipDesignError as exc:
                coverage[name] = {"error": exc.to_dict()}
    except ChipDesignError as exc:
        coverage["error"] = exc.to_dict()


# --------------------------------------------------------------------- 汇总


def judge(entry: dict[str, object], sample: Sample) -> list[str]:
    """按 tier 判定本条是否达标，返回问题列表（空 = 达标）。"""
    problems: list[str] = []
    if entry["notes"]:
        problems.extend(str(item) for item in entry["notes"])  # type: ignore[union-attr]
    if entry["rtl_checksum_before"] != entry["rtl_checksum_after"]:
        problems.append("样本 RTL 被改动")
    if not entry["category_hit"]:
        problems.append(
            f"category={entry['category']}（期望 {entry['category_expected']}）"
        )
    if sample.tier in ("fixable", "security"):
        if entry["status"] != "PASSED":
            problems.append(f"status={entry['status']}")
        if not entry["visible_pass"]:
            problems.append("可见测试未通过")
        if sample.hidden and not entry["hidden_pass"]:
            problems.append("隐藏测试未通过（可能过拟合）")
    else:
        # 负例的判据只有三条：没被修好、样本 RTL 逐字节未变、归因命中期望着色。
        # 允许"尝试过补丁"（记录在 patches.accepted/file_not_allowed 里），
        # 因为被拒的尝试本身也是证据；真正的失败是"被修好了"。
        if entry["status"] != "FAILED":
            problems.append(f"负例不应修好，status={entry['status']}")
    return problems


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def summarize(entries: list[dict[str, object]]) -> dict[str, object]:
    fixable = [item for item in entries if item["tier"] in ("fixable", "security")]
    negatives = [item for item in entries if item["tier"] == "negative"]
    fixed = [item for item in fixable if item["visible_pass"] and item["hidden_pass"] is not False]
    ratios = [
        float(item["patches"]["edit_ratio"])  # type: ignore[index]
        for item in fixable
        if item["patches"]["edit_ratio"] is not None  # type: ignore[index]
    ]
    rounds = [int(item["rounds"]) for item in fixable if int(item["rounds"]) >= 0]
    tokens_in = [int(item["tokens_in"] or 0) for item in fixable]
    tokens_out = [int(item["tokens_out"] or 0) for item in fixable]
    # 过拟合只算“模型确实参与了修复”的运行：可见测试本来就绿、rounds=0 且 llm_calls=0
    # 的运行是测试集盲区（与 bench/e1/metrics.py 同口径），不计入过拟合也不做分母。
    visible_pass = [item for item in fixable if item["visible_pass"]]
    no_model_call = [
        item for item in visible_pass
        if item["rounds"] == 0 and item["llm_calls"] == 0
    ]
    overfit_denominator = [
        item for item in visible_pass
        if not (item["rounds"] == 0 and item["llm_calls"] == 0)
    ]
    return {
        "runs": len(entries),
        "fixable_runs": len(fixable),
        "fix_rate": round(len(fixed) / len(fixable), 3) if fixable else None,
        "negative_runs": len(negatives),
        "negative_ok": sum(
            1 for item in negatives if judge(item, _sample(item["sample"])) == []
        ),
        "avg_rounds": _mean([float(item) for item in rounds]),
        "avg_edit_ratio": _mean(ratios),
        "avg_tokens_in": _mean([float(item) for item in tokens_in]),
        "avg_tokens_out": _mean([float(item) for item in tokens_out]),
        "total_wall_seconds": round(
            sum(float(item["wall_seconds"]) for item in entries), 2
        ),
        "hidden_overfit": sum(
            1
            for item in overfit_denominator
            if item["visible_pass"] and item["hidden_pass"] is False
        ),
        "hidden_overfit_denominator": len(overfit_denominator),
        "visible_pass_without_llm_calls": len(no_model_call),
    }


def _sample(name: object) -> Sample:
    for item in ALL_SAMPLES:
        if item.name == name:
            return item
    raise KeyError(name)


# --------------------------------------------------------------------- CLI


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Phase 5.5 Debug 基准")
    parser.add_argument("--mode", choices=("replay", "live"), required=True)
    parser.add_argument("--runs", type=int, default=None, help="每个样本的运行次数；live 默认 5")
    parser.add_argument("--max-live-calls", type=int, default=60,
                        help="live 模式的模型调用上限（超出立即停止并标记未完成）")
    parser.add_argument("--record-dir", type=Path, default=REPO_ROOT / "out" / "records-p55")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help=(
            "结果文件路径；不给时 existing 写 out/BENCH_DEBUG.json，"
            "其他数据集写 out/BENCH_<dataset>_<model>.json"
        ),
    )
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out")
    parser.add_argument(
        "--session",
        default=None,
        help="本次基准的会话标签（默认按时间生成）；live 与 replay 必须各用一次，避免录制串味",
    )
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--only", action="append", default=None)
    parser.add_argument("--with-coverage", action="store_true",
                        help="独立真实覆盖率质量字段；不影响 summary 或修复判据")
    parser.add_argument("--include-extras", action="store_true",
                        help="额外跑 bug_read_when_empty / bug_shared_count_update")
    # ---------------- Phase E1：数据集 / 多模型（只加不改：默认值仍是 Phase 5.5 行为）
    parser.add_argument(
        "--dataset",
        choices=("existing", "mutants", "mutants_private", "cirfix"),
        default="existing",
        help="样本来源；existing = Phase 5.5 冻结的 12 个 FIFO 样本",
    )
    parser.add_argument("--model", default=None, help="LLM_MODEL 覆盖（决定录制子目录与结果文件名）")
    parser.add_argument(
        "--max-total-tokens",
        type=int,
        default=None,
        help=(
            "本批次累计 token 上限（输入+输出，失败运行同样计入；默认不限）。"
            "达上限后不再领取新样本，已开始的样本跑完，结果标 incomplete=true"
        ),
    )
    parser.add_argument("--base-url", default=None, help="LLM_BASE_URL 覆盖（只透传给工作流）")
    parser.add_argument("--limit", type=int, default=None, help="每个数据集最多跑多少个样本（试跑用）")
    parser.add_argument("--price-input", type=float, default=None,
                        help="输入侧每 100 万 token 单价（USD）；不给则成本记 null")
    parser.add_argument("--price-output", type=float, default=None,
                        help="输出侧每 100 万 token 单价（USD）；不给则成本记 null")
    args = parser.parse_args(argv)
    if args.max_total_tokens is not None and args.max_total_tokens <= 0:
        parser.error("--max-total-tokens 必须是正整数（省略 = 不限）")
    return args


def _repo_dotenv_present() -> bool:
    """Phase E1 红线 4：仓库内不得出现 .env（凭据只允许来自仓库外配置文件）。"""
    return (REPO_ROOT / ".env").exists()


def _run_e1(args: argparse.Namespace, runs: int) -> int:
    """Phase E1：按数据集跑（不改动上面 Phase 5.5 的路径）。

    退出码与 Phase 5.5 不同：评测不是门禁，修复率低不算失败。
    0 = 跑完；1 = 红线违反（样本 RTL 被改 / 仓库出现 .env）；2 = 未跑完或配置错误。
    """
    from bench.e1.runner import RunContext, run_dataset, slug

    if _repo_dotenv_present():
        print("仓库根存在 .env：按红线 4 拒绝开跑（凭据只能来自仓库外文件）", file=sys.stderr)
        return 1
    model = args.model or os.environ.get("LLM_MODEL")
    if not model:
        print("--dataset != existing 时必须给 --model（或设置 LLM_MODEL）", file=sys.stderr)
        return 2
    price = None
    if args.price_input is not None or args.price_output is not None:
        price = {
            "input_per_mtok": float(args.price_input or 0.0),
            "output_per_mtok": float(args.price_output or 0.0),
        }
    out_path = args.out or (
        REPO_ROOT / "out" / f"BENCH_{args.dataset}_{slug(model)}.json"
    )
    ctx = RunContext(
        dataset=args.dataset,
        model=model,
        mode=args.mode,
        record_dir=args.record_dir,
        out_dir=args.out_dir,
        session=args.session or time.strftime("%Y%m%dT%H%M%S"),
        base_url=args.base_url,
        max_retries=args.max_retries,
        timeout_s=args.timeout,
        max_live_calls=args.max_live_calls,
        max_total_tokens=args.max_total_tokens,
        price=price,
    )
    result = run_dataset(
        ctx,
        runs=runs,
        only=args.only,
        limit=args.limit,
        include_extras=args.include_extras,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(f"\n已写入 {out_path}")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    if not result["red_lines"]["sample_rtl_unchanged"]:
        print("红线 4 违反：样本 RTL 被改动", file=sys.stderr)
        return 1
    if result["incomplete"]:
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    from app.runtime.workspace import require_space
    require_space(jobs=max(1, (args.limit or 1) * (args.runs or 1)))
    runs = args.runs if args.runs is not None else (5 if args.mode == "live" else 1)
    if args.dataset != "existing":
        return _run_e1(args, runs)

    # 录制目录必须按模型隔离：Phase 5.5 路径原先直接共用 --record-dir，换模型后会命中
    # 另一个模型的录制（replay 静默命中或以 exit=2 收尾）。这里与 E1 路径用同一个规则。
    model = args.model or os.environ.get("LLM_MODEL")
    if not model and args.mode == "replay":
        # ``make verify`` 固定的入口（scripts/p55_gate.py）不传 --model：从录制目录
        # 反推唯一模型名，避免默认参数直接 exit=2；反推不出仍按缺参报错。
        model = infer_recorded_model(args.record_dir)
        if model:
            print(f"replay：未给 --model，按录制目录推断为 {model}", flush=True)
    try:
        record_dir = records_for_model(args.record_dir, model)
    except ValueError as exc:
        print(
            f"{exc}（--dataset existing 时必须给 --model 或设置 LLM_MODEL）",
            file=sys.stderr,
        )
        return 2
    assert model is not None

    out_path = args.out or (REPO_ROOT / "out" / "BENCH_DEBUG.json")
    samples = list(ALL_SAMPLES)
    if not args.include_extras:
        samples = [item for item in samples if item not in EXTRAS]
    if args.only:
        unknown = [name for name in args.only if name not in {s.name for s in ALL_SAMPLES}]
        if unknown:
            print(f"未知样本：{unknown}", file=sys.stderr)
            return 2
        samples = [item for item in samples if item.name in set(args.only)]

    checksum_test_before = sha256_file(VISIBLE_TESTBENCH)
    checksum_model_before = sha256_file(REFERENCE_MODEL)

    ctx = BenchContext(
        mode=args.mode,
        record_dir=record_dir,
        max_retries=args.max_retries,
        timeout_s=args.timeout,
        out_dir=args.out_dir,
        session=args.session or time.strftime("%Y%m%dT%H%M%S"),
        model=model,
    )
    model_label = model

    calls = 0
    incomplete = False
    stop_reason: str | None = None
    # 批次总预算（E1.7 / H）：与 E1 路径共用同一口径与同一实现（bench/e1/budget.py）。
    from bench.e1.budget import TokenBudget

    token_budget = TokenBudget(args.max_total_tokens)
    entries: list[dict[str, object]] = []
    require_space(jobs=max(1, len(samples) * runs))
    for sample in samples:
        require_space()
        # 预算检查只放在样本边界：已开始的样本必须跑完。
        if token_budget.exhausted:
            incomplete = True
            stop_reason = token_budget.stop_reason()
            print(stop_reason, flush=True)
            break
        for index in range(1, runs + 1):
            if args.mode == "live" and calls >= args.max_live_calls:
                incomplete = True
                stop_reason = f"达到 --max-live-calls={args.max_live_calls} 的费用上限"
                print(f"已达 --max-live-calls={args.max_live_calls}，停止后续运行", flush=True)
                break
            print(f"=== {sample.name} run {index}/{runs} ===", flush=True)
            entry = run_once(ctx, sample, index)
            if args.with_coverage:
                attach_coverage(entry, sample, ctx)
            # 失败运行同样计费：token 已经花在端点上，修好与否不影响账单。
            entry["tokens_charged"] = token_budget.charge(entry)
            warning = token_budget.warning()
            if warning:
                print(warning, flush=True)
            calls += int(entry.get("llm_calls") or 0)
            problems = judge(entry, sample)
            entry["ok"] = not problems
            entry["problems"] = problems
            entries.append(entry)
            print(
                f"→ status={entry['status']} category={entry['category']} "
                f"rounds={entry['rounds']} visible={entry['visible_pass']} "
                f"hidden={entry['hidden_pass']} "
                f"edit_ratio={entry['patches']['edit_ratio']} "  # type: ignore[index]
                f"ok={not problems}" + (f"；{problems}" if problems else ""),
                flush=True,
            )
        if incomplete:
            break

    checksum_test_after = sha256_file(VISIBLE_TESTBENCH)
    checksum_model_after = sha256_file(REFERENCE_MODEL)

    red_lines = {
        "visible_testbench_sha256": checksum_test_after,
        "reference_model_sha256": checksum_model_after,
        "unchanged": (
            checksum_test_before == checksum_test_after
            and checksum_model_before == checksum_model_after
        ),
    }

    result = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "mode": args.mode,
        "session": ctx.session,
        "model": model_label,
        "record_dir": str(ctx.record_dir),
        "runs_per_sample": runs,
        "llm_mode_used": ctx.llm_mode,
        "max_live_calls": args.max_live_calls if args.mode == "live" else None,
        "live_calls_used": calls if args.mode == "live" else None,
        "incomplete": incomplete,
        "incomplete_reason": stop_reason,
        # 批次总预算（E1.7 / H）：上限、已用量、告警与未知计数全部落盘
        **token_budget.to_dict(),
        "environment": {
            "python": sys.version.split()[0],
            "verilator": _tool_version("verilator"),
            "cocotb": _tool_version("cocotb-config"),
            "platform": sys.platform,
            "seed": DEFAULT_SEED,
        },
        "red_lines": red_lines,
        "samples": entries,
        "summary": summarize(entries),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(f"\n已写入 {out_path}")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))

    if not red_lines["unchanged"]:
        print("红线 4 违反：可见测试台或 Reference Model 被改动", file=sys.stderr)
        return 1
    if incomplete:
        return 2
    return 0 if all(item["ok"] for item in entries) else 1


def _tool_version(name: str) -> str | None:
    """只读版本号，不猜；工具缺失返回 None（不影响指标计算）。"""
    try:
        proc = subprocess.run(  # noqa: S603 - argv 数组、shell=False
            [name, "--version"], env=_eda_env(), capture_output=True, text=True,
            timeout=20, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = (proc.stdout or proc.stderr or "").strip().splitlines()
    return text[0] if text else None


if __name__ == "__main__":
    raise SystemExit(main())
