"""Task 工作流的领域服务：校验、发布、编辑历史与 Task binding。

控制器只做鉴权与序列化，图语义一律在这里落定：

* ``validate`` 把**结构错误**与**环境不可用**分成两组返回（方案 §5.3）：
  执行链没接通不是用户的图画错了，不能当成校验失败；
* ``publish`` 只接受当前草稿 head，服务端重新编译，绝不信任客户端传来的 DAG；
* ``readiness`` 由装配根注入，服务自己不探测工具，避免把缓存 healthy 当成能力存在。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from app.errors import InvalidRequestError, ResourceNotFoundError
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanBindingRecord, PlanInputPin
from app.verification.workflow_models import (
    COMPILER_VERSION,
    NODE_SPECS,
    VERDICT_KINDS,
    Diagnostic,
    TaskBindingRecord,
    WorkflowDraftRecord,
    WorkflowGraph,
    WorkflowNodeKind,
    WorkflowVersionRecord,
    capability_catalogue,
)
from app.verification.workflow_store import VerificationWorkflowStore

#: 统一执行链路已接通并可产出真实证据的节点；其余节点可发布但运行报 NOT_READY。
EXECUTABLE_KINDS = frozenset({
    WorkflowNodeKind.LINT, WorkflowNodeKind.SIMULATION, WorkflowNodeKind.FORMAL,
    WorkflowNodeKind.SYNTHESIS, WorkflowNodeKind.NETLIST,
})
ReadinessProbe = Callable[[], Iterable[str]]


def _readiness(kind: str, executable: frozenset[WorkflowNodeKind] | None) -> str:
    """节点就绪三态；``None`` 表示没探到结果，只能报 ``unknown``。"""

    if executable is None:
        return "unknown"
    return "ready" if kind in executable else "not_ready"


@dataclass(frozen=True)
class WorkflowValidationReport:
    """结构判定与环境判定的分栏结果；``valid`` 只由结构错误决定。"""

    valid: bool
    errors: tuple[Diagnostic, ...]
    warnings: tuple[Diagnostic, ...]
    blocked: tuple[dict[str, str], ...]
    node_count: int
    edge_count: int
    dag_checksum: str | None = None
    batches: tuple[tuple[str, ...], ...] = ()

    def payload(self) -> dict[str, object]:
        return {
            "valid": self.valid,
            "errors": [item.payload() for item in self.errors],
            "warnings": [item.payload() for item in self.warnings],
            "blocked": list(self.blocked),
            "node_count": self.node_count,
            "edge_count": self.edge_count,
            "dag_checksum": self.dag_checksum,
            "batches": [list(batch) for batch in self.batches],
            "compiler_version": COMPILER_VERSION,
        }


class VerificationWorkflowService:
    def __init__(
        self,
        store: VerificationWorkflowStore,
        *,
        readiness: ReadinessProbe | None = None,
    ) -> None:
        self._store = store
        self._readiness = readiness

    # ---------------------------------------------------------------- 读取

    def get_draft(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> WorkflowDraftRecord | None:
        return self._store.get_draft(scope=scope, design_id=design_id, task_id=task_id)

    def require_draft(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> WorkflowDraftRecord:
        draft = self.get_draft(scope=scope, design_id=design_id, task_id=task_id)
        if draft is None:
            raise ResourceNotFoundError("该 Task 还没有工作流草稿", task_id=task_id)
        return draft

    def history(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        limit: int = 50,
        before_version: int | None = None,
    ) -> tuple[WorkflowDraftRecord, ...]:
        self._require_task(scope=scope, design_id=design_id, task_id=task_id)
        return self._store.list_draft_versions(
            scope=scope, design_id=design_id, task_id=task_id,
            limit=limit, before_version=before_version,
        )

    def get_version(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        workflow_version_id: str | None = None,
        version: int | None = None,
    ) -> WorkflowVersionRecord:
        self._require_task(scope=scope, design_id=design_id, task_id=task_id)
        record = self._store.get_version(
            scope=scope, design_id=design_id, task_id=task_id,
            workflow_version_id=workflow_version_id, version=version,
        )
        if record is None:
            raise ResourceNotFoundError("工作流版本不存在")
        return record

    def list_versions(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        limit: int = 50,
        before_version: int | None = None,
    ) -> tuple[WorkflowVersionRecord, ...]:
        self._require_task(scope=scope, design_id=design_id, task_id=task_id)
        return self._store.list_versions(
            scope=scope, design_id=design_id, task_id=task_id,
            limit=limit, before_version=before_version,
        )

    def get_binding(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> TaskBindingRecord | None:
        self._require_task(scope=scope, design_id=design_id, task_id=task_id)
        return self._store.get_binding(scope=scope, design_id=design_id, task_id=task_id)

    def get_plan_pin(
        self, *, scope: ResourceScope, design_id: str, plan_version_id: str
    ) -> PlanBindingRecord | None:
        """读回一个 Plan 版本的 schema 2 完整输入；旧 Plan 没有旁表行时返回 None。

        旁表行自带 design/scope 过滤，不需要再锁 Task；预检是只读路径。
        """

        return self._store.get_plan_pin(
            scope=scope, design_id=design_id, plan_version_id=plan_version_id
        )

    def pin_plan(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        plan_version_id: str,
        pin: PlanInputPin,
        actor: str,
        now: datetime,
    ) -> tuple[str, bool]:
        """冻结完整输入；同一 Plan 版本同内容重放幂等，异内容 409。"""

        self._require_task(scope=scope, design_id=design_id, task_id=task_id)
        return self._store.pin_plan(
            scope=scope, design_id=design_id, task_id=task_id,
            plan_version_id=plan_version_id, pin=pin, actor=actor, now=now,
        )

    # ---------------------------------------------------------------- 写入

    def save_draft(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        graph: WorkflowGraph,
        expected_version: int,
        expected_checksum: str,
        actor: str,
        now: datetime,
        message: str = "",
    ) -> tuple[WorkflowDraftRecord, bool]:
        """保存任意形状的草稿（含半成品）；只有非法正文/越界才拒绝。"""

        self._require_task(scope=scope, design_id=design_id, task_id=task_id)
        return self._store.put_draft(
            scope=scope, design_id=design_id, task_id=task_id, graph=graph,
            expected_version=expected_version, expected_checksum=expected_checksum,
            actor=actor, now=now, message=message,
        )

    def set_binding(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        revision_id: str | None,
        plan_version_id: str | None = None,
        workflow_version_id: str | None = None,
        simulator_profile_id: str | None = None,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> TaskBindingRecord:
        self._require_task(scope=scope, design_id=design_id, task_id=task_id)
        return self._store.put_binding(
            scope=scope, design_id=design_id, task_id=task_id,
            revision_id=revision_id, plan_version_id=plan_version_id,
            workflow_version_id=workflow_version_id, simulator_profile_id=simulator_profile_id,
            expected_version=expected_version, actor=actor, now=now,
        )

    # ------------------------------------------------------------ 校验/发布

    def validate(self, graph: WorkflowGraph) -> WorkflowValidationReport:
        """结构判定与环境判定分栏；环境缺工具不降低 ``valid``。"""

        findings = graph.validate()
        errors = tuple(item for item in findings if item.level == "error")
        warnings = tuple(item for item in findings if item.level == "warning")
        blocked = self._blocked(graph)
        if errors:
            return WorkflowValidationReport(
                valid=False, errors=errors, warnings=warnings, blocked=blocked,
                node_count=len(graph.nodes), edge_count=len(graph.data_edges) + len(graph.control_edges),
            )
        compiled = graph.compile()
        return WorkflowValidationReport(
            valid=True, errors=(), warnings=warnings, blocked=blocked,
            node_count=len(graph.nodes),
            edge_count=len(graph.data_edges) + len(graph.control_edges),
            dag_checksum=compiled.dag_checksum,
            batches=compiled.batches,
        )

    def publish(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        graph: WorkflowGraph,
        expected_version: int,
        expected_checksum: str,
        actor: str,
        now: datetime,
        message: str = "",
    ) -> tuple[WorkflowVersionRecord, bool, WorkflowValidationReport]:
        """服务端重新编译后冻结版本；结构不合法直接拒绝，环境未就绪只随响应返回。"""

        self._require_task(scope=scope, design_id=design_id, task_id=task_id)
        report = self.validate(graph)
        if not report.valid:
            raise InvalidRequestError(
                "工作流结构不合法，不能发布",
                codes=[item.code for item in report.errors],
            )
        compiled = graph.compile()
        version, created = self._store.publish(
            scope=scope, design_id=design_id, task_id=task_id, graph=graph,
            dag_document=compiled.document, dag_checksum=compiled.dag_checksum,
            expected_version=expected_version, expected_checksum=expected_checksum,
            actor=actor, now=now, message=message,
        )
        return version, created, report

    def capabilities(self) -> tuple[dict[str, object], ...]:
        """节点库：schema-driven，前端 Inspector 不硬编码端口或字段。

        ``readiness`` 三态：探测挂了是 ``unknown``，**不是** ``ready``——
        把「没探测过」显示成「能跑」等于伪造能力（红线 1/9）。
        """

        executable = self._executable_kinds()
        return tuple(
            {**entry, "readiness": _readiness(str(entry["kind"]), executable)}
            for entry in capability_catalogue()
        )

    # ---------------------------------------------------------------- 内部

    def _executable_kinds(self) -> frozenset[WorkflowNodeKind] | None:
        if self._readiness is None:
            return EXECUTABLE_KINDS
        try:
            declared = frozenset(str(value) for value in self._readiness())
        except Exception:  # noqa: BLE001 - 探测失败只能降级为「未知」，不能声称可用
            return None
        return frozenset(kind for kind in WorkflowNodeKind if kind.value in declared)

    def _blocked(self, graph: WorkflowGraph) -> tuple[dict[str, str], ...]:
        executable = self._executable_kinds()
        if executable is None:
            return tuple(
                {"node_id": node.node_id, "kind": node.kind.value, "reason": "capability_unknown",
                 "message": "尚未探测本机 EDA 能力，无法确认该节点是否可执行"}
                for node in graph.nodes
                if NODE_SPECS[node.kind].execution_stage is not None
            )
        return tuple(
            {"node_id": node.node_id, "kind": node.kind.value, "reason": "not_ready",
             "message": f"节点 {node.node_id}（{node.kind.value}）的统一执行链路未接通，运行会报 NOT_READY"}
            for node in graph.nodes
            if NODE_SPECS[node.kind].execution_stage is not None and node.kind not in executable
        )

    def _require_task(self, *, scope: ResourceScope, design_id: str, task_id: str) -> None:
        self._store.require_task(scope=scope, design_id=design_id, task_id=task_id)


def verdict_kinds() -> tuple[str, ...]:
    return tuple(sorted(kind.value for kind in VERDICT_KINDS))


__all__ = ["EXECUTABLE_KINDS", "VerificationWorkflowService", "WorkflowValidationReport",
           "verdict_kinds"]
