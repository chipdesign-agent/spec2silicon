"""E1 基准运行器：对任意数据集逐样本跑真实工作流，并落逐次记录。

与 ``scripts/bench_debug.py``（Phase 5.5，已冻结）的关系：本模块**只新增**，
不改动那一份。差异只有三点，都是 E1 要求的：

1. 样本来源可切换（existing / mutants / mutants_private / cirfix）；
2. 每个样本有自己的 ``example_dir`` / ``spec`` / 测试台 / 期望用例数；
3. 记录里补上 E1 需要的分类字段（阈值拒单、格式错误、定位命中、token/成本）。

判据仍只有一条：**真实 ``results.xml``**。工作流 PASSED 且可见测试计数吻合、
隐藏测试再跑一遍也通过，才算"修好"。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.agent.llm_transport import (  # noqa: E402
    DEFAULT_MAX_TOKENS,
    ENV_MAX_TOKENS,
    ENV_TIMEOUT_S,
    resolve_timeout_s,
)
from app.agent.patches import DEFAULT_MAX_EDIT_RATIO  # noqa: E402
from app.runtime.env import with_eda_on_path  # noqa: E402
from app.tools.eda.results_xml import parse_results_xml  # noqa: E402
from bench.e1.budget import TokenBudget  # noqa: E402
from bench.e1.datasets import BenchSample, DATASETS, load_dataset  # noqa: E402
from bench.e1.metrics import (  # noqa: E402
    FORMAT_ERROR_CODES,
    REWRITE_CODE,
    THRESHOLD_CODE,
    summarize_with_gate_blocked,
)
from bench.e1.threshold_audit import audit_response  # noqa: E402

RUN_WORKFLOW = REPO_ROOT / "scripts" / "run_workflow.py"
DEFAULT_SEED = 20261112


def slug(text: str) -> str:
    """把模型名/样本名压成文件名安全的形式（不含路径分隔符）。"""
    keep = [ch if (ch.isalnum() or ch in "-_.") else "-" for ch in text]
    return "".join(keep).strip("-") or "model"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _env() -> dict[str, str]:
    return with_eda_on_path(dict(os.environ))


def declared_max_tokens() -> int:
    """本进程生效的输出上限声明值（与 ``build_llm`` 的解析规则一致：非法值视为默认）。"""
    raw = (os.environ.get(ENV_MAX_TOKENS) or "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_MAX_TOKENS


def declared_timeout_s() -> float:
    """本进程生效的 HTTP 读超时声明值（秒）。

    非法值直接抛 ``ConfigurationError``：如果这里“容错”成默认值，日志与结果文件
    会写上 120s，而工作流子进程（同一份 env）却因非法值直接 exit=2，
    导致每个样本都变 UNKNOWN——口径与实际不符比早失败更糟。
    """
    return resolve_timeout_s(os.environ)


def repo_relative(path: Path) -> str:
    """仓库内路径写相对形式；仓库外或相对输入先 ``resolve()``。

    旧实现直接 ``path.relative_to(REPO_ROOT)``：``--record-dir`` 传相对路径时
    子路径也是相对的，会抛 ``ValueError: 'out/records-x/m' is not in the subpath of ...``。
    基准脚本不该因为参数的写法而崩，且默认绝对路径下的输出与旧实现逐字一致。
    """
    resolved = Path(path).expanduser().resolve()
    try:
        return str(resolved.relative_to(REPO_ROOT))
    except ValueError:
        return str(resolved)


def results_tag(rtl: str, test_module: str, default_module: str) -> str:
    """与 ``examples/common.mk`` 的 ``RESULTS_TAG`` 完全一致的产物目录名。"""
    tag = Path(rtl).stem
    return tag if test_module == default_module else f"{tag}__{test_module}"


def run_make_sim(
    *,
    example_dir: Path,
    rtl: str,
    testbench: str | None,
    expected: int,
    seed: int,
    timeout_s: float,
    default_module: str | None = None,
) -> dict[str, Any]:
    """跑一次 ``make <example_dir>``（默认目标 sim），只认 results.xml 计数。

    ``default_module`` 必须是该设计 Makefile 里的 ``DEFAULT_TEST_MODULE``：
    只有它决定 ``RESULTS_TAG`` 是否追加测试模块名（与 common.mk 一致）。
    """
    design_module = default_module or f"{Path(example_dir).name}_test"
    argv = ["make", "-C", str(example_dir), f"RTL={rtl}", f"FIFO_SEED={int(seed)}"]
    test_module = design_module
    if testbench is not None:
        bench_path = (example_dir / testbench).resolve()
        test_module = bench_path.stem
        argv += [f"TEST_MODULE={test_module}", f"VERIF_DIR={bench_path.parent}"]
    started = time.monotonic()
    try:
        proc = subprocess.run(  # noqa: S603 - argv 数组、shell=False（红线 5）
            argv,
            cwd=str(REPO_ROOT),
            env=_env(),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        exit_code = proc.returncode
        stderr_tail = (proc.stderr or "")[-400:]
    except subprocess.TimeoutExpired:
        exit_code = -1
        stderr_tail = f"timeout > {timeout_s}s"
    duration = round(time.monotonic() - started, 2)

    results_path = example_dir / "out" / results_tag(rtl, test_module, design_module) / "results.xml"
    counts = None
    if results_path.is_file():
        parsed = parse_results_xml(results_path)
        counts = {"tests": parsed.tests, "failures": parsed.failures, "skipped": parsed.skipped}
    return {
        "command": argv,
        "exit_code": exit_code,
        "wall_seconds": duration,
        "counts": counts,
        "results_xml": str(results_path),
        "stderr_tail": stderr_tail,
    }


# --------------------------------------------------------------------- 补丁日志

#: 录制响应索引缓存（同一次进程内只扫一遍录制目录）；键是目录绝对路径
_RESPONSE_INDEX: dict[str, dict[str, str]] = {}


def response_index(record_dir: Path) -> dict[str, str]:
    """sha256(响应文本) → 响应文本。

    被拒补丁的补丁日志只存 ``response_sha256``（不存补丁正文），阈值分类又必须看
    search/replace 结构；唯一可信来源就是录制。缺失即“未知”，绝不拿相似响应顶替。
    """
    key = str(Path(record_dir).expanduser().resolve())
    cached = _RESPONSE_INDEX.get(key)
    if cached is not None:
        return cached
    index: dict[str, str] = {}
    directory = Path(key)
    if directory.is_dir():
        for path in directory.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            response = payload.get("response")
            if isinstance(response, str):
                index[hashlib.sha256(response.encode("utf-8")).hexdigest()] = response
    _RESPONSE_INDEX[key] = index
    return index


def audit_threshold_patches(
    logs: list[dict[str, Any]],
    *,
    record_dir: Path,
    total_lines: int,
    threshold: float,
) -> list[dict[str, Any]]:
    """把本次 run 的 EDIT_RATIO_EXCEEDED 日志补上数学分类（impossible / floor_ok / unknown）。"""
    index = response_index(record_dir)
    result: list[dict[str, Any]] = []
    for item in logs:
        if item.get("decision") != "rejected":
            continue
        rejection = item.get("rejection") or {}
        if rejection.get("code") != THRESHOLD_CODE:
            continue
        sha = str(item.get("response_sha256") or "")
        audit = audit_response(
            index.get(sha),
            total_lines=total_lines,
            threshold=threshold,
            code=THRESHOLD_CODE,
            response_chars=(
                int(item["response_chars"]) if isinstance(item.get("response_chars"), int) else None
            ),
        )
        result.append({**audit.to_dict(), "debug_round": item.get("debug_round")})
    return result



def read_patch_logs(example_dir: Path, run_id: str) -> list[dict[str, Any]]:
    """读取该 example_dir 下本次 run 的补丁日志（去重规则同 Phase 5.5）。"""
    directory = example_dir / "generated" / "patches"
    if not directory.is_dir():
        return []
    entries: list[tuple[float, dict[str, Any]]] = []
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
    seen: set[tuple[Any, ...]] = set()
    unique: list[dict[str, Any]] = []
    for _, payload in entries:
        rejection = payload.get("rejection")
        key = (
            payload.get("debug_round"),
            payload.get("decision"),
            rejection.get("code") if isinstance(rejection, dict) else None,
            payload.get("response_sha256"),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(payload)
    return unique


def touched_lines(payload: dict[str, Any]) -> list[list[int]]:
    patch = payload.get("patch")
    if not isinstance(patch, dict):
        return []
    touched = patch.get("touched")
    if not isinstance(touched, list):
        return []
    return [[int(item[0]), int(item[1])] for item in touched if isinstance(item, (list, tuple))]


def truth_ranges(sample: BenchSample) -> list[list[int]]:
    """样本的 ground-truth 行号范围（拿不到就给空列表，不猜）。"""
    if sample.dataset == "existing":
        if sample.truth_path and sample.truth_path.is_file():
            payload = json.loads(sample.truth_path.read_text(encoding="utf-8"))
            return [
                [int(pair[0]), int(pair[1])]
                for pair in payload.get("line_ranges") or []
                if isinstance(pair, (list, tuple)) and len(pair) == 2
            ]
        return []
    if sample.bug_line:
        return [[int(sample.bug_line), int(sample.bug_line)]]
    if sample.dataset == "cirfix" and sample.truth_path and sample.truth_path.is_file():
        payload = json.loads(sample.truth_path.read_text(encoding="utf-8"))
        lines = payload.get("diff", {}).get("changed_lines_buggy") or []
        return [[int(line), int(line)] for line in lines]
    return []


def locate_hit(touched: list[list[int]], ranges: list[list[int]]) -> bool | None:
    if not touched or not ranges:
        return None
    for start, end in touched:
        for truth_start, truth_end in ranges:
            if start <= truth_end and truth_start <= end:
                return True
    return False


# --------------------------------------------------------------------- 运行上下文


@dataclass
class RunContext:
    dataset: str
    model: str
    mode: str
    record_dir: Path
    out_dir: Path
    session: str
    base_url: str | None = None
    max_retries: int = 2
    timeout_s: float = 1800.0
    max_live_calls: int = 60
    #: 批次累计 token 上限（输入+输出，失败运行同样计入）；None = 不限（E1.7 / H）
    max_total_tokens: int | None = None
    seed: int = DEFAULT_SEED
    price: dict[str, float] | None = None
    calls_used: int = 0
    control_cache: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def model_slug(self) -> str:
        return slug(self.model)

    @property
    def llm_mode(self) -> str:
        # live 也走 record：真实调用同时落录制，同一轮才能被 replay 复现
        return "record" if self.mode == "live" else "replay"

    @property
    def record_subdir(self) -> Path:
        return self.record_dir / self.model_slug

    def remaining_calls(self) -> int:
        return max(0, self.max_live_calls - self.calls_used)


def _workflow_env(ctx: RunContext, sample: BenchSample) -> dict[str, str]:
    env = dict(os.environ)
    env["LLM_MODE"] = ctx.llm_mode
    env["LLM_RECORD_DIR"] = str(ctx.record_subdir)
    env["LLM_MODEL"] = ctx.model
    if ctx.base_url:
        env["LLM_BASE_URL"] = ctx.base_url
    if sample.env_fault:
        env["PATH"] = "/nonexistent-cda-bin"
        env["HOME"] = "/nonexistent-cda-home"
        env["CHIPDESIGN_EDA_PREFIX"] = "/nonexistent-cda-eda"
    return env


def read_workflow_payload(json_path: Path, run_id: str) -> dict[str, Any]:
    """读本次运行的 workflow 摘要；文件缺失或 run_id 不符一律当作“未产出”。

    为什么必须校验：run_workflow 在配置/回放失败时以 exit=2 退出且**不写** JSON，
    同名旧文件如果被读进来，上一轮的 status/usage 就会冒充本轮结果（等于伪造 PASS）。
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


