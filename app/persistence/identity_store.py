"""MySQL 身份存储（A 批）：目录、会话、登录尝试、审计与服务令牌。

边界：

* 所有查询都按主体或明确作用域过滤，接口层不得用「先查全量再内存过滤」绕过；
* 审计只允许插入；本模块不提供更新/删除审计的方法；
* 审计写入失败向上抛错（fail closed）：敏感动作不能在无审计的情况下完成；
* 会话、登录尝试与服务令牌只保存哈希，明文只在签发时返回一次。
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from contextlib import nullcontext
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.errors import (
    AuthenticationError,
    ConfigurationError,
    QuotaExceededError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.observability.logging import get_logger
from app.persistence.platform_db import SCOPE_KEY_LENGTH, SUBJECT_LENGTH, PlatformDatabase
from app.security.authorization import (
    AuditEvent,
    AuditOutcome,
    Directory,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.oidc import LoginAttempt, LoginAttemptStore
from app.security.scope import ResourceLevel, ResourceScope, Role
from app.security.session import SessionRecord, SessionStore, hash_session_token

logger = get_logger("persistence.identity_store")

DEFAULT_SERVICE_TOKEN_TTL_S = 90 * 24 * 3600
MAX_SERVICE_TOKEN_TTL_S = 365 * 24 * 3600


# --------------------------------------------------------------------------- 工具


def _naive(value: datetime) -> datetime:
    """MySQL DATETIME 不带时区，统一按 UTC 存取。"""

    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _scope_from_row(row: dict[str, Any]) -> ResourceScope | None:
    """从数据库行还原作用域；数据不一致时返回 ``None``（不猜测）。"""

    try:
        level = ResourceLevel(str(row["scope_level"]))
        tenant = str(row["tenant_id"])
        if level is ResourceLevel.TENANT:
            return ResourceScope.tenant_scope(tenant)
        project = row.get("project_id")
        if level is ResourceLevel.PROJECT:
            if not project:
                return None
            return ResourceScope.project_scope(tenant, str(project))
        workspace = row.get("workspace_id")
        owner = row.get("owner_subject")
        if not project or not workspace or not owner:
            return None
        return ResourceScope.workspace_scope(
            tenant, str(project), str(workspace), str(owner)
        )
    except (ValueError, KeyError):
        return None


# --------------------------------------------------------------------------- 目录


class MySQLDirectory(Directory):
    """成员关系、工作区可见性与审计的 MySQL 实现。"""

    def __init__(self, database: PlatformDatabase, *, connection: Any = None) -> None:
        self._connection = connection
        self._db = database
        self._db.ensure_schema()

    # ------------------------------------------------------------------ 成员

    def restricted_exports(self, scope: ResourceScope) -> bool:
        with (nullcontext(self._connection) if self._connection is not None else self._db.connection()) as conn:
            return bool(self._db.fetch_one(conn, "SELECT 1 FROM project_export_policy "
                                           "WHERE tenant_id=%s AND project_id=%s", (scope.tenant, scope.project)))

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        sql = """
            SELECT IF(m.source='idp_group' AND m.workspace_id IS NOT NULL, 'viewer', m.role) AS role,
                   m.scope_level, m.tenant_id, m.project_id, m.workspace_id,
                   w.owner_subject
              FROM platform_memberships m
              LEFT JOIN platform_workspaces w
                ON w.tenant_id = m.tenant_id
               AND w.project_id = m.project_id
               AND w.workspace_id = m.workspace_id
             WHERE m.subject = %s
             ORDER BY m.created_at ASC
        """
        with (nullcontext(self._connection) if self._connection is not None else self._db.connection()) as conn:
            rows = self._db.fetch_all(conn, sql, (subject,))
        bindings: list[RoleBinding] = []
        for row in rows:
            scope = _scope_from_row(row)
            if scope is None:
                logger.warning(
                    "skip inconsistent membership",
                    extra={"subject": subject, "scope_level": row.get("scope_level")},
                )
                continue
            try:
                bindings.append(RoleBinding(scope=scope, role=Role(str(row["role"]))))
            except ValueError:
                logger.warning("skip invalid role binding", extra={"subject": subject})
        return tuple(bindings)

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        if scope.level is not ResourceLevel.WORKSPACE:
            return None
        sql = """
            SELECT visibility, owner_subject
              FROM platform_workspaces w
             WHERE tenant_id = %s AND project_id = %s AND workspace_id = %s
               AND NOT EXISTS (SELECT 1 FROM platform_project_retention r
                               WHERE r.tenant_id=w.tenant_id AND r.project_id=w.project_id AND r.state <> 'active')
        """
        with (nullcontext(self._connection) if self._connection is not None else self._db.connection()) as conn:
            row = self._db.fetch_one(
                conn, sql, (scope.tenant, scope.project, scope.workspace)
            )
        if row is None:
            return None
        # 请求里的 owner 必须与库中一致：防止用伪造 owner 的 scope 绕过私有检查。
        if str(row["owner_subject"]) != scope.owner:
            logger.warning("workspace owner mismatch", extra={"scope": scope.scope_key})
            return None
        try:
            return WorkspaceVisibility(str(row["visibility"]))
        except ValueError:
            logger.warning("invalid workspace visibility", extra={"scope": scope.scope_key})
            return None

    def scope_exists(self, scope: ResourceScope) -> bool:
        if scope.level is ResourceLevel.TENANT:
            sql = "SELECT 1 AS ok FROM platform_tenants WHERE tenant_id = %s"
            params: tuple[Any, ...] = (scope.tenant,)
        elif scope.level is ResourceLevel.PROJECT:
            sql = (
                "SELECT 1 AS ok FROM platform_projects "
                "WHERE tenant_id = %s AND project_id = %s"
            )
            params = (scope.tenant, scope.project)
        else:
            return self.workspace_visibility(scope) is not None
        with (nullcontext(self._connection) if self._connection is not None else self._db.connection()) as conn:
            return self._db.fetch_one(conn, sql, params) is not None

    # ------------------------------------------------------------------ 审计

    def record_audit(self, event: AuditEvent) -> None:
        sql = """
            INSERT INTO platform_audit
                (subject, action, scope_key, scope_level, tenant_id, project_id,
                 workspace_id, owner_subject, target_type, target_id, outcome,
                 reason, request_id, context_json, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        params = (
            event.subject,
            event.action.value,
            event.scope.scope_key,
            event.scope.level.value,
            event.scope.tenant,
            event.scope.project,
            event.scope.workspace,
            event.scope.owner,
            event.target_type,
            event.target_id,
            event.outcome.value,
            event.reason[:200],
            event.request_id[:128],
            json.dumps(event.context, ensure_ascii=False, sort_keys=True, default=str),
            _naive(event.created_at),
        )
        with (nullcontext(self._connection) if self._connection is not None else self._db.connection()) as conn:
            self._db.execute(conn, sql, params)

    def list_audit(self, tenant: str, *, limit: int = 100) -> tuple[AuditEvent, ...]:
        if not 1 <= limit <= 500:
            raise ConfigurationError("审计查询 limit 必须在 1..500 之间", value=limit)
        sql = """
            SELECT subject, action, scope_key, scope_level, tenant_id, project_id,
                   workspace_id, owner_subject, target_type, target_id, outcome,
                   reason, request_id, context_json, created_at
              FROM platform_audit
             WHERE tenant_id = %s
             ORDER BY audit_id DESC
             LIMIT %s
        """
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, (tenant, limit))
        events: list[AuditEvent] = []
        for row in rows:
            scope = _scope_from_row(row)
            if scope is None:
                continue
            try:
                context = json.loads(row["context_json"] or "{}")
            except json.JSONDecodeError:
                context = {}
            try:
                events.append(
                    AuditEvent(
                        subject=str(row["subject"]),
                        action=str(row["action"]),  # type: ignore[arg-type]
                        scope=scope,
                        outcome=AuditOutcome(str(row["outcome"])),
                        target_type=str(row["target_type"]),
                        target_id=str(row["target_id"]),
                        request_id=str(row["request_id"]),
                        reason=str(row["reason"]),
                        context=context if isinstance(context, dict) else {},
                        created_at=_utc(row["created_at"]),
                    )
                )
            except ValueError:
                continue
        return tuple(events)


