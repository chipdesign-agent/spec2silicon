"""端到端跑一次 LangGraph 工作流（Phase 3 / 4 / 5 命令行入口）。

流程：需求 → Specification → RTL → Verilator lint → cocotb 仿真 → （失败）Debug → 回归 → RunReport
结论只来自真实 ``results.xml`` 计数与 lint 结果，脚本本身不做任何"推断通过"。

用法（WSL 内）：
    ~/.venvs/cda/bin/python scripts/run_workflow.py
    ~/.venvs/cda/bin/python scripts/run_workflow.py --rtl bugs/bug_fwft_dout.sv
    ~/.venvs/cda/bin/python scripts/run_workflow.py --rtl bugs/bug_fwft_dout.sv --json out/run.json

模型生成与自动修复（Phase 4/5）：
    LLM_MODE=record LLM_RECORD_DIR=out/records ~/.venvs/cda/bin/python scripts/run_workflow.py \\
        --llm-spec --llm-rtl
    LLM_MODE=replay LLM_RECORD_DIR=out/records ~/.venvs/cda/bin/python scripts/run_workflow.py \\
        --llm-spec --llm-rtl
    ~/.venvs/cda/bin/python scripts/run_workflow.py --rtl bugs/bug_full_off_by_one.sv \\
        --llm-debug --max-retries 2

人工澄清（需要 checkpoint，才能跨进程恢复）：
    ... run_workflow.py --clarify --checkpoint-db out/ckpt.sqlite --run-id r1
    ... run_workflow.py --resume confirm --checkpoint-db out/ckpt.sqlite --run-id r1
    ... run_workflow.py --continue-run --checkpoint-db out/ckpt.sqlite --run-id r1

退出码：0 = PASSED，1 = FAILED，2 = BLOCKED / 配置错误，3 = PAUSED（等待人工输入）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.agent.debug_policy import InspectOnlyPolicy, LLMDebugPolicy  # noqa: E402
from app.agent.designers import ExistingRTLDesigner, LLMDesigner  # noqa: E402
from app.agent.llm_factory import LLMSelection, build_llm  # noqa: E402
from app.agent.spec_source import design_label, load_spec_yaml  # noqa: E402
from app.errors import ChipDesignError, ConfigurationError  # noqa: E402
from app.graph import WorkflowDeps, run_workflow  # noqa: E402
from app.models.enums import LLMMode, RunStatus  # noqa: E402
from app.observability.logging import configure_logging  # noqa: E402
from app.runtime.env import (  # noqa: E402
    ENV_FILE_NAME,
    env_file_path,
    load_env_file,
    with_eda_on_path,
)
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor  # noqa: E402
from app.runtime.whitelist import CommandRegistry  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.cocotb_runner import CocotbRunner  # noqa: E402
from app.tools.eda.verilator import VerilatorAdapter  # noqa: E402


def requirement_from_spec(spec_path: Path) -> str:
    """从该设计自己的 ``spec.functional_requirements`` 拼出需求文案。

    绝不回落到任何默认文案：一旦用别的设计（历史上是 FIFO）的需求描述一个计数器/
    仲裁器，报告与后续生成/归因都会跑到错误的对象上。取不到就报错，不静默替代。
    """
    path = Path(spec_path)
    if not path.is_file():
        raise ConfigurationError(
            "没有 --requirement，也没有可读的 spec 文件来提供需求文案（拒绝回落默认文案）",
            spec=str(path),
        )
    try:
        spec = load_spec_yaml(path)
    except (OSError, ValueError) as exc:
        raise ConfigurationError(
            "spec 文件无法解析，取不出 functional_requirements", spec=str(path)
        ) from exc
    lines = [f"{item.id}: {item.statement}" for item in spec.functional_requirements]
    if not lines:
        raise ConfigurationError(
            "spec.functional_requirements 为空，无法提供需求文案", spec=str(path)
        )
    return "\n".join(lines)


def _build_deps(args: argparse.Namespace) -> tuple[WorkflowDeps, LLMSelection | None]:
    example_dir = args.example_dir.resolve()
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    executor = ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=REPO_ROOT
    )
    store = ArtifactStore(args.store)

    selection: LLMSelection | None = None
    if args.llm_spec or args.llm_rtl or args.llm_debug:
        # 配置不齐会抛 LLMUnavailableError（ChipDesignError）→ 退出码 2，不降级
        selection = build_llm(os.environ, record_dir=args.record_dir)
    designer = (
        LLMDesigner(example_dir, selection.client)
        if args.llm_rtl and selection is not None
        else ExistingRTLDesigner(example_dir, args.rtl)
    )
    debug_policy = (
        LLMDebugPolicy(
            example_dir, selection.client, label=selection.provenance.label()
        )
        if args.llm_debug and selection is not None
        else InspectOnlyPolicy()
    )
    deps = WorkflowDeps(
        store=store,
        example_dir=example_dir,
        designer=designer,
        linter=VerilatorAdapter(executor),
        runner=CocotbRunner(
            executor,
            store,
            example_dir=example_dir,
            design=design_label(example_dir, None if args.llm_spec else args.spec),
        ),
        debug_policy=debug_policy,
        spec_path=None if args.llm_spec else args.spec,
        llm=selection.client if selection is not None else None,
        llm_label=selection.provenance.label() if selection is not None else "",
        expected_tests=args.expected_tests,
        seed=args.seed,
        timeout_s=args.timeout,
        max_retries=args.max_retries,
        waves=args.waves,
        clarify=args.clarify,
        testbench_relpath=args.testbench,
        gate_non_rtl_failures=args.gate_non_rtl,
    )
    return deps, selection


def main(argv: list[str] | None = None) -> int:
    # 项目根 .env 自动加载（命令行环境变量优先）；CHIPDESIGN_ENV_FILE= 可禁用（测试隔离）
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    loaded = load_env_file(env_path) if env_path is not None else []
    if loaded:
        print(f"已从 .env 读取：{', '.join(loaded)}（值不回显）", file=sys.stderr)
    parser = argparse.ArgumentParser(
        description="端到端运行 RTL 设计与验证工作流（结论来自真实 results.xml）"
    )
    parser.add_argument(
        "--requirement",
        default=None,
        help=(
            "需求文案；缺省时从 --spec 的 functional_requirements 拼接"
            "（取不到直接报错，不用任何默认文案）"
        ),
    )
    parser.add_argument("--example-dir", type=Path, default=REPO_ROOT / "examples" / "fifo")
    parser.add_argument("--rtl", default="rtl/fifo.sv", help="相对 example-dir 的 RTL 路径")
    parser.add_argument(
        "--spec",
        type=Path,
        default=REPO_ROOT / "examples" / "fifo" / "spec.yaml",
        help="规格 YAML（Phase 3 用文件保证规格可审计）",
    )
    parser.add_argument(
        "--llm-spec",
        action="store_true",
        help="用模型生成 Specification（不再读 --spec 文件；需 LLM_MODE 与凭据）",
    )
    parser.add_argument(
        "--llm-rtl",
        action="store_true",
        help="用模型生成 RTL（写入 examples/<design>/generated/，不覆盖历史）",
    )
    parser.add_argument(
        "--llm-debug",
        action="store_true",
        help="仿真失败后用模型修复 RTL 并回归（只改 RTL；测试 checksum 变化即失败）",
    )
    parser.add_argument(
        "--llm-mode",
        choices=[mode.value for mode in LLMMode],
        default=None,
        help="覆盖 LLM_MODE（只影响记录标签，不改变已装配的客户端）",
    )
    parser.add_argument(
        "--record-dir",
        type=Path,
        default=None,
        help="覆盖 LLM_RECORD_DIR（record 写入 / replay 读取）",
    )
    parser.add_argument("--run-id", default=None)
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="最多重试几次（直接数 retry 次数；0 表示不重试）",
    )
    parser.add_argument("--expected-tests", type=int, default=7)
    parser.add_argument(
        "--testbench",
        default="verification/fifo_test.py",
        help=(
            "相对 example-dir 的 cocotb 测试台（默认可见测试集）。"
            "Phase 5.5 用它跑隐藏测试集与「测试台本身写错」的负例"
        ),
    )
    parser.add_argument("--seed", type=int, default=20261112)
    parser.add_argument(
        "--gate-non-rtl",
        action="store_true",
        help=(
            "Debug 前置归因闸门：先用 golden RTL + 同一测试台对照运行，"
            "TESTBENCH/ENVIRONMENT 时不调用模型、不改 RTL"
        ),
    )
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--store", type=Path, default=REPO_ROOT / "artifacts")
    parser.add_argument("--json", type=Path, default=None, help="把摘要写入 JSON 文件")
    parser.add_argument(
        "--waves",
        action="store_true",
        help="仿真时抓波形（Verilator --trace；拿不到 dump.vcd 即失败）",
    )
    parser.add_argument(
        "--clarify",
        action="store_true",
        help="spec 之后中断，等待人工确认后再设计（需 --checkpoint-db）",
    )
    parser.add_argument(
        "--checkpoint-db",
        type=Path,
        default=None,
        help="SQLite checkpoint 文件（跨进程恢复澄清/中止点）",
    )
    parser.add_argument(
        "--resume",
        default=None,
        help="向中断点提交人工答案（confirm/abort 或其他文本）",
    )
    parser.add_argument(
        "--continue-run",
        action="store_true",
        help="从上次异常中止的 checkpoint 继续（无人工输入）",
    )
    args = parser.parse_args(argv)

    # 需求文案必须属于该设计本身：没有显式给，就从 --spec 的 functional_requirements 取；
    # 取不到就让这次运行失败（exit 2），不拿 FIFO 的文案顶上。
    if args.requirement is None:
        if args.llm_spec:
            print(
                "--llm-spec 必须显式给 --requirement：此时还没有 spec 文件可读",
                file=sys.stderr,
            )
            return 2
        try:
            args.requirement = requirement_from_spec(args.spec)
        except ChipDesignError as exc:
            print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
            return 2

    configure_logging()
    selection: LLMSelection | None = None
    try:
        deps, selection = _build_deps(args)
        llm_mode = (
            LLMMode(args.llm_mode)
            if args.llm_mode is not None
            else (selection.mode if selection is not None else LLMMode.REPLAY)
        )
        with ExitStack() as stack:
            checkpointer = None
            if args.checkpoint_db is not None:
                from langgraph.checkpoint.sqlite import SqliteSaver

                args.checkpoint_db.parent.mkdir(parents=True, exist_ok=True)
                checkpointer = stack.enter_context(
                    SqliteSaver.from_conn_string(str(args.checkpoint_db))
                )
            run_kwargs = {}
            if args.resume is not None:
                run_kwargs["resume"] = args.resume
            result = run_workflow(
                deps,
                args.requirement,
                run_id=args.run_id,
                max_retries=args.max_retries,
                llm_mode=llm_mode,
                checkpointer=checkpointer,
                continue_run=args.continue_run,
                **run_kwargs,
            )
    except ChipDesignError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 2

    report = result.report
    payload = {
        "run_id": result.run_id,
        # E1.7：本次使用的补丁契约口径（soft/strict 与尺寸上限）；口径不同的结果不可混比
        "contract": (
            deps.debug_policy.contract.to_dict()
            if getattr(getattr(deps, "debug_policy", None), "contract", None) is not None
            else None
        ),
        "status": result.status.value,
        "paused": result.paused,
        "interrupt": (
            {
                "node": result.interrupt.node,
                "question": result.interrupt.question,
                "value": result.interrupt.value,
            }
            if result.interrupt is not None
            else None
        ),
        "report": report.model_dump(mode="json") if report is not None else None,
        "llm": (
            {
                **selection.provenance.as_dict(),
                "config_status": selection.probe.status.value,
            }
            if selection is not None
            else None
        ),
        # Phase 5.5：累计用量（replay 时来自录制文件，usage_source 标明来源）
        "usage": (
            {
                **getattr(selection.client, "total_usage", {}),
                "usage_source": (
                    "recorded" if selection.mode is LLMMode.REPLAY else "live"
                ),
                # record 模式下"命中既有录制"不算真实调用，必须分开计数，
                # 否则会把旧响应冒充成这一次的 live 调用（Phase 5.5 的红线 5）。
                "recordings_new": getattr(selection.client, "recorded", None),
                "recordings_reused": getattr(selection.client, "reused", None),
                # 本次实际生效的输出上限（replay 时来自录制元数据，缺失即 null）：
                # 不同预算下的 fix_rate 不能直接混比，结果文件必须能区分。
                "max_tokens": selection.max_tokens,
                # 本次实际生效的 HTTP 读超时（秒；不是 --timeout 子进程超时）。
                # 超时口径变化会让“同一模型同样的输入”得到不同结果，必须可区分。
                "timeout_s": selection.timeout_s,
                # 本次装配内模型调用的累计墙钟耗时（秒；replay 时来自录制，
                # 旧录制缺字段为 null，不猜）。逐调用耗时见录制文件的 elapsed_s。
                "elapsed_s": selection.elapsed_s,
            }
            if selection is not None
            else None
        ),
        # Phase 5.5：失败归因的真实来源（不是从 verdict 反推的词）
        "failure_kind": (
            result.state["failure_kind"].value
            if result.state.get("failure_kind") is not None
            else None
        ),
        "errors": [record.model_dump(mode="json") for record in result.state.get("errors", [])],
        "history": [event.to_line() for event in result.state.get("history", [])],
    }
    if result.paused:
        payload["resume_hint"] = (
            f"重新运行并加 --resume confirm（或 abort）继续，run_id={result.run_id}"
        )
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text + "\n", encoding="utf-8")

    if result.paused:
        return 3
    if result.status is RunStatus.PASSED:
        return 0
    if result.status is RunStatus.FAILED:
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())