def run_once(ctx: RunContext, sample: BenchSample, index: int) -> dict[str, Any]:
    run_id = (
        f"e1-{ctx.dataset}-{ctx.model_slug}-{ctx.session}-"
        f"{slug(sample.sample_id.split('::')[-1])}-r{index}"
    )
    json_path = (
        ctx.out_dir / "e1" / ctx.dataset / ctx.model_slug / ctx.session
        / f"{slug(sample.sample_id)}-r{index}.json"
    )
    json_path.parent.mkdir(parents=True, exist_ok=True)
    # 陈旧结果防污染：子进程异常退出时 run_workflow 不写 JSON（exit=2），若不清掉同名旧文件，
    # 上一轮运行的 status/usage 会被当成本轮结果（伪造 PASS）。
    json_path.unlink(missing_ok=True)
    rtl_path = sample.example_dir / sample.rtl
    if not rtl_path.is_file():
        raise FileNotFoundError(f"样本 RTL 不存在：{rtl_path}")
    checksum_before = sha256_file(rtl_path)

    argv = [
        sys.executable,
        str(RUN_WORKFLOW),
        "--example-dir",
        str(sample.example_dir),
        "--rtl",
        sample.rtl,
        "--spec",
        str(sample.spec),
        "--llm-debug",
        "--max-retries",
        str(ctx.max_retries),
        "--run-id",
        run_id,
        "--json",
        str(json_path),
        "--store",
        str(ctx.out_dir / "e1" / ctx.dataset / ctx.model_slug / "artifacts"),
        "--expected-tests",
        str(sample.visible_tests),
        "--seed",
        str(sample.seed),
        "--timeout",
        str(ctx.timeout_s),
        "--testbench",
        sample.visible_test,
    ]
    if sample.tier == "negative":
        argv.append("--gate-non-rtl")
    if sample.env_fault:
        # 环境故障样本的归因闸门同样适用
        if "--gate-non-rtl" not in argv:
            argv.append("--gate-non-rtl")

    started = time.monotonic()
    try:
        proc = subprocess.run(  # noqa: S603 - argv 数组、shell=False
            argv,
            cwd=str(REPO_ROOT),
            env=_workflow_env(ctx, sample),
            capture_output=True,
            text=True,
            timeout=ctx.timeout_s + 120,
            check=False,
        )
        exit_code = proc.returncode
        stderr_tail = (proc.stderr or "")[-400:]
    except subprocess.TimeoutExpired:
        exit_code = -1
        stderr_tail = f"workflow timeout > {ctx.timeout_s}s"
    wall = round(time.monotonic() - started, 2)
    checksum_after = sha256_file(rtl_path)

    payload: dict[str, Any] = read_workflow_payload(json_path, run_id)
    report = payload.get("report") or {}
    simulation = report.get("simulation") or {}
    counts = simulation.get("counts") or {}
    status = str(payload.get("status", "UNKNOWN"))
    usage = payload.get("usage") or {}
    failure_kind = str(payload.get("failure_kind") or "unknown").lower()
    fixed_relpath = str(report.get("rtl_relpath") or sample.rtl)

    logs = read_patch_logs(sample.example_dir, run_id)
    accepted = [item for item in logs if item.get("decision") == "accepted"]
    rejected = [item for item in logs if item.get("decision") == "rejected"]
    rejection_codes = [
        str((item.get("rejection") or {}).get("code", "")) for item in rejected
    ]
    rejection_codes = [code for code in rejection_codes if code]
    patch_info = (accepted[-1].get("patch") if accepted else None) or {}
    contract_block = payload.get("contract") or {}
    touched = touched_lines(accepted[-1]) if accepted else []

    # 阈值拒单的数学分类（只读取证，不改任何判据）：旧结果没有这个字段 → 空列表
    threshold_patches = audit_threshold_patches(
        logs,
        record_dir=ctx.record_subdir,
        total_lines=len((sample.example_dir / sample.rtl).read_text(encoding="utf-8").splitlines()),
        threshold=DEFAULT_MAX_EDIT_RATIO,
    )

    visible_pass = bool(
        status == "PASSED"
        and int(counts.get("failures", -1)) == 0
        and int(counts.get("tests", -1)) == sample.visible_tests
    )

    hidden: dict[str, Any] | None = None
    hidden_pass: bool | None = None
    if sample.hidden_test and sample.hidden_tests:
        hidden = run_make_sim(
            example_dir=sample.example_dir,
            rtl=fixed_relpath,
            testbench=sample.hidden_test,
            expected=sample.hidden_tests,
            seed=sample.seed,
            timeout_s=ctx.timeout_s,
            default_module=f"{sample.design}_test",
        )
        hidden_counts = hidden.get("counts")
        hidden_pass = bool(
            hidden_counts
            and hidden_counts["tests"] == sample.hidden_tests
            and hidden_counts["failures"] == 0
        )

    notes: list[str] = []
    if exit_code not in (0, 1):
        notes.append(f"workflow exit={exit_code}")
    if not payload:
        notes.append("没有产出 JSON 摘要：" + stderr_tail)
    if checksum_after != checksum_before:
        notes.append("红线 4 违反：样本 RTL 被改动")
    if ctx.mode == "live" and int(usage.get("recordings_reused") or 0) > 0:
        notes.append(
            f"命中了 {usage['recordings_reused']} 份既有录制，不是本次真实调用"
        )

    calls = (
        int(usage.get("recordings_new") or 0)
        if ctx.llm_mode == "record"
        else int(usage.get("calls") or 0)
    )
    ctx.calls_used += calls

    entry: dict[str, Any] = {
        **sample.describe(),
        "run": index,
        "run_id": run_id,
        "model": ctx.model,
        "base_url": ctx.base_url,
        "mode": ctx.mode,
        "llm_mode": (payload.get("llm") or {}).get("llm_mode", "-"),
        "status": status,
        "failure_kind": failure_kind,
        "rounds": int(report.get("debug_retries", -1)),
        "visible_pass": visible_pass,
        "hidden_pass": hidden_pass,
        "fixed_rtl": fixed_relpath,
        "rejection_codes": rejection_codes,
        # E1.7：本次使用的契约口径（soft/strict）+ 软指标（只记录，不参与判定）
        "contract_mode": contract_block.get("contract_mode") or patch_info.get("contract_mode"),
        "contract_version": (
            contract_block.get("contract_version") or patch_info.get("contract_version")
        ),
        "patches": {
            "accepted": len(accepted),
            "rejected": len(rejected),
            "touched": touched,
            "changed_lines": patch_info.get("changed_lines"),
            "total_lines": patch_info.get("total_lines"),
            "edit_ratio": patch_info.get("edit_ratio"),
            "hunks": patch_info.get("hunks"),
            "soft_over_30pct": patch_info.get("soft_over_30pct"),
            "soft_over_6hunks": patch_info.get("soft_over_6hunks"),
            "locate_hit": locate_hit(touched, truth_ranges(sample)),
            "format_error": any(code in FORMAT_ERROR_CODES for code in rejection_codes),
            "threshold_rejected": THRESHOLD_CODE in rejection_codes,
            "rewrite_suspected": REWRITE_CODE in rejection_codes,
        },
        "threshold_patches": threshold_patches,
        "locate_hit": locate_hit(touched, truth_ranges(sample)),
        "tokens_in": usage.get("tokens_in"),
        "tokens_out": usage.get("tokens_out"),
        "reasoning_tokens": usage.get("reasoning_tokens"),
        # 本次调用实际生效的输出上限（来自工作流摘要；replay 且录制缺字段时为 null）
        "max_tokens": usage.get("max_tokens"),
        # 本次调用实际生效的 HTTP 读超时（秒；与 ctx.timeout_s 的子进程超时无关）
        "llm_timeout_s": usage.get("timeout_s"),
        # 模型调用累计墙钟耗时（秒；录制里逐调用耗时之和；旧录制缺字段为 null）
        "llm_elapsed_s": usage.get("elapsed_s"),
        "llm_calls": calls,
        "llm_calls_reused": usage.get("recordings_reused"),
        "usage_source": usage.get("usage_source"),
        "wall_seconds": wall,
        "hidden_run": hidden,
        "visible_counts": counts or None,
        "exit_code": exit_code,
        "rtl_checksum_before": checksum_before,
        "rtl_checksum_after": checksum_after,
        "notes": notes,
        "workflow_json": repo_relative(json_path),
    }
    return entry


