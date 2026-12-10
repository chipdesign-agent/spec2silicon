"""已发布工作流 → 统一执行侧的装配服务（P4-3 Step B）。

提交入口与发布器必须走**同一条编译路径**：提交时把画布 DAG 变成派发给 Runtime 的
阶段图，发布时再用 Run 自己的冻结输入把它算回来，与 Run 内固化的
``workflow_sha256`` 比对。两侧同源，证据才不会挂在「另一张图」上。

依赖一律是只读查询协议，由装配层（``app/api/v3/app.py``）注入验证侧存储，
执行侧不反向依赖画布表的实现细节。
"""

from __future__ import annotations

from typing import Protocol

from app.errors import ArtifactIntegrityError, ConflictError, ResourceNotFoundError
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanInputPin
from app.verification.profile_models import ProfileVersionRecord
from app.verification.workflow_models import WorkflowVersionRecord
from app.workflow.unified.input_pin import RunInputPin
from app.workflow.unified.models import LogicalRun
from app.workflow.unified.published import PublishedStagePlan, compile_published_workflow


class WorkflowVersionSource(Protocol):
    """按 ID 取回已发布工作流版本（``VerificationWorkflowStore.get_version``）。"""

    def get_version(
        self, *, scope: ResourceScope, design_id: str, task_id: str, workflow_version_id: str
    ) -> WorkflowVersionRecord | None: ...


class ProfileVersionSource(Protocol):
    """按版本 ID 取回 Simulator Profile 版本，批准目录来自它（``find_version``）。"""

    def find_version(self, *, scope: ResourceScope, profile_version_id: str) -> ProfileVersionRecord | None: ...


class RunPinSource(Protocol):
    """Run 的冻结完整输入（``RunInputPinStore.get``）。"""

    def get(self, *, scope: ResourceScope, run_id: str) -> RunInputPin | None: ...


class PublishedPlanService:
    def __init__(
        self, *, workflows: WorkflowVersionSource, profiles: ProfileVersionSource,
        pins: RunPinSource | None = None,
    ) -> None:
        self._workflows = workflows
        self._profiles = profiles
        self._pins = pins

    def approved_stages(self, *, scope: ResourceScope, pin: PlanInputPin) -> tuple[str, ...]:
        """阶段批准目录 = 该 Plan 绑定的 Simulator Profile 版本声明过的阶段。"""

        version_id = pin.simulator_profile_version_id
        if version_id is None:
            raise ConflictError("完整输入没有绑定 Simulator Profile 版本，阶段批准目录未知")
        record = self._profiles.find_version(scope=scope, profile_version_id=version_id)
        if record is None:
            raise ResourceNotFoundError("完整输入绑定的 Simulator Profile 版本不存在")
        return tuple(sorted({str(item) for item in record.spec.stages}))

    def plan_for_pin(
        self, *, scope: ResourceScope, design_id: str, task_id: str, pin: PlanInputPin,
        profile: str, profile_version: int,
    ) -> PublishedStagePlan:
        """按 Plan 的完整输入编译阶段图；提交 Run 时用这条路径。"""

        if pin.workflow_version_id is None:
            raise ConflictError("Plan 完整输入没有绑定已发布工作流版本")
        version = self._workflows.get_version(
            scope=scope, design_id=design_id, task_id=task_id,
            workflow_version_id=pin.workflow_version_id,
        )
        if version is None:
            raise ResourceNotFoundError("Plan 完整输入绑定的已发布工作流版本不存在")
        if version.scope != scope or version.design_id != design_id or version.task_id != task_id:
            raise ArtifactIntegrityError("已发布工作流版本与 Plan 完整输入的归属不一致")
        return compile_published_workflow(
            version=version, pin=pin, profile=profile, profile_version=profile_version,
            approved_stages=self.approved_stages(scope=scope, pin=pin),
        )

    def plan_for_run(self, run: LogicalRun) -> PublishedStagePlan | None:
        """把 Run 的冻结副本算回阶段图；没有绑定画布版本的兼容入口返回 ``None``。"""

        if self._pins is None:
            raise ConflictError("统一执行侧未装配 Run 固定输入读取")
        pin = self._pins.get(scope=run.scope, run_id=run.run_id)
        if pin is None or pin.workflow_version_id is None:
            return None
        plan = compile_published_workflow(
            version=self._require_version(run, pin), pin=pin,
            profile=run.spec.runtime_profile, profile_version=run.spec.runtime_profile_version,
            approved_stages=self.approved_stages(scope=run.scope, pin=_plan_pin(pin)),
        )
        if plan.workflow.checksum != run.workflow_sha256:
            raise ArtifactIntegrityError("已发布工作流与运行内固化的阶段图不一致")
        return plan

    def _require_version(self, run: LogicalRun, pin: RunInputPin) -> WorkflowVersionRecord:
        task_id = pin.task_id
        if task_id is None:  # pragma: no cover - 有 workflow_version_id 必然绑定 Task
            raise ArtifactIntegrityError("运行固定输入缺少 Task 引用")
        version_id = pin.workflow_version_id
        assert version_id is not None  # 调用方已保证
        version = self._workflows.get_version(
            scope=run.scope, design_id=run.design_id, task_id=task_id, workflow_version_id=version_id,
        )
        if version is None:
            raise ArtifactIntegrityError("运行绑定的已发布工作流版本已不可读")
        if version.scope != run.scope or version.design_id != run.design_id or version.task_id != task_id:
            raise ArtifactIntegrityError("已发布工作流版本与运行的归属不一致")
        return version


def _plan_pin(pin: RunInputPin) -> PlanInputPin:
    if pin.plan_pin is None:
        raise ConflictError("运行固定输入没有镜像 Plan 完整正文")
    return pin.plan_pin


__all__ = [
    "ProfileVersionSource",
    "PublishedPlanService",
    "RunPinSource",
    "WorkflowVersionSource",
]
