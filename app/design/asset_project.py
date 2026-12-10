"""Project 级 metadata 与活动（unified_12 ``platform_project_metadata``）。

metadata 只保存产品属性（描述/状态/owner），成员与 RBAC 真相留在既有平台表；
活动真相是同事务写入的审计行（scope_level='project'），查询只读审计，不建第二份账。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.design.models import ProjectActivityItem, ProjectMetadata, ProjectMetadataPatch, ProjectMetadataView
from app.design.store import _aware, _naive
from app.errors import ArtifactIntegrityError, PreconditionFailedError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope

MAX_ACTIVITY_LIMIT = 100


class AssetProjectStore:
    def __init__(self, database: PlatformDatabase) -> None:
        database.ensure_unified_schema()
        self.database = database

    def _view(self, conn: Any, scope: ResourceScope, *, lock: bool = False) -> ProjectMetadataView:
        row = self.database.fetch_one(
            conn, "SELECT tenant_id,project_id,display_name,created_at FROM platform_projects "
            "WHERE tenant_id=%s AND project_id=%s" + (" FOR UPDATE" if lock else ""),
            (scope.tenant, scope.project),
        )
        if row is None:
            raise ResourceNotFoundError("项目不存在", project=scope.scope_key)
        metadata = self.database.fetch_one(
            conn, "SELECT description,status,owner_subject,version,checksum,updated_by,updated_at "
            "FROM platform_project_metadata WHERE tenant_id=%s AND project_id=%s",
            (scope.tenant, scope.project),
        )
        counts = self.database.fetch_one(
            conn, "SELECT (SELECT COUNT(*) FROM platform_designs d WHERE d.tenant_id=%s AND d.project_id=%s) "
            "AS design_count,(SELECT COUNT(*) FROM platform_workspaces w WHERE w.tenant_id=%s AND w.project_id=%s) "
            "AS workspace_count", (scope.tenant, scope.project, scope.tenant, scope.project),
        )
        try:
            state = ProjectMetadata() if metadata is None else ProjectMetadata(
                description=metadata["description"], status=metadata["status"],
            )
            if metadata is not None and state.checksum != metadata["checksum"]:
                raise ArtifactIntegrityError("项目 metadata 摘要不匹配")
            return ProjectMetadataView(
                tenant_id=row["tenant_id"], project_id=row["project_id"], display_name=row["display_name"],
                metadata=state, owner_subject=None if metadata is None else metadata["owner_subject"],
                metadata_version=0 if metadata is None else int(metadata["version"]),
                design_count=int(counts["design_count"]), workspace_count=int(counts["workspace_count"]),
                created_at=_aware(row["created_at"]) or datetime.now(),
                updated_by=None if metadata is None else metadata["updated_by"],
                updated_at=None if metadata is None else _aware(metadata["updated_at"]),
            )
        except (ValueError, TypeError) as exc:
            raise ArtifactIntegrityError("项目 metadata 不符合已知契约") from exc

    def view(self, scope: ResourceScope) -> ProjectMetadataView:
        with self.database.connection() as conn:
            return self._view(conn, scope)

    def patch(self, scope: ResourceScope, patch: ProjectMetadataPatch, expected_version: int,
              expected_checksum: str, actor: str, now: datetime) -> ProjectMetadataView:
        patch = ProjectMetadataPatch.model_validate(patch.model_dump(exclude_unset=True))
        values = patch.model_dump(exclude_unset=True, exclude={"schema_version"})
        with self.database.transaction() as conn:
            before = self._view(conn, scope, lock=True)
            if (before.metadata_version, before.checksum) != (expected_version, expected_checksum):
                raise PreconditionFailedError("项目属性已变化")
            metadata = ProjectMetadata.model_validate({**before.metadata.model_dump(), **values})
            version = before.metadata_version + 1
            self.database.execute(
                conn, "INSERT INTO platform_project_metadata (tenant_id,project_id,description,status,"
                "owner_subject,version,checksum,updated_by,updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE description=VALUES(description),status=VALUES(status),"
                "owner_subject=VALUES(owner_subject),version=VALUES(version),checksum=VALUES(checksum),"
                "updated_by=VALUES(updated_by),updated_at=VALUES(updated_at)",
                (scope.tenant, scope.project, metadata.description, metadata.status,
                 before.owner_subject or actor, version, metadata.checksum, actor, _naive(now)),
            )
            self._audit(conn, scope, actor, now, {
                "metadata_version": version, "status": metadata.status,
                "fields": sorted(values),
            })
            return self._view(conn, scope)

    def _audit(self, conn: Any, scope: ResourceScope, actor: str, now: datetime,
               context: dict[str, object]) -> None:
        self.database.execute(
            conn, "INSERT INTO platform_audit (subject,action,scope_key,scope_level,tenant_id,project_id,"
            "workspace_id,owner_subject,target_type,target_id,outcome,reason,request_id,context_json,created_at) "
            "VALUES (%s,'edit_project',%s,'project',%s,%s,NULL,NULL,'project',%s,'allowed','','',%s,%s)",
            (actor, scope.scope_key, scope.tenant, scope.project,
             scope.project, json.dumps(context, ensure_ascii=False), _naive(now)),
        )

    def activities(self, scope: ResourceScope, *, limit: int) -> tuple[ProjectActivityItem, ...]:
        """只读 scope_level='project' 的审计行；工作区级私有活动不进入项目流。"""
        if not 1 <= int(limit) <= MAX_ACTIVITY_LIMIT:
            from app.errors import InvalidRequestError

            raise InvalidRequestError("活动条数必须在 1 到 100 之间", limit=limit)
        with self.database.connection() as conn:
            rows = self.database.fetch_all(
                conn, "SELECT audit_id,subject,action,target_type,target_id,outcome,context_json,created_at "
                "FROM platform_audit WHERE tenant_id=%s AND project_id=%s AND scope_level='project' "
                "ORDER BY audit_id DESC LIMIT %s", (scope.tenant, scope.project, int(limit)),
            )
        try:
            return tuple(
                ProjectActivityItem(
                    audit_id=int(row["audit_id"]), subject=row["subject"], action=row["action"],
                    target_type=row["target_type"], target_id=row["target_id"], outcome=row["outcome"],
                    context=json.loads(row["context_json"]), created_at=_aware(row["created_at"]) or datetime.now(),
                ) for row in rows
            )
        except (ValueError, TypeError) as exc:
            raise ArtifactIntegrityError("项目活动审计行不符合已知契约") from exc
