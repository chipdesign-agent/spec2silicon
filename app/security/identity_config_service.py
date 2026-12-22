"""单实例 OIDC 版本、测试证据及原子激活；网络调用不持数据库锁。"""

from __future__ import annotations

import hashlib
import secrets
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

from pydantic import SecretStr

from app.errors import AuthenticationError, ConfigurationError, ConflictError, ResourceNotFoundError
from app.security.identity_models import OidcDraft, OidcVersion
from app.security.oidc import GroupRoleMapping, LoginAttempt, OidcClient, RoleGrant, distinct_bindings
from app.settings.crypto import mask_secret


class VersionAttemptStore:
    def __init__(self, identities, metadata: dict[str, Any]) -> None:
        self.identities = identities
        self.metadata = metadata
        self.consumed: dict[str, Any] | None = None

    def create(self, attempt: LoginAttempt) -> None:
        with self.identities.repository.transaction() as tx:
            tx.put("attempts", attempt.state_hash, {"attempt": attempt.model_dump(mode="json"), "metadata": self.metadata,
                                                   "consumed": False}, new=True)
            if tx.database:
                tx.database.execute(tx.connection, "INSERT INTO platform_login_attempts (state_hash,nonce,code_verifier,return_to,created_at,expires_at) VALUES (%s,%s,%s,%s,%s,%s)",
                                    (attempt.state_hash, attempt.nonce, attempt.code_verifier, attempt.return_to,
                                     attempt.created_at.replace(tzinfo=None), attempt.expires_at.replace(tzinfo=None)))

    def consume(self, state_hash: str, *, now: datetime) -> LoginAttempt | None:
        with self.identities.repository.transaction() as tx:
            row = tx.get("attempts", state_hash, lock=True)
            if not row or row["consumed"]:
                return None
            attempt = LoginAttempt.model_validate(row["attempt"])
            if attempt.expires_at <= now or row["metadata"] != self.metadata:
                return None
            row["consumed"] = True
            tx.put("attempts", state_hash, row)
            if tx.database:
                tx.database.execute(tx.connection, "UPDATE platform_login_attempts SET consumed_at=%s WHERE state_hash=%s AND consumed_at IS NULL", (now.replace(tzinfo=None), state_hash))
            self.consumed = row["metadata"]
            return attempt

    def purge_expired(self, *, now: datetime) -> int:
        removed = 0
        with self.identities.repository.transaction() as tx:
            for row in tx.rows("attempts", limit=1000):
                attempt = LoginAttempt.model_validate(row["attempt"])
                if attempt.expires_at <= now:
                    tx.delete_state("attempts", attempt.state_hash)
                    if tx.database:
                        tx.database.execute(tx.connection, "DELETE FROM platform_login_attempts WHERE state_hash=%s AND expires_at<=%s",
                                            (attempt.state_hash, now.replace(tzinfo=None)))
                    removed += 1
        return removed


