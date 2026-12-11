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

from pydantic import ValidationError

from app.agent.failure_classifier import classify_failure
from app.errors import ChipDesignError, WorkflowStateError
from app.graph.contract import checked_node
from app.models.enums import ArtifactKind
from app.tools.eda.results_xml import parse_failed_testcases
from app.workflow.v2.context import (
    DebugContextV2,
    build_debug_context,
    failing_suites,
    render_debug_context,
)
from app.workflow.v2.eda import EdaOutcome
from app.workflow.v2.schemas import (
    EDA_STAGES,
    FormalEvidenceV2,
    GeneratedRTLInput,
    RunStatusV2,
    StageResultV2,
    WorkflowReportV2,
    resumed_required_stages,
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
            if pending is not None:
                rtl = pending
                detail: dict[str, object] = {
                    "source": "debug_candidate",
                    "attempt": attempt,
                }
            elif state.get("rtl") is not None:
                # 续跑：prepare_resume 已把 base 的 RTL 复制进本次 run，直接复用。
                rtl = state["rtl"]
                detail = {"source": "resume_rtl", "attempt": attempt}
            elif not isinstance(services.request.rtl, GeneratedRTLInput):
                # 请求自带 RTL（inline / registered）：直接采用，
                # 不能因为没配模型就当成“无法生成”。
                rtl = services.request.rtl.artifact
                detail = {"source": "request_rtl", "attempt": attempt}
            else:
                candidate = services.designer.design(spec=spec, attempt=attempt)
                rtl = (services.store_bundle_input(candidate.bundle) if candidate.bundle is not None
                       else services.store_rtl(candidate.text))
                detail = {
                    "source": candidate.source,
                    "rationale": candidate.rationale,
                }
            services.check_candidate(rtl, spec)
            bundle = services.bundle_for(rtl)
            _, manifest = services.capture_manifest(specification, rtl)
            result = StageResultV2(
                stage="design", status="PASSED", attempt=attempt,
                rtl_checksum=rtl.checksum, artifacts=services.candidate_artifacts(rtl),
                bundle_digest=bundle.digest if bundle is not None else None,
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
            bundle = services.bundle_for(rtl)
            summary = services.lint_candidate(rtl)
            status = "PASSED" if summary.clean else "FAILED"
            result = StageResultV2(
                stage="lint", status=status, attempt=attempt, rtl_checksum=rtl.checksum,
                bundle_digest=bundle.digest if bundle is not None else None,
                reason_code=None if summary.clean else "LINT_FAILED", artifacts=(summary.log,),
                source_locations=summary.source_locations,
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
            bundle = services.bundle_for(rtl)
            outcome = services.simulate_candidate(
                rtl, visibility=visibility, attempt=attempt, manifest_ref=manifest,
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
            bundle_digest=bundle.digest if bundle is not None else None,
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
                "cycle_trace": outcome.evidence.cycle_trace is not None,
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
        bundle = services.bundle_for(state["rtl"])
        if bundle is not None and result.bundle_digest != bundle.digest:
            return False, f"{name} 缺少匹配的完整工程身份"
        if result.simulation is None or not result.simulation.passed:
            return False, f"{name} 缺少通过的仿真计数"
        manifest_ref = state.get("dependency_manifest")
        if manifest_ref is None:
            return False, "缺少候选依赖清单"
        services.validate_simulation_stage(result, visibility=name,
                                           manifest=services.verify_manifest(manifest_ref))
    return True, ""


def _eda_resume_simulation(
    services: WorkflowServicesV2, rtl_checksum: str
) -> tuple[bool, str]:
    """EDA入口重新判读base原生XML、执行配置及完整身份；继承不冒充本轮执行。"""
    plan = services.resume_plan
    if plan is None or plan.stage != "eda":
        return False, "本轮没有可见 / 隐藏仿真记录"
    try:
        report = WorkflowReportV2.model_validate_json(
            services.store.read_bytes(plan.base_report)
        )
    except ValidationError:
        return False, "base run 报告无法解析，不能作为 eda 入口证据"
    if report.rtl is None or report.rtl.checksum != rtl_checksum:
        return False, "base候选entry与本轮不同"
    if plan.rtl_bundle is not None and (
        report.rtl_bundle is None or plan.rtl_bundle.digest != report.rtl_bundle.digest
    ):
        return False, "base完整工程与本轮不同"
    services.validate_resume_simulations(report)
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
            plan = services.resume_plan
            if (
                not ready
                and plan is not None
                and plan.stage == "eda"
                and not state.get("history")
            ):
                # eda 入口续跑：入口之前两段属于 base run，本轮 history 为空。
                ready, reason = _eda_resume_simulation(services, rtl.checksum)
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
        bundle = services.bundle_for(rtl)
        for stage in stages:
            if stage == "coverage":
                outcome = services.eda.coverage(rtl)
            elif stage == "mutation":
                outcome = services.eda.mutation(rtl)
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
                bundle_digest=bundle.digest if bundle is not None else None,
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
        try:
            manifest_ref = state.get("dependency_manifest")
            if manifest_ref is None:
                raise WorkflowStateError("Debug缺少候选验证依赖清单")
            services.validate_simulation_stage(result, visibility="visible",
                manifest=services.verify_manifest(manifest_ref), require_passed=False)
            # 多 suite：收集**全部**失败且未超时的 suite（主 suite 与附加 suite 一视同仁），
            # 不再只取第一个；首个仍作为归因与明细解析的锚点，其余由上下文各自独立成段。
            failing = failing_suites(evidence)
            if not failing:
                raise WorkflowStateError("未找到原生公开testcase failure，不执行修复")
            primary = failing[0]
            control = services.golden_control(manifest_ref)
        except ChipDesignError as exc:
            return _blocked_debug(services, attempt=attempt, code="DEBUG_NO_SIMULATION_EVIDENCE",
                                  reason=f"公开证据或Golden控制不可用：{exc.message}")
        classification = classify_failure(
            failure_kind="simulation_mismatch", tests=primary.tests, control=control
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
            failed_tests = parse_failed_testcases(services.store.path_of(primary.results_xml))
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
                # 传完整证据（含 additional_suites），由上下文按 suite 各自独立展开。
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
            bundle = services.bundle_for(rtl)
            if context.rtl_checksum != rtl.checksum or context.bundle_digest != (
                None if bundle is None else bundle.digest
            ):
                raise WorkflowStateError("失败现场不属于当前完整候选")
            spec = services.read_specification(specification)
            if bundle is not None:
                from app.tools.eda.rtl_bundle import read_bundle
                outcome = services.debugger.repair_bundle(spec=spec, bundle=bundle,
                    texts=read_bundle(services.store, bundle), failure_report=render_debug_context(context),
                    attempt=attempt)
            else:
                outcome = services.debugger.repair(spec=spec, rtl_text=services.read_rtl(rtl),
                    failure_report=render_debug_context(context), rtl_name=services.rtl_name, attempt=attempt)
            if not outcome.accepted:
                code = outcome.rejection_code or "PATCH_REJECTED"
                result = StageResultV2(
                    stage="debug", status="FAILED", attempt=attempt, rtl_checksum=rtl.checksum,
                    reason_code=code,  # type: ignore[arg-type]
                )
                update = _stage_update(
                    services, result=result,
                    detail={"rationale": outcome.rationale, "feedback": outcome.feedback,
                            "audit": outcome.audit,
                            "before": [ref.model_dump(mode="json") for ref in services.candidate_artifacts(rtl)]},
                )
                update["debug_next_action"] = "give_up"
                return update
            candidate = (services.store_bundle_input(outcome.candidate_bundle) if outcome.candidate_bundle is not None
                         else services.store_rtl(outcome.candidate_text or ""))
            candidate_bundle = services.bundle_for(candidate)
            result = StageResultV2(
                stage="debug", status="PASSED", attempt=attempt,
                rtl_checksum=candidate.checksum, reason_code="PATCH_ACCEPTED",
                bundle_digest=None if candidate_bundle is None else candidate_bundle.digest,
                artifacts=services.candidate_artifacts(candidate),
            )
            update = _stage_update(
                services, result=result, detail={"rationale": outcome.rationale, "audit": outcome.audit,
                    "before": [ref.model_dump(mode="json") for ref in services.candidate_artifacts(rtl)],
                    "after": [ref.model_dump(mode="json") for ref in services.candidate_artifacts(candidate)]}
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
    bundle_digest: str | None = None,
) -> RunStatusV2:
    if rtl_checksum is None:
        return "FAILED"
    latest: dict[str, StageResultV2] = {}
    for result in results:
        current = latest.get(result.stage)
        if current is None or result.attempt > current.attempt:
            latest[result.stage] = result
    required = (
        services.options.required_stages()
        if services.resume_plan is None
        else resumed_required_stages(
            services.options,
            services.resume_plan.stage,
            services.resume_plan.eda_stages,
        )
    )
    for name in required:
        result = latest.get(name)
        if result is None or result.status != "PASSED":
            return "FAILED"
        if name != "spec" and result.rtl_checksum != rtl_checksum:
            return "FAILED"
        if name != "spec" and bundle_digest is not None and result.bundle_digest != bundle_digest:
            return "FAILED"
    for name in ("visible", "hidden"):
        if name not in required:
            continue
        simulation = latest[name].simulation
        if simulation is None or not simulation.passed:
            return "FAILED"
    return "PASSED"


def make_finalize_node(services: WorkflowServicesV2) -> NodeFn:
    def finalize(state: dict[str, Any]) -> dict[str, Any]:
        results = services.all_stage_results(state.get("history", ()))
        rtl = state.get("rtl")
        plan = services.resume_plan
        bundle = services.bundle_for(rtl) if rtl is not None else None
        status = _decide_status(
            services, results, None if rtl is None else rtl.checksum,
            None if bundle is None else bundle.digest,
        )
        from app.verification.packages.scenes import SceneManifest
        scene_ref = services.store.latest(services.run_id, f"{services.design}_v2_scene_manifest")
        if scene_ref is None and plan is not None:
            base = WorkflowReportV2.model_validate_json(services.store.read_bytes(plan.base_report))
            scene_ref = base.scene_manifest
        matrix = None if scene_ref is None else SceneManifest.model_validate_json(services.store.read_bytes(scene_ref))
        if scene_ref is not None and state.get("dependency_manifest") is not None:
            dependency = services.read_manifest(state["dependency_manifest"])
            expected_scene = next((item for item in dependency.files if item.role == "scene_manifest"), None)
            if expected_scene is None or expected_scene.checksum != scene_ref.checksum:
                status = "FAILED"
                matrix = None
                scene_ref = None
        report = WorkflowReportV2(
            run_id=services.run_id,
            design=services.profile.design,
            verification_package=services.profile.verification_package,
            parameters=services.profile.parameter_values,
            rtl_bundle=bundle,
            scene_matrix=matrix, scene_manifest=scene_ref,
            status=status,
            options=services.options,
            request=state["request"],
            specification=state.get("specification"),
            rtl=rtl,
            dependency_manifest=state.get("dependency_manifest"),
            stages=results,
            # 续跑但本次连候选 RTL 都没产出时，没有可对比的摘要：
            # 不登记溯源，让报告如实停在 FAILED。
            resumed_from=(
                None if plan is None or rtl is None else plan.resumed_from(rtl, bundle)
            ),
        )
        ref = services.store.put_json(
            run_id=services.run_id,
            name=f"{services.design}_v2_report",
            payload=report.model_dump(mode="json"),
            kind=ArtifactKind.REPORT,
            filename="workflow_report.json",
        )
        return {"report": ref, "status": report.status,
                "artifacts": [ref, *([scene_ref] if scene_ref is not None else [])]}

    return checked_node("v2.finalize", WorkflowStateV2, finalize)
