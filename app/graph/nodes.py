"""图节点实现（主图与三个子图共用工厂）。

每个节点只做三件事：读 State 里的小数据 → 调用 ``WorkflowDeps`` 注入的能力 →
返回**要更新的字段**。EDA 调用全部发生在 :mod:`app.tools.eda`，本文件不拼任何命令。
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

from langgraph.types import interrupt

from app.agent.debug_policy import DebugProposal
from app.agent.failure_classifier import Classification, ControlRun, classify_failure
from app.agent.llm import generate_structured
from app.agent.prompts import build_spec_prompt
from app.agent.spec_source import load_spec_yaml, validate_fifo_golden
from app.errors import ChipDesignError, WorkflowStateError
from app.graph.deps import DEFAULT_TESTBENCH_RELPATH, WorkflowDeps
from app.models.diagnostics import FailureContext
from app.models.enums import ArtifactKind, FailureKind, Phase, RunStatus, Verdict
from app.models.report import RunReport
from app.models.results import SimulationCounts
from app.models.specification import DesignSpec
from app.observability.logging import get_logger
from app.state.main import DebugAttempt, ErrorRecord, HistoryEvent, MainState
from app.state.subgraphs import DebugState, RTLDesignState, VerificationState
from app.tools.eda.results_xml import parse_failed_testcases

logger = get_logger("graph.nodes")

PHASE = Phase.PHASE_4


def _history(node: str, summary: str, *refs: str) -> HistoryEvent:
    return HistoryEvent(node=node, phase=PHASE, summary=summary, refs=tuple(refs))


def _error_record(
    node: str, exc: ChipDesignError, kind: FailureKind = FailureKind.TOOL_ERROR
) -> ErrorRecord:
    context = {key: str(value) for key, value in exc.context.items()}
    return ErrorRecord(code=exc.code, message=exc.message, kind=kind, node=node, phase=PHASE,
                       context=context)


def _blocked(exc: ChipDesignError, *, node: str, kind: FailureKind, status: RunStatus) -> dict:
    return {
        "status": status,
        "failure_kind": kind,
        "errors": [_error_record(node, exc, kind)],
        "history": [_history(node, f"失败：{exc.code} — {exc.message}")],
    }


# --------------------------------------------------------------------------- spec


def make_spec_node(deps: WorkflowDeps) -> Callable[[MainState], dict]:
    """需求 → DesignSpec（文件优先；否则走结构化 LLM 输出 + 有限重试）。

    LLM 路径的提示词由 :func:`app.agent.prompts.build_spec_prompt` 组装：硬约束是我们写的
    可信指令，用户需求经 prompt_guard 转义后包进数据区；指令级注入直接拒绝（不进模型）。
    """

    def spec_node(state: MainState) -> dict:
        run_id = state["run_id"]
        findings_note = ""
        llm_note = ""
        try:
            if deps.spec_path is not None:
                spec: DesignSpec = load_spec_yaml(deps.spec_path)
                source = f"file:{Path(deps.spec_path).name}"
            else:
                rendered = build_spec_prompt(state.get("requirement", ""))
                spec = generate_structured(
                    deps.llm,
                    prompt=rendered.text,
                    schema=DesignSpec,
                    hint=DesignSpec.model_json_schema().__str__(),
                )
                source = f"llm:{getattr(deps.llm, 'name', 'unknown')}"
                findings_note = f"；{rendered.finding_summary()}"
                if deps.llm_label:
                    llm_note = f"；模型来源：{deps.llm_label}"
            validate_fifo_golden(spec)
        except ChipDesignError as exc:
            return _blocked(
                exc, node="spec", kind=FailureKind.SPEC_ERROR, status=RunStatus.BLOCKED
            )

        ref = deps.store.put_text(
            run_id=run_id,
            name=f"{spec.design}_spec",
            text=spec.model_dump_json(indent=2),
            kind=ArtifactKind.SPEC,
            media_type="application/json; charset=utf-8",
            filename="spec.json",
        )
        return {
            "spec": spec,
            "spec_ref": ref,
            "artifacts": [ref],
            "phase": PHASE,
            "status": RunStatus.RUNNING,
            "history": [
                _history(
                    "spec",
                    f"规格就绪：{spec.design} v{spec.version}（来源 {source}，"
                    f"digest {spec.digest()[:19]}…{findings_note}{llm_note}）",
                    ref.uri,
                )
            ],
        }

    return spec_node


# --------------------------------------------------------------------------- clarify

CLARIFY_CONFIRM = "confirm"
CLARIFY_ABORT = "abort"

_ABORT_WORDS = frozenset({"abort", "cancel", "stop", "no", "reject", "取消", "中止", "拒绝"})


def _normalize_decision(answer: object) -> str:
    """把 resume 值归一成 confirm / abort。

    宁严不宽：只有显式表达“继续 / 确认”才放行，其余（含无法识别）一律视为中止——
    澄清环节不能用默认值替用户拍板。
    """
    if isinstance(answer, dict):
        answer = answer.get("decision", answer.get("answer", ""))
    text = str(answer or "").strip().lower()
    if text in _ABORT_WORDS:
        return CLARIFY_ABORT
    if text in {"confirm", "ok", "yes", "approve", "继续", "确认", "同意"}:
        return CLARIFY_CONFIRM
    return CLARIFY_ABORT


def make_clarify_node(deps: WorkflowDeps) -> Callable[[MainState], dict]:
    """人工澄清：

    * ``deps.clarify`` 为假时是直通节点（返回空 update，不改任何字段）；
    * 为真时用 :func:`langgraph.types.interrupt` 暂停，等人工确认规格后才进入设计。

    必须在带 checkpointer 的图上运行：中断点与已完成的 superstep 都靠 checkpoint 保留，
    resume 时该节点会从头重放，``interrupt()`` 返回用户的 resume 值。
    """

    def clarify_node(state: MainState) -> dict:
        if not deps.clarify:
            return {}
        spec = state.get("spec")
        if spec is None:
            raise WorkflowStateError("clarify 节点缺少 spec")
        payload = {
            "question": (
                f"确认规格 {spec.design} v{spec.version}（{spec.title}）后继续 RTL 设计？"
            ),
            "design": spec.design,
            "digest": spec.digest(),
            "requirements": [f"{r.id}: {r.statement}" for r in spec.functional_requirements],
            "corner_cases": [
                f"{c.id}: {c.condition} → {c.expected}" for c in spec.corner_cases
            ],
            "options": [CLARIFY_CONFIRM, CLARIFY_ABORT],
        }
        answer = interrupt(payload)
        decision = _normalize_decision(answer)
        if decision == CLARIFY_ABORT:
            exc = ChipDesignError(
                "人工澄清未通过：规格未确认，不进入 RTL 设计",
                node="clarify",
                answer=str(answer),
            )
            return _blocked(
                exc, node="clarify", kind=FailureKind.SPEC_ERROR, status=RunStatus.BLOCKED
            )
        return {"history": [_history("clarify", f"规格已人工确认（{decision}）")]}

    return clarify_node


# --------------------------------------------------------------------------- design


def make_design_node(deps: WorkflowDeps) -> Callable[[RTLDesignState], dict]:
    """设计器产出 RTL 文件，并登记为带 checksum 的 Artifact。"""

    def design_node(state: RTLDesignState) -> dict:
        spec = state.get("spec")
        if spec is None:
            raise WorkflowStateError("design 节点缺少 spec")
        run_id = state["run_id"]
        debug_round = int(state.get("retries", 0)) + 1
        try:
            proposal = deps.designer.design(spec=spec, debug_round=debug_round)
            source_path = deps.example_dir / proposal.rtl_relpath
            if not source_path.is_file():
                raise WorkflowStateError(
                    "设计器给出的 RTL 文件不存在", rtl_relpath=proposal.rtl_relpath
                )
            ref = deps.store.put_file(
                run_id=run_id,
                name=f"{spec.design}_rtl",
                source=source_path,
                kind=ArtifactKind.RTL,
                filename=source_path.name,
            )
        except ChipDesignError as exc:
            return _blocked(
                exc,
                node="design",
                kind=FailureKind.COMPILE_ERROR,
                status=RunStatus.FAILED,
            )

        return {
            "rtl": [ref],
            "rtl_relpath": proposal.rtl_relpath,
            "artifacts": [ref],
            "history": [
                _history(
                    "design.emit",
                    f"RTL 产出：{proposal.rtl_relpath}（来源 {proposal.source}，"
                    f"debug_round={debug_round}，v{ref.version}）",
                    ref.uri,
                )
            ],
        }

    return design_node


def make_lint_node(
    deps: WorkflowDeps, *, node_name: str = "design.lint"
) -> Callable[[RTLDesignState | VerificationState], dict]:
    """Verilator lint。只做静态检查，**不产生 PASS 结论**。"""

    def lint_node(state: RTLDesignState | VerificationState) -> dict:
        spec = state.get("spec")
        relpath = state.get("rtl_relpath")
        if spec is None or not relpath:
            raise WorkflowStateError("lint 节点缺少 spec 或 rtl_relpath")
        try:
            summary = deps.linter.lint(
                run_id=state["run_id"],
                store=deps.store,
                design=spec.design,
                rtl=deps.example_dir / relpath,
                timeout_s=deps.timeout_s,
            )
        except ChipDesignError as exc:
            return _blocked(
                exc, node=node_name, kind=FailureKind.COMPILE_ERROR, status=RunStatus.FAILED
            )

        update: dict = {
            "lint": summary,
            "artifacts": [summary.log],
            "history": [
                _history(
                    node_name,
                    f"lint exit={summary.exit_code} errors={summary.error_count} "
                    f"warnings={summary.warning_count}（lint 非仿真结论）",
                    summary.log.uri,
                )
            ],
        }
        if not summary.clean:
            update["failure_kind"] = FailureKind.COMPILE_ERROR
        return update

    return lint_node


# --------------------------------------------------------------------------- verification


def _file_sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def make_prepare_node(deps: WorkflowDeps) -> Callable[[VerificationState], dict]:
    """登记测试与 Reference Model，并守住"测试文件不得被改动"（红线 4）。"""

    def prepare_node(state: VerificationState) -> dict:
        run_id = state["run_id"]
        spec = state.get("spec")
        if spec is None:
            raise WorkflowStateError("verify.prepare 缺少 spec")
        testbench_path = deps.testbench_path
        if not testbench_path.is_file():
            raise WorkflowStateError(
                "测试文件不存在", path=str(testbench_path)
            )

        current = _file_sha256(testbench_path)
        recorded = state.get("testbench_checksum")
        artifacts = []
        history = []
        if recorded is None:
            artifacts.append(
                deps.store.put_file(
                    run_id=run_id,
                    name=f"{spec.design}_testbench",
                    source=testbench_path,
                    kind=ArtifactKind.TESTBENCH,
                    filename=testbench_path.name,
                )
            )
            history.append(
                _history("verify.prepare", f"测试登记：{deps.testbench_relpath}", artifacts[0].uri)
            )
        elif recorded != current:
            # 红线 4：Debug 阶段改动测试视为失败
            exc = ChipDesignError("测试文件在运行期间被修改（违反红线 4）",
                                  path=str(testbench_path), recorded=recorded, current=current)
            return _blocked(exc, node="verify.prepare", kind=FailureKind.TOOL_ERROR,
                            status=RunStatus.FAILED)

        reference_model = state.get("reference_model")
        if reference_model is None and deps.reference_model_path is not None:
            ref_path = Path(deps.reference_model_path)
            if ref_path.is_file():
                reference_model = deps.store.put_file(
                    run_id=run_id,
                    name=f"{spec.design}_reference_model",
                    source=ref_path,
                    kind=ArtifactKind.REFERENCE_MODEL,
                    filename=ref_path.name,
                )
                artifacts.append(reference_model)
                history.append(
                    _history("verify.prepare", f"Reference Model 登记：{ref_path.name}",
                             reference_model.uri)
                )

        update: dict = {"testbench_checksum": current}
        if artifacts:
            update["artifacts"] = artifacts
        if history:
            update["history"] = history
        if reference_model is not None:
            update["reference_model"] = reference_model
        return update

    return prepare_node


def make_simulate_node(deps: WorkflowDeps) -> Callable[[VerificationState], dict]:
    """调用仿真器；结论一律来自 ``results.xml`` 计数（红线 1）。"""

    def simulate_node(state: VerificationState) -> dict:
        spec = state.get("spec")
        relpath = state.get("rtl_relpath")
        if spec is None or not relpath:
            raise WorkflowStateError("verify.simulate 缺少 spec 或 rtl_relpath")
        run_id = state["run_id"]
        overrides: dict = {}
        # Phase 5.5：测试台可被 --testbench 覆盖（隐藏测试集 / 负例自带的错误测试台）。
        # 只有真的换了测试台才传，避免污染默认链路的 argv 与既有替身实现。
        if deps.testbench_relpath != DEFAULT_TESTBENCH_RELPATH:
            overrides["testbench"] = deps.testbench_relpath
        try:
            run = deps.runner.run(
                run_id=run_id,
                rtl=relpath,
                seed=deps.seed,
                expected_tests=deps.expected_tests,
                timeout_s=deps.timeout_s,
                waves=deps.waves,
                **overrides,
            )
        except ChipDesignError as exc:
            return _blocked(
                exc, node="verify.simulate", kind=FailureKind.TOOL_ERROR, status=RunStatus.FAILED
            )

        summary = run.summary
        artifacts = [summary.results_xml]
        if summary.log is not None:
            artifacts.append(summary.log)
        if summary.waveform is not None:
            artifacts.append(summary.waveform)
        update: dict = {
            "simulation": summary,
            "artifacts": artifacts,
            "history": [
                _history(
                    "verify.simulate",
                    f"仿真结论 {summary.verdict.value}：tests={summary.counts.tests} "
                    f"failures={summary.counts.failures} skipped={summary.counts.skipped}"
                    f"（seed={summary.seed}）",
                    summary.results_xml.uri,
                )
            ],
        }
        if not summary.passed:
            update["failure_kind"] = FailureKind.SIMULATION_MISMATCH
        return update

    return simulate_node


# --------------------------------------------------------------------------- debug


def make_debug_collect_node(deps: WorkflowDeps) -> Callable[[DebugState], dict]:
    """把失败现场写成结构化 Artifact（失败用例名来自真实 results.xml）。"""

    def collect_node(state: DebugState) -> dict:
        run_id = state["run_id"]
        spec = state.get("spec")
        simulation = state.get("simulation")
        relpath = state.get("rtl_relpath", "")
        if spec is None:
            raise WorkflowStateError("debug.collect 缺少 spec")

        failed = []
        if simulation is not None:
            try:
                results_path = deps.store.path_of(simulation.results_xml)
                failed = parse_failed_testcases(results_path)
            except ChipDesignError as exc:
                failed = []
                logger.warning("failure context degraded", extra={"error": exc.code})

        if simulation is None:
            verdict = Verdict.UNKNOWN
            counts = SimulationCounts(tests=0, failures=0, skipped=0)
            results_xml = None
            log_ref = None
            seed = None
        else:
            verdict = simulation.verdict
            counts = simulation.counts
            results_xml = simulation.results_xml
            log_ref = simulation.log
            seed = simulation.seed

        context = FailureContext(
            run_id=run_id,
            design=spec.design,
            rtl=relpath or "<unknown>",
            verdict=verdict,
            failure_kind=state.get("failure_kind", FailureKind.TOOL_ERROR),
            counts=counts,
            failed_tests=failed,
            results_xml=results_xml,
            log=log_ref,
            seed=seed,
            debug_round=int(state.get("retries", 0)) + 1,
        )
        ref = deps.store.put_json(
            run_id=run_id,
            name=f"{spec.design}_failure_context",
            payload=context.model_dump(mode="json"),
            kind=ArtifactKind.REPORT,
            filename="failure_context.json",
        )
        return {
            "debug_context": context,
            "failure_context": ref,
            "artifacts": [ref],
            "history": [
                _history(
                    "debug.collect",
                    f"失败现场：kind={context.failure_kind.value} "
                    f"failed_tests={context.failed_count}",
                    ref.uri,
                )
            ],
        }

    return collect_node


def _non_rtl_classification(
    deps: WorkflowDeps, context: FailureContext
) -> Classification:
    """Debug 前置归因（Phase 5.5）：先证明"这不一定是 RTL 的错"，再决定改不改。

    证据只有两种来源，都不来自模型自述：

    * 仿真没产出有效结果（``tests == 0``）或工具报错 → 直接判 ENVIRONMENT，连对照都不用跑；
    * 否则用 **golden RTL + 同一测试台** 跑一次对照：对照也失败说明问题在测试台/期望
      （TESTBENCH），对照跑不起来则 UNKNOWN（不猜）。

    对照运行失败绝不等于"RTL 没问题"以外的结论——它只用于阻止把正确的 RTL 改坏。
    """
    if context.counts.tests <= 0 or context.failure_kind is FailureKind.TOOL_ERROR:
        return classify_failure(
            failure_kind=context.failure_kind.value.lower(), tests=context.counts.tests
        )
    try:
        run = deps.runner.run(
            run_id=f"{context.run_id}-control",
            rtl=deps.golden_rtl_relpath,
            seed=context.seed,
            expected_tests=deps.expected_tests,
            timeout_s=deps.timeout_s,
            testbench=deps.testbench_relpath,
        )
        summary = run.summary
        control = ControlRun(
            ran=True,
            passed=summary.passed,
            detail=(
                f"golden RTL + {deps.testbench_relpath}：tests={summary.counts.tests} "
                f"failures={summary.counts.failures} skipped={summary.counts.skipped}"
            ),
        )
    except ChipDesignError as exc:
        control = ControlRun(ran=False, passed=False, detail=f"对照运行失败：{exc.message}")
    return classify_failure(
        failure_kind=context.failure_kind.value.lower(),
        tests=context.counts.tests,
        control=control,
    )


def make_debug_propose_node(deps: WorkflowDeps) -> Callable[[DebugState], dict]:
    """询问策略是否修复；不允许改测试文件（红线 4）。"""

    def propose_node(state: DebugState) -> dict:
        spec = state.get("spec")
        context = state.get("debug_context")
        if spec is None or context is None:
            raise WorkflowStateError("debug.propose 缺少 spec 或 debug_context")

        run_id = state["run_id"]
        retries = int(state.get("retries", 0))
        max_retries = int(state.get("max_retries", deps.max_retries))
        debug_round = retries + 1

        # 红线 4：调试期间测试文件 checksum 必须保持不变
        recorded = state.get("testbench_checksum")
        if recorded is not None and deps.testbench_path.is_file():
            current = _file_sha256(deps.testbench_path)
            if current != recorded:
                exc = ChipDesignError(
                    "Debug 阶段测试文件 checksum 变化（违反红线 4）",
                    path=str(deps.testbench_path),
                    recorded=recorded,
                    current=current,
                )
                return _blocked(
                    exc, node="debug.propose", kind=FailureKind.TOOL_ERROR,
                    status=RunStatus.FAILED
                )

        proposal: DebugProposal | None = None
        if deps.gate_non_rtl_failures:
            # 先归因再动手：TESTBENCH / ENVIRONMENT 一律不改 RTL（Phase 5.5 / C.4）
            gate = _non_rtl_classification(deps, context)
            if gate.category in ("ENVIRONMENT", "TESTBENCH"):
                proposal = DebugProposal(
                    hypothesis=(
                        f"第 {debug_round} 轮失败归因 {gate.category}：{gate.reason}"
                    ),
                    next_action="give_up",
                    rationale=(
                        f"Debug 前置归因判定 {gate.category}，未调用模型、未改动 RTL"
                        f"（已重试 {retries}/{max_retries} 次）"
                    ),
                )
        if proposal is None:
            proposal = deps.debug_policy.propose(
                context=context, retries=retries, max_retries=max_retries, spec=spec
            )
        # 策略越权也不能超额：预算由工作流强制（不能只靠策略自律）
        if proposal.next_action == "retry" and retries >= max_retries:
            proposal = DebugProposal(
                hypothesis=proposal.hypothesis,
                next_action="give_up",
                rationale=(
                    f"已达重试上限 max_retries={max_retries}"
                    + (f"；{proposal.rationale}" if proposal.rationale else "")
                ),
            )

        accepted = proposal.next_action == "retry"
        rtl_ref = None
        update: dict = {}
        if accepted:
            update["retries"] = retries + 1
            fixed_path = deps.example_dir / proposal.fixed_rtl_relpath
            rtl_ref = deps.store.put_file(
                run_id=run_id,
                name=f"{spec.design}_rtl",
                source=fixed_path,
                kind=ArtifactKind.RTL,
                filename=fixed_path.name,
            )
            update.update(
                {
                    "rtl": [rtl_ref],
                    "rtl_relpath": proposal.fixed_rtl_relpath,
                    "artifacts": [rtl_ref],
                    "status": RunStatus.RUNNING,
                }
            )
        else:
            update["status"] = RunStatus.FAILED

        entry = DebugAttempt(
            debug_round=debug_round,
            hypothesis=proposal.hypothesis,
            failure_kind=context.failure_kind,
            rtl_ref=rtl_ref,
            simulation=state.get("simulation"),
            testbench_checksum=recorded,
            accepted=accepted,
            next_action=proposal.next_action,
        )
        update["debug_rounds"] = [entry]
        update["debug_next_action"] = proposal.next_action
        update["history"] = [
            _history(
                "debug.propose",
                f"第 {debug_round} 轮决策：{proposal.next_action}"
                f"（已用 retry {retries + (1 if accepted else 0)}/{max_retries}；"
                f"{proposal.rationale or '无补充说明'}）",
                *([rtl_ref.uri] if rtl_ref is not None else []),
            )
        ]
        return update

    return propose_node


# --------------------------------------------------------------------------- finalize


def make_finalize_node(deps: WorkflowDeps) -> Callable[[MainState], dict]:
    """汇总为 RunReport；PASSED 必须同时满足 lint 与 results.xml 证据。"""

    def finalize_node(state: MainState) -> dict:
        spec = state.get("spec")
        spec_ref = state.get("spec_ref")
        if spec is None or spec_ref is None:
            raise WorkflowStateError("finalize 缺少 spec 或 spec_ref")

        simulation = state.get("simulation")
        lint = state.get("lint")
        if simulation is None:
            blocked = state.get("status") is RunStatus.BLOCKED
            status = RunStatus.BLOCKED if blocked else RunStatus.FAILED
        elif simulation.passed and (lint is None or lint.clean):
            status = RunStatus.PASSED
        else:
            status = RunStatus.FAILED

        attempts = state.get("debug_rounds", [])
        report = RunReport(
            run_id=state["run_id"],
            design=spec.design,
            requirement=state.get("requirement", ""),
            status=status,
            spec_digest=spec.digest(),
            spec_ref=spec_ref,
            rtl_relpath=state.get("rtl_relpath", ""),
            rtl=list(state.get("rtl", [])),
            testbench=list(state.get("testbench", [])),
            reference_model=state.get("reference_model"),
            lint=lint,
            simulation=simulation,
            debug_rounds=len(attempts),
            debug_retries=int(state.get("retries", 0)),
            debug_notes=[entry.hypothesis for entry in attempts],
            artifacts=list(state.get("artifacts", [])),
        )
        ref = deps.store.put_json(
            run_id=state["run_id"],
            name=f"{spec.design}_run_report",
            payload=report.model_dump(mode="json"),
            kind=ArtifactKind.REPORT,
            filename="run_report.json",
        )
        return {
            "status": status,
            "report": ref,
            "artifacts": [ref],
            "history": [
                _history(
                    "finalize",
                    f"运行结束：{status.value}（{report.counts}，"
                    f"debug_rounds={report.debug_rounds} retries={report.debug_retries}）",
                    ref.uri,
                )
            ],
        }

    return finalize_node