"""持久化派发意图；生成 Job 前后均可由数据库恢复。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.errors import ArtifactIntegrityError
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope


class DispatchState(StrEnum):
    PENDING = "PENDING"
    DISPATCHED = "DISPATCHED"
    SUPPRESSED = "SUPPRESSED"


@dataclass(frozen=True)
class DispatchIntent:
    run_id: str
    stage_id: str
    job_id: str
    scope_key: str
    state: DispatchState


def intent_for(scope: ResourceScope, run_id: str, stage_id: str) -> DispatchIntent:
    job_id = uuid5(NAMESPACE_URL, f"chipdesign:unified:job:{scope.scope_key}:{run_id}:{stage_id}").hex
    return DispatchIntent(run_id, stage_id, job_id, scope.scope_key, DispatchState.PENDING)


def persist_pending(database: PlatformDatabase, conn: Any, intent: DispatchIntent) -> None:
    """意图应与 READY 转换同事务写入；已派发或抑制的意图不被重启覆盖。"""
    database.execute(
        conn, "INSERT INTO platform_unified_dispatch (run_id,stage_id,job_id,scope_key,state,created_at) "
        "VALUES (%s,%s,%s,%s,%s,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE run_id=run_id",
        (intent.run_id, intent.stage_id, intent.job_id, intent.scope_key, DispatchState.PENDING),
    )
    row = database.fetch_one(
        conn, "SELECT job_id,scope_key FROM platform_unified_dispatch WHERE run_id=%s AND stage_id=%s FOR UPDATE",
        (intent.run_id, intent.stage_id),
    )
    if row != {"job_id": intent.job_id, "scope_key": intent.scope_key}:
        raise ArtifactIntegrityError("派发意图的固定作业身份不一致")
