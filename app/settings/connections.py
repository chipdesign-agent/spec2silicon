"""个人模型连接。按租户与主体限定每一次查询，明文只在内部快照中。"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.errors import ConfigurationError, ConflictError, InvalidRequestError, ResourceNotFoundError
from app.settings.crypto import SecretBox
from app.settings.model_policy import ModelCatalog, ModelTarget, SafeId


class ConnectionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str = Field(min_length=1, max_length=120)
    target_id: str = Field(pattern=SafeId)
    model: str = Field(min_length=1, max_length=200)
    key_action: Literal["keep", "replace", "clear"] = "keep"
    api_key: SecretStr | None = Field(default=None, max_length=512)
    enabled: bool = True


@dataclass(frozen=True)
class ModelSnapshot:
    source: Literal["personal", "organization"]
    connection_id: str
    revision: int
    target: ModelTarget
    model: str
    api_key: str = field(repr=False)
    binding_id: str = field(default="", repr=False)

    def public(self) -> dict:
        return {"source": self.source, "connection_id": self.connection_id, "revision": self.revision,
                "target_id": self.target.target_id, "protocol": self.target.protocol, "model": self.model}


def personal_purpose(tenant: str, owner: str, connection_id: str, digest: str) -> str:
    return f"model/personal/{tenant}/{owner}/{connection_id}/{digest}"


def validate_key(key: str) -> None:
    if not re.fullmatch(r"[\x21-\x7e]{1,512}", key):
        raise InvalidRequestError("模型 API Key 格式非法")


class ModelConnectionStore:
    def __init__(self, database: Any, box: SecretBox | None, catalog: ModelCatalog,
                 *, id_factory: Callable[[], str] = lambda: uuid4().hex) -> None:
        self.db, self.box, self.catalog, self._id_factory = database, box, catalog, id_factory

    def ensure_key_ready(self) -> None:
        if self.box is not None:
            return
        with self.db.connection() as conn:
            exists = self.db.fetch_one(conn, "SELECT 1 AS present FROM platform_model_connections WHERE secret_token IS NOT NULL LIMIT 1")
        if exists:
            self.require_box()

    def require_box(self) -> SecretBox:
        if self.box is None:
            raise ConfigurationError("模型凭据需要部署主密钥")
        return self.box

    def _row(self, conn: Any, tenant: str, owner: str, connection_id: str, *, lock: bool = False) -> dict:
        row = self.db.fetch_one(conn, "SELECT * FROM platform_model_connections "
            "WHERE tenant_id=%s AND owner_subject=%s AND connection_id=%s AND state<>'deleted'" +
            (" FOR UPDATE" if lock else ""), (tenant, owner, connection_id))
        if row is None:
            raise ResourceNotFoundError("个人模型连接不存在")
        return row

    def _pointer(self, conn: Any, tenant: str, owner: str, *, lock: bool = False) -> str | None:
        if lock:
            # 稳定行也覆盖首次创建、默认切换和清空 Key 的并发场景。
            self.db.execute(conn, "INSERT INTO platform_model_connection_defaults (tenant_id,owner_subject,connection_id) "
                "VALUES (%s,%s,NULL) ON DUPLICATE KEY UPDATE owner_subject=VALUES(owner_subject)", (tenant, owner))
        row = self.db.fetch_one(conn, "SELECT connection_id FROM platform_model_connection_defaults "
            "WHERE tenant_id=%s AND owner_subject=%s" + (" FOR UPDATE" if lock else ""), (tenant, owner))
        return row["connection_id"] if row else None

    def _ready(self, row: dict) -> bool:
        target = self.catalog.targets.get(row["target_id"])
        return bool(target and row["state"] == "enabled" and row["secret_token"] and row["verified_at"]
                    and target.digest == row["verified_digest"] == row["target_digest"])

    def _public(self, row: dict, default: str | None) -> dict:
        result = {key: row[key] for key in ("connection_id", "display_name", "target_id", "protocol", "model", "revision", "state", "verified_at")}
        result.update(secret_present=bool(row["secret_token"]), verified=self._ready(row), is_default=row["connection_id"] == default)
        return result

    def list(self, tenant: str, owner: str) -> list[dict]:
        with self.db.connection() as conn:
            default = self._pointer(conn, tenant, owner)
            rows = self.db.fetch_all(conn, "SELECT * FROM platform_model_connections WHERE tenant_id=%s AND owner_subject=%s "
                "AND state<>'deleted' ORDER BY display_name,connection_id LIMIT 100", (tenant, owner))
            return [self._public(row, default) for row in rows]

    def get(self, tenant: str, owner: str, connection_id: str) -> dict:
        with self.db.connection() as conn:
            row = self._row(conn, tenant, owner, connection_id)
            return self._public(row, self._pointer(conn, tenant, owner))

    def save(self, tenant: str, owner: str, payload: ConnectionWrite, *, connection_id: str | None = None,
             expected_revision: int | None = None) -> dict:
        target = self.catalog.get(payload.target_id)
        target.require_model(payload.model)
        name = payload.display_name.strip()
        if not name:
            raise InvalidRequestError("模型连接名称不能为空")
        key = payload.api_key.get_secret_value() if payload.api_key else None
        if (payload.key_action == "replace") != (key is not None):
            raise InvalidRequestError("替换凭据时必须且只能提交新 Key")
        with self.db.transaction() as conn:
            default = self._pointer(conn, tenant, owner, lock=True)
            old = self._row(conn, tenant, owner, connection_id, lock=True) if connection_id else None
            if old and old["revision"] != expected_revision:
                raise ConflictError("个人模型连接版本冲突")
            if old is None:
                size = self.db.fetch_one(conn, "SELECT COUNT(*) AS count FROM platform_model_connections "
                    "WHERE tenant_id=%s AND owner_subject=%s AND state<>'deleted'", (tenant, owner))
                if int(size["count"]) >= 100:
                    raise ConflictError("个人模型连接数量达到上限")
            cid = connection_id or self._id_factory()
            same_target = bool(old and old["target_digest"] == target.digest and old["protocol"] == target.protocol)
            if key is not None:
                validate_key(key)
                token = self.require_box().encrypt(key, purpose=personal_purpose(tenant, owner, cid, target.digest))
            elif payload.key_action == "keep" and old:
                if old["secret_token"] and not same_target:
                    raise InvalidRequestError("变更目标时必须重新提供或清除 API Key")
                token = old["secret_token"]
            else:
                token = None
            verified_at = None
            verified_digest = None
            revision = int(old["revision"]) + 1 if old else 1
            state = "enabled" if payload.enabled else "disabled"
            self.db.execute(conn, "INSERT INTO platform_model_connections (tenant_id,owner_subject,connection_id,display_name,"
                "target_id,protocol,model,secret_token,target_digest,revision,state,verified_digest,verified_at,updated_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE "
                "display_name=VALUES(display_name),target_id=VALUES(target_id),protocol=VALUES(protocol),model=VALUES(model),"
                "secret_token=VALUES(secret_token),target_digest=VALUES(target_digest),revision=VALUES(revision),state=VALUES(state),"
                "verified_digest=VALUES(verified_digest),verified_at=VALUES(verified_at),updated_at=VALUES(updated_at)",
                (tenant, owner, cid, name, target.target_id, target.protocol, payload.model, token, target.digest,
                 revision, state, verified_digest, verified_at))
            row = self._row(conn, tenant, owner, cid)
            if default == cid and not self._ready(row):
                self._set_pointer(conn, tenant, owner, None)
                default = None
            return self._public(row, default)

    def migrate_legacy(self, *, apply: bool) -> dict[str, int]:
        """仅按明确的租户与主体迁移；旧记录保留，删除后不会再次导入。"""
        from app.errors import ChipDesignError
        from app.persistence.identity_directory import IdentityTransaction
        from app.settings.store import purpose_for

        keys = ("connection.base_url", "connection.model", "connection.api_key")
        counts: Counter[str] = Counter()
        with self.db.connection() as conn:
            owners = self.db.fetch_all(conn, "SELECT DISTINCT tenant_id,owner FROM platform_settings "
                                       "WHERE setting_key IN (%s,%s,%s) AND owner<>'' ORDER BY tenant_id,owner", keys)
        for scope in owners:
            tenant, owner = scope["tenant_id"], scope["owner"]
            cid = hashlib.sha256(json.dumps(["legacy-model", tenant, owner]).encode()).hexdigest()[:32]
            with self.db.transaction() as conn:
                tx = IdentityTransaction(self.db, conn)
                user = tx.get("users", owner, lock=apply)
                member = self.db.fetch_one(conn, "SELECT 1 AS found FROM platform_memberships WHERE tenant_id=%s AND subject=%s LIMIT 1"
                                           + (" FOR UPDATE" if apply else ""), (tenant, owner))
                if not user or user.get("subject") != owner or user.get("enabled") is not True or not member:
                    counts["unconfirmed_owner"] += 1
                    continue
                rows = self.db.fetch_all(conn, "SELECT setting_key,value_json,secret_token,is_secret FROM platform_settings "
                                         "WHERE tenant_id=%s AND owner=%s AND setting_key IN (%s,%s,%s)"
                                         + (" FOR UPDATE" if apply else ""), (tenant, owner, *keys))
                by_key = {row["setting_key"]: row for row in rows}
                if by_key.keys() != set(keys) or not by_key[keys[2]]["secret_token"] or not by_key[keys[2]]["is_secret"]:
                    counts["incomplete"] += 1
                    continue
                try:
                    base, model = (json.loads(by_key[key]["value_json"]) for key in keys[:2])
                    if not isinstance(base, str) or not isinstance(model, str) or not base or not model:
                        raise ValueError
                except (ValueError, TypeError):
                    counts["incomplete"] += 1
                    continue
                from app.settings.model_policy import canonical_base
                try:
                    canonical = canonical_base(base)
                except InvalidRequestError:
                    counts["target_not_approved"] += 1
                    continue
                eligible = [target for target in self.catalog.targets.values() if target.base_url == canonical]
                if len(eligible) != 1:
                    counts["ambiguous_target" if eligible else "target_not_approved"] += 1
                    continue
                target = eligible[0]
                try:
                    target.require_model(model)
                except ChipDesignError:
                    counts["model_not_approved"] += 1
                    continue
                try:
                    box = self.require_box()
                    key = box.decrypt(by_key[keys[2]]["secret_token"], purpose=purpose_for(tenant, owner, keys[2]))
                    validate_key(key)
                except ChipDesignError:
                    counts["unusable_credential"] += 1
                    continue
                if apply:
                    self._pointer(conn, tenant, owner, lock=True)
                if self.db.fetch_one(conn, "SELECT connection_id FROM platform_model_connections "
                                     "WHERE tenant_id=%s AND owner_subject=%s AND connection_id=%s", (tenant, owner, cid)):
                    counts["already_migrated"] += 1
                    continue
                size = self.db.fetch_one(conn, "SELECT COUNT(*) AS count FROM platform_model_connections "
                                         "WHERE tenant_id=%s AND owner_subject=%s AND state<>'deleted'", (tenant, owner))
                if int(size["count"]) >= 100:
                    counts["connection_limit"] += 1
                    continue
                if apply:
                    token = box.encrypt(key, purpose=personal_purpose(tenant, owner, cid, target.digest))
                    self.db.execute(conn, "INSERT INTO platform_model_connections (tenant_id,owner_subject,connection_id,display_name,"
                                    "target_id,protocol,model,secret_token,target_digest,revision,state,updated_at) "
                                    "VALUES (%s,%s,%s,'Migrated connection',%s,%s,%s,%s,%s,1,'enabled',UTC_TIMESTAMP(6))",
                                    (tenant, owner, cid, target.target_id, target.protocol, model, token, target.digest))
                counts["migrated" if apply else "eligible"] += 1
        return dict(counts)

    def _set_pointer(self, conn: Any, tenant: str, owner: str, cid: str | None) -> None:
        self.db.execute(conn, "UPDATE platform_model_connection_defaults SET connection_id=%s WHERE tenant_id=%s AND owner_subject=%s", (cid, tenant, owner))

    def set_default(self, tenant: str, owner: str, cid: str | None, *, expected_revision: int | None) -> dict:
        with self.db.transaction() as conn:
            self._pointer(conn, tenant, owner, lock=True)
            if cid:
                row = self._row(conn, tenant, owner, cid, lock=True)
                if row["revision"] != expected_revision or not self._ready(row):
                    raise ConflictError("只有已验证且版本一致的连接可以设为默认")
            self._set_pointer(conn, tenant, owner, cid)
        return {"connection_id": cid}

    def delete(self, tenant: str, owner: str, cid: str, expected_revision: int) -> None:
        with self.db.transaction() as conn:
            default = self._pointer(conn, tenant, owner, lock=True)
            row = self._row(conn, tenant, owner, cid, lock=True)
            if row["revision"] != expected_revision:
                raise ConflictError("个人模型连接版本冲突")
            if default == cid:
                self._set_pointer(conn, tenant, owner, None)
            self.db.execute(conn, "UPDATE platform_model_connections SET state='deleted',secret_token=NULL,"
                "verified_at=NULL,verified_digest=NULL,revision=revision+1,updated_at=UTC_TIMESTAMP(6) "
                "WHERE tenant_id=%s AND owner_subject=%s AND connection_id=%s", (tenant, owner, cid))

    def snapshot(self, tenant: str, owner: str, cid: str | None = None, *, verified: bool = True,
                 decrypt: bool = True, expected_revision: int | None = None) -> ModelSnapshot:
        with self.db.connection() as conn:
            cid = cid or self._pointer(conn, tenant, owner)
            if not cid:
                raise ConfigurationError("请先设置个人默认模型", reason="MODEL_NOT_CONFIGURED")
            row = self._row(conn, tenant, owner, cid)
        target = self.catalog.get(row["target_id"])
        if expected_revision is not None and row["revision"] != expected_revision:
            raise ConflictError("模型连接版本已变更", reason="MODEL_CONFIG_DRIFT")
        if row["state"] != "enabled" or not row["secret_token"] or row["target_digest"] != target.digest or row["protocol"] != target.protocol:
            raise ConfigurationError("个人模型连接无可用凭据", reason="MODEL_NOT_CONFIGURED")
        if verified and not self._ready(row):
            raise ConfigurationError("请先完成当前模型连接的生成测试", reason="MODEL_NOT_VERIFIED")
        target.require_model(row["model"])
        key = self.require_box().decrypt(row["secret_token"], purpose=personal_purpose(tenant, owner, cid, target.digest)) if decrypt else ""
        return ModelSnapshot("personal", cid, int(row["revision"]), target, row["model"], key)

    def verified(self, tenant: str, owner: str, snapshot: ModelSnapshot) -> None:
        with self.db.transaction() as conn:
            self._pointer(conn, tenant, owner, lock=True)
            row = self._row(conn, tenant, owner, snapshot.connection_id, lock=True)
            if row["revision"] != snapshot.revision or row["target_digest"] != snapshot.target.digest or row["state"] != "enabled":
                raise ConflictError("测试期间个人配置已改变，请重试")
            self.db.execute(conn, "UPDATE platform_model_connections SET verified_at=%s,verified_digest=%s "
                "WHERE tenant_id=%s AND owner_subject=%s AND connection_id=%s", (datetime.now(UTC).replace(tzinfo=None),
                    snapshot.target.digest, tenant, owner, snapshot.connection_id))
