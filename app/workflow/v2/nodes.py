"""v2 工作流节点：只读 State、只调服务层、只返回增量字段。

失败处理的边界：

* 规格 / 设计 / lint / 仿真工具层面的异常一律记成 ``ERROR`` 阶段并结束本轮，
  绝不用"上一条成功记录"替它兜底；
* 只有**可见仿真**失败且归因为 ``RTL_LOGIC`` 时才调用模型修复；
  隐藏测试失败只影响交付状态，不回喂模型；
* 预算用满、证据缺失、测试台问题都记为 ``debug`` 阶段（``BLOCKED``/``FAILED``），
  并在 State 里留下 ``debug_next_action="give_up"`` 供路由使用。
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.agent.failure_classifier import classify_failure
from app.errors import ChipDesignError, WorkflowStateError
from app.graph.contract import checked_node
from app.models.enums import ArtifactKind
from app.tools.eda.results_xml import parse_failed_testcases
from app.workflow.v2.context import (
    DebugContextV2,
    build_debug_context,
    render_debug_context,
)
from app.workflow.v2.eda import EdaOutcome
from app.workflow.v2.schemas import (
    EDA_STAGES,
    FormalEvidenceV2,
    RunStatusV2,
    StageResultV2,
    WorkflowReportV2,
)
from app.workflow.v2.services import WorkflowServicesV2
from app.workflow.v2.state import StageRecordV2, WorkflowStateV2

NodeFn = Callable[[dict[str, Any]], dict[str, Any]]


def _stage_update(
    services: WorkflowServicesV2,
    *,
    result: StageResultV2,
    detail: dict[str, object] | None = None,
) -> dict[str, Any]:
    """把阶段结果写成报告 Artifact，并给出 State 增量。"""
    record: StageRecordV2 = services.record(result, detail or {})
    return {
        "history": [record],
        "artifacts": list(result.artifacts),
        "current_stage": result.stage,
    }


def _error_update(
    services: WorkflowServicesV2,
    *,
    stage: str,
    attempt: int,
    code: str,
    message: str,
    context: dict[str, object] | None = None,
    rtl_checksum: str | None = None,
) -> dict[str, Any]:
    result = StageResultV2(
        stage=stage,  # type: ignore[arg-type]
        status="ERROR",
        attempt=attempt,
        rtl_checksum=rtl_checksum,  # type: ignore[arg-type]
        reason_code=code,  # type: ignore[arg-type]
    )
    update = _stage_update(
        services, result=result, detail={"message": message, "context": context or {}}
    )
    update["debug_next_action"] = "give_up"
    return update


def _attempt(
    services: WorkflowServicesV2, state: dict[str, Any], stage: str,
    body: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    attempt = int(state.get("attempt", 0))
    try:
        return body()
    except ChipDesignError as exc:
        return _error_update(
            services,
            stage=stage,
            attempt=attempt,
            code=exc.code,
            message=exc.message,
            context=dict(exc.context),
        )


# --------------------------------------------------------------------------- spec


def make_spec_node(services: WorkflowServicesV2) -> NodeFn:
    def spec(state: dict[str, Any]) -> dict[str, Any]:
        def body() -> dict[str, Any]:
            specification, ref = services.resolve_specification()
            result = StageResultV2(stage="spec", status="PASSED", attempt=0, artifacts=(ref,))
            update = _stage_update(
                services,
                result=result,
                detail={
                    "source": services.request.spec_source,
                    "digest": specification.digest(),
                    "llm": services.llm_label,
                },
            )
            update["specification"] = ref
            return update

        return _attempt(services, state, "spec", body)

    return checked_node("v2.spec", WorkflowStateV2, spec)


# --------------------------------------------------------------------------- design


def make_design_node(services: WorkflowServicesV2) -> NodeFn:
    """首轮生成 RTL；后续轮次消费 debug 产出的候选（不重新让模型自由发挥）。"""

    def design(state: dict[str, Any]) -> dict[str, Any]:
        attempt = int(state.get("attempt", 0))

        def body() -> dict[str, Any]:
            specification = state.get("specification")
            if specification is None:
                raise WorkflowStateError("design 之前缺少规格 Artifact")
            spec = services.read_specification(specification)
            pending = state.get("pending_candidate")
            if pending is None:
                candidate = services.designer.design(spec=spec, attempt=attempt)
                rtl = services.store_rtl(candidate.text)
                detail: dict[str, object] = {
                    "source": candidate.source,
                    "rationale": candidate.rationale,
                }
            else:
                rtl = pending
                detail = {"source": "debug_candidate", "attempt": attempt}
            services.check_interface(services.read_rtl(rtl), spec)
            _, manifest = services.capture_manifest(specification, rtl)
            result = StageResultV2(
                stage="design", status="PASSED", attempt=attempt,
                rtl_checksum=rtl.checksum, artifacts=(rtl,),
            )
            update = _stage_update(services, result=result, detail=detail)
            update.update(
                {
                    "rtl": rtl,
                    "dependency_manifest": manifest,
                    "pending_candidate": None,
                    "artifacts": [*update["artifacts"], manifest],
                }
            )
            return update

        return _attempt(services, state, "design", body)

    return checked_node("v2.design", WorkflowStateV2, design)


# --------------------------------------------------------------------------- lint


def make_lint_node(services: WorkflowServicesV2) -> NodeFn:
    def lint(state: dict[str, Any]) -> dict[str, Any]:
        attempt = int(state.get("attempt", 0))

        def body() -> dict[str, Any]:
            rtl = state.get("rtl")
            if rtl is None:
                raise WorkflowStateError("lint 之前缺少候选 RTL")
            manifest = state.get("dependency_manifest")
            if manifest is not None:
                services.verify_manifest(manifest)
            summary = services.linter.lint(
                run_id=services.run_id,
                store=services.store,
                design=services.design,
                rtl=services.materialize(rtl),
                timeout_s=services.options.timeout_s,
            )
            status = "PASSED" if summary.clean else "FAILED"
            result = StageResultV2(
                stage="lint", status=status, attempt=attempt, rtl_checksum=rtl.checksum,
                reason_code=None if summary.clean else "LINT_FAILED", artifacts=(summary.log,),
            )
            return _stage_update(
                services,
                result=result,
                detail={
                    "errors": summary.error_count,
                    "warnings": summary.warning_count,
                    "exit_code": summary.exit_code,
                },
            )

        return _attempt(services, state, "lint", body)

    return checked_node("v2.lint", WorkflowStateV2, lint)


# --------------------------------------------------------------------------- 仿真


def _simulation_node(services: WorkflowServicesV2, *, stage: str, visibility: str) -> NodeFn:
    def node(state: dict[str, Any]) -> dict[str, Any]:
        attempt = int(state.get("attempt", 0))
        rtl = state.get("rtl")
        if rtl is None:
            return _error_update(
                services, stage=stage, attempt=attempt,
                code="MISSING_RTL", message="仿真之前缺少候选 RTL",
            )
        try:
            manifest = state.get("dependency_manifest")
            if manifest is not None:
                services.verify_manifest(manifest)
            outcome = services.simulation.run(
                run_id=services.run_id,
                rtl_path=services.materialize(rtl),
                visibility=visibility,  # type: ignore[arg-type]
                attempt=attempt,
            )
        except ChipDesignError as exc:
            return _error_update(
                services, stage=stage, attempt=attempt, code=exc.code,
                message=exc.message, context=dict(exc.context), rtl_checksum=rtl.checksum,
            )
        result = StageResultV2(
            stage=stage,  # type: ignore[arg-type]
            status="PASSED" if outcome.passed else "FAILED",
            attempt=attempt,
            rtl_checksum=rtl.checksum,
            reason_code=None if outcome.passed else "SIMULATION_FAILED",
            artifacts=outcome.artifacts,
            simulation=outcome.evidence,
        )
        return _stage_update(
            services,
            result=result,
            detail={
                "tests": outcome.evidence.tests,
                "failures": outcome.evidence.failures,
                "skipped": outcome.evidence.skipped,
                "expected_tests": outcome.evidence.expected_tests,
                "exit_code": outcome.evidence.exit_code,
                "timed_out": outcome.evidence.timed_out,
                "failure_window": outcome.evidence.failure_window is not None,
                "waveform": outcome.evidence.waveform is not None,
            },
        )

    return checked_node(f"v2.{stage}", WorkflowStateV2, node)


def make_visible_node(services: WorkflowServicesV2) -> NodeFn:
    return _simulation_node(services, stage="visible", visibility="visible")


def make_hidden_node(services: WorkflowServicesV2) -> NodeFn:
    return _simulation_node(services, stage="hidden", visibility="hidden")


# --------------------------------------------------------------------------- EDA


def _simulation_ready(
    services: WorkflowServicesV2, state: dict[str, Any], rtl_checksum: str
) -> tuple[bool, str]:
    """EDA 只接受本轮公开与隐藏仿真均已通过、且绑定同一候选的结论。"""
    attempt = int(state.get("attempt", 0))
    for name in ("visible", "hidden"):
        record = services.latest(state.get("history", ()), name)
        if record is None or record.attempt != attempt:
            return False, f"{name} 在本轮没有阶段记录"
        result, _ = services.read_stage(record)
        if result.status != "PASSED":
            return False, f"{name} 状态为 {result.status}"
        if result.rtl_checksum != rtl_checksum:
            return False, f"{name} 绑定的 RTL 与当前候选不同"
        if result.simulation is None or not result.simulation.passed:
            return False, f"{name} 缺少通过的仿真计数"
    return True, ""


def _eda_blocked(stage: str, code: str, message: str) -> EdaOutcome:
    return EdaOutcome(
        stage=stage,  # type: ignore[arg-type]
        status="BLOCKED",
        reason_code=code,
        artifacts=(),
        evidence=None,
        detail={"message": message},
    )


def _eda_records(
    services: WorkflowServicesV2,
    stages: tuple[str, ...],
    *,
    attempt: int,
    rtl_checksum: str | None,
    code: str,
    message: str,
) -> dict[str, Any]:
    """一次性把启用阶段全部记为 BLOCKED；不执行任何工具。"""
    merged: dict[str, Any] = {"history": [], "artifacts": [], "current_stage": stages[0]}
    for stage in stages:
        result = StageResultV2(
            stage=stage,  # type: ignore[arg-type]
            status="BLOCKED",
            attempt=attempt,
            rtl_checksum=rtl_checksum,  # type: ignore[arg-type]
            reason_code=code,  # type: ignore[arg-type]
        )
        update = _stage_update(services, result=result, detail={"message": message})
        merged["history"] += update["history"]
        merged["artifacts"] += update["artifacts"]
        merged["current_stage"] = update["current_stage"]
    return merged


def _formal_tasks(outcome: EdaOutcome) -> tuple[str, ...]:
    if isinstance(outcome.evidence, FormalEvidenceV2):
        return tuple(task.task for task in outcome.evidence.tasks)
    return tuple(str(item) for item in outcome.detail.get("tasks") or ())


def make_eda_node(services: WorkflowServicesV2) -> NodeFn:
    """在仿真通过后执行显式启用的工具阶段；综合失败会阻断电路图与后端。"""

    def eda(state: dict[str, Any]) -> dict[str, Any]:
        enabled = set(state.get("eda_stages") or ())
        # 固定顺序：综合必须先于电路图与后端；未登记名字不进入分支链。
        stages = tuple(stage for stage in EDA_STAGES if stage in enabled)
        if not stages:
            return {}
        attempt = int(state.get("attempt", 0))
        rtl = state.get("rtl")
        if rtl is None:
            return _eda_records(
                services, stages, attempt=attempt, rtl_checksum=None,
                code="MISSING_RTL", message="EDA 之前缺少候选 RTL",
            )
        if services.eda is None:
            return _eda_records(
                services, stages, attempt=attempt, rtl_checksum=rtl.checksum,
                code="EDA_SERVICE_MISSING", message="本次运行没有装配工具证据服务",
            )
        try:
            manifest = state.get("dependency_manifest")
            if manifest is not None:
                services.verify_manifest(manifest)
            ready, reason = _simulation_ready(services, state, rtl.checksum)
        except ChipDesignError as exc:
            return _error_update(
                services, stage=stages[0], attempt=attempt, code=exc.code,
                message=exc.message, context=dict(exc.context), rtl_checksum=rtl.checksum,
            )
        if not ready:
            return _eda_records(
                services, stages, attempt=attempt, rtl_checksum=rtl.checksum,
                code="SIMULATION_NOT_PASSED", message=reason,
            )
        merged: dict[str, Any] = {"history": [], "artifacts": [], "current_stage": stages[0]}
        synthesis = None
        for stage in stages:
            if stage == "coverage":
                outcome = services.eda.coverage(rtl)
            elif stage == "formal":
                outcome = services.eda.formal(rtl)
            elif stage == "synth":
                outcome = services.eda.synth(rtl)
                synthesis = outcome.raw
            elif stage == "schematic":
                outcome = (
                    services.eda.schematic(synthesis)
                    if synthesis is not None and synthesis.status == "OK"
                    else _eda_blocked("schematic", "SYNTH_NOT_PASSED", "综合未成功，不渲染电路图")
                )
            elif stage == "backend":
                outcome = (
                    services.eda.backend(synthesis)
                    if synthesis is not None and synthesis.status == "OK"
                    else _eda_blocked("backend", "SYNTH_NOT_PASSED", "综合未成功，不启动后端")
                )
            else:  # pragma: no cover - 上面的元组已按 EDA_STAGES 过滤
                continue
            result = StageResultV2(
                stage=stage,  # type: ignore[arg-type]
                status=outcome.status,
                attempt=attempt,
                rtl_checksum=rtl.checksum,
                reason_code=outcome.reason_code,  # type: ignore[arg-type]
                artifacts=outcome.artifacts,
                eda=outcome.evidence,
                formal_tasks=_formal_tasks(outcome) if stage == "formal" else (),
            )
            update = _stage_update(services, result=result, detail=outcome.detail)
            merged["history"] += update["history"]
            merged["artifacts"] += update["artifacts"]
            merged["current_stage"] = update["current_stage"]
        return merged

    return checked_node("v2.eda", WorkflowStateV2, eda)


# --------------------------------------------------------------------------- debug


def _blocked_debug(
    services: WorkflowServicesV2,
    *,
    attempt: int,
    code: str,
    reason: str,
    status: str = "BLOCKED",
) -> dict[str, Any]:
    result = StageResultV2(
        stage="debug", status=status, attempt=attempt,  # type: ignore[arg-type]
        reason_code=code,  # type: ignore[arg-type]
    )
    update = _stage_update(services, result=result, detail={"reason": reason})
    update["debug_next_action"] = "give_up"
    return update


def make_debug_gate_node(services: WorkflowServicesV2) -> NodeFn:
    """判定这一轮失败是否值得调用模型（证据、归因、预算三关）。"""

    def gate(state: dict[str, Any]) -> dict[str, Any]:
        attempt = int(state.get("attempt", 0))
        history = state.get("history", ())
        visible = services.latest(history, "visible")
        if visible is None:
            return _blocked_debug(
                services, attempt=attempt, code="DEBUG_NO_VISIBLE_EVIDENCE",
                reason="没有可见测试台的阶段记录，不能进入修复",
            )
        result, _ = services.read_stage(visible)
        if result.status != "FAILED":
            return _blocked_debug(
                services, attempt=attempt, code="DEBUG_NOT_NEEDED",
                reason=f"可见阶段状态为 {result.status}，不进入修复",
            )
        if attempt >= services.options.max_debug_attempts:
            return _blocked_debug(
                services, attempt=attempt, code="DEBUG_BUDGET_EXHAUSTED",
                reason=f"已用满 {services.options.max_debug_attempts} 轮修复预算",
                status="FAILED",
            )
        evidence = result.simulation
        if evidence is None:
            return _blocked_debug(
                services, attempt=attempt, code="DEBUG_NO_SIMULATION_EVIDENCE",
                reason="可见阶段没有可用的 results.xml 证据，不改 RTL",
            )
        control = services.simulation.control(run_id=services.run_id)
        classification = classify_failure(
            failure_kind="simulation_mismatch", tests=evidence.tests, control=control
        )
        if classification.category != "RTL_LOGIC":
            return _blocked_debug(
                services, attempt=attempt, code=f"DEBUG_{classification.category}",
                reason=classification.reason,
            )
        rtl = state.get("rtl")
        if rtl is None:  # pragma: no cover - 可见仿真成功过才会到不了这里
            return _blocked_debug(
                services, attempt=attempt, code="DEBUG_NO_CANDIDATE",
                reason="缺少候选 RTL 引用",
            )
        try:
            failed_tests = parse_failed_testcases(services.store.path_of(evidence.results_xml))
        except ChipDesignError as exc:
            return _blocked_debug(
                services, attempt=attempt, code="DEBUG_NO_SIMULATION_EVIDENCE",
                reason=f"failed testcase 读取失败：{exc.message}",
            )
        log = next((ref for ref in result.artifacts if ref.kind is ArtifactKind.LOG), None)
        try:
            context = build_debug_context(
                profile=services.profile,
                store=services.store,
                evidence=evidence,
                visibility="visible",
                attempt=attempt,
                rtl_checksum=rtl.checksum,
                failed_tests=failed_tests,
                log=log,
                attribution=classification.reason,
            )
        except ChipDesignError as exc:
            return _blocked_debug(
                services, attempt=attempt, code=exc.code,
                reason=f"失败现场与仿真证据不一致：{exc.message}",
            )
        ref = services.store.put_json(
            run_id=services.run_id,
            name=f"{services.design}_v2_failure_context",
            payload=context.model_dump(mode="json"),
            kind=ArtifactKind.REPORT,
            filename="failure_context.json",
        )
        return {
            "debug_context": ref,
            "debug_next_action": "retry",
            "artifacts": [ref],
        }

    return checked_node("v2.debug_gate", WorkflowStateV2, gate)


def make_debug_patch_node(services: WorkflowServicesV2) -> NodeFn:
    """调用修复适配层；补丁被拒也算本轮结束（下一轮由路由决定是否继续）。"""

    def patch(state: dict[str, Any]) -> dict[str, Any]:
        attempt = int(state.get("attempt", 0))

        def body() -> dict[str, Any]:
            context_ref = state.get("debug_context")
            specification = state.get("specification")
            rtl = state.get("rtl")
            if context_ref is None or specification is None or rtl is None:
                raise WorkflowStateError("修复之前缺少失败现场、规格或候选 RTL")
            context = DebugContextV2.model_validate_json(services.store.read_bytes(context_ref))
            outcome = services.debugger.repair(
                spec=services.read_specification(specification),
                rtl_text=services.read_rtl(rtl),
                failure_report=render_debug_context(context),
                rtl_name=services.rtl_name,
                attempt=attempt,
            )
            if not outcome.accepted:
                code = outcome.rejection_code or "PATCH_REJECTED"
                result = StageResultV2(
                    stage="debug", status="FAILED", attempt=attempt, rtl_checksum=rtl.checksum,
                    reason_code=code,  # type: ignore[arg-type]
                )
                update = _stage_update(
                    services, result=result,
                    detail={"rationale": outcome.rationale, "feedback": outcome.feedback},
                )
                update["debug_next_action"] = "give_up"
                return update
            candidate = services.store_rtl(outcome.candidate_text or "")
            result = StageResultV2(
                stage="debug", status="PASSED", attempt=attempt,
                rtl_checksum=candidate.checksum, reason_code="PATCH_ACCEPTED",
                artifacts=(candidate,),
            )
            update = _stage_update(
                services, result=result, detail={"rationale": outcome.rationale}
            )
            update.update(
                {
                    "pending_candidate": candidate,
                    "debug_next_action": "retry",
                    "attempt": attempt + 1,
                }
            )
            return update

        return _attempt(services, state, "debug", body)

    return checked_node("v2.debug_patch", WorkflowStateV2, patch)


# --------------------------------------------------------------------------- finalize


def _decide_status(
    services: WorkflowServicesV2,
    results: tuple[StageResultV2, ...],
    rtl_checksum: str | None,
) -> RunStatusV2:
    if rtl_checksum is None:
        return "FAILED"
    latest: dict[str, StageResultV2] = {}
    for result in results:
        current = latest.get(result.stage)
        if current is None or result.attempt > current.attempt:
            latest[result.stage] = result
    required = services.options.required_stages()
    for name in required:
        result = latest.get(name)
        if result is None or result.status != "PASSED":
            return "FAILED"
        if name != "spec" and result.rtl_checksum != rtl_checksum:
            return "FAILED"
    for name in ("visible", "hidden"):
        simulation = latest[name].simulation
        if simulation is None or not simulation.passed:
            return "FAILED"
    return "PASSED"


def make_finalize_node(services: WorkflowServicesV2) -> NodeFn:
    def finalize(state: dict[str, Any]) -> dict[str, Any]:
        results = services.all_stage_results(state.get("history", ()))
        rtl = state.get("rtl")
        status = _decide_status(services, results, None if rtl is None else rtl.checksum)
        report = WorkflowReportV2(
            run_id=services.run_id,
            design=services.profile.design,
            status=status,
            options=services.options,
            request=state["request"],
            specification=state.get("specification"),
            rtl=rtl,
            dependency_manifest=state.get("dependency_manifest"),
            stages=results,
        )
        ref = services.store.put_json(
            run_id=services.run_id,
            name=f"{services.design}_v2_report",
            payload=report.model_dump(mode="json"),
            kind=ArtifactKind.REPORT,
            filename="workflow_report.json",
        )
        return {"report": ref, "status": report.status, "artifacts": [ref]}

    return checked_node("v2.finalize", WorkflowStateV2, finalize)
