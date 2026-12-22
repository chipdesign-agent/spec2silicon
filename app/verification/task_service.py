"""Verification Task 业务规则；API 只负责授权与响应映射。"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from app.design.models import DesignRecord
from app.design.store import DesignStore
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.scheduling.models import ResourceRequest
from app.security.scope import ResourceScope
from app.verification.task_models import (
    TASK_KEY_RE,
    VerificationContext,
    VerificationPlanBody,
    VerificationPlanVersionRecord,
    VerificationTaskRecord,
    VerificationTaskStatus,
    VerificationTaskSummary,
)
from app.verification.task_store import VerificationTaskStore


class VerificationTaskService:
    def __init__(
        self,
        store: VerificationTaskStore,
        designs: DesignStore,
        *,
        workflow_keys: Collection[tuple[str, int]],
    ) -> None:
        self._store = store
        self._designs = designs
        self._workflow_keys = frozenset(workflow_keys)

    def create(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_key: str,
        name: str,
        description: str,
        actor: str,
        now: datetime,
        initial_plan: VerificationPlanBody | None = None,
        initial_message: str = "",
    ) -> tuple[VerificationTaskRecord, VerificationPlanVersionRecord | None]:
        self._design(scope, design_id, require_active=True)
        if TASK_KEY_RE.fullmatch(task_key) is None:
            raise InvalidRequestError("task_key 非法")
        if initial_plan is not None:
            self._validate_plan(initial_plan)
        return self._store.create(
            scope=scope,
            design_id=design_id,
            task_key=task_key,
            name=name,
            description=description,
            actor=actor,
            now=now,
            initial_plan=initial_plan,
            initial_message=initial_message,
        )

    def get(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> VerificationTaskRecord:
        self._design(scope, design_id)
        task = self._store.get(scope=scope, design_id=design_id, task_id=task_id)
        if task is None:
            raise ResourceNotFoundError("Verification Task 不存在")
        return task

    def get_for_scope(
        self, *, scope: ResourceScope, task_id: str
    ) -> VerificationTaskRecord:
        """解析 ``/tasks/{task_id}`` 引用，并复核其 Design 归属。"""

        task = self._store.get_for_scope(scope=scope, task_id=task_id)
        if task is None:
            raise ResourceNotFoundError("Verification Task 不存在")
        self._design(scope, task.design_id)
        return task

    def summary(
        self, *, scope: ResourceScope, design_id: str, task_id: str
    ) -> VerificationTaskSummary:
        self._design(scope, design_id)
        summary = self._store.get_summary(scope=scope, design_id=design_id, task_id=task_id)
        if summary is None:
            raise ResourceNotFoundError("Verification Task 不存在")
        return summary

    def list(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        limit: int = 50,
        include_archived: bool = False,
    ) -> tuple[VerificationTaskSummary, ...]:
        self._design(scope, design_id)
        return self._store.list_summaries(
            scope=scope,
            design_id=design_id,
            limit=limit,
            include_archived=include_archived,
        )

    def list_workspace(
        self,
        *,
        scope: ResourceScope,
        limit: int,
        include_archived: bool,
        design_id: str | None = None,
        after_updated_at: datetime | None = None,
        after_task_id: str | None = None,
    ) -> tuple[tuple[VerificationTaskSummary, ...], int, bool]:
        if design_id is not None:
            self._design(scope, design_id)
        return self._store.list_workspace_summaries(
            scope=scope,
            limit=limit,
            include_archived=include_archived,
            design_id=design_id,
            after_updated_at=after_updated_at,
            after_task_id=after_task_id,
        )

    def update(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        expected_version: int,
        name: str,
        description: str,
        status: VerificationTaskStatus,
        actor: str,
        now: datetime,
    ) -> VerificationTaskRecord:
        self._design(scope, design_id, require_active=True)
        self.get(scope=scope, design_id=design_id, task_id=task_id)
        return self._store.update(
            scope=scope,
            design_id=design_id,
            task_id=task_id,
            expected_version=expected_version,
            name=name,
            description=description,
            status=status,
            actor=actor,
            now=now,
        )

    def append_plan(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        body: VerificationPlanBody,
        message: str,
        actor: str,
        now: datetime,
    ) -> tuple[VerificationPlanVersionRecord, bool]:
        self._design(scope, design_id, require_active=True)
        task = self.get(scope=scope, design_id=design_id, task_id=task_id)
        if task.status is not VerificationTaskStatus.OPEN:
            raise ConflictError("Verification Task 已归档，不能追加计划")
        self._validate_plan(body)
        return self._store.append_plan(
            scope=scope,
            design_id=design_id,
            task_id=task_id,
            body=body,
            message=message,
            actor=actor,
            now=now,
        )

    def list_plans(
        self, *, scope: ResourceScope, design_id: str, task_id: str, limit: int = 100
    ) -> tuple[VerificationPlanVersionRecord, ...]:
        self.get(scope=scope, design_id=design_id, task_id=task_id)
        return self._store.list_plans(
            scope=scope, design_id=design_id, task_id=task_id, limit=limit
        )

    def get_plan(
        self, *, scope: ResourceScope, design_id: str, task_id: str, plan_version_id: str
    ) -> VerificationPlanVersionRecord:
        self.get(scope=scope, design_id=design_id, task_id=task_id)
        plan = self._store.get_plan(
            scope=scope,
            design_id=design_id,
            task_id=task_id,
            plan_version_id=plan_version_id,
        )
        if plan is None:
            raise ResourceNotFoundError("Verification Plan 不存在")
        return plan

    def resolve_context(
        self, *, scope: ResourceScope, design_id: str, task_id: str, plan_version_id: str
    ) -> tuple[VerificationContext, VerificationPlanVersionRecord]:
        self._design(scope, design_id, require_active=True)
        # 归档拒绝由 Run 创建事务的行锁复核完成；此处允许读取，
        # 以便同幂等键重放仍返回归档前已存在的原 Run。
        self.get(scope=scope, design_id=design_id, task_id=task_id)
        plan = self.get_plan(
            scope=scope, design_id=design_id, task_id=task_id, plan_version_id=plan_version_id
        )
        return (
            VerificationContext(
                task_id=task_id,
                plan_version_id=plan.plan_version_id,
                plan_version=plan.version,
                plan_checksum=plan.checksum,
            ),
            plan,
        )

    @staticmethod
    def assert_request_matches_plan(
        plan: VerificationPlanVersionRecord,
        *,
        profile: str,
        profile_version: int,
        resources: ResourceRequest,
        top_module: str | None,
        accept_clamp: bool,
    ) -> None:
        body = plan.body
        if (
            body.profile != profile
            or body.profile_version != profile_version
            or body.resources != resources
            or body.top_module != top_module
            or body.accept_clamp != accept_clamp
        ):
            raise ConflictError("Run 参数与 Verification Plan 不一致；请先创建新的计划版本")

    def _validate_plan(self, body: VerificationPlanBody) -> None:
        if (body.profile, body.profile_version) not in self._workflow_keys:
            raise InvalidRequestError("当前服务未登记指定版本的受管工作流")

    def _design(
        self, scope: ResourceScope, design_id: str, *, require_active: bool = False
    ) -> DesignRecord:
        design = self._designs.get(scope=scope, design_id=design_id)
        if design is None:
            raise ResourceNotFoundError("设计不存在")
        if require_active and design.status != "active":
            raise ConflictError("设计已归档，不能管理 Verification Task")
        return design


__all__ = ["VerificationTaskService"]
