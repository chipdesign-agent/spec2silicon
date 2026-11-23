"""旧历史 run 的只读归属映射（A 批）。

历史 v2 run 没有租户/工作区信息，不能凭文件名或提交人猜测归属。这里只提供
**管理员显式建立的只读映射**：

* 一个 ``legacy_run_id`` 只能映射到一个工作区（主键约束），避免两个团队同时
  声称同一份历史证据；
* 映射本身不移动、不改写旧 Artifact，只让企业 API 在授权后读取；
* 未映射的历史保持 legacy 隔离，不参与企业列表、搜索与导出；
* 映射记录不可由普通接口删除（只增），需要撤销时由运维按审计流程处理。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.errors import (
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.observability.logging import get_logger
from app.persistence.platform_db import SUBJECT_LENGTH, PlatformDatabase
from app.security.scope import ResourceScope

logger = get_logger("persistence.legacy_store")

#: 旧 run_id 由 v2 生成，长度上限与 ArtifactRef 一致。
LEGACY_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
NOTE_MAX_LENGTH = 200


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class LegacyMapping(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    legacy_run_id: str
    scope: ResourceScope
    mapped_by: str
    note: str = ""
    mapped_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class LegacyRunMap:
    """``platform_legacy_runs`` 的读写；只允许新增与查询。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 写

    def map_run(
        self,
        *,
        scope: ResourceScope,
        legacy_run_id: str,
        mapped_by: str,
        note: str = "",
    ) -> bool:
        """建立只读映射；返回是否新建（同一工作区重复登记视为幂等）。"""

        if not scope.executable:
            raise ResourceNotFoundError("旧历史只能映射到工作区作用域")
        run_id = (legacy_run_id or "").strip()
        if not LEGACY_RUN_ID_PATTERN.match(run_id):
            raise InvalidRequestError("legacy_run_id 非法", legacy_run_id=run_id)
        if not mapped_by.startswith(("user:", "service:")) or len(mapped_by) > SUBJECT_LENGTH:
            raise InvalidRequestError("mapped_by 必须是 user:/service: 主体", subject=mapped_by)
        moment = _naive(datetime.now(UTC))
        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                "SELECT tenant_id, project_id, workspace_id FROM platform_legacy_runs "
                "WHERE legacy_run_id = %s FOR UPDATE",
                (run_id,),
            )
            if existing is not None:
                same_scope = (
                    str(existing["tenant_id"]) == scope.tenant
                    and str(existing["project_id"]) == scope.project
                    and str(existing["workspace_id"]) == scope.workspace
                )
                if not same_scope:
                    raise ConflictError("该历史 run 已映射到其他工作区", legacy_run_id=run_id)
                return False
            self._db.execute(
                conn,
                "INSERT INTO platform_legacy_runs "
                "(legacy_run_id, tenant_id, project_id, workspace_id, owner_subject, "
                " mapped_by, note, mapped_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    run_id,
                    scope.tenant,
                    scope.project,
                    scope.workspace,
                    scope.owner,
                    mapped_by,
                    (note or "").strip()[:NOTE_MAX_LENGTH],
                    moment,
                ),
            )
        logger.info(
            "legacy run mapped",
            extra={"legacy_run_id": run_id, "scope": scope.scope_key, "by": mapped_by},
        )
        return True

    # ------------------------------------------------------------------ 读

    def scope_for(self, legacy_run_id: str) -> ResourceScope | None:
        sql = (
            "SELECT tenant_id, project_id, workspace_id, owner_subject "
            "FROM platform_legacy_runs WHERE legacy_run_id = %s"
        )
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, ((legacy_run_id or "").strip(),))
        return None if row is None else self._scope(row)

    def list_for_scope(self, scope: ResourceScope) -> tuple[LegacyMapping, ...]:
        if not scope.executable:
            raise ResourceNotFoundError("历史映射只属于工作区作用域")
        sql = (
            "SELECT legacy_run_id, tenant_id, project_id, workspace_id, owner_subject, "
            "       mapped_by, note, mapped_at "
            "  FROM platform_legacy_runs "
            " WHERE tenant_id = %s AND project_id = %s AND workspace_id = %s "
            " ORDER BY mapped_at DESC"
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, sql, (scope.tenant, scope.project, scope.workspace)
            )
        items: list[LegacyMapping] = []
        for row in rows:
            mapped_scope = self._scope(row)
            if mapped_scope is None:
                continue
            items.append(
                LegacyMapping(
                    legacy_run_id=str(row["legacy_run_id"]),
                    scope=mapped_scope,
                    mapped_by=str(row["mapped_by"]),
                    note=str(row["note"]),
                    mapped_at=_utc(row["mapped_at"]),
                )
            )
        return tuple(items)

    @staticmethod
    def _scope(row: dict[str, Any]) -> ResourceScope | None:
        try:
            return ResourceScope.workspace_scope(
                str(row["tenant_id"]),
                str(row["project_id"]),
                str(row["workspace_id"]),
                str(row["owner_subject"]),
            )
        except (KeyError, ValueError):
            return None


__all__ = ["LEGACY_RUN_ID_PATTERN", "LegacyMapping", "LegacyRunMap"]