def _tool_version(name: str) -> str | None:
    try:
        proc = subprocess.run(  # noqa: S603 - argv 数组、shell=False
            [name, "--version"],
            env=_env(),
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (proc.stdout or proc.stderr or "").strip().splitlines()
    return lines[0] if lines else None


def run_dataset(
    ctx: RunContext,
    *,
    runs: int,
    only: list[str] | None = None,
    limit: int | None = None,
    include_extras: bool = False,
) -> dict[str, Any]:
    """跑一个数据集；返回可直接落盘的完整结果字典。"""
    if ctx.dataset not in DATASETS:
        raise ValueError(f"未知数据集 {ctx.dataset!r}")
    samples = load_dataset(ctx.dataset, include_extras=include_extras)
    if only:
        wanted = set(only)
        samples = [
            sample for sample in samples
            if sample.sample_id in wanted
            or sample.sample_id.split("::")[-1] in wanted
            or sample.design in wanted
        ]
    if limit is not None:
        samples = samples[:limit]
    if not samples:
        raise SystemExit("没有匹配的样本：检查 --only / --limit")

    from app.runtime.workspace import require_space
    require_space(jobs=max(1, len(samples) * runs))
    checksums_before = {
        str(sample.sample_id): sha256_file(sample.example_dir / sample.rtl) for sample in samples
    }

    entries: list[dict[str, Any]] = []
    incomplete = False
    reason = None
    # 批次总预算（E1.7 / H）：只累计真实 usage，达上限后不再领新样本。
    # 单次 max_tokens 与超时只是安全阀，回答不了“这一批最多花多少”。
    token_budget = TokenBudget(ctx.max_total_tokens)
    # 预算必须写在日志与结果里：不同 max_tokens 下的 fix_rate 不可直接混比。
    budget = declared_max_tokens()
    read_timeout = declared_timeout_s()
    print(
        f"[budget] LLM_MAX_TOKENS={budget}"
        f"（{'来自环境变量' if (os.environ.get(ENV_MAX_TOKENS) or '').strip() else '代码默认'}）"
        f" LLM_TIMEOUT_S={read_timeout:g}s"
        f"（{'来自环境变量' if (os.environ.get(ENV_TIMEOUT_S) or '').strip() else '代码默认'}）"
        f" model={ctx.model} mode={ctx.mode}",
        flush=True,
    )
    for sample in samples:
        require_space()
        # 预算检查只放在样本边界：已开始的样本必须跑完，否则“一次修复”会被切成半证据。
        if token_budget.exhausted:
            incomplete = True
            reason = token_budget.stop_reason()
            print(reason, flush=True)
            break
        for index in range(1, runs + 1):
            if ctx.mode == "live" and ctx.remaining_calls() <= 0:
                incomplete = True
                reason = f"达到 --max-live-calls={ctx.max_live_calls}"
                print(reason + "，停止后续运行", flush=True)
                break
            print(f"=== {sample.sample_id} run {index}/{runs} ===", flush=True)
            entry = run_once(ctx, sample, index)
            # 失败运行同样计费：token 已经花在端点上，修好与否不影响账单。
            entry["tokens_charged"] = token_budget.charge(entry)
            warning = token_budget.warning()
            if warning:
                print(warning, flush=True)
            entries.append(entry)
            print(
                f"→ status={entry['status']} visible={entry['visible_pass']} "
                f"hidden={entry['hidden_pass']} rounds={entry['rounds']} "
                f"calls={entry['llm_calls']} codes={entry['rejection_codes']}",
                flush=True,
            )
        if incomplete:
            break

    checksums_after = {
        str(sample.sample_id): sha256_file(sample.example_dir / sample.rtl)
        for sample in samples
    }

    fixable = [entry for entry in entries if entry["tier"] in ("fixable", "security")]
    negatives = [entry for entry in entries if entry["tier"] == "negative"]
    # gate_blocked 样本（缺陷与接口闸门结构性冲突）不进 fix_rate 分母，单列计算；
    # 两个口径（含/不含）都写进 summary，见 bench/e1/metrics.py。
    summary = summarize_with_gate_blocked(fixable, price=ctx.price)
    negative_ok = sum(
        1
        for entry in negatives
        if entry["status"] == "FAILED"
        and not entry["notes"]
        and entry["rtl_checksum_before"] == entry["rtl_checksum_after"]
    )

    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "dataset": ctx.dataset,
        "model": ctx.model,
        "base_url": ctx.base_url,
        "mode": ctx.mode,
        "session": ctx.session,
        "runs_per_sample": runs,
        "llm_mode_used": ctx.llm_mode,
        "record_dir": repo_relative(ctx.record_subdir),
        "max_live_calls": ctx.max_live_calls if ctx.mode == "live" else None,
        "live_calls_used": ctx.calls_used if ctx.mode == "live" else None,
        # 批次总预算（E1.7 / H）：上限、已用量、告警与未知计数全部落盘
        **token_budget.to_dict(),
        # 输出预算：declared = 本进程声明值；used = 工作流摘要里实际生效值（去重排序）
        "llm_max_tokens_declared": budget,
        "llm_max_tokens_used": sorted(
            {
                int(entry["max_tokens"])
                for entry in entries
                if isinstance(entry.get("max_tokens"), int)
            }
        )
        or None,
        # HTTP 读超时：declared = 本进程声明值（非法值已在开跑前报错）；
        # used = 工作流摘要里实际生效值（去重排序；replay 且录制缺字段时为 null）
        "llm_timeout_s_declared": read_timeout,
        "llm_timeout_s_used": sorted(
            {
                float(entry["llm_timeout_s"])
                for entry in entries
                if isinstance(entry.get("llm_timeout_s"), (int, float))
            }
        )
        or None,
        "live_retries": sum(max(0, entry["rounds"]) for entry in entries if entry["rounds"] >= 0),
        "incomplete": incomplete,
        "incomplete_reason": reason,
        "price": ctx.price,
        "environment": {
            "python": sys.version.split()[0],
            "verilator": _tool_version("verilator"),
            "cocotb": _tool_version("cocotb-config"),
            "platform": sys.platform,
            "seed": ctx.seed,
        },
        "red_lines": {
            "sample_rtl_unchanged": checksums_before == checksums_after,
            "checksums": checksums_after,
        },
        "summary": summary,
        "negatives": {
            "runs": len(negatives),
            "ok": negative_ok,
            "rate": round(negative_ok / len(negatives), 4) if negatives else None,
        },
        "samples": entries,
    }
