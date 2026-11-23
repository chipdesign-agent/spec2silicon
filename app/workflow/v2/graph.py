"""v2 主图：spec → design → verify → (debug → design)* → eda（按需）→ finalize。

与旧 ``app.graph.main`` 的关系：旧图与 E1.7 契约保持不动，本图是独立入口；
两者共用同一套底层适配器（ArtifactStore / CocotbRunner / VerilatorAdapter），
但阶段契约、报告模型、路由与录制命名空间都是 v2 自己的。
"""
from __future__ import annotations

import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agent.patches import ContractSettings
from app.errors import InvalidRequestError, WorkflowStateError
from app.models.artifacts import RUN_ID_PATTERN, ArtifactRef
from app.models.enums import ArtifactKind
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2 import routing
from app.workflow.v2.dependencies import EnvironmentIdentity
from app.workflow.v2.nodes import make_eda_node, make_finalize_node, make_spec_node
from app.workflow.v2.schemas import (
    EDA_STAGES,
    RunStatusV2,
    WorkflowReportV2,
    WorkflowRequestV2,
)
from app.workflow.v2.services import WorkflowServicesV2, build_services
from app.workflow.v2.state import WorkflowStateV2
from app.workflow.v2.subgraphs import (
    build_debug_subgraph,
    build_design_subgraph,
    build_verification_subgraph,
)


def new_run_id() -> str:
    """``v2-<UTC 时间>-<8 位随机>``：满足 ArtifactRef.run_id 的字符集约束。"""
    return f"v2-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"


def initial_state_v2(services: WorkflowServicesV2) -> WorkflowStateV2:
    """请求与注册表先落成 Artifact，State 里只留引用。

    续跑时把 ``prepare_resume`` 已复制进本次 run 的规格 / RTL / 依赖清单直接
    注入 State：入口之前的阶段不会重跑，节点必须能看到这些证据引用。
    """
    request_ref = services.store.put_json(
        run_id=services.run_id,
        name=f"{services.design}_v2_request",
        payload=services.request.model_dump(mode="json"),
        kind=ArtifactKind.REPORT,
        filename="request.json",
    )
    profile_ref = services.store.put_json(
        run_id=services.run_id,
        name=f"{services.design}_v2_profile",
        payload=services.profile.model_dump(mode="json"),
        kind=ArtifactKind.REPORT,
        filename="profile.json",
    )
    plan = services.resume_plan
    seeded: list[ArtifactRef] = [request_ref, profile_ref]
    if plan is not None:
        seeded.append(plan.specification)
        if plan.rtl is not None:
            seeded.append(plan.rtl)
        if plan.dependency_manifest is not None:
            seeded.append(plan.dependency_manifest)
    state: WorkflowStateV2 = WorkflowStateV2(
        schema_version=2,
        run_id=services.run_id,
        design=services.profile.design,
        status="RUNNING",
        current_stage="spec" if plan is None else plan.stage,
        attempt=0,
        request=request_ref,
        profile=profile_ref,
        eda_stages=(
            plan.eda_stages
            if plan is not None and plan.eda_stages is not None
            else services.options.enabled_eda_stages()
        ),
        artifacts=seeded,
        history=[],
    )
    if plan is not None:
        state["specification"] = plan.specification
        if plan.rtl is not None:
            state["rtl"] = plan.rtl
        if plan.dependency_manifest is not None:
            state["dependency_manifest"] = plan.dependency_manifest
    return state


def build_v2_graph(services: WorkflowServicesV2) -> Any:
    """编译主图；三块子图各自独立编译后作为节点挂上。"""
    graph = StateGraph(WorkflowStateV2)
    graph.add_node("spec", make_spec_node(services))
    graph.add_node("design", build_design_subgraph(services))
    graph.add_node("verify", build_verification_subgraph(services))
    graph.add_node("eda", make_eda_node(services))
    graph.add_node("debug", build_debug_subgraph(services))
    graph.add_node("finalize", make_finalize_node(services))

    # 续跑从入口阶段直接起跑：入口之前的证据已在装配期复制并校验。
    entry = "spec" if services.resume_plan is None else services.resume_plan.stage
    graph.add_edge(START, entry)
    graph.add_conditional_edges(
        "spec", routing.route_after_spec, {"design": "design", "finalize": "finalize"}
    )
    graph.add_conditional_edges(
        "design",
        routing.route_after_design_subgraph,
        {"verify": "verify", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "verify",
        routing.route_after_verification,
        {"debug": "debug", "eda": "eda", "finalize": "finalize"},
    )
    graph.add_edge("eda", "finalize")
    graph.add_conditional_edges(
        "debug", routing.route_after_debug, {"design": "design", "finalize": "finalize"}
    )
    graph.add_edge("finalize", END)
    return graph.compile()


@dataclass(frozen=True)
class WorkflowResultV2:
    """一次 v2 运行的返回值：报告 + 已校验的 State 快照。"""

    run_id: str
    status: RunStatusV2
    report: WorkflowReportV2
    report_ref: ArtifactRef
    state: Mapping[str, Any]


def run_workflow_v2(
    request: WorkflowRequestV2,
    *,
    run_id: str | None = None,
    env: Mapping[str, str] | None = None,
    root: Path | None = None,
    store: ArtifactStore | None = None,
    executor: ProcessExecutor | None = None,
    record_dir: Path | str | None = None,
    opener: object | None = None,
    contract: ContractSettings | None = None,
    environment: EnvironmentIdentity | None = None,
    services: WorkflowServicesV2 | None = None,
) -> WorkflowResultV2:
    """运行 v2 工作流。

    ``run_id`` 缺省时现场生成；API / CLI 传入自己的运行记录号，保证状态库、
    Artifact 目录与返回结果使用同一个 ID（不再二次派生）。
    ``services`` 仅供测试注入；正常入口一律现场装配。
    """
    if run_id is not None and not RUN_ID_PATTERN.match(run_id):
        raise InvalidRequestError(
            "run_id 非法：只允许字母、数字、点、下划线、连字符", run_id=run_id
        )
    if services is None:
        resolved_root = (root or repository_root()).resolve()
        services = build_services(
            request,
            run_id=run_id or new_run_id(),
            env=env if env is not None else dict(os.environ),
            root=resolved_root,
            store=store,
            executor=executor,
            record_dir=record_dir,
            opener=opener,
            contract=contract,
            environment=environment,
        )
    elif services.request.design != request.design or services.profile.design != request.design:
        raise InvalidRequestError("注入的服务与请求设计不一致")

    final = build_v2_graph(services).invoke(
        initial_state_v2(services),
        config={"recursion_limit": 6 * (services.options.max_debug_attempts + 1) + 20},
    )
    report_ref = final.get("report")
    if report_ref is None:
        raise WorkflowStateError("工作流结束但没有产出报告 Artifact")
    report = WorkflowReportV2.model_validate_json(services.store.read_bytes(report_ref))
    return WorkflowResultV2(
        run_id=services.run_id,
        status=report.status,
        report=report,
        report_ref=report_ref,
        state=final,
    )