class IdentityConfigService:
    def __init__(self, identities, box, network, *, public_base_url: str) -> None:
        from urllib.parse import urlsplit
        parts = urlsplit(public_base_url)
        if parts.scheme != "https" or not parts.netloc or parts.username or parts.query or parts.fragment or parts.path not in {"", "/"}:
            raise ConfigurationError("CDA_PUBLIC_BASE_URL 必须是 HTTPS 公共站点 origin")
        self.identities, self.box, self.network = identities, box, network
        hostname = (parts.hostname or "").encode("idna").decode("ascii").lower()
        host = f"[{hostname}]" if ":" in hostname else hostname
        self.base_url = f"https://{host}" + (f":{parts.port}" if parts.port not in {None, 443} else "")
        self._jwks: dict[str, Any] = {}
        self._probe_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cda-oidc-probe")
        self._probe_slots = threading.BoundedSemaphore(4)
        with identities.repository.transaction() as tx:
            after = ""
            while True:
                rows = tx.rows("versions", after=after, limit=1000)
                for row in rows:
                    if row.get("secret_token"):
                        self.secret(OidcVersion.model_validate(row))
                if len(rows) < 1000:
                    break
                after = rows[-1]["version"]

    def version(self, version: str, tx=None) -> OidcVersion:
        if tx is None:
            with self.identities.repository.transaction() as current:
                return self.version(version, current)
        value = tx.get("versions", version)
        if not value:
            raise ResourceNotFoundError("OIDC 配置版本不存在")
        result = OidcVersion.model_validate(value)
        if result.version != version:
            raise AuthenticationError("OIDC 版本记录身份不匹配")
        return result

    @staticmethod
    def purpose(version: str) -> str:
        return "identity:instance:" + version + ":client_secret"

    def secret(self, version: OidcVersion) -> str:
        if not version.secret_token:
            return ""
        if not self.box:
            raise ConfigurationError("OIDC 密文缺少主密钥")
        return self.box.decrypt(version.secret_token.get_secret_value(), purpose=self.purpose(version.version))

    def save(self, actor: str, draft: OidcDraft, expected: int, *, source: str = "database") -> OidcVersion:
        with self.identities.repository.transaction() as tx:
            policy = self.identities.policy(tx, lock=True)
            if actor != "user:recovery" or source not in {"legacy_environment", "legacy_database"}:
                self.identities.assert_actor(tx, actor)
            if policy.policy_revision != expected:
                raise ConflictError("认证策略版本冲突")
            version_id = secrets.token_hex(16)
            value = draft.model_dump(mode="json", exclude={"client_secret", "secret_action"})
            secret = ""
            if draft.secret_action == "keep" and (policy.draft_version or policy.active_version):
                secret = self.secret(self.version(policy.draft_version or policy.active_version, tx))
            elif draft.secret_action == "replace":
                if not draft.client_secret or not draft.client_secret.get_secret_value():
                    raise ConfigurationError("替换 Secret 时必须提供新值")
                secret = draft.client_secret.get_secret_value()
            if secret and not self.box:
                raise ConfigurationError("保存 Client Secret 需要部署主密钥")
            version = OidcVersion(version=version_id, config=value, secret_hint=mask_secret(secret) if secret else "",
                                  secret_token=SecretStr(self.box.encrypt(secret, purpose=self.purpose(version_id))) if secret else None,
                                  created_by=actor, source=source)
            # 保存允许不完整草稿，协议校验由连接测试执行；URL 边界仍在正式调用前校验。
            tx.put("versions", version_id, version.stored(), new=True)
            policy.draft_version = version_id
            policy.policy_revision += 1
            self.identities.save_policy(tx, policy)
            self.identities.audit(tx, "oidc_draft_saved", actor, target=version_id)
            return version

    def client(self, version: OidcVersion, metadata: dict[str, Any], *, test: bool = False) -> OidcClient:
        from app.security.oidc import OidcSettings
        try:
            settings = version.settings(self.secret(version), self.base_url + ("/api/v3/auth/oidc-test/callback" if test else "/api/v3/auth/callback"))
            settings = OidcSettings.model_validate(settings.model_dump() | {"allowed_algorithms": getattr(self.network, "algorithms", ("RS256", "PS256", "ES256"))})
        except (ValueError, ConfigurationError):
            raise ConfigurationError("OIDC 候选配置不完整或不可解密") from None
        grants = tuple(RoleGrant.model_validate(item) for item in version.config["grants"])
        client = OidcClient(settings, attempts=VersionAttemptStore(self.identities, metadata),
                            role_mapping=GroupRoleMapping(grants), http=self.network)
        if version.version in self._jwks:
            client._jwks = self._jwks[version.version]
        else:
            self._jwks[version.version] = client._jwks_cache()
        return client

    def connection_test(self, actor: str, session_hash: str, version_id: str, key: str) -> dict:
        operation_id = hashlib.sha256((actor + session_hash + version_id + key).encode()).hexdigest()
        with self.identities.repository.transaction() as tx:
            previous = tx.get("operations", operation_id)
            if previous:
                return previous
            version = self.version(version_id, tx)
            result = {"operation_id": operation_id, "kind": "connection", "version": version_id, "actor": actor,
                      "session_hash": session_hash, "network": self.network.fingerprint, "state": "running",
                      "created_at": self.identities.now().isoformat(), "expires_at": (self.identities.now() + timedelta(minutes=30)).isoformat()}
            tx.put("operations", operation_id, result, new=True)
        started = time.monotonic()
        try:
            if not self._probe_slots.acquire(blocking=False):
                raise AuthenticationError("OIDC 探测队列已满")
            future = self._probe_pool.submit(self._probe, version)
            future.add_done_callback(lambda _future: self._probe_slots.release())
            discovery = future.result(timeout=20)
            result.update(state="passed", detail="Discovery and JWKS verified; no login performed", discovery=discovery)
        except (AuthenticationError, ConfigurationError, ValueError, TimeoutError) as exc:
            result.update(state="failed", detail="OIDC configuration, network or discovery validation failed", error_code=type(exc).__name__)
        result["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        with self.identities.repository.transaction() as tx:
            tx.put("operations", operation_id, result)
            self.identities.audit(tx, "oidc_connection_test", actor, outcome=result["state"], target=version_id)
        return result

    def _probe(self, version: OidcVersion) -> dict:
        from app.security.oidc import _jwt_module
        client = self.client(version, {})
        discovery = client.discovery()
        for url in (discovery.authorization_endpoint, discovery.token_endpoint, discovery.jwks_uri):
            self.network.addresses(url)
        if discovery.end_session_endpoint:
            self.network.addresses(discovery.end_session_endpoint)
        payload = self.network.get_json(discovery.jwks_uri, timeout=10)
        keys = payload.get("keys")
        if not isinstance(keys, list) or not 1 <= len(keys) <= 64:
            raise AuthenticationError("JWKS 没有有效签名密钥")
        jwt = _jwt_module()
        valid = False
        for value in keys:
            if (not isinstance(value, dict) or not value.get("kid") or value.get("use") not in {None, "sig"}
                    or value.get("kty") not in {"RSA", "EC"} or value.get("alg") not in {None, "RS256", "PS256", "ES256"}):
                continue
            try:
                jwt.PyJWK(value)
                valid = True
            except (ValueError, jwt.PyJWTError):
                continue
        if not valid:
            raise AuthenticationError("JWKS 公钥材料非法")
        return discovery.model_dump(mode="json")

    def close(self) -> None:
        self._probe_pool.shutdown(wait=False, cancel_futures=True)

    def begin(self, return_to: str = "/projects", *, actor: str = "", session_hash: str = "", version_id: str = "", reauth: bool = False, operation_id: str = ""):
        policy = self.identities.policy()
        test = bool(version_id)
        if not test and not policy.active_version:
            raise ConfigurationError("SSO 未启用")
        version = self.version(version_id or policy.active_version)
        metadata = {"purpose": "reauth" if reauth else "test" if test else "normal", "version": version.version,
                    "epoch": policy.oidc_epoch, "actor": actor, "session_hash": session_hash, "network": self.network.fingerprint,
                                        "operation_id": operation_id, "started_at": int(self.identities.now().timestamp())}
        client = self.client(version, metadata, test=test)
        discovery = client.discovery()
        for url in (discovery.authorization_endpoint, discovery.token_endpoint, discovery.jwks_uri):
            self.network.addresses(url)
        authorization = client.begin_login(return_to, reauthenticate=reauth)
        if test:
            operation_id = operation_id or hashlib.sha256(authorization.state.encode()).hexdigest()
            operation = metadata | {"operation_id": operation_id, "kind": "login", "state": "running",
                                    "expires_at": (self.identities.now() + timedelta(minutes=30)).isoformat()}
            with self.identities.repository.transaction() as tx:
                tx.put("operations", operation_id, operation)
        else:
            operation_id = ""
        return authorization, operation_id

    def complete(self, state: str, code: str, *, test: bool, session_hash: str = "", error: bool = False):
        state_hash = "sha256:" + hashlib.sha256(state.encode()).hexdigest()
        with self.identities.repository.transaction() as tx:
            row = tx.get("attempts", state_hash)
        if not row:
            raise AuthenticationError("登录尝试不存在")
        metadata = row["metadata"]
        if (metadata["purpose"] == "test") != test or metadata["network"] != self.network.fingerprint:
            raise AuthenticationError("登录尝试来源或网络策略不匹配")
        if metadata["purpose"] in {"test", "reauth"}:
            if not session_hash or metadata["session_hash"] != session_hash:
                raise AuthenticationError("登录测试发起会话不匹配")
            self.identities.require_admin(metadata["actor"], session_hash)
        policy = self.identities.policy()
        if not test and (metadata["epoch"] != policy.oidc_epoch or metadata["version"] != policy.active_version):
            raise AuthenticationError("登录期间 SSO 配置发生变化")
        version = self.version(metadata["version"])
        client = self.client(version, metadata, test=test)
        if error:
            client._attempts.consume(state_hash, now=self.identities.now())
            raise AuthenticationError("IdP 拒绝了登录")
        result = client.complete_login(code, state)
        if test:
            operation_id = metadata.get("operation_id") or hashlib.sha256(state.encode()).hexdigest()
            with self.identities.repository.transaction() as tx:
                operation = tx.get("operations", operation_id)
                operation.update(state="passed", subject=result.claims.sub, issuer=result.claims.iss,
                                 roles=[binding.model_dump(mode="json") for binding in result.bindings])
                tx.put("operations", operation_id, operation)
                self.identities.audit(tx, "oidc_login_test", metadata["actor"], target=version.version)
            return result, metadata
        # 身份及权限变化前复核 epoch；签发会话时再次在策略锁下校验。
        current = self.identities.policy()
        if current.oidc_epoch != metadata["epoch"] or current.active_version != version.version:
            raise AuthenticationError("登录期间活动版本已改变")
        return result, metadata

    def finish_reauthentication(self, result, metadata: dict) -> None:
        from app.security.identity_models import pair_digest
        if result.claims.auth_time is None or result.claims.auth_time < metadata["started_at"] - 60:
            raise AuthenticationError("IdP 未证明近期重新认证")
        if result.claims.auth_time > int(self.identities.now().timestamp()) + 60:
            raise AuthenticationError("IdP auth_time 在未来")
        with self.identities.repository.transaction() as tx:
            policy = self.identities.policy(tx, lock=True)
            identity = tx.get("external", pair_digest(result.claims.iss, result.claims.sub))
            if not identity or identity["subject"] != metadata["actor"] or policy.oidc_epoch != metadata["epoch"]:
                raise AuthenticationError("重新认证身份或活动版本不一致")
            user = self.identities.user(metadata["actor"], tx)
            if not user.enabled or not user.is_instance_admin:
                raise AuthenticationError("实例管理员已被撤权")
            source = tx.get("sessions", metadata["session_hash"])
            if not source or source["method"] != "oidc" or source["version"] != metadata["version"]:
                raise AuthenticationError("重新认证原会话不匹配")
            source["reauthenticated_at"] = self.identities.now().isoformat()
            tx.put("sessions", metadata["session_hash"], source)
            self.identities.audit(tx, "oidc_reauthenticated", metadata["actor"])

    def _evidence(self, tx, version: str, actor: str, session_hash: str) -> None:
        seen = set()
        after = ""
        while True:
            rows = tx.rows("operations", after=after, limit=1000)
            for row in rows:
                if (row.get("version") == version and row.get("actor") == actor and row.get("session_hash") == session_hash
                        and row.get("state") == "passed" and row.get("network") == self.network.fingerprint
                        and datetime.fromisoformat(row["expires_at"]) > self.identities.now()):
                    seen.add(row["kind"])
            if len(rows) < 1000:
                break
            after = rows[-1]["operation_id"]
        if not {"connection", "login"} <= seen:
            raise ConflictError("需要当前版本、会话及网络策略下的有效连接与真实登录测试")

    def verified_sso_admin(self, tx, version_id: str, actor: str, session_hash: str) -> bool:
        issuer = self.version(version_id, tx).config["issuer"]
        candidates = []
        after = ""
        while True:
            rows = tx.rows("operations", after=after, limit=1000)
            candidates.extend(row for row in rows if row.get("kind") == "login" and row.get("state") == "passed"
                              and row.get("version") == version_id and row.get("actor") == actor
                              and row.get("session_hash") == session_hash and row.get("network") == self.network.fingerprint
                              and datetime.fromisoformat(row["expires_at"]) > self.identities.now())
            if len(rows) < 1000:
                break
            after = rows[-1]["operation_id"]
        from app.security.identity_models import pair_digest
        for result in candidates:
            external = tx.get("external", pair_digest(issuer, result.get("subject", "")))
            if external and external["issuer"] == issuer:
                user = self.identities.user(external["subject"], tx)
                if user.enabled and user.is_instance_admin:
                    return True
        return False

    @staticmethod
    def _validate_mapping_authority(tx, version: OidcVersion, actor: str) -> None:
        from app.persistence.identity_store import MySQLDirectory
        from app.security.authorization import Action, AuthorizationService, WorkspaceVisibility
        from app.security.identity import PrincipalKind
        from app.security.scope import Role

        try:
            bindings = distinct_bindings(tuple(RoleGrant.model_validate(item).to_binding()
                                               for item in version.config.get("grants", [])))
        except ValueError as exc:
            raise ConfigurationError("组授权规则无效或冲突") from exc
        if not bindings:
            return
        directory = MySQLDirectory(tx.database, connection=tx.connection)
        authz = AuthorizationService(directory)
        principal = authz.principal(actor, kind=PrincipalKind.USER)
        for binding in bindings:
            scope = binding.scope
            if scope.workspace:
                authz.require_owner(principal, scope)
                if (binding.role is not Role.VIEWER
                        or directory.workspace_visibility(scope) is not WorkspaceVisibility.SHARED):
                    raise ConfigurationError("组映射仅支持共享工作区的只读授权，写权限由所有者手工授予")
            else:
                authz.authorize(principal, scope, Action.MANAGE_MEMBERS, target_type="oidc_mapping",
                                target_id=version.version)

    def transition(self, actor: str, session_hash: str, action: str, expected: int, *, version: str = "",
                   local_enabled: bool | None = None, key: str) -> dict:
        self.identities.require_admin(actor, session_hash, recent=True,
                                      recovery=action in {"disable", "rollback", "enable_local"} or (action == "policy" and local_enabled is True))
        receipt = hashlib.sha256((actor + session_hash + key).encode()).hexdigest()
        request = {"action": action, "expected": expected, "version": version, "local_enabled": local_enabled}
        with self.identities.repository.transaction() as tx:
            policy = self.identities.policy(tx, lock=True)
            if actor != "user:recovery":
                self.identities.assert_actor(tx, actor)
            previous = tx.get("operations", receipt)
            if previous:
                if previous["request"] != request:
                    raise ConflictError("幂等键已用于其他请求")
                return previous["result"]
            if policy.policy_revision != expected:
                raise ConflictError("认证策略版本冲突")
            if action in {"activate", "rollback"}:
                self._validate_mapping_authority(tx, self.version(version, tx), actor)
                if action == "activate":
                    self._evidence(tx, version, actor, session_hash)
                elif version not in policy.activated_versions:
                    raise ConflictError("不能回滚到从未激活的版本")
                if not self.identities.local_admins(tx):
                    raise ConflictError("需要可登录的 Local 管理员恢复路径")
                policy.active_version = version
                policy.needs_retest = action == "rollback"
                policy.oidc_epoch += 1
                if version not in policy.activated_versions:
                    policy.activated_versions.append(version)
                source = self.identities.context(session_hash)
                if action == "rollback" and source.method not in {"local", "recovery"}:
                    raise ConflictError("回滚必须使用 Local 管理员或部署恢复会话")
                if action == "activate" and not policy.local_enabled:
                    raise ConflictError("激活前请先启用日常 Local 管理员恢复路径")
                if action == "rollback" and not policy.local_enabled:
                    policy.local_enabled = True
                    policy.local_epoch += 1
            elif action == "disable":
                if not self.identities.local_admins(tx):
                    raise ConflictError("禁用 SSO 前必须存在可登录 Local 管理员")
                policy.active_version = None
                policy.needs_retest = False
                policy.local_enabled = True
                policy.oidc_epoch += 1
            elif action in {"policy", "enable_local"}:
                if action == "policy" and local_enabled is None:
                    raise ConflictError("需要显式指定 Local 开关")
                if local_enabled is False:
                    if not policy.active_version:
                        raise ConflictError("不存在活动 SSO，不能关闭 Local")
                    self._evidence(tx, policy.active_version, actor, session_hash)
                    if not self.identities.recovery_configured:
                        raise ConflictError("关闭 Local 前必须配置独立的部署恢复凭据")
                    if not self.verified_sso_admin(tx, policy.active_version, actor, session_hash):
                        raise ConflictError("必须完成一个启用的 SSO 实例管理员的真实登录测试")
                selected_local = bool(local_enabled) if action == "policy" else True
                if policy.local_enabled != selected_local:
                    policy.local_epoch += 1
                policy.local_enabled = selected_local
            else:
                raise ConflictError("未知认证策略动作")
            policy.policy_revision += 1
            self.identities.save_policy(tx, policy)
            self.identities.audit(tx, "oidc_" + action, actor, target=version)
            result = policy.model_dump(mode="json")
            tx.put("operations", receipt, {"operation_id": receipt, "kind": "mutation", "request": request, "result": result}, new=True)
            return result
