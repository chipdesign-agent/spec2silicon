"""协议端点、插件与发布的持久化（E 批）。

约束：

* endpoint 的 protocol/目标/白名单/私网例外在创建后不可修改，审批只改状态、
  批准人与有效期；需要换目标就登记新的 endpoint ID；
* 插件内容（能力、镜像 digest、命令名、许可证）按 ``(scope_key, plugin_id,
  version)`` 只写一次，审核只改状态字段；新内容必须发新版本；
* 私有组件发布内容不可变，批准只翻转 ``approved``；
* 这里只存元数据与 JSON 快照，不存 secret、源码、日志或响应体。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.protocols.models import (
    ComponentRelease,
    EndpointApproval,
    EndpointState,
    EndpointTarget,
    PluginManifest,
    PluginStatus,
    ProtocolKind,
    ReleaseKind,
    aware,
    utcnow,
)
from app.protocols.plugins import manifest_checksum
from app.registry.models import ToolCapability
from app.security.scope import ResourceLevel, ResourceScope

#: 单次列表上限：审批目录是人工维护的小表。
PROTOCOL_LIST_LIMIT = 200


def _naive(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _row_scope(row: dict[str, Any]) -> ResourceScope:
    tenant = str(row["tenant_id"])
    project = row.get("project_id")
    if project:
        return ResourceScope.project_scope(tenant, str(project))
    return ResourceScope.tenant_scope(tenant)


def _row_endpoint(row: dict[str, Any]) -> EndpointApproval:
    return EndpointApproval(
        endpoint_id=str(row["endpoint_id"]),
        protocol=ProtocolKind(str(row["protocol"])),
        scope=_row_scope(row),
        target=EndpointTarget.model_validate(json.loads(row["target_json"])),
        host_allowlist=tuple(json.loads(row["host_allowlist_json"])),
        allow_private=bool(row["allow_private"]),
        private_reason=str(row["private_reason"]),
        allow_plain_http=bool(row["allow_plain_http"]),
        max_redirects=int(row["max_redirects"]),
        state=EndpointState(str(row["state"])),
        requested_by=str(row["requested_by"]),
        approved_by=str(row["approved_by"]),
        approved_at=aware(row["approved_at"]),
        expires_at=aware(row["expires_at"]),
        note=str(row["note"]),
        created_at=aware(row["created_at"]) or utcnow(),
        updated_at=aware(row["updated_at"]) or utcnow(),
    )


def _row_manifest(row: dict[str, Any]) -> PluginManifest:
    capabilities = tuple(
        ToolCapability.model_validate(item)
        for item in json.loads(row["capabilities_json"])
    )
    return PluginManifest(
        plugin_id=str(row["plugin_id"]),
        version=str(row["version"]),
        kind=row["kind"],
        adapter=str(row["adapter"]),
        parser=str(row["parser"]),
        schema_digest=row["schema_digest"],
        image_digest=str(row["image_digest"]),
        capabilities=capabilities,
        command_names=tuple(json.loads(row["command_names_json"])),
        profiles=tuple(json.loads(row["profiles_json"])),
        source_license=str(row["source_license"]),
        status=PluginStatus(str(row["status"])),
        reviewed_build=bool(row["reviewed_build"]),
        submitted_by=str(row["submitted_by"]),
        submitted_at=aware(row["submitted_at"]) or utcnow(),
        decided_by=str(row["decided_by"]),
        decided_at=aware(row["decided_at"]),
        note=str(row["note"]),
    )


def _row_release(row: dict[str, Any]) -> ComponentRelease:
    return ComponentRelease(
        release_id=str(row["release_id"]),
        plugin_id=str(row["plugin_id"]),
        version=str(row["version"]),
        kind=ReleaseKind(str(row["kind"])),
        image_digest=row["image_digest"],
        artifact_checksum=row["artifact_checksum"],
        profiles=tuple(json.loads(row["profiles_json"])),
        source_license=str(row["source_license"]),
        approved=bool(row["approved"]),
        approved_by=str(row["approved_by"]),
        approved_at=aware(row["approved_at"]),
        created_by=str(row["created_by"]),
        created_at=aware(row["created_at"]) or utcnow(),
        note=str(row["note"]),
    )


class ProtocolStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 端点

    def create_endpoint(self, approval: EndpointApproval) -> EndpointApproval:
        """首次登记；同一作用域内 endpoint_id 唯一。"""

        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                "SELECT endpoint_id FROM platform_gateway_endpoints "
                " WHERE scope_key = %s AND endpoint_id = %s",
                (approval.scope.scope_key, approval.endpoint_id),
            )
            if existing is not None:
                raise ConflictError(
                    "endpoint 已登记", endpoint_id=approval.endpoint_id
                )
            self._db.execute(
                conn,
                "INSERT INTO platform_gateway_endpoints "
                "(endpoint_id, tenant_id, project_id, scope_key, protocol, "
                " target_json, host_allowlist_json, allow_private, private_reason, "
                " allow_plain_http, max_redirects, state, requested_by, approved_by, "
                " approved_at, expires_at, note, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                " %s, %s, %s, %s, %s, %s, %s)",
                (
                    approval.endpoint_id,
                    approval.scope.tenant,
                    approval.scope.project,
                    approval.scope.scope_key,
                    approval.protocol.value,
                    json.dumps(approval.target.model_dump(mode="json"), sort_keys=True),
                    json.dumps(list(approval.host_allowlist), sort_keys=True),
                    int(approval.allow_private),
                    approval.private_reason,
                    int(approval.allow_plain_http),
                    approval.max_redirects,
                    approval.state.value,
                    approval.requested_by,
                    approval.approved_by,
                    _naive(approval.approved_at),
                    _naive(approval.expires_at),
                    approval.note,
                    _naive(approval.created_at),
                    _naive(approval.updated_at),
                ),
            )
        stored = self.get_endpoint(
            scope=approval.scope, endpoint_id=approval.endpoint_id
        )
        if stored is None:  # pragma: no cover - 刚插入
            raise ResourceNotFoundError("endpoint 写入后不可见")
        return stored

    def save_endpoint(self, approval: EndpointApproval) -> EndpointApproval:
        """只更新审批状态字段；目标与白名单必须通过新 endpoint 变更。"""

        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_gateway_endpoints SET state = %s, approved_by = %s, "
                " approved_at = %s, expires_at = %s, note = %s, updated_at = %s "
                " WHERE scope_key = %s AND endpoint_id = %s",
                (
                    approval.state.value,
                    approval.approved_by,
                    _naive(approval.approved_at),
                    _naive(approval.expires_at),
                    approval.note,
                    _naive(approval.updated_at),
                    approval.scope.scope_key,
                    approval.endpoint_id,
                ),
            )
        if changed == 0:
            raise ResourceNotFoundError("endpoint 不存在", endpoint_id=approval.endpoint_id)
        stored = self.get_endpoint(
            scope=approval.scope, endpoint_id=approval.endpoint_id
        )
        if stored is None:  # pragma: no cover - 刚更新
            raise ResourceNotFoundError("endpoint 更新后不可见")
        return stored

    def get_endpoint(
        self, *, scope: ResourceScope, endpoint_id: str
    ) -> EndpointApproval | None:
        sql = "SELECT * FROM platform_gateway_endpoints WHERE endpoint_id = %s AND tenant_id = %s"
        params: list[object] = [endpoint_id, scope.tenant]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project)
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, params)
        return None if row is None else _row_endpoint(row)

    def list_endpoints(
        self,
        *,
        scope: ResourceScope,
        include_revoked: bool = False,
        limit: int = PROTOCOL_LIST_LIMIT,
    ) -> tuple[EndpointApproval, ...]:
        if not 1 <= limit <= PROTOCOL_LIST_LIMIT:
            raise InvalidRequestError("limit 必须在 1..200", limit=limit)
        sql = "SELECT * FROM platform_gateway_endpoints WHERE tenant_id = %s"
        params: list[object] = [scope.tenant]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project)
        if not include_revoked:
            sql += " AND state <> %s"
            params.append(EndpointState.REVOKED.value)
        sql += " ORDER BY endpoint_id ASC LIMIT %s"
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, params)
        return tuple(_row_endpoint(row) for row in rows)

    # ------------------------------------------------------------------ 插件

    def create_manifest(
        self, manifest: PluginManifest, *, scope: ResourceScope
    ) -> PluginManifest:
        checksum = manifest_checksum(manifest)
        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                "SELECT plugin_id FROM platform_plugin_manifests "
                " WHERE scope_key = %s AND plugin_id = %s AND version = %s",
                (scope.scope_key, manifest.plugin_id, manifest.version),
            )
            if existing is not None:
                raise ConflictError(
                    "插件版本已登记",
                    plugin_id=manifest.plugin_id,
                    version=manifest.version,
                )
            moment = manifest.submitted_at
            self._db.execute(
                conn,
                "INSERT INTO platform_plugin_manifests "
                "(scope_key, tenant_id, project_id, plugin_id, version, kind, "
                " adapter, parser, schema_digest, image_digest, capabilities_json, "
                " command_names_json, profiles_json, source_license, "
                " manifest_checksum, status, reviewed_build, submitted_by, "
                " submitted_at, decided_by, decided_at, note, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                " %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    scope.scope_key,
                    scope.tenant,
                    scope.project,
                    manifest.plugin_id,
                    manifest.version,
                    manifest.kind.value,
                    manifest.adapter,
                    manifest.parser,
                    manifest.schema_digest,
                    manifest.image_digest,
                    json.dumps(
                        [item.model_dump(mode="json") for item in manifest.capabilities],
                        sort_keys=True,
                    ),
                    json.dumps(list(manifest.command_names), sort_keys=True),
                    json.dumps(list(manifest.profiles), sort_keys=True),
                    manifest.source_license,
                    checksum,
                    manifest.status.value,
                    int(manifest.reviewed_build),
                    manifest.submitted_by,
                    _naive(manifest.submitted_at),
                    manifest.decided_by,
                    _naive(manifest.decided_at),
                    manifest.note,
                    _naive(moment),
                    _naive(moment),
                ),
            )
        stored = self.get_manifest(
            scope=scope, plugin_id=manifest.plugin_id, version=manifest.version
        )
        if stored is None:  # pragma: no cover - 刚插入
            raise ResourceNotFoundError("插件写入后不可见")
        return stored

    def save_manifest(
        self, manifest: PluginManifest, *, scope: ResourceScope
    ) -> PluginManifest:
        """只更新审核状态；内容变化必须登记新版本。"""

        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_plugin_manifests SET status = %s, reviewed_build = %s, "
                " decided_by = %s, decided_at = %s, note = %s, updated_at = %s "
                " WHERE scope_key = %s AND plugin_id = %s AND version = %s",
                (
                    manifest.status.value,
                    int(manifest.reviewed_build),
                    manifest.decided_by,
                    _naive(manifest.decided_at),
                    manifest.note,
                    _naive(utcnow()),
                    scope.scope_key,
                    manifest.plugin_id,
                    manifest.version,
                ),
            )
        if changed == 0:
            raise ResourceNotFoundError(
                "插件不存在", plugin_id=manifest.plugin_id, version=manifest.version
            )
        stored = self.get_manifest(
            scope=scope, plugin_id=manifest.plugin_id, version=manifest.version
        )
        if stored is None:  # pragma: no cover - 刚更新
            raise ResourceNotFoundError("插件更新后不可见")
        return stored

    def get_manifest(
        self, *, scope: ResourceScope, plugin_id: str, version: str
    ) -> PluginManifest | None:
        sql = (
            "SELECT * FROM platform_plugin_manifests "
            " WHERE tenant_id = %s AND plugin_id = %s AND version = %s"
        )
        params: list[object] = [scope.tenant, plugin_id, version]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project)
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, params)
        return None if row is None else _row_manifest(row)

    def list_manifests(
        self,
        *,
        scope: ResourceScope,
        status: PluginStatus | None = None,
        limit: int = PROTOCOL_LIST_LIMIT,
    ) -> tuple[PluginManifest, ...]:
        if not 1 <= limit <= PROTOCOL_LIST_LIMIT:
            raise InvalidRequestError("limit 必须在 1..200", limit=limit)
        sql = "SELECT * FROM platform_plugin_manifests WHERE tenant_id = %s"
        params: list[object] = [scope.tenant]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project)
        if status is not None:
            sql += " AND status = %s"
            params.append(status.value)
        sql += " ORDER BY plugin_id ASC, version ASC LIMIT %s"
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, params)
        return tuple(_row_manifest(row) for row in rows)

    def scope_of_manifest(
        self, *, scope: ResourceScope, plugin_id: str, version: str
    ) -> ResourceScope | None:
        """条目实际所属作用域：项目级查询可能命中的是租户级登记。"""

        sql = (
            "SELECT tenant_id, project_id FROM platform_plugin_manifests"
            " WHERE tenant_id = %s AND plugin_id = %s AND version = %s"
        )
        params: list[object] = [scope.tenant, plugin_id, version]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project)
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, params)
        return None if row is None else _row_scope(row)

    # ------------------------------------------------------------------ 发布

    def create_release(
        self, release: ComponentRelease, *, scope: ResourceScope
    ) -> ComponentRelease:
        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                "SELECT release_id FROM platform_component_releases WHERE release_id = %s",
                (release.release_id,),
            )
            if existing is not None:
                raise ConflictError("发布已存在", release_id=release.release_id)
            self._db.execute(
                conn,
                "INSERT INTO platform_component_releases "
                "(release_id, scope_key, tenant_id, project_id, plugin_id, version, "
                " kind, image_digest, artifact_checksum, profiles_json, "
                " source_license, approved, approved_by, approved_at, created_by, "
                " created_at, note) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                " %s, %s, %s, %s)",
                (
                    release.release_id,
                    scope.scope_key,
                    scope.tenant,
                    scope.project,
                    release.plugin_id,
                    release.version,
                    release.kind.value,
                    release.image_digest,
                    release.artifact_checksum,
                    json.dumps(list(release.profiles), sort_keys=True),
                    release.source_license,
                    int(release.approved),
                    release.approved_by,
                    _naive(release.approved_at),
                    release.created_by,
                    _naive(release.created_at),
                    release.note,
                ),
            )
        stored = self.get_release(scope=scope, release_id=release.release_id)
        if stored is None:  # pragma: no cover - 刚插入
            raise ResourceNotFoundError("发布写入后不可见")
        return stored

    def save_release(
        self, release: ComponentRelease, *, scope: ResourceScope
    ) -> ComponentRelease:
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_component_releases SET approved = %s, approved_by = %s, "
                " approved_at = %s WHERE release_id = %s AND scope_key = %s",
                (
                    int(release.approved),
                    release.approved_by,
                    _naive(release.approved_at),
                    release.release_id,
                    scope.scope_key,
                ),
            )
        if changed == 0:
            raise ResourceNotFoundError("发布不存在", release_id=release.release_id)
        stored = self.get_release(scope=scope, release_id=release.release_id)
        if stored is None:  # pragma: no cover - 刚更新
            raise ResourceNotFoundError("发布更新后不可见")
        return stored

    def get_release(
        self, *, scope: ResourceScope, release_id: str
    ) -> ComponentRelease | None:
        sql = (
            "SELECT * FROM platform_component_releases "
            " WHERE release_id = %s AND tenant_id = %s"
        )
        params: list[object] = [release_id, scope.tenant]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project)
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, params)
        return None if row is None else _row_release(row)

    def scope_of_release(
        self, *, scope: ResourceScope, release_id: str
    ) -> ResourceScope | None:
        """发布实际所属作用域：批准必须更新条目自身那一行。"""

        sql = (
            "SELECT tenant_id, project_id FROM platform_component_releases"
            " WHERE release_id = %s AND tenant_id = %s"
        )
        params: list[object] = [release_id, scope.tenant]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project)
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, params)
        return None if row is None else _row_scope(row)

    def list_releases(
        self,
        *,
        scope: ResourceScope,
        plugin_id: str | None = None,
        limit: int = PROTOCOL_LIST_LIMIT,
    ) -> tuple[ComponentRelease, ...]:
        if not 1 <= limit <= PROTOCOL_LIST_LIMIT:
            raise InvalidRequestError("limit 必须在 1..200", limit=limit)
        sql = "SELECT * FROM platform_component_releases WHERE tenant_id = %s"
        params: list[object] = [scope.tenant]
        if scope.level is ResourceLevel.TENANT:
            sql += " AND project_id IS NULL"
        else:
            sql += " AND (project_id IS NULL OR project_id = %s)"
            params.append(scope.project)
        if plugin_id is not None:
            sql += " AND plugin_id = %s"
            params.append(plugin_id)
        sql += " ORDER BY created_at DESC LIMIT %s"
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, params)
        return tuple(_row_release(row) for row in rows)


__all__ = ["PROTOCOL_LIST_LIMIT", "ProtocolStore"]
