"""企业用户、会话、恢复与实例管理业务；工程授权仍由原 RBAC 决定。"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr

from app.errors import AccessDeniedError, AuthenticationError, ConfigurationError, ConflictError
from app.security.identity import Principal, PrincipalKind
from app.security.identity_models import AuthPolicy, IdentityUser, SessionContext, pair_digest, username_key
from app.security.password_codec import password_hash, password_matches
from app.security.session import IssuedSession, SessionRecord, hash_session_token


class IdentityService:
    def __init__(self, repository, authz, sessions, *, env: Mapping[str, str] | None = None, spaces=None) -> None:
        self.repository, self.authz, self.sessions = repository, authz, sessions
        self.spaces = spaces
        self.env = dict(env or {})
        self.dummy_hash = password_hash(secrets.token_urlsafe(24))

    @property
    def recovery_configured(self) -> bool:
        from app.security.password_codec import hash_material
        try:
            username_key(self.env.get("CDA_RECOVERY_USERNAME", ""))
            hash_material(self.env.get("CDA_RECOVERY_PASSWORD_HASH", ""))
            return True
        except (ValueError, TypeError):
            return False

    @property
    def recovery_epoch(self) -> int:
        value = "\n".join(self.env.get(name, "") for name in
                          ("CDA_RECOVERY_USERNAME", "CDA_RECOVERY_PASSWORD_HASH", "CDA_RECOVERY_ALLOWED_CIDRS"))
        return int(hashlib.sha256(value.encode()).hexdigest()[:16], 16)

    @staticmethod
    def now() -> datetime:
        return datetime.now(UTC)

    def policy(self, tx=None, *, lock: bool = False) -> AuthPolicy:
        if tx is None:
            with self.repository.transaction() as current:
                return self.policy(current, lock=lock)
        document = tx.get("policy", "instance", lock=lock)
        if document is None:
            raise ConfigurationError("实例身份策略尚未初始化，请使用受控 identity_admin 命令")
        return AuthPolicy.model_validate(document)

    def available(self) -> tuple[bool, bool]:
        try:
            with self.repository.transaction() as tx:
                policy = self.policy(tx)
                after = ""
                local_ready = False
                while policy.local_enabled:
                    rows = tx.rows("users", after=after, limit=1000)
                    if any(row["enabled"] and row.get("password_hash") for row in rows):
                        local_ready = True
                        break
                    if len(rows) < 1000:
                        break
                    after = rows[-1]["subject"]
                return local_ready, bool(policy.active_version)
        except ConfigurationError:
            return False, False

    @staticmethod
    def save_policy(tx, policy: AuthPolicy) -> None:
        tx.put("policy", "instance", policy.model_dump(mode="json"))

    def audit(self, tx, event: str, subject: str, *, outcome: str = "allowed", target: str = "", reason: str = "") -> None:
        moment = self.now()
        key = moment.strftime("%Y%m%d%H%M%S%f") + secrets.token_hex(8)
        tx.put("events", key, {"event_id": key, "event": event, "subject": subject,
                               "outcome": outcome, "target": target, "reason": reason,
                               "created_at": moment.isoformat()}, new=True)

    def user(self, subject: str, tx=None) -> IdentityUser:
        if tx is None:
            with self.repository.transaction() as current:
                return self.user(subject, current)
        value = tx.get("users", subject)
        if not value:
            raise AuthenticationError("用户不存在或不可用")
        return IdentityUser.model_validate(value)

    def require_admin(self, subject: str, token_hash: str, *, recent: bool = False, recovery: bool = False) -> IdentityUser | None:
        record = self.sessions._store.get(token_hash)
        if not record or not record.active or record.expires_at <= self.now():
            raise AuthenticationError("管理会话已撤销或过期")
        context = self.context(token_hash)
        if context.subject != subject or record.subject != subject:
            raise AuthenticationError("会话主体不一致")
        self.validate_context(context)
        if context.method == "recovery":
            if recovery:
                return None
            raise AccessDeniedError("恢复会话仅允许恢复动作")
        user = self.user(subject)
        if not user.is_instance_admin or context.restricted:
            raise AccessDeniedError("需要实例管理员浏览器会话")
        if recent and (not context.reauthenticated_at or self.now() - context.reauthenticated_at > timedelta(minutes=5)):
            raise AuthenticationError("需要近期重新认证", reason="reauth_required")
        return user

    def context(self, token_hash: str) -> SessionContext:
        with self.repository.transaction() as tx:
            value = tx.get("sessions", token_hash)
        if not value:
            raise AuthenticationError("旧会话或来源不明的会话，请重新登录")
        context = SessionContext.model_validate(value)
        if context.token_hash != token_hash:
            raise AuthenticationError("会话上下文键不匹配")
        return context

    def validate_context(self, context: SessionContext) -> IdentityUser | None:
        policy = self.policy()
        if context.method == "recovery":
            credential = self.env.get("CDA_RECOVERY_PASSWORD_HASH", "")
            if not self.recovery_configured or not credential or context.epoch != self.recovery_epoch:
                raise AuthenticationError("恢复凭据已失效")
            return None
        user = self.user(context.subject)
        if not user.enabled or user.credential_version != context.credential_version:
            raise AuthenticationError("用户被停用或凭据已修改")
        if context.method == "local" and (not policy.local_enabled or context.epoch != policy.local_epoch):
            raise AuthenticationError("Local 登录已停用或会话策略已变更")
        if context.method == "oidc" and (context.epoch != policy.oidc_epoch or context.version != policy.active_version):
            raise AuthenticationError("SSO 配置已变更，请重新登录")
        return user

    def resolve(self, token: str | None) -> tuple[Principal, SessionRecord, SessionContext, bool]:
        record = self.sessions.resolve(token, touch=False)
        if self.now() - (record.last_seen_at or record.created_at) > timedelta(minutes=30):
            self.sessions.revoke(token)
            raise AuthenticationError("会话空闲过期")
        context = self.context(record.token_hash)
        if context.subject != record.subject:
            raise AuthenticationError("会话来源与主体不一致")
        user = self.validate_context(context)
        issuer = "local" if context.method == "local" else record.issuer
        if context.method == "oidc":
            with self.repository.transaction() as tx:
                version = tx.get("versions", context.version)
            if not version or record.issuer != version["config"]["issuer"]:
                raise AuthenticationError("会话 issuer 与活动配置不一致")
        principal = self.authz.principal(record.subject, kind=record.kind, issuer=issuer, display_name=record.display_name)
        self.sessions._store.touch(record.token_hash, now=self.now())
        return principal, record, context, bool(user and user.is_instance_admin)

    def issue(self, user: IdentityUser | None, method: str, *, issuer: str = "local", version: str | None = None,
              expected_epoch: int | None = None, bindings=None, auth_time: int | None = None, recovery_address: str = "") -> IssuedSession:
        now, token = self.now(), secrets.token_urlsafe(32)
        subject = user.subject if user else "user:recovery"
        record = SessionRecord(token_hash=hash_session_token(token), csrf_token=secrets.token_urlsafe(32), subject=subject,
                               kind=PrincipalKind.USER, issuer=issuer, display_name=user.display_name if user else "Recovery",
                               created_at=now, last_seen_at=now, expires_at=now + timedelta(minutes=15) if method == "recovery"
                               else now + timedelta(seconds=self.sessions._ttl_s))
        with self.repository.transaction() as tx:
            policy = self.policy(tx, lock=True)
            epoch = policy.oidc_epoch if method == "oidc" else policy.local_epoch
            if method == "local" and not policy.local_enabled:
                raise AuthenticationError("Local 登录在认证期间被禁用")
            if method == "recovery":
                if not self.recovery_configured or not recovery_address:
                    raise AuthenticationError("恢复会话必须绑定有效配置及可信客户地址")
                epoch = self.recovery_epoch
            if expected_epoch is not None and (epoch != expected_epoch or policy.active_version != version):
                raise ConflictError("登录期间配置已更改")
            if user and (not self.user(user.subject, tx).enabled or self.user(user.subject, tx).credential_version != user.credential_version):
                raise AuthenticationError("登录期间用户凭据发生变化")
            context = SessionContext(token_hash=record.token_hash, subject=subject, method=method, epoch=epoch,
                                     version=version, credential_version=user.credential_version if user else 0,
                                     reauthenticated_at=(now if method in {"local", "recovery"} else
                                         datetime.fromtimestamp(auth_time, UTC) if auth_time is not None and
                                         now.timestamp() - 300 <= auth_time <= now.timestamp() + 60 else None),
                                     restricted=bool(user and user.must_change_password), client_ip=recovery_address,
                                     session_id=secrets.token_hex(16))
            if tx.database is None:
                self.sessions._store.create(record)
            else:
                tx.database.execute(tx.connection, "INSERT INTO platform_sessions (token_hash,csrf_token,subject,kind,issuer,display_name,created_at,expires_at,last_seen_at,revoked_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                                    (record.token_hash, record.csrf_token, subject, "user", issuer, record.display_name,
                                     now.replace(tzinfo=None), record.expires_at.replace(tzinfo=None), now.replace(tzinfo=None), None))
            tx.put("sessions", record.token_hash, context.model_dump(mode="json"), new=True)
            if bindings is not None and self.spaces is not None:
                self.spaces.replace_idp_bindings(subject, bindings, connection=tx.connection)
            self.audit(tx, "login", subject, target=method)
        return IssuedSession(token=token, record=record)

    def limit(self, key: str, count: int, seconds: int) -> None:
        # 全局策略行串行化桶创建，包括没有任何旧行时的并发。
        moment = self.now().timestamp()
        digest = hashlib.sha256(key.encode()).hexdigest()
        denied = False
        with self.repository.transaction() as tx:
            self.policy(tx, lock=True)
            value = tx.get("limits", digest) or {"started": moment, "count": 0}
            if moment - value["started"] >= seconds:
                value = {"started": moment, "count": 0}
            denied = value["count"] >= count
            value["count"] += 1
            tx.put("limits", digest, value)
        if denied:
            from app.errors import QuotaExceededError
            raise QuotaExceededError("认证请求过于频繁，请稍后重试")

    def local_login(self, username: str, password: str, client_ip: str) -> IssuedSession:
        self.limit("login-ip:" + client_ip, 30, 300)
        self.limit("login-user:" + username.lower(), 5, 300)
        with self.repository.transaction() as tx:
            policy = self.policy(tx)
            rows = tx.rows("users", lookup=username_key(username), limit=1)
        user = IdentityUser.model_validate(rows[0]) if rows else None
        encoded = user.password_hash.get_secret_value() if user and user.password_hash else self.dummy_hash
        valid = password_matches(password, encoded)
        if not valid or not user or not user.enabled or not user.password_hash or not policy.local_enabled:
            with self.repository.transaction() as tx:
                self.audit(tx, "login", "unknown", outcome="denied", target="local")
            raise AuthenticationError("用户名或密码错误")
        if encoded.startswith("scrypt$16384$"):
            upgraded = password_hash(password)
            with self.repository.transaction() as tx:
                self.policy(tx, lock=True)
                current = self.user(user.subject, tx)
                if current.password_hash and current.password_hash.get_secret_value() == encoded:
                    current.password_hash = SecretStr(upgraded)
                    tx.put("users", current.subject, current.stored(), lookup=current.username_key)
        return self.issue(user, "local")

    def bootstrap(self, username: str, password: str) -> IdentityUser:
        user = IdentityUser(subject="user:local-" + secrets.token_hex(16), username=username,
                            username_key=username_key(username), password_hash=SecretStr(password_hash(password)),
                            display_name=username, is_instance_admin=True)
        with self.repository.transaction() as tx:
            if tx.get("policy", "instance", lock=True):
                raise ConflictError("实例已初始化，禁止重复引导")
            tx.put("policy", "instance", AuthPolicy().model_dump(mode="json"), new=True)
            tx.put("users", user.subject, user.stored(), new=True, lookup=user.username_key)
            self.audit(tx, "bootstrap", user.subject)
        return user

    def local_admins(self, tx) -> list[IdentityUser]:
        # 分页遍历，不因账号超过单页长度而误判最后管理员。
        users, after = [], ""
        while True:
            rows = tx.rows("users", after=after, limit=1000)
            users.extend(IdentityUser.model_validate(row) for row in rows)
            if len(rows) < 1000:
                break
            after = rows[-1]["subject"]
        return [user for user in users if user.enabled and user.is_instance_admin and user.password_hash and not user.must_change_password]

    def assert_actor(self, tx, actor: str) -> None:
        user = self.user(actor, tx)
        if not user.enabled or not user.is_instance_admin or user.must_change_password:
            raise AccessDeniedError("管理操作期间实例管理员已失去权限")

    def create_user(self, actor: str, username: str, password: str, *, admin: bool = False) -> IdentityUser:
        user = IdentityUser(subject="user:local-" + secrets.token_hex(16), username=username,
                            username_key=username_key(username), password_hash=SecretStr(password_hash(password)),
                            display_name=username, is_instance_admin=admin, must_change_password=True)
        with self.repository.transaction() as tx:
            self.policy(tx, lock=True)
            self.assert_actor(tx, actor)
            if tx.rows("users", lookup=user.username_key, limit=1):
                raise ConflictError("用户名已存在")
            tx.put("users", user.subject, user.stored(), new=True, lookup=user.username_key)
            self.audit(tx, "user_created", actor, target=user.subject)
        return user

    def update_user(self, actor: str, subject: str, *, enabled: bool | None = None,
                    admin: bool | None = None, display_name: str | None = None, password: str | None = None) -> IdentityUser:
        encoded = password_hash(password) if password is not None else None
        with self.repository.transaction() as tx:
            policy = self.policy(tx, lock=True)
            self.assert_actor(tx, actor)
            user = self.user(subject, tx)
            if enabled is not None:
                user.enabled = enabled
            if admin is not None:
                user.is_instance_admin = admin
            if display_name is not None:
                user.display_name = display_name
            if encoded:
                user.password_hash = SecretStr(encoded)
                user.must_change_password = True
            if enabled is not None or encoded:
                user.credential_version += 1
            tx.put("users", subject, user.stored(), lookup=user.username_key)
            if not self.local_admins(tx) and not (encoded and user.enabled and user.is_instance_admin):
                raise ConflictError("必须保留一个可登录的企业 Local 实例管理员")
            policy.policy_revision += 1
            self.save_policy(tx, policy)
            self.audit(tx, "user_changed", actor, target=subject)
        return user

    def change_password(self, token_hash: str, old_password: str, new_password: str) -> None:
        context = self.context(token_hash)
        user = self.validate_context(context)
        if not user or not user.password_hash or not password_matches(old_password, user.password_hash.get_secret_value()):
            raise AuthenticationError("当前密码错误")
        encoded = password_hash(new_password)
        with self.repository.transaction() as tx:
            self.policy(tx, lock=True)
            current = self.user(user.subject, tx)
            if current.credential_version != user.credential_version:
                raise ConflictError("凭据已发生变化")
            current.password_hash = SecretStr(encoded)
            current.must_change_password = False
            current.credential_version += 1
            tx.put("users", current.subject, current.stored(), lookup=current.username_key)
            self.audit(tx, "password_changed", current.subject)
        self.sessions.revoke_all(user.subject)

    def reauthenticate(self, token_hash: str, password: str) -> None:
        context = self.context(token_hash)
        user = self.validate_context(context)
        if context.method != "local" or not user or not user.password_hash:
            raise AuthenticationError("该会话需通过 OIDC 重新认证")
        self.limit("reauth:" + context.subject, 5, 300)
        if not password_matches(password, user.password_hash.get_secret_value()):
            raise AuthenticationError("当前密码错误")
        context.reauthenticated_at = self.now()
        with self.repository.transaction() as tx:
            tx.put("sessions", token_hash, context.model_dump(mode="json"))

    def recover_user(self, subject: str, password: str) -> IdentityUser:
        encoded = password_hash(password)
        with self.repository.transaction() as tx:
            policy = self.policy(tx, lock=True)
            user = self.user(subject, tx)
            if not user.username or not user.password_hash or subject in {"user:local", "user:local-admin", "user:recovery"}:
                raise AccessDeniedError("恢复只允许已有企业 Local 用户")
            user.enabled = True
            user.is_instance_admin = True
            user.password_hash = SecretStr(encoded)
            user.must_change_password = True
            user.credential_version += 1
            tx.put("users", subject, user.stored(), lookup=user.username_key)
            policy.local_enabled = True
            policy.local_epoch += 1
            policy.policy_revision += 1
            self.save_policy(tx, policy)
            self.audit(tx, "administrator_recovered", "user:recovery", target=subject)
        self.sessions.revoke_all(subject)
        return user

    def external_user(self, issuer: str, sub: str, display_name: str | None) -> IdentityUser:
        digest = pair_digest(issuer, sub)
        with self.repository.transaction() as tx:
            self.policy(tx, lock=True)
            identity = tx.get("external", digest)
            if identity:
                if identity["issuer"] != issuer or identity["sub"] != sub:
                    raise AuthenticationError("外部身份摘要碰撞")
                user = self.user(identity["subject"], tx)
                if not user.enabled:
                    raise AuthenticationError("用户已被停用")
                return user
            subject = "user:oidc-" + digest
            if tx.get("users", subject):
                raise AuthenticationError("外部身份关联缺失，不自动认领旧账号")
            user = IdentityUser(subject=subject, display_name=display_name or "OIDC user")
            tx.put("users", subject, user.stored(), new=True)
            tx.put("external", digest, {"issuer": issuer, "sub": sub, "subject": subject, "evidence": "verified_login"}, new=True)
            self.audit(tx, "oidc_user_created", subject)
            return user
