"""Canvas 提案元数据的持久化（F 批）。

约束：

* 提案正文（含逐文件 Diff）以 JSON Artifact 归档在跑次命名空间里，表中只存
  ``ArtifactRef`` 元数据与身份摘要，不复制源码正文；
* 一条提案只记录"提案"，确认动作只追加确认人、确认时间、重跑计划与复现
  manifest 引用；历史记录不覆盖、不删除；
* 过期/被取代只翻转状态，不清理行；重放攻击由 ``status='proposed'`` 条件
  更新挡住。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from app.canvas.models import RerunPlan
from app.errors import ConflictError, InvalidRequestError
from app.models.artifacts import ArtifactRef
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope

PROPOSAL_LIST_LIMIT = 100

ProposalStatus = Literal["proposed", "confirmed", "expired", "superseded"]


def _naive(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _row_scope(row: Mapping[str, Any]) -> ResourceScope:
    project = row.get("project_id")
    workspace = row.get("workspace_id")
    owner = row.get("owner_subject")
    if not project or not workspace or not owner:
        raise InvalidRequestError("提案记录缺少工作区作用域", proposal_id=row.get("proposal_id"))
    return ResourceScope.workspace_scope(
        str(row["tenant_id"]), str(project), str(workspace), str(owner)
    )


@dataclass(frozen=True)
class CanvasProposalRecord:
    """一条局部 patch 提案的元数据；正文在 ``patch_ref`` 指向的 Artifact。"""

    proposal_id: str
    scope: ResourceScope
    base_run_id: str
    attempt: int
    design_id: str
    node_id: str
    stage: str
    node_attempt: int
    graph_revision: str
    bundle_digest: str | None
    rtl_checksum: str | None
    instruction_checksum: str
    patch_checksum: str
    patch_ref: ArtifactRef
    status: ProposalStatus
    reason: str
    created_by: str
    created_at: datetime
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None
    rerun_plan: RerunPlan | None = None
    manifest_ref: ArtifactRef | None = None
    manifest_checksum: str | None = None


def _row_record(row: Mapping[str, Any]) -> CanvasProposalRecord:
    plan_json = row.get("rerun_plan_json")
    manifest_json = row.get("manifest_ref_json")
    return CanvasProposalRecord(
        proposal_id=str(row["proposal_id"]),
        scope=_row_scope(row),
        base_run_id=str(row["base_run_id"]),
        attempt=int(row["attempt"]),
        design_id=str(row["design_id"]),
        node_id=str(row["node_id"]),
        stage=str(row["stage"]),
        node_attempt=int(row["stage_attempt"]),
        graph_revision=str(row["graph_revision"]),
        bundle_digest=row["bundle_digest"],
        rtl_checksum=row["rtl_checksum"],
        instruction_checksum=str(row["instruction_checksum"]),
        patch_checksum=str(row["patch_checksum"]),
        patch_ref=ArtifactRef.model_validate(json.loads(row["patch_ref_json"])),
        status=str(row["status"]),  # type: ignore[arg-type]
        reason=str(row["reason"]),
        created_by=str(row["created_by"]),
        created_at=_aware(row["created_at"]) or datetime.now(UTC),
        confirmed_by=row["confirmed_by"],
        confirmed_at=_aware(row["confirmed_at"]),
        rerun_plan=None if plan_json is None else RerunPlan.model_validate_json(plan_json),
        manifest_ref=(
            None if manifest_json is None else ArtifactRef.model_validate(json.loads(manifest_json))
        ),
        manifest_checksum=row["manifest_checksum"],
    )


class CanvasStore:
    """提案表；只做插入、按作用域读取与状态翻转。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 写

    def create(self, record: CanvasProposalRecord) -> CanvasProposalRecord:
        """登记新提案；proposal_id 全局唯一，重复即冲突。"""

        if record.status != "proposed":
            raise InvalidRequestError("新提案必须以 proposed 状态登记")
        if not record.scope.executable:
            raise InvalidRequestError("提案只属于工作区级作用域")
        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                "SELECT proposal_id FROM platform_canvas_proposals "
                " WHERE proposal_id = %s",
                (record.proposal_id,),
            )
            if existing is not None:
                raise ConflictError("proposal_id 已存在", proposal_id=record.proposal_id)
            self._db.execute(
                conn,
                "INSERT INTO platform_canvas_proposals "
                "(proposal_id, scope_key, tenant_id, project_id, workspace_id, "
                " owner_subject, base_run_id, attempt, design_id, node_id, stage, "
                " stage_attempt, graph_revision, bundle_digest, rtl_checksum, "
                " instruction_checksum, patch_checksum, patch_ref_json, status, "
                " reason, created_by, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                " %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    record.proposal_id,
                    record.scope.scope_key,
                    record.scope.tenant,
                    record.scope.project,
                    record.scope.workspace,
                    record.scope.owner,
                    record.base_run_id,
                    record.attempt,
                    record.design_id,
                    record.node_id,
                    record.stage,
                    record.node_attempt,
                    record.graph_revision,
                    record.bundle_digest,
                    record.rtl_checksum,
                    record.instruction_checksum,
                    record.patch_checksum,
                    _json(record.patch_ref.model_dump(mode="json")),
                    record.status,
                    record.reason,
                    record.created_by,
                    _naive(record.created_at),
                ),
            )
        stored = self.get(scope=record.scope, proposal_id=record.proposal_id)
        if stored is None:  # pragma: no cover - 刚插入
            raise ConflictError("提案写入后不可见", proposal_id=record.proposal_id)
        return stored

    def confirm(
        self,
        record: CanvasProposalRecord,
        *,
        actor: str,
        now: datetime,
        plan: RerunPlan,
        manifest_ref: ArtifactRef | None = None,
        manifest_checksum: str | None = None,
    ) -> CanvasProposalRecord:
        """确认提案并归档重跑计划；已确认/已失效的提案拒绝二次确认。"""

        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_canvas_proposals SET status = %s, confirmed_by = %s, "
                " confirmed_at = %s, rerun_plan_json = %s, manifest_ref_json = %s, "
                " manifest_checksum = %s WHERE proposal_id = %s AND scope_key = %s "
                " AND status = %s",
                (
                    "confirmed",
                    actor,
                    _naive(now),
                    _json(plan.model_dump(mode="json")),
                    None if manifest_ref is None
                    else _json(manifest_ref.model_dump(mode="json")),
                    manifest_checksum,
                    record.proposal_id,
                    record.scope.scope_key,
                    "proposed",
                ),
            )
        if changed == 0:
            raise ConflictError(
                "提案已确认或已失效，请重新加载 Canvas", proposal_id=record.proposal_id
            )
        stored = self.get(scope=record.scope, proposal_id=record.proposal_id)
        if stored is None:  # pragma: no cover - 刚更新
            raise ConflictError("提案确认后不可见", proposal_id=record.proposal_id)
        return stored

    def expire(
        self, *, scope: ResourceScope, proposal_id: str, reason: str
    ) -> bool:
        """把仍处于 proposed 的提案标记为过期；返回是否真的发生了翻转。"""

        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_canvas_proposals SET status = %s, reason = %s "
                " WHERE proposal_id = %s AND scope_key = %s AND status = %s",
                ("expired", reason[:500], proposal_id, scope.scope_key, "proposed"),
            )
        return changed > 0

    # ------------------------------------------------------------------ 读

    def get(
        self, *, scope: ResourceScope, proposal_id: str
    ) -> CanvasProposalRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                "SELECT * FROM platform_canvas_proposals "
                " WHERE proposal_id = %s AND scope_key = %s",
                (proposal_id, scope.scope_key),
            )
        return None if row is None else _row_record(row)

    def list_for_run(
        self,
        *,
        scope: ResourceScope,
        base_run_id: str,
        limit: int = PROPOSAL_LIST_LIMIT,
    ) -> tuple[CanvasProposalRecord, ...]:
        if not 1 <= limit <= PROPOSAL_LIST_LIMIT:
            raise InvalidRequestError("limit 必须在 1..100", limit=limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT * FROM platform_canvas_proposals "
                " WHERE scope_key = %s AND base_run_id = %s "
                " ORDER BY created_at DESC LIMIT %s",
                (scope.scope_key, base_run_id, limit),
            )
        return tuple(_row_record(row) for row in rows)


__all__ = [
    "PROPOSAL_LIST_LIMIT",
    "CanvasProposalRecord",
    "CanvasStore",
    "ProposalStatus",
]
