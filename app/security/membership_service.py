"""Manual grants share a transaction with the live authorization decision and audit."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from app.errors import AccessDeniedError, ChipDesignError, ConflictError, ResourceNotFoundError
from app.persistence.identity_directory import IdentityTransaction
from app.persistence.identity_store import MySQLDirectory
from app.persistence.platform_db import PlatformDatabase
from app.persistence.space_store import MEMBERSHIP_SOURCE_MANUAL, SpaceAdminStore
from app.security.auth_mode import AuthMode, local_subject
from app.security.authorization import Action, AuditEvent, AuditOutcome, AuthorizationService
from app.security.identity import Principal, PrincipalKind
from app.security.identity_models import username_key
from app.security.scope import SUBJECT_PATTERN, ResourceLevel, ResourceScope, Role

if TYPE_CHECKING:
    from app.security.identity_service import IdentityService
    from app.security.local_account import LocalDeveloperAccount


def authorize_member_directory(authz: AuthorizationService, actor: Principal,
                               scope: ResourceScope, request_id: str) -> None:
    if actor.kind is not PrincipalKind.USER:
        raise AccessDeniedError("只有用户可以管理成员")
    if scope.level is ResourceLevel.WORKSPACE:
        authz.authorize(actor, scope, Action.READ, target_type="members", request_id=request_id)
        authz.require_owner(actor, scope)
    else:
        authz.authorize(actor, scope, Action.MANAGE_MEMBERS, target_type="members", request_id=request_id)


def resolve_member_account(authz: AuthorizationService, actor: Principal, scope: ResourceScope,
                           request_id: str, username: str, identities: IdentityService | None,
                           local_account: LocalDeveloperAccount | None) -> tuple[str, str]:
    """Exact lookup for managers. Never return the instance directory or credential fields."""
    authorize_member_directory(authz, actor, scope, request_id)
    if identities is not None:
        identities.limit("member-lookup:" + actor.subject, 30, 60)
        try:
            key = username_key(username)
        except ValueError:
            key = None
        if key:
            with identities.repository.transaction() as tx:
                rows = tx.rows("users", lookup=key, limit=1)
            if rows and rows[0].get("enabled") and rows[0].get("username"):
                return rows[0]["subject"], rows[0]["username"]
    elif local_account and username == local_account.username:
        return local_account.subject, local_account.username
    raise ResourceNotFoundError("未找到可用账号")


class _ChangeDirectory(MySQLDirectory):
    """Keep the policy's denial reason across rollback."""

    denial: AuditEvent | None = None

    def record_audit(self, event: AuditEvent) -> None:
        if event.outcome is AuditOutcome.DENIED:
            self.denial = event
        elif event.context:
            # Only persist the full change event, not the preliminary scope check.
            super().record_audit(event)


