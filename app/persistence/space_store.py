"""空间与成员管理（A 批）：团队 / 项目 / 个人工作区。

* 创建操作都先校验父级存在，避免出现孤儿工作区；
* 成员关系以 ``(subject, scope_key)`` 唯一，重复授予执行更新（显式、可审计）；
* 工作区可见性只能通过显式接口在私有/共享之间切换，且必须由调用方先完成
  所有者或管理员授权（本层不做身份判断）；
* 个人工作区默认私有，发布共享后项目成员可见，但个人内容不会自动全部公开。
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.errors import (
    ConfigurationError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.observability.logging import get_logger
from app.persistence.platform_db import (
    SCOPE_KEY_LENGTH,
    SUBJECT_LENGTH,
    PlatformDatabase,
)
from app.security.authorization import WorkspaceVisibility
from app.security.identity import RoleBinding
from app.security.scope import SUBJECT_PATTERN, ResourceScope, Role, role_at_least

logger = get_logger("persistence.space_store")

DEFAULT_VISIBILITY = WorkspaceVisibility.PRIVATE

#: 成员来源：人工授予 / IdP 组映射（登录时整批刷新）。
MEMBERSHIP_SOURCE_MANUAL = "manual"
MEMBERSHIP_SOURCE_IDP = "idp_group"
MEMBERSHIP_SOURCES = frozenset({MEMBERSHIP_SOURCE_MANUAL, MEMBERSHIP_SOURCE_IDP})


def _now() -> datetime:
    return datetime.now(UTC)


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


class MembershipView(BaseModel):
    """一条成员关系；``source`` 区分人工授予与 IdP 组映射。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject: str
    role: Role
    source: str
    scope_key: str

    def describe(self) -> dict[str, object]:
        return {
            "subject": self.subject,
            "role": self.role.value,
            "source": self.source,
            "scope": self.scope_key,
        }