# --------------------------------------------------------------------------- 会话


class MySQLSessionStore(SessionStore):
    """会话表；过期会话可删除（会话不是审计记录）。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def create(self, record: SessionRecord) -> None:
        sql = """
            INSERT INTO platform_sessions
                (token_hash, csrf_token, subject, kind, issuer, display_name,
                 created_at, expires_at, last_seen_at, revoked_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        params = (
            record.token_hash,
            record.csrf_token,
            record.subject,
            record.kind.value,
            record.issuer[:512],
            record.display_name,
            _naive(record.created_at),
            _naive(record.expires_at),
            None if record.last_seen_at is None else _naive(record.last_seen_at),
            None if record.revoked_at is None else _naive(record.revoked_at),
        )
        with self._db.connection() as conn:
            self._db.execute(conn, sql, params)

    def get(self, token_hash: str) -> SessionRecord | None:
        sql = """
            SELECT token_hash, csrf_token, subject, kind, issuer, display_name,
                   created_at, expires_at, last_seen_at, revoked_at
              FROM platform_sessions
             WHERE token_hash = %s
        """
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, sql, (token_hash,))
        if row is None:
            return None
        try:
            return SessionRecord(
                token_hash=str(row["token_hash"]),
                csrf_token=str(row["csrf_token"]),
                subject=str(row["subject"]),
                kind=PrincipalKind(str(row["kind"])),
                issuer=str(row["issuer"]),
                display_name=row["display_name"],
                created_at=_utc(row["created_at"]),
                expires_at=_utc(row["expires_at"]),
                last_seen_at=None if row["last_seen_at"] is None else _utc(row["last_seen_at"]),
                revoked_at=None if row["revoked_at"] is None else _utc(row["revoked_at"]),
            )
        except ValueError as exc:
            raise StorageBackendError("会话记录损坏", error=str(exc)) from exc

    def touch(self, token_hash: str, *, now: datetime) -> None:
        sql = """
            UPDATE platform_sessions
               SET last_seen_at = %s
             WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > %s
        """
        with self._db.connection() as conn:
            self._db.execute(conn, sql, (_naive(now), token_hash, _naive(now)))

    def revoke(self, token_hash: str, *, now: datetime) -> None:
        sql = (
            "UPDATE platform_sessions SET revoked_at = %s "
            "WHERE token_hash = %s AND revoked_at IS NULL"
        )
        with self._db.connection() as conn:
            self._db.execute(conn, sql, (_naive(now), token_hash))

    def revoke_all(self, subject: str, *, now: datetime) -> int:
        sql = (
            "UPDATE platform_sessions SET revoked_at = %s "
            "WHERE subject = %s AND revoked_at IS NULL"
        )
        with self._db.connection() as conn:
            return self._db.execute(conn, sql, (_naive(now), subject))

    def purge_expired(self, *, now: datetime) -> int:
        sql = "DELETE FROM platform_sessions WHERE expires_at <= %s"
        with self._db.connection() as conn:
            return self._db.execute(conn, sql, (_naive(now),))


