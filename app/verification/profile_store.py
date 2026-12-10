"""Simulator Profile 的 MySQL 存储（unified_15 的两张 profile 表）。

约定与 :class:`~app.verification.workflow_store.VerificationWorkflowStore` 一致：
head 行做 CAS、版本行只追加、读路径校 checksum，不一致一律完整性错误。

不得越过的边界：

* head 的 ``version``（bigint）是 CAS 计数器，``checksum`` 是 head 正文摘要；
  两者的职责分开，改默认指针会推进 ``version`` 但不改变版本内容；
* 版本行的 ``checksum`` 只覆盖 spec 正文，``UNIQUE(profile_id, checksum)`` 因此
  是**内容去重**：重复提交同一份配置回放既有版本，不催生新版本号；
* 归档（``archived``）替代物理删除，历史 Run 引用的版本行永不级联清除；
* 本模块只做 SQL，不解析工具、不访问 MinIO。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pymysql

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    PreconditionFailedError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.verification.profile_models import (
    ProfileStatus,
    ProfileVersionRecord,
    SimulatorProfileRecord,
    SimulatorProfileSpec,
    VersionStatus,
    profile_head_digest,
)

_PROFILE_COLUMNS = (
    "profile_id,scope_key,name,display_name,description,status,default_version,head_version,"
    "version,checksum,created_by,created_at,updated_by,updated_at"
)
_VERSION_COLUMNS = (
    "profile_version_id,profile_id,scope_key,version,simulator,hdl_standard,config_json,"
    "capabilities_json,resources_json,status,checksum,message,created_by,created_at"
)


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


def _aware(value: datetime | None) -> datetime:
    if value is None:
        raise ArtifactIntegrityError("Simulator Profile 行时间字段缺失")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _json_object(raw: object, *, label: str) -> dict[str, Any]:
    try:
        value = json.loads(str(raw))
    except ValueError as exc:
        raise ArtifactIntegrityError(f"{label} 不是合法 JSON") from exc
    if not isinstance(value, dict):
        raise ArtifactIntegrityError(f"{label} 结构非法")
    return value


def _profile(row: dict[str, Any], scope: ResourceScope) -> SimulatorProfileRecord:
    status = str(row["status"])
    if status not in tuple(item.value for item in ProfileStatus):
        raise ArtifactIntegrityError("Simulator Profile 状态不在允许列表")
    try:
        record = SimulatorProfileRecord(
            profile_id=str(row["profile_id"]),
            scope=scope,
            name=str(row["name"]),
            display_name=str(row["display_name"]),
            description=str(row["description"]),
            status=ProfileStatus(status),
            default_version=int(row["default_version"]),
            head_version=int(row["head_version"]),
            version=int(row["version"]),
            checksum=str(row["checksum"]),
            created_by=str(row["created_by"]),
            created_at=_aware(row["created_at"]),
            updated_by=str(row["updated_by"]),
            updated_at=_aware(row["updated_at"]),
        )
    except ValueError as exc:
        # 数据库行不自洽是存储完整性事故（统一 500），不能当成用户请求错误回 422。
        raise ArtifactIntegrityError(f"Simulator Profile head 不自洽: {exc}") from exc
    return record


def _version(row: dict[str, Any], scope: ResourceScope) -> ProfileVersionRecord:
    spec = SimulatorProfileSpec.model_validate(_json_object(row["config_json"], label="profile 正文"))
    checksum = str(row["checksum"])
    if spec.checksum != checksum:
        raise ArtifactIntegrityError("profile 版本正文与登记 checksum 不一致")
    status = str(row["status"])
    if status not in tuple(item.value for item in VersionStatus):
        raise ArtifactIntegrityError("profile 版本状态不在允许列表")
    try:
        record = ProfileVersionRecord(
            profile_version_id=str(row["profile_version_id"]),
            profile_id=str(row["profile_id"]),
            scope=scope,
            version=int(row["version"]),
            spec=spec,
            simulator=str(row["simulator"]),
            hdl_standard=str(row["hdl_standard"]),
            capabilities=_json_object(row["capabilities_json"], label="profile 能力快照"),
            resources=_json_object(row["resources_json"], label="profile 资源快照"),
            status=VersionStatus(status),
            checksum=checksum,
            message=str(row["message"]),
            created_by=str(row["created_by"]),
            created_at=_aware(row["created_at"]),
        )
    except ValueError as exc:
        raise ArtifactIntegrityError(f"profile 版本行不自洽: {exc}") from exc
    return record


def _is_duplicate(exc: BaseException) -> bool:
    """唯一键冲突。

    ``PlatformDatabase.execute()`` 已经把 ``pymysql.MySQLError`` 包装成
    :class:`StorageBackendError`，因此必须沿 ``__cause__`` 链找原始错误码，
    否则 1062 会被当成存储事故上报。
    """

    current: BaseException | None = exc
    while current is not None:
        if (isinstance(current, pymysql.err.IntegrityError) and current.args
                and int(current.args[0]) == 1062):
            return True
        current = current.__cause__
    return False


class SimulatorProfileStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_unified_schema()

    # ---------------------------------------------------------------- 读取

    def get(
        self, *, scope: ResourceScope, profile_id: str
    ) -> SimulatorProfileRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_PROFILE_COLUMNS} FROM platform_simulator_profiles "
                "WHERE profile_id=%s AND scope_key=%s",
                (profile_id, scope.scope_key),
            )
        return None if row is None else _profile(row, scope)

    def require(
        self, *, scope: ResourceScope, profile_id: str
    ) -> SimulatorProfileRecord:
        record = self.get(scope=scope, profile_id=profile_id)
        if record is None:
            # 跨 scope 与不存在都给同一个 404，不透露归属。
            raise ResourceNotFoundError("Simulator Profile 不存在", profile_id=profile_id)
        return record

    def get_by_name(
        self, *, scope: ResourceScope, name: str
    ) -> SimulatorProfileRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_PROFILE_COLUMNS} FROM platform_simulator_profiles "
                "WHERE scope_key=%s AND name=%s",
                (scope.scope_key, name),
            )
        return None if row is None else _profile(row, scope)

    def list(
        self,
        *,
        scope: ResourceScope,
        status: ProfileStatus | None = None,
        limit: int = 50,
        before_updated_at: datetime | None = None,
        before_profile_id: str | None = None,
        include_ancestors: bool = False,
    ) -> tuple[SimulatorProfileRecord, ...]:
        """按 ``(updated_at, profile_id)`` 倒序 keyset 分页；不用截断页冒充全量。"""

        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        if (before_updated_at is None) != (before_profile_id is None):
            raise InvalidRequestError("游标必须同时给出 updated_at 与 profile_id")
        keys = (scope.scope_key,) if not include_ancestors else scope.ancestor_keys
        placeholders = ",".join(["%s"] * len(keys))
        sql = [
            f"SELECT {_PROFILE_COLUMNS} FROM platform_simulator_profiles",
            f"WHERE scope_key IN ({placeholders})",
        ]
        params: list[object] = list(keys)
        if status is not None:
            sql.append("AND status=%s")
            params.append(status.value)
        if before_updated_at is not None and before_profile_id is not None:
            sql.append("AND (updated_at, profile_id) < (%s, %s)")
            params.extend((_naive(before_updated_at), before_profile_id))
        sql.append("ORDER BY updated_at DESC, profile_id DESC LIMIT %s")
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, " ".join(sql), tuple(params))
        return tuple(_profile(row, scope) for row in rows)

    def get_version(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        profile_version_id: str | None = None,
        version: int | None = None,
    ) -> ProfileVersionRecord | None:
        if (profile_version_id is None) == (version is None):
            raise InvalidRequestError("必须且只能指定 profile_version_id 或 version")
        column = "profile_version_id" if profile_version_id is not None else "version"
        value = profile_version_id if profile_version_id is not None else version
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_VERSION_COLUMNS} FROM platform_simulator_profile_versions "
                f"WHERE {column}=%s AND profile_id=%s AND scope_key=%s",
                (value, profile_id, scope.scope_key),
            )
        return None if row is None else _version(row, scope)

    def find_version(
        self, *, scope: ResourceScope, profile_version_id: str
    ) -> ProfileVersionRecord | None:
        """按版本 ID 反查：Plan 完整输入只存 ``profile_version_id``，
        再存一份 ``profile_id`` 就是同一个事实的两个副本，会漂移。
        """

        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_VERSION_COLUMNS} FROM platform_simulator_profile_versions "
                "WHERE profile_version_id=%s AND scope_key=%s",
                (profile_version_id, scope.scope_key),
            )
        return None if row is None else _version(row, scope)

    def list_versions(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        limit: int = 50,
        before_version: int | None = None,
    ) -> tuple[ProfileVersionRecord, ...]:
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        clause = "" if before_version is None else " AND version < %s"
        params: tuple[object, ...] = (
            (profile_id, scope.scope_key, before_version, limit)
            if before_version is not None
            else (profile_id, scope.scope_key, limit)
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                f"SELECT {_VERSION_COLUMNS} FROM platform_simulator_profile_versions "
                f"WHERE profile_id=%s AND scope_key=%s{clause} "
                "ORDER BY version DESC LIMIT %s",
                params,
            )
        return tuple(_version(row, scope) for row in rows)

    # ---------------------------------------------------------------- 写入

    def create(
        self,
        *,
        scope: ResourceScope,
        name: str,
        display_name: str,
        description: str,
        spec: SimulatorProfileSpec,
        simulator: str,
        capabilities: dict[str, Any],
        resources: dict[str, Any],
        actor: str,
        now: datetime,
        message: str = "",
    ) -> tuple[SimulatorProfileRecord, ProfileVersionRecord]:
        """建 profile 与版本 1 在同一事务里落地，默认指针直接指向版本 1。"""

        self._check_meta(name=name, display_name=display_name, description=description)
        profile_id = uuid4().hex
        head_checksum = profile_head_digest(
            name=name, display_name=display_name, description=description,
            status=ProfileStatus.ACTIVE, default_version=1, head_version=1,
        )
        try:
            with self._db.transaction() as conn:
                self._db.execute(
                    conn,
                    "INSERT INTO platform_simulator_profiles "
                    "(profile_id,scope_key,name,display_name,description,status,default_version,"
                    "head_version,version,checksum,created_by,created_at,updated_by,updated_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (profile_id, scope.scope_key, name, display_name, description,
                     ProfileStatus.ACTIVE.value, 1, 1, 1, head_checksum, actor, _naive(now),
                     actor, _naive(now)),
                )
                self._insert_version(
                    conn, scope=scope, profile_id=profile_id, version=1, spec=spec,
                    simulator=simulator, capabilities=capabilities, resources=resources,
                    message=message or "初始版本", actor=actor, now=now,
                )
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                raise ConflictError(
                    "该作用域下已存在同名 Simulator Profile", name=name
                ) from exc
            if isinstance(exc, StorageBackendError):
                raise
            raise StorageBackendError("创建 Simulator Profile 失败", error=str(exc)) from exc
        created = self.require(scope=scope, profile_id=profile_id)
        version = self.get_version(scope=scope, profile_id=profile_id, version=1)
        if version is None:  # pragma: no cover - 同事务写入后必然可见
            raise ArtifactIntegrityError("Simulator Profile 版本行缺失")
        return created, version

    def add_version(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        spec: SimulatorProfileSpec,
        simulator: str,
        capabilities: dict[str, Any],
        resources: dict[str, Any],
        expected_version: int,
        actor: str,
        now: datetime,
        message: str = "",
        set_default: bool = True,
    ) -> tuple[ProfileVersionRecord, bool]:
        """追加不可变版本；正文与既有版本相同则幂等回放（不催生空版本）。"""

        if len(message) > 500:
            raise InvalidRequestError("版本说明最长 500 字符")
        with self._db.transaction() as conn:
            record = self._lock_head(conn, scope=scope, profile_id=profile_id)
            if record.version != expected_version:
                raise PreconditionFailedError(
                    "Simulator Profile 已被他人修改",
                    expected_version=expected_version,
                    actual_version=record.version,
                )
            existing = self._db.fetch_one(
                conn,
                "SELECT profile_version_id,version FROM platform_simulator_profile_versions "
                "WHERE profile_id=%s AND scope_key=%s AND checksum=%s",
                (profile_id, scope.scope_key, spec.checksum),
            )
            if existing is not None:
                version_no = int(existing["version"])
                if set_default and version_no != record.default_version:
                    self._bump_head(conn, record, scope=scope, default_version=version_no,
                                    head_version=record.head_version, actor=actor, now=now)
                # 锁内读回：另开连接会在 head 行锁未释放时拿到旧快照。
                return self._read_version(
                    conn, scope=scope, profile_id=profile_id, version=version_no
                ), False
            version_no = record.head_version + 1
            self._insert_version(
                conn, scope=scope, profile_id=profile_id, version=version_no, spec=spec,
                simulator=simulator, capabilities=capabilities, resources=resources,
                message=message, actor=actor, now=now,
            )
            self._bump_head(
                conn, record, scope=scope,
                default_version=version_no if set_default else record.default_version,
                head_version=version_no, actor=actor, now=now,
            )
        created = self.get_version(scope=scope, profile_id=profile_id, version=version_no)
        if created is None:  # pragma: no cover
            raise ArtifactIntegrityError("Simulator Profile 版本写入后不可见")
        return created, True

    def patch(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        expected_version: int,
        actor: str,
        now: datetime,
        display_name: str | None = None,
        description: str | None = None,
        status: ProfileStatus | None = None,
        default_version: int | None = None,
    ) -> SimulatorProfileRecord:
        """只改元数据/状态/默认指针；正文变化必须走 :meth:`add_version`。"""

        with self._db.transaction() as conn:
            record = self._lock_head(conn, scope=scope, profile_id=profile_id)
            if record.version != expected_version:
                raise PreconditionFailedError(
                    "Simulator Profile 已被他人修改",
                    expected_version=expected_version,
                    actual_version=record.version,
                )
            next_display = record.display_name if display_name is None else display_name
            next_description = record.description if description is None else description
            next_status = record.status if status is None else status
            next_default = record.default_version if default_version is None else default_version
            self._check_meta(
                name=record.name, display_name=next_display, description=next_description
            )
            if record.status is ProfileStatus.ARCHIVED and next_status is not ProfileStatus.ARCHIVED:
                raise ConflictError("已归档的 Simulator Profile 不能重新启用")
            if next_default:
                # 默认指针必须指向**已存在且未退役**的版本：空头指针会让
                # Verify 预检拿到一个不存在的配方，宁可拒绝也不能猜。
                target = self._db.fetch_one(
                    conn,
                    "SELECT status FROM platform_simulator_profile_versions "
                    "WHERE profile_id=%s AND scope_key=%s AND version=%s",
                    (profile_id, scope.scope_key, next_default),
                )
                if target is None:
                    raise InvalidRequestError("默认版本指针指向不存在的版本")
                if str(target["status"]) != VersionStatus.ACTIVE.value:
                    raise ConflictError("默认版本指针不能指向已退役版本")
            if next_default > record.head_version:
                raise InvalidRequestError("默认版本指针不得越过 head")
            self._bump_head(
                conn, record, scope=scope, default_version=next_default,
                head_version=record.head_version, actor=actor, now=now,
                display_name=next_display, description=next_description, status=next_status,
            )
        updated = self.require(scope=scope, profile_id=profile_id)
        return updated

    def set_version_status(
        self,
        *,
        scope: ResourceScope,
        profile_id: str,
        version: int,
        status: VersionStatus,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> ProfileVersionRecord:
        """退役/恢复版本正文不变，只改状态位，并推进 head 的 CAS 计数。"""

        with self._db.transaction() as conn:
            record = self._lock_head(conn, scope=scope, profile_id=profile_id)
            if record.version != expected_version:
                raise PreconditionFailedError(
                    "Simulator Profile 已被他人修改",
                    expected_version=expected_version,
                    actual_version=record.version,
                )
            row = self._db.fetch_one(
                conn,
                f"SELECT {_VERSION_COLUMNS} FROM platform_simulator_profile_versions "
                "WHERE profile_id=%s AND scope_key=%s AND version=%s",
                (profile_id, scope.scope_key, version),
            )
            if row is None:
                raise ResourceNotFoundError("Simulator Profile 版本不存在", version=version)
            if status is VersionStatus.ACTIVE and record.default_version == version:
                raise ConflictError("默认版本不能直接恢复，请先切换默认指针")
            if record.default_version == version and status is VersionStatus.RETIRED:
                raise ConflictError("默认版本必须先改指向其他版本才能退役")
            if str(row["status"]) == status.value:
                return _version(row, scope)
            self._db.execute(
                conn,
                "UPDATE platform_simulator_profile_versions SET status=%s "
                "WHERE profile_version_id=%s AND profile_id=%s AND scope_key=%s",
                (status.value, str(row["profile_version_id"]), profile_id, scope.scope_key),
            )
            self._bump_head(
                conn, record, scope=scope, default_version=record.default_version,
                head_version=record.head_version, actor=actor, now=now,
            )
        fetched = self.get_version(scope=scope, profile_id=profile_id, version=version)
        if fetched is None:  # pragma: no cover
            raise ArtifactIntegrityError("Simulator Profile 版本状态更新后不可见")
        return fetched

    # ---------------------------------------------------------------- 内部

    def _lock_head(
        self, conn: Any, *, scope: ResourceScope, profile_id: str
    ) -> SimulatorProfileRecord:
        row = self._db.fetch_one(
            conn,
            f"SELECT {_PROFILE_COLUMNS} FROM platform_simulator_profiles "
            "WHERE profile_id=%s AND scope_key=%s FOR UPDATE",
            (profile_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError("Simulator Profile 不存在", profile_id=profile_id)
        return _profile(row, scope)

    def _read_version(
        self, conn: Any, *, scope: ResourceScope, profile_id: str, version: int
    ) -> ProfileVersionRecord:
        """在调用方事务内读回版本行（不得另开连接）。"""

        row = self._db.fetch_one(
            conn,
            f"SELECT {_VERSION_COLUMNS} FROM platform_simulator_profile_versions "
            "WHERE profile_id=%s AND scope_key=%s AND version=%s",
            (profile_id, scope.scope_key, version),
        )
        if row is None:
            raise ArtifactIntegrityError("Simulator Profile 版本行缺失")
        return _version(row, scope)

    def _bump_head(
        self,
        conn: Any,
        record: SimulatorProfileRecord,
        *,
        scope: ResourceScope,
        default_version: int,
        head_version: int,
        actor: str,
        now: datetime,
        display_name: str | None = None,
        description: str | None = None,
        status: ProfileStatus | None = None,
    ) -> SimulatorProfileRecord:
        updated = SimulatorProfileRecord(
            profile_id=record.profile_id, scope=scope, name=record.name,
            display_name=record.display_name if display_name is None else display_name,
            description=record.description if description is None else description,
            status=record.status if status is None else status,
            default_version=default_version, head_version=head_version,
            version=record.version + 1,
            checksum=profile_head_digest(
                name=record.name,
                display_name=record.display_name if display_name is None else display_name,
                description=record.description if description is None else description,
                status=record.status if status is None else status,
                default_version=default_version, head_version=head_version,
            ),
            created_by=record.created_by,
            created_at=record.created_at, updated_by=actor, updated_at=now,
        )
        self._db.execute(
            conn,
            "UPDATE platform_simulator_profiles SET display_name=%s,description=%s,status=%s,"
            "default_version=%s,head_version=%s,version=%s,checksum=%s,updated_by=%s,"
            "updated_at=%s WHERE profile_id=%s AND scope_key=%s AND version=%s",
            (updated.display_name, updated.description, str(updated.status),
             updated.default_version, updated.head_version, updated.version,
             updated.expected_checksum, actor, _naive(now), record.profile_id,
             scope.scope_key, record.version),
        )
        return updated

    def _insert_version(
        self,
        conn: Any,
        *,
        scope: ResourceScope,
        profile_id: str,
        version: int,
        spec: SimulatorProfileSpec,
        simulator: str,
        capabilities: dict[str, Any],
        resources: dict[str, Any],
        message: str,
        actor: str,
        now: datetime,
    ) -> ProfileVersionRecord:
        profile_version_id = uuid4().hex
        self._db.execute(
            conn,
            "INSERT INTO platform_simulator_profile_versions "
            "(profile_version_id,profile_id,scope_key,version,simulator,hdl_standard,config_json,"
            "capabilities_json,resources_json,status,checksum,message,created_by,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (profile_version_id, profile_id, scope.scope_key, version, simulator,
             spec.hdl_standard,
             json.dumps(spec.payload(), ensure_ascii=False, sort_keys=True, separators=(",", ":")),
             json.dumps(capabilities, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
             json.dumps(resources, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
             VersionStatus.ACTIVE.value, spec.checksum, message[:500], actor, _naive(now)),
        )
        return ProfileVersionRecord(
            profile_version_id=profile_version_id, profile_id=profile_id, scope=scope,
            version=version, spec=spec, simulator=simulator, hdl_standard=spec.hdl_standard,
            capabilities=capabilities, resources=resources, status=VersionStatus.ACTIVE,
            checksum=spec.checksum, message=message[:500], created_by=actor,
            created_at=_aware(now),
        )

    @staticmethod
    def _check_meta(*, name: str, display_name: str, description: str) -> None:
        if not 1 <= len(display_name) <= 128:
            raise InvalidRequestError("display_name 必须是 1..128 字符")
        if len(description) > 2000:
            raise InvalidRequestError("description 最长 2000 字符")
        if not 1 <= len(name) <= 64:
            raise InvalidRequestError("name 必须是 1..64 字符")


__all__ = ["SimulatorProfileStore"]