class MembershipService:
    def __init__(self, database: PlatformDatabase, mode: AuthMode, *, enterprise: bool = False) -> None:
        self.enterprise = enterprise
        self.db = database
        self.mode = mode
        self.store = SpaceAdminStore(database)

    def change(self, actor: Principal, scope: ResourceScope, subject: str,
               role: Role | None, request_id: str, *,
               expected_role: Role | Literal["absent"] | None = None) -> bool:
        directory = None
        try:
            with self.db.transaction() as conn:
                directory = _ChangeDirectory(self.db, connection=conn)
                if actor.kind is not PrincipalKind.USER or not SUBJECT_PATTERN.fullmatch(subject):
                    raise AccessDeniedError("成员主体或操作身份无效")
                self._lock_scope(conn, scope)
                if self.enterprise:
                    user = IdentityTransaction(self.db, conn).get("users", actor.subject, lock=True)
                    if not user or not user.get("enabled") or user.get("must_change_password"):
                        raise AccessDeniedError("当前用户不能管理成员")
                # Serialize against concurrent IdP refreshes of the caller's roles.
                self.db.fetch_all(conn, "SELECT scope_key FROM platform_memberships "
                                  "WHERE subject=%s FOR UPDATE", (actor.subject,))
                current = actor.model_copy(update={"bindings": directory.bindings_for(actor.subject)})

                def previous() -> Role | None:
                    target = self.store.membership(subject, scope, connection=conn)
                    if expected_role is not None and expected_role != (target.role if target else "absent"):
                        raise ConflictError("成员权限已变化，请刷新后重新确认")
                    if target is None:
                        if role is None:
                            raise ResourceNotFoundError("成员关系不存在")
                        return None
                    if target.source != MEMBERSHIP_SOURCE_MANUAL:
                        raise ConflictError("组映射的成员权限只能由身份提供方更新")
                    self._protect_admin(conn, scope, subject, target.role, role)
                    return target.role

                AuthorizationService(directory).require_can_grant(
                    current, scope, role, subject=subject, load_previous=previous, request_id=request_id,
                )
                if scope.workspace and role != Role.DEVELOPER:
                    self.db.execute(conn, "UPDATE design_checkouts SET holder=NULL,expires_at=NULL,fence=fence+1 "
                                    "WHERE scope_key=%s AND holder=%s", (scope.scope_key, subject))
                if role is None:
                    if not self.store.remove_membership(subject, scope, connection=conn):
                        raise ConflictError("成员关系已变化")
                    return False
                return self.store.upsert_membership(subject, scope, role, connection=conn)
        except ChipDesignError as exc:
            denied = directory.denial if directory else None
            MySQLDirectory(self.db).record_audit(denied or AuditEvent(
                subject=actor.subject, action=Action.MANAGE_MEMBERS, scope=scope,
                outcome=AuditOutcome.DENIED, target_type="membership", target_id=subject,
                request_id=request_id, reason=exc.code,
            ))
            raise

    def _lock_scope(self, conn: Any, scope: ResourceScope) -> None:
        # One ordering for all membership changes, including two concurrent demotions.
        tenant = self.db.fetch_one(conn, "SELECT tenant_id FROM platform_tenants "
                                   "WHERE tenant_id=%s FOR UPDATE", (scope.tenant,))
        if not tenant:
            raise ResourceNotFoundError("作用域不可用")
        if scope.project and not self.db.fetch_one(
            conn, "SELECT project_id FROM platform_projects WHERE tenant_id=%s AND project_id=%s FOR UPDATE",
            (scope.tenant, scope.project),
        ):
            raise ResourceNotFoundError("作用域不可用")
        if scope.workspace and not self.db.fetch_one(
            conn, "SELECT visibility FROM platform_workspaces WHERE tenant_id=%s AND project_id=%s "
            "AND workspace_id=%s AND owner_subject=%s FOR UPDATE",
            (scope.tenant, scope.project, scope.workspace, scope.owner),
        ):
            raise ResourceNotFoundError("作用域不可用")

    def _protect_admin(self, conn: Any, scope: ResourceScope, subject: str,
                       previous: Role, role: Role | None) -> None:
        if scope.level is ResourceLevel.WORKSPACE:
            return
        admin = Role.TENANT_ADMIN if scope.level is ResourceLevel.TENANT else Role.PROJECT_ADMIN
        if previous is not admin or role is admin:
            return
        rows = self.db.fetch_all(
            conn, "SELECT subject FROM platform_memberships WHERE tenant_id=%s AND scope_key=%s "
            "AND role=%s AND source='manual' AND subject<>%s FOR UPDATE",
            (scope.tenant, scope.scope_key, admin.value, subject),
        )
        tx = IdentityTransaction(self.db, conn)
        for row in rows:
            candidate = row["subject"]
            if not candidate.startswith("user:"):
                continue
            if local_subject(self.mode) is not None:
                if candidate == local_subject(self.mode):
                    return
                continue
            user = tx.get("users", candidate, lock=True)
            if user and user.get("enabled") and not user.get("must_change_password"):
                return
        raise ConflictError("需要保留至少一名可管理此范围的直接管理员")