# --------------------------------------------------------------------------- 登录尝试


class MySQLLoginAttemptStore(LoginAttemptStore):
    """一次性登录状态的持久化；取用使用 ``SELECT ... FOR UPDATE`` 防并发重放。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def create(self, attempt: LoginAttempt) -> None:
        sql = """
            INSERT INTO platform_login_attempts
                (state_hash, nonce, code_verifier, return_to, created_at, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        params = (
            attempt.state_hash,
            attempt.nonce,
            attempt.code_verifier,
            attempt.return_to,
            _naive(attempt.created_at),
            _naive(attempt.expires_at),
        )
        with self._db.connection() as conn:
            self._db.execute(conn, sql, params)

    def consume(self, state_hash: str, *, now: datetime) -> LoginAttempt | None:
        sql = """
            SELECT state_hash, nonce, code_verifier, return_to, created_at,
                   expires_at, consumed_at
              FROM platform_login_attempts
             WHERE state_hash = %s
             FOR UPDATE
        """
        with self._db.transaction() as conn:
            row = self._db.fetch_one(conn, sql, (state_hash,))
            if row is None or row["consumed_at"] is not None:
                return None
            expires = _utc(row["expires_at"])
            if expires <= now:
                return None
            self._db.execute(
                conn,
                "UPDATE platform_login_attempts SET consumed_at = %s "
                "WHERE state_hash = %s AND consumed_at IS NULL",
                (_naive(now), state_hash),
            )
            return LoginAttempt(
                state_hash=str(row["state_hash"]),
                nonce=str(row["nonce"]),
                code_verifier=str(row["code_verifier"]),
                return_to=str(row["return_to"]),
                created_at=_utc(row["created_at"]),
                expires_at=expires,
            )

    def purge_expired(self, *, now: datetime) -> int:
        sql = "DELETE FROM platform_login_attempts WHERE expires_at <= %s"
        with self._db.connection() as conn:
            return self._db.execute(conn, sql, (_naive(now),))


# --------------------------------------------------------------------------- 服务令牌


class ServiceTokenRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    token_id: str
    subject: str
    scope_key: str
    scope_level: str
    role: Role
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None


@dataclass(frozen=True)
class IssuedServiceToken:
    """签发结果：``token`` 只在此刻返回，服务端只留哈希。"""

    token: str
    record: ServiceTokenRecord


class MySQLServiceTokenStore:
    """CI 服务令牌：绑定单一作用域与角色，不提供平台级万能令牌。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_schema()

    def issue(
        self,
        *,
        subject: str,
        scope: ResourceScope,
        role: Role,
        ttl_s: int = DEFAULT_SERVICE_TOKEN_TTL_S,
        quota_per_user: int | None = None,
        recovery_minutes: int = 0,
        now: datetime | None = None,
        issued_by: str = "",
        name: str = "",
    ) -> IssuedServiceToken:
        """签发令牌；``quota_per_user`` 为 None 表示调用方不做配额限制。"""

        if not subject.startswith("service:"):
            raise ConfigurationError("服务令牌主体必须是 service: 前缀", subject=subject)
        if len(subject) > SUBJECT_LENGTH:
            raise ConfigurationError("服务令牌主体过长", length=len(subject))
        if not 300 <= ttl_s <= MAX_SERVICE_TOKEN_TTL_S:
            raise ConfigurationError("服务令牌有效期必须在 300..31536000 秒之间")
        if len(scope.scope_key) > SCOPE_KEY_LENGTH:
            raise ConfigurationError("作用域键超出数据库列长度", key=scope.scope_key)
        if role not in {Role.VIEWER, Role.DEVELOPER}:
            raise ConfigurationError("服务令牌只允许 viewer/developer 角色")
        # 构造一次 RoleBinding：角色与层级不兼容时在这里就失败。
        try:
            RoleBinding(scope=scope, role=role)
        except ValueError as exc:
            raise ConfigurationError("服务令牌的角色与作用域层级不兼容", error=str(exc)) from exc
        moment = now or datetime.now(UTC)
        token_id = secrets.token_hex(16)
        token = secrets.token_urlsafe(32)
        record = ServiceTokenRecord(
            token_id=token_id,
            subject=subject,
            scope_key=scope.scope_key,
            scope_level=scope.level.value,
            role=role,
            created_at=moment,
            expires_at=moment + timedelta(seconds=ttl_s),
        )
        sql = """
            INSERT INTO platform_service_tokens
                (token_id, token_hash, subject, scope_key, scope_level, tenant_id,
                 project_id, workspace_id, owner_subject, role, created_at, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        params = (
            token_id,
            hash_session_token(token),
            subject,
            scope.scope_key,
            scope.level.value,
            scope.tenant,
            scope.project,
            scope.workspace,
            scope.owner,
            role.value,
            _naive(record.created_at),
            _naive(record.expires_at),
        )
        from app.persistence.identity_directory import IdentityTransaction, encode
        with self._db.transaction() as conn:
            lock_id = "quota:" + hashlib.sha256((subject + "\n" + scope.tenant).encode()).hexdigest()
            raw = encode({"kind": "quota"})
            self._db.execute(conn, "INSERT IGNORE INTO platform_auth_token_context (record_id,lookup_key,document_json,document_checksum,updated_at) VALUES (%s,NULL,%s,%s,%s)",
                             (lock_id, raw, hashlib.sha256(raw.encode()).hexdigest(), _naive(moment)))
            self._db.fetch_one(conn, "SELECT record_id FROM platform_auth_token_context WHERE record_id=%s FOR UPDATE", (lock_id,))
            if quota_per_user is not None:
                self._enforce_quota(subject=subject, tenant=scope.tenant, quota=quota_per_user,
                                    recovery_minutes=recovery_minutes, moment=moment, connection=conn)
            self._db.execute(conn, sql, params)
            IdentityTransaction(self._db, conn).put("tokens", token_id,
                {"token_id": token_id, "subject": subject, "name": name, "kind": "token", "issued_by": issued_by or "legacy_unknown",
                 "enabled": True, "last_used_at": None, "scope": scope.model_dump(mode="json")}, new=True)
        return IssuedServiceToken(token=token, record=record)

    def _enforce_quota(
        self,
        *,
        subject: str,
        tenant: str,
        quota: int,
        recovery_minutes: int,
        moment: datetime,
        connection: Any = None,
    ) -> None:
        """锁定该主体的令牌行并计数；满额直接拒绝。

        ``FOR UPDATE`` 在 ``subject`` 索引范围上加间隙锁，与并发插入互斥，
        避免"先查后插"在两名管理员之间超卖。撤销未过回收时间的令牌仍占用名额。
        """

        if quota < 1:
            raise ConfigurationError("服务令牌配额必须 >= 1", quota=quota)
        if recovery_minutes < 0:
            raise ConfigurationError(
                "服务令牌回收时间不能为负", recovery_minutes=recovery_minutes
            )
        cutoff = _naive(moment - timedelta(minutes=recovery_minutes))
        sql = """
            SELECT token_id FROM platform_service_tokens
             WHERE subject = %s AND tenant_id = %s AND expires_at > %s
               AND (revoked_at IS NULL OR revoked_at > %s)
             FOR UPDATE
        """
        with (nullcontext(connection) if connection is not None else self._db.transaction()) as conn:
            rows = self._db.fetch_all(
                conn, sql, (subject, tenant, _naive(moment), cutoff)
            )
            active = len(rows)
            if active >= quota:
                raise QuotaExceededError(
                    "服务令牌配额已满：撤销后需等待回收时间才恢复名额",
                    subject=subject,
                    tenant=tenant,
                    quota=quota,
                    active=active,
                    recovery_minutes=recovery_minutes,
                )

    def authenticate(self, token: str, *, now: datetime | None = None) -> Principal:
        if not token:
            raise AuthenticationError("缺少服务令牌")
        sql = """
            SELECT token_id, subject, scope_level, tenant_id, project_id,
                   workspace_id, owner_subject, role, created_at, expires_at, revoked_at
              FROM platform_service_tokens
             WHERE token_hash = %s FOR UPDATE
        """
        from app.persistence.identity_directory import IdentityTransaction
        with self._db.transaction() as conn:
            row = self._db.fetch_one(conn, sql, (hash_session_token(token),))
            if row is None:
                raise AuthenticationError("服务令牌无效")
            moment = now or datetime.now(UTC)
            if row["revoked_at"] is not None or _utc(row["expires_at"]) <= moment:
                raise AuthenticationError("服务令牌已撤销或过期")
            scope = _scope_from_row(row)
            if scope is None:
                raise AuthenticationError("服务令牌的作用域记录损坏")
            try:
                binding = RoleBinding(scope=scope, role=Role(str(row["role"])))
            except ValueError as exc:
                raise AuthenticationError("服务令牌的角色记录损坏") from exc
            tx = IdentityTransaction(self._db, conn)
            metadata = tx.get("tokens", str(row["token_id"]), lock=True)
            if metadata:
                if not metadata.get("enabled", True):
                    raise AuthenticationError("服务身份已停用")
                metadata["last_used_at"] = moment.isoformat()
                tx.put("tokens", str(row["token_id"]), metadata)
        return Principal(
            subject=str(row["subject"]),
            kind=PrincipalKind.SERVICE,
            issuer="service-token",
            display_name=None,
            bindings=(binding,),
        )

    def token_id_for(self, token: str) -> str:
        with self._db.connection() as conn:
            row = self._db.fetch_one(conn, "SELECT token_id FROM platform_service_tokens WHERE token_hash=%s", (hash_session_token(token),))
        if not row:
            raise AuthenticationError("服务令牌不存在")
        return str(row["token_id"])

    def get_with_scope(
        self, token_id: str, *, connection: Any = None
    ) -> tuple[ServiceTokenRecord, ResourceScope] | None:
        """按 ID 取令牌元数据与其作用域（不含明文与哈希）；用于撤销前授权。"""

        sql = """
            SELECT token_id, subject, scope_key, scope_level, tenant_id, project_id,
                   workspace_id, owner_subject, role, created_at, expires_at, revoked_at
              FROM platform_service_tokens
             WHERE token_id = %s
        """
        if connection is not None:
            sql += " FOR UPDATE"
        with (nullcontext(connection) if connection is not None else self._db.connection()) as conn:
            row = self._db.fetch_one(conn, sql, (token_id,))
        if row is None:
            return None
        scope = _scope_from_row(row)
        if scope is None:
            logger.warning("invalid service token scope", extra={"token_id": token_id})
            return None
        try:
            record = ServiceTokenRecord(
                token_id=str(row["token_id"]),
                subject=str(row["subject"]),
                scope_key=str(row["scope_key"]),
                scope_level=str(row["scope_level"]),
                role=Role(str(row["role"])),
                created_at=_utc(row["created_at"]),
                expires_at=_utc(row["expires_at"]),
                revoked_at=None if row["revoked_at"] is None else _utc(row["revoked_at"]),
            )
        except ValueError:
            logger.warning("invalid service token row", extra={"token_id": token_id})
            return None
        return record, scope

    def revoke(self, token_id: str, *, now: datetime | None = None) -> bool:
        sql = (
            "UPDATE platform_service_tokens SET revoked_at = %s "
            "WHERE token_id = %s AND revoked_at IS NULL"
        )
        with self._db.connection() as conn:
            return bool(self._db.execute(conn, sql, (_naive(now or datetime.now(UTC)), token_id)))


def require_workspace_scope(scope: ResourceScope) -> ResourceScope:
    """便捷断言：只有工作区作用域可以承载执行。"""

    if not scope.executable:
        raise ResourceNotFoundError("该接口只接受工作区作用域", level=scope.level.value)
    return scope


__all__ = [
    "DEFAULT_SERVICE_TOKEN_TTL_S",
    "IssuedServiceToken",
    "MAX_SERVICE_TOKEN_TTL_S",
    "MySQLDirectory",
    "MySQLLoginAttemptStore",
    "MySQLServiceTokenStore",
    "MySQLSessionStore",
    "ServiceTokenRecord",
    "require_workspace_scope",
]
