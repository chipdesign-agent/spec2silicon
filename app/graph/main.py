"""主图与三个子图的组装（Phase 3 / 3.5）。

结构（AGENTS.md 架构约束）::

    Main Graph:  spec → clarify → design ⇄ debug ⇄ verify → finalize → END
    design 子图:  emit → lint
    verify 子图:  prepare → lint → simulate
    debug  子图:  collect → propose

``clarify`` 在 ``deps.clarify`` 为假时是直通节点；为真时用 ``interrupt()`` 暂停等人工确认，
要求编译图时带 checkpointer，并通过 ``run_workflow(..., resume=...)`` 恢复。

约定：
* 节点只返回要更新的字段；追加型集合一律按业务键去重
  （子图作为节点会把整个子图 State 回传给父图，这一点不处理就会重复追加）。
* 所有节点都经 :func:`app.graph.contract.checked_node` 包装，返回键必须落在声明的
  State 里——LangGraph 对未声明字段是静默丢弃的，必须自己拦住（Phase 3.5 A）。
* 所有 EDA 调用都在注入的 ``WorkflowDeps`` 里完成，本模块只负责连边。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.errors import ConfigurationError, WorkflowStateError
from app.graph.contract import build_nodes
from app.graph.deps import WorkflowDeps
from app.graph.routing import (
    route_after_clarify,
    route_after_debug,
    route_after_design,
    route_after_spec,
    route_after_verification,
    route_design_internal,
    route_verification_after_lint,
    route_verification_internal,
)
from app.models.enums import IsolationMode, LLMMode, Phase, RunStatus
from app.models.report import RunReport
from app.observability.logging import get_logger
from app.state.main import MainState, initial_state, new_run_id
from app.state.subgraphs import DebugState, RTLDesignState, VerificationState

logger = get_logger("graph.main")

#: 子图内部步骤也计入超步，给足余量（正常一轮 < 15 超步）
DEFAULT_RECURSION_LIMIT = 100

#: ``resume=None`` 是合法 resume 值，因此用哨兵表示"没有 resume"
NO_RESUME: Any = object()


def build_design_subgraph(deps: WorkflowDeps) -> Any:
    """RTL Design 子图：产出 RTL → Verilator lint。"""
    nodes = build_nodes(deps, graph="design")
    graph = StateGraph(RTLDesignState)
    graph.add_node("emit", nodes["design.emit"])
    graph.add_node("lint", nodes["design.lint"])
    graph.add_edge(START, "emit")
    graph.add_conditional_edges(
        "emit", route_design_internal, {"lint": "lint", "__end__": END}
    )
    graph.add_edge("lint", END)
    return graph.compile()


def build_verification_subgraph(deps: WorkflowDeps) -> Any:
    """Verification 子图：登记测试（含红线 4 checksum）→ 重新 lint → 真实仿真。

    这里再 lint 一次是故意的：Debug retry 会换成新版本 RTL，
    设计阶段的 lint 只对应旧版本，不能当新版本证据（红线 1）。
    """
    nodes = build_nodes(deps, graph="verify")
    graph = StateGraph(VerificationState)
    graph.add_node("prepare", nodes["verify.prepare"])
    graph.add_node("lint", nodes["verify.lint"])
    graph.add_node("simulate", nodes["verify.simulate"])
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges(
        "prepare", route_verification_internal, {"lint": "lint", "__end__": END}
    )
    graph.add_conditional_edges(
        "lint",
        route_verification_after_lint,
        {"simulate": "simulate", "__end__": END},
    )
    graph.add_edge("simulate", END)
    return graph.compile()


def build_debug_subgraph(deps: WorkflowDeps) -> Any:
    """Debug 子图：收集失败现场 → 询问策略（Phase 3 只记录，不自动改 RTL）。"""
    nodes = build_nodes(deps, graph="debug")
    graph = StateGraph(DebugState)
    graph.add_node("collect", nodes["debug.collect"])
    graph.add_node("propose", nodes["debug.propose"])
    graph.add_edge(START, "collect")
    graph.add_edge("collect", "propose")
    graph.add_edge("propose", END)
    return graph.compile()


def build_main_graph(deps: WorkflowDeps, *, checkpointer: Any | None = None) -> Any:
    """组装主图（三个子图作为节点，schema 为主图 State 的子集）。"""
    nodes = build_nodes(deps, graph="main")
    graph = StateGraph(MainState)
    graph.add_node("spec", nodes["spec"])
    graph.add_node("clarify", nodes["clarify"])
    graph.add_node("design", build_design_subgraph(deps))
    graph.add_node("verify", build_verification_subgraph(deps))
    graph.add_node("debug", build_debug_subgraph(deps))
    graph.add_node("finalize", nodes["finalize"])

    graph.add_edge(START, "spec")
    graph.add_conditional_edges(
        "spec", route_after_spec, {"design": "clarify", "__end__": END}
    )
    graph.add_conditional_edges(
        "clarify", route_after_clarify, {"design": "design", "__end__": END}
    )
    graph.add_conditional_edges(
        "design",
        route_after_design,
        {"verification": "verify", "debug": "debug", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "verify",
        route_after_verification,
        {"finalize": "finalize", "debug": "debug"},
    )
    graph.add_conditional_edges(
        "debug", route_after_debug, {"verification": "verify", "finalize": "finalize"}
    )
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)


@dataclass(frozen=True)
class PendingInterrupt:
    """一次暂停：工作流在等人工输入（澄清中断）。"""

    node: str
    question: str
    value: dict[str, Any]

    @classmethod
    def from_raw(cls, node: str, value: Any) -> PendingInterrupt:
        payload: dict[str, Any] = dict(value) if isinstance(value, dict) else {"value": value}
        return cls(node=node, question=str(payload.get("question", "")), value=payload)


@dataclass(frozen=True)
class WorkflowResult:
    """一次工作流运行的结果（报告从 Artifact 回读，含 checksum 校验）。"""

    run_id: str
    status: RunStatus
    state: MainState
    report: RunReport | None = None
    interrupt: PendingInterrupt | None = None

    @property
    def passed(self) -> bool:
        return self.status is RunStatus.PASSED

    @property
    def paused(self) -> bool:
        """是否暂停在中断点（等人工输入，既不是通过也不是失败）。"""
        return self.interrupt is not None

    def summary_line(self) -> str:
        if self.interrupt is not None:
            return f"{self.run_id} PAUSED（等待 {self.interrupt.node}：{self.interrupt.question}）"
        if self.report is None:
            return f"{self.run_id} {self.status.value}（无 RunReport：规格阶段即中止）"
        return f"{self.run_id} {self.status.value} {self.report.counts}"


def _pending_node(graph: Any, config: dict[str, Any]) -> str:
    """从 checkpoint 读当前停在哪一个节点（没有则返回 "?"）。"""
    try:
        tasks = graph.get_state(config).tasks
    except Exception:  # pragma: no cover - 仅影响审计标签
        return "?"
    return tasks[0].name if tasks else "?"


def run_workflow(
    deps: WorkflowDeps,
    requirement: str | None = None,
    *,
    run_id: str | None = None,
    max_retries: int | None = None,
    isolation: IsolationMode = IsolationMode.NONE,
    llm_mode: LLMMode = LLMMode.REPLAY,
    checkpointer: Any | None = None,
    resume: Any = NO_RESUME,
    continue_run: bool = False,
) -> WorkflowResult:
    """跑一次完整工作流，返回最终 State 与（若已收口）RunReport。

    三种启动方式（均以 ``run_id`` 作为 checkpoint 的 ``thread_id``）：

    * 首次运行（默认）：用 ``initial_state`` 从头跑；
    * ``resume=<值>``：向中断的 ``clarify`` 节点提交人工答案后继续；
    * ``continue_run=True``：上次因异常中止时从最后一个成功 superstep 继续。

    后两种必须同时提供 ``checkpointer`` 与 ``run_id``，否则抛 ``ConfigurationError``。
    """
    resuming = resume is not NO_RESUME
    if resuming and resume is None:
        raise ConfigurationError("resume 不能为 None（用 continue_run=True 表示无输入恢复）")
    if (resuming or continue_run) and checkpointer is None:
        raise ConfigurationError("resume/continue 需要 checkpointer（否则没有可恢复的 checkpoint）")
    if (resuming or continue_run) and not run_id:
        raise ConfigurationError("resume/continue 必须显式指定 run_id（thread_id 即 run_id）")
    if deps.clarify and checkpointer is None:
        raise ConfigurationError("deps.clarify=True 需要 checkpointer：中断点必须可持久化")

    effective_run_id = run_id or new_run_id()
    graph = build_main_graph(deps, checkpointer=checkpointer)
    config: dict[str, Any] = {"recursion_limit": DEFAULT_RECURSION_LIMIT}
    if checkpointer is not None:
        config["configurable"] = {"thread_id": effective_run_id}

    if continue_run:
        raw: dict[str, Any] = graph.invoke(None, config)
    elif resuming:
        raw = graph.invoke(Command(resume=resume), config)
    else:
        if not requirement or not requirement.strip():
            raise ConfigurationError("首次运行必须提供 requirement")
        if deps.store.manifest(effective_run_id):
            # 红线 6：不覆盖历史；同名 Artifact 只会新增版本，这里明确告知
            logger.warning(
                "run_id 复用：历史产物保留，本次写入将新增版本",
                extra={"run_id": effective_run_id},
            )
        raw = graph.invoke(
            initial_state(
                requirement,
                run_id=effective_run_id,
                phase=Phase.PHASE_4,
                isolation=isolation,
                llm_mode=llm_mode,
                max_retries=max_retries if max_retries is not None else deps.max_retries,
            ),
            config,
        )

    interrupts = raw.get("__interrupt__") or []
    final: dict[str, Any] = {key: value for key, value in raw.items() if key != "__interrupt__"}
    pending: PendingInterrupt | None = None
    if interrupts:
        first = interrupts[0]
        pending = PendingInterrupt.from_raw(
            _pending_node(graph, config), getattr(first, "value", first)
        )

    report: RunReport | None = None
    report_ref = final.get("report")
    if report_ref is not None:
        payload = json.loads(deps.store.read_text(report_ref))
        report = RunReport.model_validate(payload)
        if report.status is not final.get("status"):
            raise WorkflowStateError(
                "RunReport 状态与最终 State 不一致",
                report=report.status.value,
                state=str(final.get("status")),
            )

    status = final.get("status", RunStatus.FAILED)
    return WorkflowResult(
        run_id=final.get("run_id", effective_run_id),
        status=status,
        state=final,
        report=report,
        interrupt=pending,
    )