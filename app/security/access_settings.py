"""访问设置的应用服务；查询先限定主体/空间，机密不进入公开投影。"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from app.errors import (
    AccessDeniedError,
    AuthenticationError,
    ConfigurationError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.persistence.identity_directory import IdentityRepository, IdentityTransaction, encode
from app.persistence.identity_store import MySQLDirectory
from app.persistence.implementation_preferences import insert_project_default
from app.persistence.provision_schema import PROVISION_LAYOUT
from app.security.auth_mode import AuthMode
from app.security.authorization import Action, AuditEvent, AuditOutcome, AuthorizationService
from app.security.identity import PrincipalKind
from app.security.scope import ResourceScope, Role
from app.security.identity_models import username_key
from app.persistence.space_store import SpaceAdminStore
from app.tools.eda.builtin_flows import RUN_CONFIGURABLE_FLOWS


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def require_user(identity: Any) -> None:
    if identity.principal.kind is not PrincipalKind.USER or identity.restricted:
        raise AccessDeniedError("需要正常的用户身份")


def token_subject(name: str) -> str:
    """名称确定服务身份；同名重复签发继续使用同一配额桶。"""
    value = name.strip()
    if not value or len(value) > 200:
        raise InvalidRequestError("令牌名称需要 1..200 字符")
    slug = re.sub(r"[^a-z0-9._-]+", "-", value.casefold()).strip("-.")[:40] or "automation"
    return "service:" + slug + "-" + hashlib.sha256(value.casefold().encode()).hexdigest()[:16]


def record_browser(context: Any, token_hash: str, user_agent: str) -> None:
    if context.identities or context.settings.auth_mode is AuthMode.LOCAL_TOKEN:
        service = SessionSettings(context)
        with service.service.repository.transaction() as tx:
            record = service._record(tx, token_hash)
            if record:
                service._backfill(tx, record.subject)
            source = tx.get("sessions", token_hash, lock=True)
            if source:
                source["user_agent"] = "".join(c for c in user_agent if c.isprintable())[:256]
                tx.put("sessions", token_hash, source)


def assert_browser_session(tx: Any, service: Any, subject: str, token_hash: str) -> None:
    policy = service.policy(tx, lock=True)
    source = tx.get("sessions", token_hash, lock=True)
    user = tx.get("users", subject, lock=True)
    if (
        not source
        or not user
        or source.get("subject") != subject
        or not user.get("enabled")
        or user.get("must_change_password")
    ):
        raise AuthenticationError("用户会话已不可用")
    method = source.get("method")
    if (
        source.get("credential_version") != user.get("credential_version")
        or (method == "local" and (not policy.local_enabled or source.get("epoch") != policy.local_epoch))
        or (
            method == "oidc"
            and (source.get("epoch") != policy.oidc_epoch or source.get("version") != policy.active_version)
        )
        or method not in {"local", "oidc"}
    ):
        raise AuthenticationError("用户会话策略已变化")


class SessionSettings:
    def __init__(self, context: Any) -> None:
        self.context = context
        if context.identities is None:
            if context.settings.auth_mode is not AuthMode.LOCAL_TOKEN:
                raise ConfigurationError("当前认证模式不支持设备会话管理")
            self.repository = IdentityRepository(context.database)
        self.service = context.identities or self

    @staticmethod
    def now() -> datetime:
        return datetime.now(UTC)

    def audit(self, tx: Any, event: str, subject: str, *, target: str = "") -> None:
        moment = self.now()
        key = moment.strftime("%Y%m%d%H%M%S%f") + secrets.token_hex(8)
        tx.put(
            "events",
            key,
            {
                "event_id": key,
                "event": event,
                "subject": subject,
                "outcome": "allowed",
                "target": target,
                "reason": "",
                "created_at": moment.isoformat(),
            },
            new=True,
        )

    def _sources(
        self, tx: Any, subject: str, *, limit: int | None = None, position: Any = None
    ) -> list[dict[str, Any]]:
        if tx.database is None:
            return [dict(row) for row in tx.records.get("sessions", {}).values() if row["subject"] == subject]
        # 从会话主表限定用户，而非读取实例的前 1000 个上下文再过滤。
        query = (
            "SELECT c.document_json,c.document_checksum FROM platform_sessions s "
            "JOIN platform_auth_session_context c ON c.record_id=s.token_hash WHERE s.subject=%s"
        )
        params: list[Any] = [subject]
        identifier = "JSON_UNQUOTE(JSON_EXTRACT(c.document_json,'$.session_id'))"
        if position:
            query += f" AND (s.created_at<%s OR (s.created_at=%s AND {identifier}<%s))"
            moment = utc(position.created_at).replace(tzinfo=None)
            params.extend((moment, moment, position.id))
        query += f" ORDER BY s.created_at DESC,{identifier} DESC"
        if limit:
            query += " LIMIT %s"
            params.append(limit + 1)
        rows = tx.database.fetch_all(tx.connection, query, tuple(params))
        return [tx._decode(row) for row in rows]

    def count(self, subject: str) -> int:
        with self.service.repository.transaction() as tx:
            if tx.database is None:
                return len(self._sources(tx, subject))
            return int(
                tx.database.fetch_one(
                    tx.connection,
                    "SELECT COUNT(*) AS n FROM platform_sessions s JOIN platform_auth_session_context c "
                    "ON c.record_id=s.token_hash WHERE s.subject=%s",
                    (subject,),
                )["n"]
            )

    def _backfill(self, tx: Any, subject: str) -> None:
        if self.context.identities is None and tx.database is not None:
            missing = tx.database.fetch_all(
                tx.connection,
                "SELECT s.token_hash,s.subject,s.issuer FROM platform_sessions s "
                "LEFT JOIN platform_auth_session_context c "
                "ON c.record_id=s.token_hash WHERE s.subject=%s AND c.record_id IS NULL FOR UPDATE",
                (subject,),
            )
            for row in missing:
                tx.put(
                    "sessions",
                    row["token_hash"],
                    {
                        "token_hash": row["token_hash"],
                        "subject": subject,
                        "method": "local" if row["issuer"] == "local" else "unknown",
                        "session_id": secrets.token_hex(16),
                        "user_agent": "",
                    },
                    new=True,
                )
        if tx.database is None:
            sources = self._sources(tx, subject)
        else:
            rows = tx.database.fetch_all(
                tx.connection,
                "SELECT c.document_json,c.document_checksum FROM platform_sessions s "
                "JOIN platform_auth_session_context c ON c.record_id=s.token_hash WHERE s.subject=%s "
                "AND (JSON_EXTRACT(c.document_json,'$.session_id') IS NULL "
                "OR JSON_UNQUOTE(JSON_EXTRACT(c.document_json,'$.session_id'))='') FOR UPDATE",
                (subject,),
            )
            sources = [tx._decode(row) for row in rows]
        for source in sources:
            if not source.get("session_id"):
                source["session_id"] = secrets.token_hex(16)
                tx.put("sessions", source["token_hash"], source)

    def _record(self, tx: Any, token_hash: str) -> Any:
        if tx.database is None:
            return self.context.sessions._store.get(token_hash)
        row = tx.database.fetch_one(
            tx.connection, "SELECT * FROM platform_sessions WHERE token_hash=%s FOR UPDATE", (token_hash,)
        )
        if not row:
            return None
        from app.security.session import SessionRecord

        return SessionRecord(
            token_hash=row["token_hash"],
            csrf_token=row["csrf_token"],
            subject=row["subject"],
            kind=row["kind"],
            issuer=row["issuer"],
            display_name=row["display_name"],
            created_at=utc(row["created_at"]),
            expires_at=utc(row["expires_at"]),
            last_seen_at=utc(row["last_seen_at"]) if row["last_seen_at"] else None,
            revoked_at=utc(row["revoked_at"]) if row["revoked_at"] else None,
        )

    def list(
        self, subject: str, current_hash: str = "", *, limit: int | None = None, position: Any = None
    ) -> list[dict[str, Any]]:
        items = []
        with self.service.repository.transaction() as tx:
            self._backfill(tx, subject)
            policy = self.service.policy(tx) if self.context.identities else None
            account = tx.get("users", subject) if self.context.identities else None
            for source in self._sources(tx, subject, limit=limit, position=position):
                record = self._record(tx, source["token_hash"])
                if not record or record.subject != subject or source["subject"] != subject:
                    continue
                if not source.get("session_id"):
                    source["session_id"] = secrets.token_hex(16)
                    tx.put("sessions", source["token_hash"], source)
                now = self.service.now()
                expired = record.expires_at <= now or now - (record.last_seen_at or record.created_at) > timedelta(
                    minutes=30
                )
                if policy:
                    expired = expired or not account or not account.get("enabled")
                    if account:
                        expired = expired or source.get("credential_version") != account.get("credential_version")
                    if source["method"] == "local":
                        expired = expired or not policy.local_enabled or source.get("epoch") != policy.local_epoch
                    elif source["method"] == "oidc":
                        expired = (
                            expired
                            or source.get("epoch") != policy.oidc_epoch
                            or source.get("version") != policy.active_version
                        )
                items.append(
                    {
                        "session_id": source["session_id"],
                        "current": record.token_hash == current_hash,
                        "method": source["method"],
                        "user_agent": source.get("user_agent", ""),
                        "created_at": record.created_at,
                        "expires_at": record.expires_at,
                        "last_seen_at": record.last_seen_at,
                        "revoked": not record.active,
                        "status": "revoked" if not record.active else "expired" if expired else "active",
                    }
                )
        items = sorted(items, key=lambda row: (row["created_at"], row["session_id"]), reverse=True)
        if position and self.context.database is None:
            items = [
                row for row in items if (row["created_at"], row["session_id"]) < (position.created_at, position.id)
            ]
        return items[: limit + 1] if limit else items

    def revoke(self, subject: str, current_hash: str, *, session_id: str = "", others: bool = False) -> int:
        memory_updates = []
        with self.service.repository.transaction() as tx:
            if self.context.identities:
                assert_browser_session(tx, self.service, subject, current_hash)
            current = self._record(tx, current_hash)
            if (
                not current
                or current.subject != subject
                or not current.active
                or current.expires_at <= self.service.now()
            ):
                raise AuthenticationError("当前会话已过期或撤销")
            sources = self._sources(tx, subject)
            selected = [
                row
                for row in sources
                if (row["token_hash"] != current_hash if others else row.get("session_id") == session_id)
            ]
            if not others and not selected:
                raise ResourceNotFoundError("会话不存在或不可访问")
            changed = 0
            now = self.service.now()
            for source in selected:
                record = self._record(tx, source["token_hash"])
                if not record or record.subject != subject:
                    raise ResourceNotFoundError("会话不存在或不可访问")
                if record.token_hash == current_hash:
                    raise ConflictError("请使用退出登录结束当前会话")
                if not record.active:
                    continue
                if tx.database is None:
                    memory_updates.append(record.token_hash)
                else:
                    tx.database.execute(
                        tx.connection,
                        "UPDATE platform_sessions SET revoked_at=%s "
                        "WHERE token_hash=%s AND subject=%s AND revoked_at IS NULL",
                        (now.replace(tzinfo=None), record.token_hash, subject),
                    )
                changed += 1
            self.service.audit(tx, "sessions_revoked", subject, target="others" if others else session_id)
        # 内存单测实现必须在审计事务成功之后生效。
        for token_hash in memory_updates:
            self.context.sessions._store.revoke(token_hash, now=now)
        return changed


class AccessQuery:
    def __init__(self, database: Any) -> None:
        self.db = database

    def tokens(
        self, scope: ResourceScope, *, limit: int = 50, position: Any = None
    ) -> tuple[list[dict[str, Any]], int]:
        condition = "t.tenant_id=%s AND t.project_id=%s AND t.workspace_id=%s AND t.owner_subject=%s"
        params: list[Any] = [scope.tenant, scope.project, scope.workspace, scope.owner]
        with self.db.connection() as conn:
            total = int(
                self.db.fetch_one(
                    conn, "SELECT COUNT(*) AS n FROM platform_service_tokens t WHERE " + condition, tuple(params)
                )["n"]
            )
            if position:
                condition += " AND (t.created_at<%s OR (t.created_at=%s AND t.token_id<%s))"
                moment = utc(position.created_at).replace(tzinfo=None)
                params.extend((moment, moment, position.id))
            rows = self.db.fetch_all(
                conn,
                "SELECT t.*,c.document_json,c.document_checksum FROM platform_service_tokens t "
                "LEFT JOIN platform_auth_token_context c ON c.record_id=t.token_id WHERE "
                + condition
                + " ORDER BY t.created_at DESC,t.token_id DESC LIMIT %s",
                (*params, limit + 1),
            )
        items = []
        now = datetime.now(UTC)
        for row in rows:
            metadata = IdentityTransaction._decode(row) if row.get("document_json") else {}
            state = (
                "revoked"
                if row["revoked_at"]
                else "expired"
                if utc(row["expires_at"]) <= now
                else "active"
                if metadata.get("enabled", True)
                else "disabled"
            )
            items.append(
                {
                    "token_id": row["token_id"],
                    "name": metadata.get("name") or row["subject"],
                    "subject": row["subject"],
                    "scope_key": row["scope_key"],
                    "role": row["role"],
                    "created_at": utc(row["created_at"]),
                    "expires_at": utc(row["expires_at"]),
                    "revoked_at": utc(row["revoked_at"]) if row["revoked_at"] else None,
                    "issued_by": metadata.get("issued_by", "legacy_unknown"),
                    "last_used_at": metadata.get("last_used_at"),
                    "enabled": metadata.get("enabled", True),
                    "status": state,
                }
            )
        return items, total

    def audit(
        self, domain: str, tenant: str, filters: dict[str, Any], position: Any, limit: int, watermark: str | None = None
    ) -> tuple[list[dict[str, Any]], int, str]:
        authentication = domain == "authentication"
        table = "platform_auth_events e" if authentication else "platform_audit e"
        time = "JSON_UNQUOTE(JSON_EXTRACT(e.document_json,'$.created_at'))" if authentication else "e.created_at"
        key = "e.record_id" if authentication else "e.audit_id"
        fields = {"subject": "subject", "action": "event" if authentication else "action", "outcome": "outcome"}
        expressions = {
            name: f"JSON_UNQUOTE(JSON_EXTRACT(e.document_json,'$.{field}'))" if authentication else f"e.{field}"
            for name, field in fields.items()
        }
        where, params = (["1=1"], []) if authentication else (["e.tenant_id=%s"], [tenant])
        for name, expression in expressions.items():
            if filters.get(name):
                where.append(expression + "=%s")
                params.append(filters[name])
        for name, operator in (("since", ">="), ("until", "<=")):
            if filters.get(name):
                moment = utc(datetime.fromisoformat(filters[name]))
                where.append(time + operator + "%s")
                params.append(moment.isoformat() if authentication else moment.replace(tzinfo=None))
        if not authentication:
            for name, column in (("project", "project_id"), ("workspace", "workspace_id")):
                if filters.get(name):
                    where.append(f"e.{column}=%s")
                    params.append(filters[name])
        if filters.get("q"):
            # 通配符按字面匹配，避免用户输入扩大 LIKE 范围。
            query = "%" + filters["q"].replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            search = list(expressions.values())
            search += (
                ["JSON_UNQUOTE(JSON_EXTRACT(e.document_json,'$.target'))"]
                if authentication
                else ["e.target_id", "e.reason", "e.request_id"]
            )
            where.append("(" + " OR ".join(expr + " LIKE %s ESCAPE '!'" for expr in search) + ")")
            params.extend([query] * len(search))
        with self.db.connection() as conn:
            if watermark is None:
                maxrow = self.db.fetch_one(
                    conn, f"SELECT MAX({key}) AS watermark FROM {table} WHERE " + " AND ".join(where), tuple(params)
                )
                watermark = str(maxrow["watermark"] or ("" if authentication else "0"))
            where.append(key + "<=%s")
            params.append(watermark)
            condition = " AND ".join(where)
            total = int(
                self.db.fetch_one(conn, f"SELECT COUNT(*) AS n FROM {table} WHERE {condition}", tuple(params))["n"]
            )
            if position:
                moment = utc(position.created_at)
                coordinate = moment.isoformat() if authentication else moment.replace(tzinfo=None)
                condition += f" AND ({time}<%s OR ({time}=%s AND {key}<%s))"
                params.extend((coordinate, coordinate, position.id))
            rows = self.db.fetch_all(
                conn,
                f"SELECT e.* FROM {table} WHERE {condition} ORDER BY {time} DESC,{key} DESC LIMIT %s",
                (*params, limit + 1),
            )
        items = []
        for row in rows:
            if authentication:
                item = IdentityTransaction._decode(row)
                items.append(
                    {
                        "id": row["record_id"],
                        "created_at": utc(datetime.fromisoformat(item["created_at"])),
                        "subject": item["subject"],
                        "action": item["event"],
                        "outcome": item["outcome"],
                        "target_id": item.get("target", ""),
                        "reason": item.get("reason", ""),
                        "request_id": "",
                        "source": domain,
                        "semantics": "identity_event",
                    }
                )
            else:
                detail = json.loads(row["context_json"] or "{}")
                items.append(
                    {
                        "id": str(row["audit_id"]),
                        "created_at": utc(row["created_at"]),
                        "subject": row["subject"],
                        "action": row["action"],
                        "outcome": row["outcome"],
                        "target_id": row["target_id"],
                        "reason": row["reason"],
                        "request_id": row["request_id"],
                        "source": domain,
                        "semantics": "change_record"
                        if detail.get("phase") == "committed"
                        or (row["target_type"] == "membership" and detail.get("operation") in {"grant", "revoke"})
                        else "authorization_decision",
                    }
                )
        return items, total, watermark


class ProjectSpaceService:
    def __init__(self, context: Any) -> None:
        self.context = context
        self.db = context.database

    def create(self, identity: Any, payload: Any, key: str, request_id: str) -> dict[str, Any]:
        require_user(identity)
        if self.context.settings.auth_mode is AuthMode.NONE:
            raise AccessDeniedError("身份认证关闭时不能创建项目空间")
        if not key or len(key) > 128:
            raise InvalidRequestError("需要 1..128 字符的 Idempotency-Key")
        tenant_scope = ResourceScope.tenant_scope(payload.tenant)
        # 审计拒绝由常规授权器处理；事务内再次校验身份与成员绑定。
        self.context.authz.authorize(identity.principal, tenant_scope, Action.CREATE_PROJECT)
        with self.db.transaction() as conn:
            if not PROVISION_LAYOUT.verify(conn):
                raise ConfigurationError("项目空间创建迁移尚未应用")
            self.db.fetch_one(
                conn, "SELECT tenant_id FROM platform_tenants WHERE tenant_id=%s FOR UPDATE", (payload.tenant,)
            )
            if self.context.identities:
                tx = IdentityTransaction(self.db, conn)
                if identity.session:
                    assert_browser_session(
                        tx, self.context.identities, identity.principal.subject, identity.session.token_hash
                    )
                else:
                    user = self.context.identities.user(identity.principal.subject, tx)
                    if not user.enabled or user.must_change_password:
                        raise AccessDeniedError("用户身份已不可用")
            self.db.fetch_all(
                conn,
                "SELECT scope_key FROM platform_memberships WHERE subject=%s FOR UPDATE",
                (identity.principal.subject,),
            )
            directory = MySQLDirectory(self.db, connection=conn)
            authz = AuthorizationService(directory)
            principal = authz.principal(identity.principal.subject, kind=PrincipalKind.USER)
            authz.authorize(principal, tenant_scope, Action.CREATE_PROJECT, request_id=request_id)
            key_hash = hashlib.sha256(key.encode()).hexdigest()
            fields = payload.model_dump(mode="json")
            # Preserve idempotency receipts issued before workflow selection existed.
            if not fields.get("members"):
                fields.pop("members", None)
            if not fields.get("restrict_exports"):
                fields.pop("restrict_exports", None)
            flow_id = fields.get("implementation_flow_id")
            if flow_id is None:
                fields.pop("implementation_flow_id", None)
            digest = hashlib.sha256(encode(fields).encode()).hexdigest()
            existing = self.db.fetch_one(
                conn,
                "SELECT payload_digest,response_json FROM platform_space_receipts "
                "WHERE tenant_id=%s AND actor=%s AND key_hash=%s FOR UPDATE",
                (payload.tenant, principal.subject, key_hash),
            )
            if existing:
                if existing["payload_digest"] != digest:
                    raise ConflictError("幂等键已经用于不同请求")
                result = json.loads(existing["response_json"])
                scope = ResourceScope.workspace_scope(
                    result["tenant"], result["project"], result["workspace"], principal.subject
                )
                authz.authorize(principal, scope, Action.READ)
                return result
            project = payload.project or "p-" + secrets.token_hex(8)
            if flow_id is not None and flow_id not in {flow.flow_id for flow in RUN_CONFIGURABLE_FLOWS}:
                raise InvalidRequestError("该实现流程尚未接通运行配置", flow_id=flow_id)
            project_scope = ResourceScope.project_scope(payload.tenant, project)
            self.context.spaces.create_project(payload.tenant, project, payload.display_name, connection=conn)
            authz.authorize(
                principal,
                project_scope,
                Action.CREATE_WORKSPACE,
                request_id=request_id,
                target_type="workspace",
                target_id=project,
            )
            scope = self.context.spaces.create_workspace(
                payload.tenant,
                project,
                project,
                principal.subject,
                payload.display_name,
                payload.visibility,
                bind_owner=True,
                connection=conn,
            )
            if flow_id is not None:
                insert_project_default(self.db, conn, project_scope, flow_id)
            if fields.get("restrict_exports"):
                self.db.execute(conn, "INSERT INTO project_export_policy VALUES (%s,%s)", (scope.tenant, project))
            if fields.get("members"):
                if payload.visibility.value != "shared" or not self.context.identities:
                    raise InvalidRequestError("初始成员需要共享工作区与已启用的用户目录")
                members = SpaceAdminStore(self.db)
                seen = {principal.subject}
                for member in payload.members:
                    try:
                        lookup = username_key(member.username.strip())
                    except ValueError as exc:
                        raise InvalidRequestError("用户名无效") from exc
                    accounts = IdentityTransaction(self.db, conn).rows("users", lookup=lookup, limit=1)
                    if not accounts or not accounts[0].get("enabled"):
                        raise InvalidRequestError("成员账号不可用", username=member.username)
                    subject = accounts[0]["subject"]
                    if subject in seen:
                        raise ConflictError("不能重复添加成员或所有者")
                    seen.add(subject)
                    role = Role(member.role)
                    authz.require_can_grant(principal, scope, role, subject=subject, request_id=request_id)
                    members.upsert_membership(subject, scope, role, connection=conn)
            directory.record_audit(
                AuditEvent(
                    subject=principal.subject,
                    action=Action.CREATE_WORKSPACE,
                    scope=scope,
                    outcome=AuditOutcome.ALLOWED,
                    target_type="project_space",
                    target_id=project,
                    request_id=request_id,
                    context={"phase": "committed", **({"implementation_flow_id": flow_id} if flow_id else {})},
                )
            )
            result = {
                "tenant": scope.tenant,
                "project": scope.project,
                "workspace": scope.workspace,
                "display_name": payload.display_name,
                "visibility": payload.visibility.value,
            }
            if flow_id is not None:
                result["implementation_flow_id"] = flow_id
            self.db.execute(
                conn,
                "INSERT INTO platform_space_receipts "
                "(tenant_id,actor,key_hash,payload_digest,response_json,created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                (
                    scope.tenant,
                    principal.subject,
                    key_hash,
                    digest,
                    encode(result),
                    datetime.now(UTC).replace(tzinfo=None),
                ),
            )
            return result
