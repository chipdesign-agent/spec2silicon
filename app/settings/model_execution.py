"""统一解析、数据出站授权与按次解密。委托中没有可重放的凭据。"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Literal, Self
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent.llm_http import request_bytes
from app.agent.model_protocols import ProtocolClient
from app.errors import AccessDeniedError, ChipDesignError, ConflictError, ConfigurationError, QuotaExceededError
from app.security.authorization import Action
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope
from app.settings.connections import ModelConnectionStore, ModelSnapshot
from app.settings.providers import ProviderStore


class ModelSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source: Literal["personal_default", "personal", "organization"] = "personal_default"
    connection_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.source == "personal_default") != (self.connection_id is None):
            raise ValueError("模型选择与连接 ID 不匹配")
        if self.source == "personal" and not re.fullmatch(r"[a-f0-9]{32}", self.connection_id or ""):
            raise ValueError("个人连接 ID 格式非法")
        return self


class ModelLimits:
    def __init__(self, database) -> None:
        self.db = database

    @contextmanager
    def acquire(self, tenant: str, actor: str) -> Iterator[None]:
        id_ = uuid4().hex
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.db.transaction() as conn:
            self.db.execute(conn, "INSERT INTO platform_model_limits (bucket_id,window_id,reserved) VALUES ('concurrency',0,0) "
                "ON DUPLICATE KEY UPDATE bucket_id=VALUES(bucket_id)")
            self.db.fetch_one(conn, "SELECT bucket_id FROM platform_model_limits WHERE bucket_id='concurrency' FOR UPDATE")
            self.db.execute(conn, "DELETE FROM platform_model_leases WHERE expires_at<=UTC_TIMESTAMP(6)")
            active = self.db.fetch_one(conn, "SELECT COUNT(*) AS count FROM platform_model_leases")
            if int(active["count"]) >= 8:
                raise QuotaExceededError("实例模型并发已满", reason="MODEL_CONCURRENCY")
            for scope, seconds, limit in ((f"user:{tenant}:{actor}", 60, 20), (f"tenant:{tenant}", 60, 120),
                                          (f"tenant:{tenant}", 86400, 2000)):
                key = hashlib.sha256(f"{scope}:{seconds}".encode()).hexdigest()
                window = int(time.time()) // seconds
                self.db.execute(conn, "INSERT INTO platform_model_limits (bucket_id,window_id,reserved) VALUES (%s,%s,0) "
                    "ON DUPLICATE KEY UPDATE bucket_id=VALUES(bucket_id)", (key, window))
                row = self.db.fetch_one(conn, "SELECT window_id,reserved FROM platform_model_limits WHERE bucket_id=%s FOR UPDATE", (key,))
                count = int(row["reserved"]) if row["window_id"] == window else 0
                if count >= limit:
                    raise QuotaExceededError("模型调用预算已用尽", reason="MODEL_RATE_LIMIT")
                self.db.execute(conn, "UPDATE platform_model_limits SET window_id=%s,reserved=%s WHERE bucket_id=%s", (window, count + 1, key))
            self.db.execute(conn, "INSERT INTO platform_model_leases (lease_id,expires_at) VALUES (%s,%s)", (id_, now + timedelta(minutes=4)))
        try:
            yield
        finally:
            # 释放失败时由有界租期回收，不能把已计费成功的生成伪装成可重试失败。
            try:
                with self.db.transaction() as conn:
                    self.db.execute(conn, "DELETE FROM platform_model_leases WHERE lease_id=%s", (id_,))
            except ChipDesignError:
                from app.observability.logging import get_logger
                get_logger(__name__).warning("model capacity release deferred")


class GuardedModel:
    def __init__(self, initial: ModelSnapshot, resolve: Callable[[], ProtocolClient]) -> None:
        self.name, self.model, self.source = initial.target.protocol, initial.model, initial.public()
        self.max_tokens, self.timeout_s = 4096, 60.0
        self._resolve = resolve
        self.used = False

    def generate(self, *, prompt: str, hint: str = "") -> str:
        text = self._resolve().generate(prompt=prompt, hint=hint)
        self.used = True
        return text


class ModelExecutionService:
    def __init__(self, personal: ModelConnectionStore, organization: ProviderStore, *, personal_enabled: bool = False,
                 limits=None, client_factory: Callable = ProtocolClient, live: bool = True) -> None:
        self.personal, self.organization = personal, organization
        self.catalog = personal.catalog
        self.personal_enabled, self.live = personal_enabled, live
        self.limits = limits or ModelLimits(personal.db)
        self.client_factory = client_factory

    def require_enabled(self) -> None:
        if not self.personal_enabled:
            raise ConfigurationError("个人模型连接未启用", reason="BYOK_DISABLED")

    def _live(self) -> None:
        if not self.live:
            raise ConfigurationError("企业模型出站需要部署启用 live 模式", reason="MODEL_MODE_UNAVAILABLE")

    def _policy_digest(self, scope: ResourceScope) -> str:
        policy = self.catalog.projects.get(f"{scope.tenant}/{scope.project}")
        if policy is None:
            raise AccessDeniedError("项目数据出站未经批准")
        fields = {key: sorted(values) for key, values in policy.model_dump().items()}
        return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def _select(self, scope: ResourceScope, principal: Principal, selection: ModelSelection, categories: frozenset[str],
                *, decrypt: bool, expected: ModelSnapshot | None = None) -> ModelSnapshot:
        policy = self.catalog.projects.get(f"{scope.tenant}/{scope.project}")
        if policy is None or not categories or not categories <= policy.data_categories:
            raise AccessDeniedError("项目数据出站未经批准")
        if principal.kind not in {PrincipalKind.USER, PrincipalKind.SERVICE}:
            raise AccessDeniedError("当前主体不能调用企业模型")
        if selection.source != "organization":
            self.require_enabled()
            if principal.kind is not PrincipalKind.USER:
                raise AccessDeniedError("服务主体不能访问人员凭据")
            # 先验证元数据及项目许可，再读取密钥；禁止默认指针切换期间跨版本。
            candidate = self.personal.snapshot(scope.tenant, principal.subject, selection.connection_id, decrypt=False,
                                               expected_revision=expected.revision if expected else None)
            if candidate.target.target_id not in policy.personal_targets:
                raise AccessDeniedError("个人目标未获项目批准")
            return (self.personal.snapshot(scope.tenant, principal.subject, candidate.connection_id,
                    expected_revision=candidate.revision, decrypt=True) if decrypt else candidate)
        if selection.connection_id not in policy.organization_providers:
            raise AccessDeniedError("公司模型未获项目批准")
        if principal.kind is PrincipalKind.SERVICE and principal.subject not in policy.service_subjects:
            raise AccessDeniedError("服务主体未获模型调用授权")
        result = self.organization.resolve_snapshot(scope.tenant, selection.connection_id, decrypt=decrypt,
            expected_revision=expected.revision if expected else None, expected_binding=expected.binding_id if expected else None)
        if not result or result[2] is None:
            raise ConfigurationError("公司模型不可用", reason="MODEL_NOT_CONFIGURED")
        record, key, target = result
        return ModelSnapshot("organization", record.provider_id, record.revision, target, record.model, key, record.binding_id)

    def freeze(self, scope: ResourceScope, principal: Principal, selection: ModelSelection, categories: frozenset[str],
               *, credential_id: str = "") -> dict:
        self._live()
        snapshot = self._select(scope, principal, selection, categories, decrypt=False)
        return snapshot.public() | {"subject": principal.subject, "kind": principal.kind.value,
             "credential_id": credential_id, "target_digest": snapshot.target.digest, "categories": sorted(categories),
             "binding_id": snapshot.binding_id, "policy_digest": self._policy_digest(scope), "scope_key": scope.scope_key}

    def bound(self, scope: ResourceScope, frozen: dict, authorize: Callable[[], Principal]) -> GuardedModel:
        self._live()
        if frozen.get("scope_key") != scope.scope_key:
            raise AccessDeniedError("模型委托不属于当前工作区")
        selector = ModelSelection(source=frozen["source"], connection_id=frozen["connection_id"])
        categories = frozenset(frozen["categories"])

        def snapshot(*, decrypt: bool) -> ModelSnapshot:
            current = authorize()
            if current.subject != frozen["subject"] or current.kind.value != frozen["kind"]:
                raise AccessDeniedError("模型委托主体与当前授权不匹配")
            if self._policy_digest(scope) != frozen["policy_digest"]:
                raise ConflictError("模型委托的项目策略已改变", reason="MODEL_CONFIG_DRIFT")
            value = self._select(scope, current, selector, categories, decrypt=False)
            require_frozen(value)
            if not decrypt:
                return value
            decoded = self._select(scope, current, selector, categories, decrypt=True, expected=value)
            require_frozen(decoded)
            return decoded

        def require_frozen(value: ModelSnapshot) -> None:
            if (value.revision != frozen["revision"] or value.target.digest != frozen["target_digest"]
                    or value.binding_id != frozen["binding_id"] or value.model != frozen["model"]):
                raise ConflictError("模型委托的配置已改变", reason="MODEL_CONFIG_DRIFT")

        class LimitedClient:
            def generate(_, *, prompt: str, hint: str = "") -> str:
                with self.limits.acquire(scope.tenant, frozen["subject"]):
                    current = snapshot(decrypt=True)
                    return self.client_factory(self.catalog, current.target, current.model, current.api_key).generate(prompt=prompt, hint=hint)

        return GuardedModel(snapshot(decrypt=False), LimitedClient)

    def probe(self, tenant: str, owner: str, cid: str, revision: int, *, kind: str,
              authorize: Callable[[], None] | None = None) -> dict:
        self.require_enabled()
        self._live()
        value = self.personal.snapshot(tenant, owner, cid, verified=False, expected_revision=revision)

        def send(url: str, **kwargs) -> bytes:
            with self.limits.acquire(tenant, owner):
                if authorize is not None:
                    authorize()
                self.personal.snapshot(tenant, owner, cid, verified=False, decrypt=False, expected_revision=revision)
                return request_bytes(url, **kwargs)

        client = self.client_factory(self.catalog, value.target, value.model, value.api_key, max_tokens=64, timeout=15, send=send)
        if kind == "models":
            return {"items": client.list_models(), "revision": revision, "state": "credential_reachable"}
        if kind == "connection":
            client.list_models(max_pages=1)
            return {"revision": revision, "state": "credential_reachable"}
        if kind != "generation":
            raise ValueError("未知模型测试类型")
        client.generate(prompt="This is a connection check. Reply with the single word OK.")
        if authorize is not None:
            authorize()
        self.personal.verified(tenant, owner, value)
        return {"revision": revision, "state": "generation_verified"}

    def probe_organization(self, tenant: str, provider_id: str, actor: str, revision: int,
                           *, authorize: Callable[[], None]) -> dict:
        self._live()
        with self.limits.acquire(tenant, actor):
            authorize()
            snapshot = self.organization.resolve_snapshot(tenant, provider_id, verified=False, expected_revision=revision)
            if snapshot is None or snapshot[2] is None:
                raise ConfigurationError("公司模型未绑定批准目标", reason="MODEL_NOT_CONFIGURED")
            record, key, target = snapshot
            if record.revision != revision:
                raise ConflictError("公司模型版本已改变", reason="MODEL_CONFIG_DRIFT")
            self.client_factory(self.catalog, target, record.model, key, max_tokens=64, timeout=15).generate(
                prompt="This is a connection check. Reply with the single word OK.")
            authorize()
            self.organization.mark_verified(record)
        return {"state": "generation_verified", "revision": revision}

    def verify_actor(self, context, scope: ResourceScope, frozen: dict, action: Action) -> Principal:
        subject = frozen["subject"]
        if frozen["kind"] == "user" and context.identities is not None:
            account = context.identities.user(subject)
            if not account.enabled or account.must_change_password:
                raise AccessDeniedError("模型任务发起账号已停用或受限")
            principal = context.authz.principal(subject, kind=PrincipalKind.USER)
        elif frozen["kind"] == "service" and frozen["credential_id"]:
            found = context.tokens.get_with_scope(frozen["credential_id"])
            if not found:
                raise AccessDeniedError("模型任务服务凭据不存在")
            token, token_scope = found
            with context.identities.repository.transaction() as tx:
                metadata = tx.get("tokens", token.token_id)
            if (token.subject != subject or token_scope != scope or token.revoked_at is not None
                or token.expires_at <= datetime.now(UTC) or (metadata and not metadata.get("enabled", True))):
                raise AccessDeniedError("模型任务服务凭据不可用")
            principal = Principal(subject=subject, kind=PrincipalKind.SERVICE, issuer="service-token",
                                  bindings=(RoleBinding(scope=token_scope, role=token.role),))
        else:
            raise AccessDeniedError("模型任务没有可验证的发起者")
        context.authz.authorize(principal, scope, action)
        return principal