class SpaceView(BaseModel):
    """前端空间切换器所需的最小视图。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant: str
    tenant_name: str = ""
    project: str | None = None
    project_name: str | None = None
    workspace: str | None = None
    workspace_name: str | None = None
    owner: str | None = None
    visibility: WorkspaceVisibility | None = None
    role: Role

    @property
    def scope_key(self) -> str:
        return f"{self.tenant}/{self.project or ''}/{self.workspace or ''}"

    def describe(self) -> dict[str, object]:
        return {
            "tenant": self.tenant,
            "tenant_name": self.tenant_name,
            "project": self.project,
            "project_name": self.project_name,
            "workspace": self.workspace,
            "workspace_name": self.workspace_name,
            "owner": self.owner,
            "visibility": None if self.visibility is None else self.visibility.value,
            "role": self.role.value,
        }


class SpaceAdminStore:
    """团队/项目/工作区与成员关系的最小管理面。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 创建

    def create_tenant(self, tenant: str, display_name: str) -> None:
        scope = ResourceScope.tenant_scope(tenant)
        name = (display_name or "").strip() or tenant
        if len(name) > 200:
            raise ConfigurationError("团队名称过长")
        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                "SELECT tenant_id FROM platform_tenants WHERE tenant_id = %s FOR UPDATE",
                (scope.tenant,),
            )
            if existing is not None:
                raise ConflictError("团队已存在", tenant=scope.tenant)
            self._db.execute(
                conn,
                "INSERT INTO platform_tenants (tenant_id, display_name, created_at) "
                "VALUES (%s, %s, %s)",
                (scope.tenant, name, _naive(_now())),
            )

    def create_project(self, tenant: str, project: str, display_name: str, *, connection: Any = None) -> None:
        scope = ResourceScope.project_scope(tenant, project)
        name = (display_name or "").strip() or scope.project
        if len(name) > 200:
            raise ConfigurationError("项目名称过长")
        with (nullcontext(connection) if connection is not None else self._db.transaction()) as conn:
            parent = self._db.fetch_one(
                conn,
                "SELECT tenant_id FROM platform_tenants WHERE tenant_id = %s FOR UPDATE",
                (scope.tenant,),
            )
            if parent is None:
                raise ResourceNotFoundError("团队不存在", tenant=scope.tenant)
            existing = self._db.fetch_one(
                conn,
                "SELECT project_id FROM platform_projects "
                "WHERE tenant_id = %s AND project_id = %s FOR UPDATE",
                (scope.tenant, scope.project),
            )
            if existing is not None:
                raise ConflictError("项目已存在", project=scope.scope_key)
            self._db.execute(
                conn,
                "INSERT INTO platform_projects "
                "(tenant_id, project_id, display_name, created_at) VALUES (%s, %s, %s, %s)",
                (scope.tenant, scope.project, name, _naive(_now())),
            )

    def create_workspace(
        self,
        tenant: str,
        project: str,
        workspace: str,
        owner: str,
        display_name: str,
        visibility: WorkspaceVisibility = DEFAULT_VISIBILITY,
        *, bind_owner: bool = False, connection: Any = None,
    ) -> ResourceScope:
        scope = ResourceScope.workspace_scope(tenant, project, workspace, default_workspace_owner(owner))
        name = (display_name or "").strip() or scope.workspace
        if len(name) > 200:
            raise ConfigurationError("工作区名称过长")
        with (nullcontext(connection) if connection is not None else self._db.transaction()) as conn:
            parent = self._db.fetch_one(
                conn,
                "SELECT project_id FROM platform_projects "
                "WHERE tenant_id = %s AND project_id = %s FOR UPDATE",
                (scope.tenant, scope.project),
            )
            if parent is None:
                raise ResourceNotFoundError("项目不存在", project=scope.scope_key)
            from app.persistence.project_retention import require_active

            require_active(self._db, conn, scope)
            existing = self._db.fetch_one(
                conn,
                "SELECT workspace_id FROM platform_workspaces "
                "WHERE tenant_id = %s AND project_id = %s AND workspace_id = %s FOR UPDATE",
                (scope.tenant, scope.project, scope.workspace),
            )
            if existing is not None:
                raise ConflictError("工作区已存在", workspace=scope.scope_key)
            self._db.execute(
                conn,
                "INSERT INTO platform_workspaces "
                "(tenant_id, project_id, workspace_id, owner_subject, visibility, "
                " display_name, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    scope.tenant,
                    scope.project,
                    scope.workspace,
                    scope.owner,
                    visibility.value,
                    name,
                    _naive(_now()),
                ),
            )
            if bind_owner:
                self.upsert_membership(owner, scope, Role.DEVELOPER, connection=conn)
        return scope

    # ------------------------------------------------------------------ 成员

    def upsert_membership(
        self,
        subject: str,
        scope: ResourceScope,
        role: Role,
        *,
        source: str = MEMBERSHIP_SOURCE_MANUAL,
        connection: Any = None,
    ) -> bool:
        """授予/更新成员角色；返回是否新建。

        ``source`` 区分人工授予与 IdP 组映射：``idp_group`` 的绑定在每次登录
        回调时整批刷新，人工绑定不会被组映射覆盖或删除。
        """

        try:
            RoleBinding(scope=scope, role=role)
        except ValueError as exc:
            raise InvalidRequestError("角色与作用域层级不兼容", error=str(exc)) from exc
        if not subject.startswith(("user:", "service:")) or len(subject) > SUBJECT_LENGTH:
            raise InvalidRequestError("成员主体标识非法", subject=subject)
        if source not in MEMBERSHIP_SOURCES:
            raise InvalidRequestError("成员来源非法", source=source)
        moment = _naive(_now())
        sql = """
            INSERT INTO platform_memberships
                (subject, scope_key, scope_level, tenant_id, project_id, workspace_id,
                 role, source, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE role = VALUES(role), source = VALUES(source),
                                    updated_at = VALUES(updated_at)
        """
        params = (
            subject,
            scope.scope_key,
            scope.level.value,
            scope.tenant,
            scope.project,
            scope.workspace,
            role.value,
            source,
            moment,
            moment,
        )
        with (nullcontext(connection) if connection is not None else self._db.transaction()) as conn:
            existing = self.membership(subject, scope, connection=conn)
            if existing is not None and existing.source != source:
                raise ConflictError("不能覆盖其他来源的授权")
            affected = self._db.execute(conn, sql, params)
        # MySQL: 1=insert, 2=update, 0=无变化
        return affected == 1

    def replace_idp_bindings(self, subject: str, bindings: Sequence[RoleBinding], *, connection: Any = None) -> int:
        """用本次登录解析出的组映射整体替换该主体的 ``idp_group`` 绑定。

        同一事务内先删除旧组绑定再插入新绑定：IdP 侧移除组后，下一次登录立即
        失去对应权限（不保留历史残留）。人工绑定（``manual``）不受影响。
        """

        if not subject.startswith("user:") or len(subject) > SUBJECT_LENGTH:
            raise ConfigurationError("IdP 组绑定只适用于用户主体", subject=subject)
        from app.security.oidc import distinct_bindings

        try:
            bindings = distinct_bindings(tuple(bindings))
        except ValueError as exc:
            raise ConfigurationError("组授权规则冲突") from exc
        moment = _naive(_now())
        rows: list[tuple[Any, ...]] = []
        for binding in bindings:
            scope = binding.scope
            if len(scope.scope_key) > SCOPE_KEY_LENGTH:
                raise ConfigurationError("作用域键超出数据库列长度", key=scope.scope_key)
            rows.append(
                (
                    subject,
                    scope.scope_key,
                    scope.level.value,
                    scope.tenant,
                    scope.project,
                    scope.workspace,
                    # Existing configurations cannot bypass the owner's manual write grant.
                    Role.VIEWER.value if scope.workspace else binding.role.value,
                    MEMBERSHIP_SOURCE_IDP,
                    moment,
                    moment,
                )
            )
        insert_sql = """
            INSERT INTO platform_memberships
                (subject, scope_key, scope_level, tenant_id, project_id, workspace_id,
                 role, source, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE role = IF(source='manual', role, VALUES(role)),
                                    updated_at = IF(source='manual', updated_at, VALUES(updated_at)),
                                    source = IF(source='manual', source, VALUES(source))
        """
        with (nullcontext(connection) if connection is not None else self._db.transaction()) as conn:
            from app.persistence.identity_store import MySQLDirectory

            directory = MySQLDirectory(self._db, connection=conn)
            for binding in bindings:
                if not directory.scope_exists(binding.scope):
                    raise ConfigurationError("组授权范围不存在或工作区所有者不匹配")
            self._db.execute(
                conn,
                "DELETE FROM platform_memberships WHERE subject = %s AND source = %s",
                (subject, MEMBERSHIP_SOURCE_IDP),
            )
            for row in rows:
                self._db.execute(conn, insert_sql, row)
        logger.info(
            "idp bindings refreshed",
            extra={"subject": subject, "bindings": len(rows)},
        )
        return len(rows)

    def remove_membership(self, subject: str, scope: ResourceScope, *, connection: Any = None) -> bool:
        sql = "DELETE FROM platform_memberships WHERE subject = %s AND scope_key = %s AND source = 'manual'"
        with (nullcontext(connection) if connection is not None else self._db.transaction()) as conn:
            return bool(self._db.execute(conn, sql, (subject, scope.scope_key)))

    def membership(self, subject: str, scope: ResourceScope, *, connection: Any = None) -> MembershipView | None:
        """取单个成员关系；不存在返回 ``None``（不区分“不存在”与“不可见”）。"""

        sql = (
            "SELECT subject, role, source, scope_key FROM platform_memberships "
            "WHERE subject = %s AND scope_key = %s" + (" FOR UPDATE" if connection is not None else "")
        )
        with (nullcontext(connection) if connection is not None else self._db.transaction()) as conn:
            row = self._db.fetch_one(conn, sql, (subject, scope.scope_key))
        if row is None:
            return None
        try:
            return MembershipView(
                subject=str(row["subject"]),
                role=Role(str(row["role"])),
                source=str(row["source"]),
                scope_key=str(row["scope_key"]),
            )
        except ValueError:
            logger.warning("invalid membership row", extra={"subject": subject})
            return None

    def list_members(self, scope: ResourceScope) -> tuple[MembershipView, ...]:
        """列出某作用域上的直接成员（不展开继承的上级绑定）。"""

        sql = (
            "SELECT subject, IF(source='idp_group' AND workspace_id IS NOT NULL, 'viewer', role) AS role, "
            "source, scope_key FROM platform_memberships WHERE scope_key = %s ORDER BY subject"
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, (scope.scope_key,))
        items: list[MembershipView] = []
        for row in rows:
            try:
                items.append(
                    MembershipView(
                        subject=str(row["subject"]),
                        role=Role(str(row["role"])),
                        source=str(row["source"]),
                        scope_key=str(row["scope_key"]),
                    )
                )
            except ValueError:
                logger.warning("skip invalid membership", extra={"scope": scope.scope_key})
        return tuple(items)

    # ------------------------------------------------------------------ 可见性

    def set_workspace_visibility(
        self, scope: ResourceScope, visibility: WorkspaceVisibility
    ) -> None:
        """把私有/共享工作区的可见性设为目标值；重复设为同一个值仍然成功。

        幂等与否只能靠“先读现状”得到：pymysql 未启用 ``CLIENT.FOUND_ROWS``，
        ``cursor.rowcount`` 报的是 **changed rows**，同值 UPDATE 恒为 0。以前直接
        拿它当“是否命中行”用，于是对已经是 shared 的工作区再设一次 shared 会被误
        判成“工作区不存在”而 404。这里不在全局启用 FOUND_ROWS——那会让库里每一处
        ``execute()`` 返回值的含义一起漂移。

        SELECT 与 UPDATE 必须在同一个连接、同一个事务里：锁只在事务内有效，隔开就
        变成“先检查后写”的竞态。``owner_subject`` 条件保留作纵深防御：即使调用方
        传入的 scope 归属不对，也绝不会改到他人的工作区行。
        """

        if not scope.executable:
            raise ResourceNotFoundError("只有工作区可以设置可见性")
        select_sql = """
            SELECT visibility FROM platform_workspaces
             WHERE tenant_id = %s AND project_id = %s AND workspace_id = %s
               AND owner_subject = %s
             FOR UPDATE
        """
        update_sql = """
            UPDATE platform_workspaces
               SET visibility = %s
             WHERE tenant_id = %s AND project_id = %s AND workspace_id = %s
               AND owner_subject = %s
        """
        params = (scope.tenant, scope.project, scope.workspace, scope.owner)
        with self._db.transaction() as conn:
            row = self._db.fetch_one(conn, select_sql, params)
            if row is None:
                raise ResourceNotFoundError("工作区不存在或不属于当前所有者")
            if str(row["visibility"]) == visibility.value:
                # 已是目标值：成功返回且不写库，重复调用不再被误判成 404。
                return
            changed = self._db.execute(conn, update_sql, (visibility.value, *params))
            if not changed:
                # 行锁下仍写不进去，只可能是归属已变：维持原 404 结论，不假装成功。
                raise ResourceNotFoundError("工作区不存在或不属于当前所有者")

    # ------------------------------------------------------------------ 查询

    def inactive_projects(self, tenants: set[str]) -> set[tuple[str, str]]:
        if not tenants:
            return set()
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, "SELECT tenant_id,project_id FROM platform_project_retention "
                                      "WHERE state <> 'active' AND tenant_id IN (" +
                                      ','.join(['%s'] * len(tenants)) + ')', tuple(tenants))
        return {(row['tenant_id'], row['project_id']) for row in rows}

    def list_spaces(self, subject: str) -> tuple[SpaceView, ...]:
        """返回主体可见的空间；个人工作区即使没有成员行也包含在内。

        共享工作区必须单独走一条查询：只靠成员行会让“已发布共享”的空间对项目
        成员不可发现——读得掉却进不去，等于读语义没闭环。这里给它们上
        :data:`Role.VIEWER`：共享只开放阅读，写/执行仍然需要直接的工作区绑定。

        发现规则与 :meth:`AuthorizationService._visibility` 同源，而不是另立一套：
        列表里出现的条目必须读得动。成员行因此要按可见性过滤——私有工作区对非
        所有者不可见，那么“曾经拿过直接绑定”的人也不该在切换器里看见它：留着
        就是一条点进去处处 404 的入口。反过来放宽读取去迁就列表是不允许的。
        """

        # 工作区级条目只承认三种来源：自己是所有者、空间已共享、或根本不是工作区行
        # （租户/项目级授权没有可见性概念，ProjectsPage 要靠它判断能否建项目）。
        # 孤儿绑定（工作区行已被删除）JOIN 出来是 NULL，三个条件全不成立 → 不列出：
        # 这种条目连 ``resolve_workspace`` 都会 404，摆出来只会误导。
        membership_sql = """
            SELECT m.tenant_id, m.project_id, m.workspace_id,
                   IF(m.source='idp_group' AND m.workspace_id IS NOT NULL, 'viewer', m.role) AS role,
                   t.display_name AS tenant_name,
                   p.display_name AS project_name,
                   w.display_name AS workspace_name,
                   w.visibility, w.owner_subject
              FROM platform_memberships m
              LEFT JOIN platform_tenants t ON t.tenant_id = m.tenant_id
              LEFT JOIN platform_projects p
                ON p.tenant_id = m.tenant_id AND p.project_id = m.project_id
              LEFT JOIN platform_workspaces w
                ON w.tenant_id = m.tenant_id
               AND w.project_id = m.project_id
               AND w.workspace_id = m.workspace_id
             WHERE m.subject = %s
               AND (m.workspace_id IS NULL
                    OR w.owner_subject = %s
                    OR w.visibility = %s)
             ORDER BY m.scope_level, m.tenant_id, m.project_id, m.workspace_id
        """
        owned_sql = """
            SELECT w.tenant_id, w.project_id, w.workspace_id,
                   t.display_name AS tenant_name,
                   p.display_name AS project_name,
                   w.display_name AS workspace_name, w.visibility, w.owner_subject
              FROM platform_workspaces w
              LEFT JOIN platform_tenants t ON t.tenant_id = w.tenant_id
              LEFT JOIN platform_projects p
                ON p.tenant_id = w.tenant_id AND p.project_id = w.project_id
             WHERE w.owner_subject = %s
        """
        # 共享发现范围与 ``AuthorizationService._visibility`` 的 SHARED 分支对齐：
        # 必须在同一个团队里持有绑定，且绑定层级不窄于项目（工作区级绑定
        # 已由 membership_sql 覆盖）。私有工作区永不进入这里。
        shared_sql = """
            SELECT w.tenant_id, w.project_id, w.workspace_id,
                   t.display_name AS tenant_name,
                   p.display_name AS project_name,
                   w.display_name AS workspace_name, w.visibility, w.owner_subject
              FROM platform_workspaces w
              JOIN platform_tenants t ON t.tenant_id = w.tenant_id
              JOIN platform_projects p
                ON p.tenant_id = w.tenant_id AND p.project_id = w.project_id
             WHERE w.visibility = %s
               AND w.owner_subject <> %s
               AND EXISTS (
                    SELECT 1 FROM platform_memberships m
                     WHERE m.subject = %s
                       AND m.tenant_id = w.tenant_id
                       AND (m.project_id IS NULL OR m.project_id = w.project_id)
                       AND (m.workspace_id IS NULL OR m.workspace_id = w.workspace_id)
               )
             ORDER BY w.tenant_id, w.project_id, w.workspace_id
        """
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                membership_sql,
                (subject, subject, WorkspaceVisibility.SHARED.value),
            )
            owned = self._db.fetch_all(conn, owned_sql, (subject,))
            shared = self._db.fetch_all(
                conn, shared_sql, (WorkspaceVisibility.SHARED.value, subject, subject)
            )
        merged: dict[str, SpaceView] = {}
        for row in rows:
            view = self._view_from_row(row, role=Role(str(row["role"])))
            if view is not None:
                merged[view.scope_key] = view
        for row in owned:
            view = self._view_from_row(
                {**row, "role": Role.DEVELOPER.value}, role=Role.DEVELOPER
            )
            if view is None:
                continue
            current = merged.get(view.scope_key)
            if current is None or not role_at_least(current.role, view.role):
                merged[view.scope_key] = view
        for row in shared:
            view = self._view_from_row({**row, "role": Role.VIEWER.value}, role=Role.VIEWER)
            # 已有条目要么是直接绑定、要么是所有者，都比“仅共享”更强，不能被顶低。
            if view is not None and view.scope_key not in merged:
                merged[view.scope_key] = view
        return tuple(sorted(merged.values(), key=lambda item: item.scope_key))

    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        """按 ID 解析工作区作用域；``owner`` 一律取自数据库，绝不信任客户端。"""

        sql = (
            "SELECT owner_subject FROM platform_workspaces "
            "WHERE tenant_id = %s AND project_id = %s AND workspace_id = %s "
            "AND NOT EXISTS (SELECT 1 FROM platform_project_retention r WHERE "
            "r.tenant_id=platform_workspaces.tenant_id AND r.project_id=platform_workspaces.project_id "
            "AND r.state <> 'active')"
        )
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, (tenant, project, workspace))
        if row is None:
            raise ResourceNotFoundError("工作区不存在")
        return ResourceScope.workspace_scope(tenant, project, workspace, str(row["owner_subject"]))

    def get_workspace(self, scope: ResourceScope) -> SpaceView | None:
        if not scope.executable:
            return None
        sql = """
            SELECT w.tenant_id, w.project_id, w.workspace_id, w.owner_subject,
                   w.visibility, w.display_name AS workspace_name,
                   t.display_name AS tenant_name,
                   p.display_name AS project_name
              FROM platform_workspaces w
              LEFT JOIN platform_tenants t ON t.tenant_id = w.tenant_id
              LEFT JOIN platform_projects p
                ON p.tenant_id = w.tenant_id AND p.project_id = w.project_id
             WHERE w.tenant_id = %s AND w.project_id = %s AND w.workspace_id = %s
               AND w.owner_subject = %s
        """
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                sql,
                (scope.tenant, scope.project, scope.workspace, scope.owner),
            )
        if row is None:
            return None
        return self._view_from_row({**row, "role": Role.DEVELOPER.value}, role=Role.DEVELOPER)

    @staticmethod
    def _view_from_row(row: dict[str, Any], *, role: Role) -> SpaceView | None:
        try:
            visibility = row.get("visibility")
            return SpaceView(
                tenant=str(row["tenant_id"]),
                tenant_name=str(row.get("tenant_name") or ""),
                project=None if not row.get("project_id") else str(row["project_id"]),
                project_name=row.get("project_name"),
                workspace=None if not row.get("workspace_id") else str(row["workspace_id"]),
                workspace_name=row.get("workspace_name"),
                owner=None if not row.get("owner_subject") else str(row["owner_subject"]),
                visibility=(
                    None if visibility is None else WorkspaceVisibility(str(visibility))
                ),
                role=role,
            )
        except (KeyError, ValueError) as exc:
            logger.warning("skip invalid space row", extra={"error": str(exc)})
            return None


def default_workspace_owner(subject: str) -> str:
    """New workspace governance must be tied to a user."""
    if not subject.startswith("user:") or not SUBJECT_PATTERN.fullmatch(subject):
        raise ConfigurationError("工作区所有者必须为用户")
    return subject


__all__ = [
    "DEFAULT_VISIBILITY",
    "MEMBERSHIP_SOURCES",
    "MEMBERSHIP_SOURCE_IDP",
    "MEMBERSHIP_SOURCE_MANUAL",
    "MembershipView",
    "SpaceAdminStore",
    "SpaceView",
    "default_workspace_owner",
]
