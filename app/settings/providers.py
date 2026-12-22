"""``platform_llm_providers``：租户级模型端点登记与运行期解析（阶段 7）。

分层口径：

* **数据库优先于 .env**：只要库里有启用的提供方，``base_url`` / ``model`` /
  ``api_key`` 三项就一起取库里的值，不和 .env 拼接——两处各取一部分会让
  "到底在调谁"无法回答；
* **显式导入**：``python -m app.settings.providers import`` 把 .env 里的一次性
  凭据加密落库；命令只打印条数、provider_id 与末四位，不打印密钥；
* **热生效**：解析发生在每次运行装配（``build_services``）里，保存后下一次运行
  即生效，不需要重启进程；
* **replay 不读数据库**：回放必须离线可重复，库故障不能让既有录制跑不通；
* **端点先校验再落库**：写入时过 :class:`~app.security.llm_endpoint.EndpointPolicy`
  （https、私网、白名单），运行时 HTTP 客户端还会做 DNS 复核，坏地址不会等到
  第一次真调用才暴露；
* 库里已有密文而进程没有主密钥时 fail-closed（复用
  :func:`~app.settings.crypto.require_box_for_existing`），不把密钥读成空串。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from app.agent.provenance import ENV_API_KEY, ENV_BASE_URL, ENV_MODE, ENV_MODEL
from app.errors import (
    ChipDesignError,
    ConfigurationError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.enums import LLMMode
from app.observability.logging import configure_logging
from app.persistence.db_profiles import DatabaseProfile, resolve_profile
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file
from app.security.llm_endpoint import EndpointPolicy
from app.settings.crypto import (
    SECRET_KEY_ENV,
    SecretBox,
    mask_secret,
    require_box_for_existing,
)
from app.settings.model_policy import ModelCatalog, ModelTarget, canonical_base
from app.settings.store import SettingsStore

if TYPE_CHECKING:
    from app.agent.llm_factory import LLMSelection

#: 解析提供方时使用的租户；与 ``AuthMode.NONE`` 的隐式本地主体保持一致。
ENV_PROVIDER_TENANT = "CDA_LLM_PROVIDER_TENANT"
#: 显式选择提供方（留空表示用 ``is_default=1`` 的那一条）。
ENV_PROVIDER = "CDA_LLM_PROVIDER"
#: 单次运行的模型调用上限（库里的 ``llm.max_calls_per_run`` 优先）。
ENV_MAX_CALLS_PER_RUN = "LLM_MAX_CALLS_PER_RUN"

DEFAULT_TENANT = "local"
#: 设置目录里的配额键；存储层只接受登记过的键。
BUDGET_KEY = "llm.max_calls_per_run"

TENANT_ID_MAX = 64
PROVIDER_ID_MAX = 64
DISPLAY_NAME_MAX = 120
ACTOR_MAX = 128
MODEL_MAX = 200
URL_MAX = 2048
API_KEY_MAX = 512
#: provider_id 进入 URL/日志，限制成小写稳定标识，避免大小写两份同名配置。
PROVIDER_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")

_COLUMNS = (
    "tenant_id, provider_id, display_name, base_url, model, api_key_token, "
    "api_key_hint, enabled, is_default, revision, updated_at, updated_by"
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def purpose_for(tenant_id: str, provider_id: str) -> str:
    """密文用途：租户 + 提供方；换一个租户或 id 都解不开。"""

    return f"llm-provider/{tenant_id}/{provider_id}"


def organization_purpose(tenant: str, provider: str, digest: str) -> str:
    return f"model/organization/{tenant}/{provider}/{digest}"


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _tenant(tenant_id: str) -> str:
    text = (tenant_id or "").strip()
    if not text or len(text) > TENANT_ID_MAX:
        raise InvalidRequestError("租户标识非法", tenant_id=tenant_id)
    return text


def _provider_id(provider_id: str) -> str:
    text = (provider_id or "").strip().lower()
    if not PROVIDER_ID_PATTERN.match(text):
        raise InvalidRequestError(
            "提供方标识必须是小写字母/数字开头、最长 64 位的 [a-z0-9._-]",
            provider_id=provider_id,
        )
    return text


def _bounded(value: str, *, label: str, limit: int) -> str:
    text = (value or "").strip()
    if len(text) > limit:
        raise InvalidRequestError(f"{label}过长", limit=limit)
    return text


@dataclass(frozen=True)
class ProviderRecord:
    """一条提供方的安全投影：密钥只有末四位提示，没有明文。"""

    tenant_id: str
    provider_id: str
    display_name: str
    base_url: str
    model: str
    hint: str
    enabled: bool
    is_default: bool
    revision: int
    updated_at: datetime
    updated_by: str
    target_id: str | None = None
    protocol: str | None = None
    binding_id: str = field(default="", repr=False)
    verified_at: datetime | None = None

    def describe(self) -> dict[str, Any]:
        """给管理界面/CLI 的投影；任何字段都不含明文密钥。"""

        return {
            "tenant_id": self.tenant_id,
            "provider_id": self.provider_id,
            "display_name": self.display_name,
            "base_url": self.base_url,
            "model": self.model,
            "api_key_hint": self.hint,
            "enabled": self.enabled,
            "is_default": self.is_default,
            "revision": self.revision,
            "updated_at": self.updated_at.isoformat(),
            "updated_by": self.updated_by,
        }


@dataclass(frozen=True)
class SecretProviderRow:
    """轮换需要的密文行；只承载密文。"""

    tenant_id: str
    provider_id: str
    token: str


class ProviderStore:
    """``platform_llm_providers`` 的最小读写面。"""

    def __init__(
        self,
        database: PlatformDatabase,
        *,
        box: SecretBox | None = None,
        policy: EndpointPolicy | None = None,
        catalog: ModelCatalog | None = None,
    ) -> None:
        self._db = database
        self._db.ensure_schema()
        self._box = box
        self._policy = policy or EndpointPolicy()
        self.catalog = catalog

    def _lock_tenant(self, conn: Any, tenant: str) -> None:
        if self.catalog is None:
            return
        if self._db.fetch_one(conn, "SELECT tenant_id FROM platform_tenants WHERE tenant_id=%s FOR UPDATE", (tenant,)) is None:
            raise ResourceNotFoundError("模型租户不存在")

    # ------------------------------------------------------------------ 主密钥

    @property
    def key_id(self) -> str | None:
        return None if self._box is None else self._box.key_id

    def secret_tokens(self) -> tuple[SecretProviderRow, ...]:
        """全部密文行；缺载荷视为记录损坏，不跳过。"""

        sql = (
            "SELECT tenant_id, provider_id, api_key_token FROM platform_llm_providers "
            "WHERE api_key_token IS NOT NULL ORDER BY tenant_id, provider_id"
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql)
        result: list[SecretProviderRow] = []
        for row in rows:
            token = row.get("api_key_token")
            if not token:
                raise StorageBackendError(
                    "模型提供方缺少密文载荷", provider=str(row.get("provider_id"))
                )
            result.append(
                SecretProviderRow(
                    tenant_id=str(row["tenant_id"]),
                    provider_id=str(row["provider_id"]),
                    token=str(token),
                )
            )
        return tuple(result)

    def ensure_key_ready(self) -> None:
        """有密文就必须有主密钥，否则拒绝以无密钥状态运行。"""

        require_box_for_existing(self._box, (row.token for row in self.secret_tokens()))

    def rotate_secrets(self, new_box: SecretBox) -> int:
        """把提供方密文换封到新主密钥；先全量验证旧钥可解，再统一写入。"""

        if self._box is None:
            raise ConfigurationError(
                f"提供方密钥轮换需要旧主密钥：先设置 {SECRET_KEY_ENV}", env=SECRET_KEY_ENV
            )
        rows = self.secret_tokens()
        planned: list[tuple[SecretProviderRow, str]] = []
        for row in rows:
            purpose = purpose_for(row.tenant_id, row.provider_id)
            plaintext = self._box.decrypt(row.token, purpose=purpose)
            planned.append((row, new_box.encrypt(plaintext, purpose=purpose)))
        sql = (
            "UPDATE platform_llm_providers SET api_key_token = %s "
            "WHERE tenant_id = %s AND provider_id = %s"
        )
        with self._db.transaction() as conn:
            for row, token in planned:
                updated = self._db.execute(conn, sql, (token, row.tenant_id, row.provider_id))
                if updated != 1:
                    raise StorageBackendError(
                        "轮换时提供方记录已被改动",
                        provider=row.provider_id,
                        tenant_id=row.tenant_id,
                    )
        self._box = new_box
        return len(planned)

    # ------------------------------------------------------------------ 查询

    def list(self, tenant_id: str) -> tuple[ProviderRecord, ...]:
        tenant = _tenant(tenant_id)
        sql = (
            f"SELECT {_COLUMNS} FROM platform_llm_providers "
            "WHERE tenant_id = %s ORDER BY provider_id"
        )
        if self.catalog is not None and self.catalog.targets:
            sql = ("SELECT p.*, m.target_id, m.target_digest, m.protocol, m.binding_id, m.verified_at FROM platform_llm_providers p "
                   "LEFT JOIN platform_model_organization m ON m.tenant_id=p.tenant_id AND m.provider_id=p.provider_id "
                   "AND m.revision=p.revision WHERE p.tenant_id=%s ORDER BY p.provider_id")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, (tenant,))
        if self.catalog is None:
            return tuple(_record_from_row(row) for row in rows)
        items = []
        for row in rows:
            items.append(self._managed_view(row))
        return tuple(items)

    def _managed_view(self, row: dict) -> ProviderRecord:
        record = _record_from_row(row)
        target = self.catalog.targets.get(record.target_id or "")
        approved = (target is not None and target.digest == row.get("target_digest")
                    and target.base_url == record.base_url and target.protocol == record.protocol)
        return replace(record, base_url=record.base_url if approved else "", hint="",
                       verified_at=record.verified_at if approved else None)

    def get(self, tenant_id: str, provider_id: str) -> ProviderRecord | None:
        tenant = _tenant(tenant_id)
        pid = _provider_id(provider_id)
        row = self._fetch_row(tenant, pid)
        return None if row is None else _record_from_row(row)

    def default_provider(self, tenant_id: str) -> ProviderRecord | None:
        """返回该租户启用的默认提供方；停用行不参与解析，多默认视为损坏。"""

        tenant = _tenant(tenant_id)
        sql = (
            f"SELECT {_COLUMNS} FROM platform_llm_providers "
            "WHERE tenant_id = %s AND is_default = 1 ORDER BY provider_id"
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, (tenant,))
        records = [_record_from_row(row) for row in rows]
        if len(records) > 1:
            raise StorageBackendError(
                "默认模型提供方不唯一：请重新指定默认项", tenant=tenant, count=len(records)
            )
        if not records or not records[0].enabled:
            return None
        return records[0]

    def resolve_snapshot(self, tenant_id: str, provider_id: str | None = None, *, decrypt: bool = True,
                         verified: bool = True, expected_revision: int | None = None,
                         expected_binding: str | None = None) -> tuple[ProviderRecord, str, ModelTarget | None] | None:
        tenant = _tenant(tenant_id)
        with self._db.connection() as conn:
            if self.catalog is not None:
                if provider_id is None:
                    raise InvalidRequestError("公司模型必须显式选择")
                pid = _provider_id(provider_id)
                row = self._db.fetch_one(conn, "SELECT p.*, m.target_id, m.target_digest, m.protocol, m.binding_id, m.verified_at "
                    "FROM platform_llm_providers p JOIN platform_model_organization m "
                    "ON m.tenant_id=p.tenant_id AND m.provider_id=p.provider_id AND m.revision=p.revision "
                    "WHERE p.tenant_id=%s AND p.provider_id=%s", (tenant, pid))
                if row is None:
                    raise ResourceNotFoundError("公司模型不存在或尚未接管")
                target = self.catalog.get(row["target_id"])
                if target.digest != row["target_digest"] or target.base_url != row["base_url"] or target.protocol != row["protocol"]:
                    raise ConfigurationError("公司模型目标变化，必须重新绑定凭据")
                target.require_model(row["model"])
                if verified and not row["verified_at"]:
                    from app.errors import LLMUnavailableError
                    raise LLMUnavailableError("请先验证当前公司模型版本", reason="MODEL_NOT_VERIFIED")
                purpose = organization_purpose(tenant, pid, target.digest)
            else:
                target = None
                if provider_id:
                    pid = _provider_id(provider_id)
                    row = self._db.fetch_one(conn, f"SELECT {_COLUMNS} FROM platform_llm_providers WHERE tenant_id = %s AND provider_id = %s", (tenant, pid))
                    if row is None:
                        raise ConfigurationError("显式选择的模型提供方不存在")
                else:
                    rows = self._db.fetch_all(conn, f"SELECT {_COLUMNS} FROM platform_llm_providers WHERE tenant_id = %s AND is_default = 1 ORDER BY provider_id", (tenant,))
                    if len(rows) > 1:
                        raise StorageBackendError("默认模型提供方不唯一")
                    if not rows:
                        return None
                    row = rows[0]
                    pid = row["provider_id"]
                purpose = purpose_for(tenant, pid)
            record = _record_from_row(row)
            if ((expected_revision is not None and record.revision != expected_revision)
                    or (expected_binding is not None and record.binding_id != expected_binding)):
                raise ConflictError("公司模型连接已变更", reason="MODEL_CONFIG_DRIFT")
            if not record.enabled:
                if provider_id:
                    raise ConfigurationError("模型提供方已停用")
                return None
            if target is None:
                self._checked_url(record.base_url)
            key = self._require_box().decrypt(str(row["api_key_token"]), purpose=purpose) if decrypt else ""
            return record, key, target

    def mark_verified(self, record: ProviderRecord) -> None:
        with self._db.transaction() as conn:
            self._lock_tenant(conn, record.tenant_id)
            changed = self._db.execute(conn, "UPDATE platform_model_organization SET verified_at=UTC_TIMESTAMP(6) "
                                       "WHERE tenant_id=%s AND provider_id=%s AND revision=%s AND binding_id=%s",
                                       (record.tenant_id, record.provider_id, record.revision, record.binding_id))
            if changed != 1:
                raise ConflictError("测试期间公司模型已变化", reason="MODEL_CONFIG_DRIFT")

    def read_api_key(self, tenant_id: str, provider_id: str) -> str:
        """解密提供方密钥；仅供服务端装配客户端，不经过任何响应。"""

        tenant = _tenant(tenant_id)
        pid = _provider_id(provider_id)
        row = self._fetch_row(tenant, pid)
        if row is None:
            raise ResourceNotFoundError("模型提供方不存在", provider=pid, tenant=tenant)
        _record_from_row(row)  # 先做完整性校验，避免对半损坏记录解密
        return self._require_box().decrypt(
            str(row["api_key_token"]), purpose=purpose_for(tenant, pid)
        )

    # ------------------------------------------------------------------ 写入

    def put(
        self,
        tenant_id: str,
        provider_id: str,
        *,
        base_url: str | None,
        model: str,
        api_key: str | None = None,
        display_name: str | None = None,
        enabled: bool | None = None,
        make_default: bool = False,
        updated_by: str = "",
        expected_revision: int | None = None,
        target_id: str | None = None,
        adopt_legacy: bool = False,
    ) -> ProviderRecord:
        """新增或覆盖一条提供方；``api_key`` 为空表示沿用旧密文。

        ``enabled`` / ``display_name`` 为 ``None`` 时保持旧值（新建时分别取
        ``True`` / 空串），避免"只换密钥"把停用项意外打开。
        """

        tenant = _tenant(tenant_id)
        pid = _provider_id(provider_id)
        if self.catalog is not None and not target_id:
            raise InvalidRequestError("公司模型必须选用批准目标 ID")
        target = self.catalog.get(target_id) if self.catalog is not None and target_id else None
        if target is not None and base_url is not None and canonical_base(base_url) != target.base_url:
            raise InvalidRequestError("提交地址与批准目标不符")
        url = target.base_url if target else self._checked_url(base_url or "")
        model_text = _bounded(model, label="模型名", limit=MODEL_MAX)
        if not model_text:
            raise InvalidRequestError("模型名不能为空", provider=pid)
        if target:
            target.require_model(model_text)
        name = (
            _bounded(display_name, label="显示名", limit=DISPLAY_NAME_MAX)
            if display_name is not None
            else None
        )
        actor = _bounded(updated_by, label="修改者标识", limit=ACTOR_MAX)
        key_text = (api_key or "").strip()
        if len(key_text) > API_KEY_MAX or (key_text and not re.fullmatch(r"[\x21-\x7e]+", key_text)):
            raise InvalidRequestError("API Key 格式非法", limit=API_KEY_MAX)
        moment = datetime.now(UTC)

        with self._db.transaction() as conn:
            self._lock_tenant(conn, tenant)
            existing = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = %s FOR UPDATE",
                (tenant, pid),
            )
            revision = 0 if existing is None else int(existing["revision"])
            if (target and expected_revision is None and existing) or (expected_revision is not None and revision != expected_revision):
                raise ConflictError("公司模型配置版本冲突")
            bound = None if target is None or existing is None else self._db.fetch_one(conn,
                "SELECT target_digest,revision FROM platform_model_organization WHERE tenant_id=%s AND provider_id=%s", (tenant, pid))
            purpose = organization_purpose(tenant, pid, target.digest) if target else purpose_for(tenant, pid)
            if adopt_legacy:
                if (not target or target.protocol != "openai" or not existing or bound or key_text
                        or canonical_base(existing["base_url"]) != target.base_url or existing["model"] != model_text):
                    raise InvalidRequestError("旧组织凭据只能接管到同地址、同模型的批准 OpenAI 兼容目标")
                key_text = self._require_box().decrypt(existing["api_key_token"], purpose=purpose_for(tenant, pid))
                if not re.fullmatch(r"[\x21-\x7e]{1,512}", key_text):
                    raise InvalidRequestError("旧组织凭据不符合新格式要求")
            if key_text:
                token = self._require_box().encrypt(key_text, purpose=purpose)
                hint = mask_secret(key_text)
            elif existing is not None:
                if canonical_base(str(existing["base_url"])) != canonical_base(url) or (target and (not bound or bound["target_digest"] != target.digest or bound["revision"] != revision)):
                    raise InvalidRequestError("更改模型目标或接管旧凭据时必须重新配置 API Key")
                token = str(existing["api_key_token"] or "")
                hint = str(existing.get("api_key_hint") or "")
                if not token:
                    raise StorageBackendError(
                        "更新时缺少旧密文且未提供新密钥", provider=pid, tenant_id=tenant
                    )
            else:
                raise InvalidRequestError("新建模型提供方必须提供 API Key", provider=pid)

            resolved_name = (
                name
                if name is not None
                else str((existing or {}).get("display_name") or "")
            )
            resolved_enabled = (
                bool(existing.get("enabled")) if enabled is None and existing is not None
                else (True if enabled is None else bool(enabled))
            )
            is_default = bool(make_default) or (
                existing is not None and bool(existing.get("is_default"))
            )
            if is_default and not resolved_enabled:
                raise InvalidRequestError(
                    "默认模型提供方必须处于启用状态", provider=pid
                )
            if is_default:
                self._db.execute(
                    conn,
                    "UPDATE platform_llm_providers SET is_default = 0 "
                    "WHERE tenant_id = %s AND provider_id <> %s AND is_default = 1",
                    (tenant, pid),
                )
            self._db.execute(
                conn,
                "INSERT INTO platform_llm_providers "
                "(tenant_id, provider_id, display_name, base_url, model, api_key_token, "
                " api_key_hint, enabled, is_default, revision, updated_at, updated_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s, %s) "
                "ON DUPLICATE KEY UPDATE display_name = VALUES(display_name), "
                "base_url = VALUES(base_url), model = VALUES(model), "
                "api_key_token = VALUES(api_key_token), api_key_hint = VALUES(api_key_hint), "
                "enabled = VALUES(enabled), is_default = VALUES(is_default), "
                "revision = revision + 1, updated_at = VALUES(updated_at), "
                "updated_by = VALUES(updated_by)",
                (
                    tenant,
                    pid,
                    resolved_name,
                    url,
                    model_text,
                    token,
                    hint,
                    1 if resolved_enabled else 0,
                    1 if is_default else 0,
                    _naive(moment),
                    actor,
                ),
            )
            if target:
                binding_id = uuid4().hex
                self._db.execute(conn, "INSERT INTO platform_model_organization (tenant_id,provider_id,target_id,target_digest,protocol,revision,binding_id) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE target_id=VALUES(target_id),target_digest=VALUES(target_digest),protocol=VALUES(protocol),revision=VALUES(revision),binding_id=VALUES(binding_id),verified_at=NULL",
                    (tenant, pid, target.target_id, target.digest, target.protocol, revision + 1, binding_id))
            row = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = %s",
                (tenant, pid),
            )
        if row is None:
            raise StorageBackendError("保存提供方后未能读回", provider=pid, tenant=tenant)
        record = _record_from_row(row)
        return replace(record, hint="", target_id=target.target_id, protocol=target.protocol, binding_id=binding_id) if target else record

    def set_default(
        self, tenant_id: str, provider_id: str, *, updated_by: str = "", expected_revision: int | None = None
    ) -> ProviderRecord:
        """切换默认提供方；只允许启用中的项，且同事务内清掉旧默认。"""

        tenant = _tenant(tenant_id)
        pid = _provider_id(provider_id)
        actor = _bounded(updated_by, label="修改者标识", limit=ACTOR_MAX)
        moment = datetime.now(UTC)
        with self._db.transaction() as conn:
            self._lock_tenant(conn, tenant)
            row = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = %s",
                (tenant, pid),
            )
            if row is None:
                raise ResourceNotFoundError("模型提供方不存在", provider=pid, tenant=tenant)
            self._require_revision(row, expected_revision)
            if not bool(row.get("enabled")):
                raise InvalidRequestError("停用的提供方不能设为默认", provider=pid)
            self._db.execute(
                conn,
                "UPDATE platform_llm_providers SET is_default = 0 "
                "WHERE tenant_id = %s AND provider_id <> %s AND is_default = 1",
                (tenant, pid),
            )
            self._db.execute(
                conn,
                "UPDATE platform_llm_providers "
                "SET is_default = 1, revision = revision + 1, updated_at = %s, updated_by = %s "
                "WHERE tenant_id = %s AND provider_id = %s",
                (_naive(moment), actor, tenant, pid),
            )
            if self.catalog is not None:
                self._db.execute(conn, "UPDATE platform_model_organization SET revision=revision+1 "
                                 "WHERE tenant_id=%s AND provider_id=%s AND revision=%s", (tenant, pid, row["revision"]))
                sql = ("SELECT p.*,m.target_id,m.target_digest,m.protocol,m.binding_id,m.verified_at FROM platform_llm_providers p "
                       "LEFT JOIN platform_model_organization m ON m.tenant_id=p.tenant_id AND m.provider_id=p.provider_id "
                       "AND m.revision=p.revision WHERE p.tenant_id=%s AND p.provider_id=%s")
            else:
                sql = f"SELECT {_COLUMNS} FROM platform_llm_providers WHERE tenant_id = %s AND provider_id = %s"
            updated = self._db.fetch_one(conn, sql, (tenant, pid))
        if updated is None:
            raise StorageBackendError("切换默认后未能读回", provider=pid, tenant=tenant)
        return self._managed_view(updated) if self.catalog is not None else _record_from_row(updated)

    def _require_revision(self, row: dict, expected_revision: int | None) -> None:
        if (self.catalog is not None or expected_revision is not None) and row["revision"] != expected_revision:
            raise ConflictError("公司模型配置版本冲突")

    def delete(self, tenant_id: str, provider_id: str, *, expected_revision: int | None = None) -> bool:
        """删除一条提供方；未命中不报错。删除默认项后回落到 .env，不静默改选。"""

        tenant = _tenant(tenant_id)
        pid = _provider_id(provider_id)
        with self._db.transaction() as conn:
            self._lock_tenant(conn, tenant)
            if self.catalog is not None or expected_revision is not None:
                row = self._db.fetch_one(conn, "SELECT revision FROM platform_llm_providers WHERE tenant_id=%s AND provider_id=%s", (tenant, pid))
                if row is None:
                    return False
                self._require_revision(row, expected_revision)
            if self.catalog is not None:
                self._db.execute(conn, "DELETE FROM platform_model_organization WHERE tenant_id=%s AND provider_id=%s", (tenant, pid))
            return bool(
                self._db.execute(
                    conn,
                    "DELETE FROM platform_llm_providers "
                    "WHERE tenant_id = %s AND provider_id = %s",
                    (tenant, pid),
                )
            )

    # ------------------------------------------------------------------ 内部

    def _checked_url(self, base_url: str) -> str:
        url = (base_url or "").strip()
        if not url:
            raise InvalidRequestError("模型端点地址不能为空")
        if len(url) > URL_MAX:
            raise InvalidRequestError("模型端点地址过长", limit=URL_MAX)
        try:
            self._policy.check_url(url)
        except ChipDesignError as exc:
            raise InvalidRequestError(
                "模型端点未通过出站安全策略",
                denial=str(exc.context.get("denial") or exc.code),
                reason="MODEL_TARGET_DENIED",
            ) from None
        return url

    def _fetch_row(self, tenant: str, provider_id: str) -> dict[str, Any] | None:
        sql = (
            f"SELECT {_COLUMNS} FROM platform_llm_providers "
            "WHERE tenant_id = %s AND provider_id = %s"
        )
        with self._db.connection() as conn:
            return self._db.fetch_one(conn, sql, (tenant, provider_id))

    def _require_box(self) -> SecretBox:
        if self._box is None:
            raise ConfigurationError(
                f"写入或读取模型提供方密钥需要主密钥：{SECRET_KEY_ENV} 未设置",
                env=SECRET_KEY_ENV,
            )
        return self._box


@dataclass(frozen=True)
class LLMResolution:
    """一次运行装配前的模型配置结论；``env`` 是已合并（或原样）的变量视图。"""

    env: Mapping[str, str] = field(repr=False)
    source: str
    provider_id: str | None = None
    model: str | None = None
    max_calls: int | None = None
    provider_revision: int | None = None
    selection: LLMSelection | None = field(default=None, repr=False)

    @property
    def from_database(self) -> bool:
        return self.source == "database"

    def describe(self) -> str:
        if not self.from_database:
            return "环境变量（.env）"
        return f"数据库提供方 {self.provider_id}（模型 {self.model}）"


def resolve_llm_config(
    env: Mapping[str, str],
    *,
    store: ProviderStore | None = None,
    settings_store: SettingsStore | None = None,
    tenant_id: str | None = None,
    provider_id: str | None = None,
) -> LLMResolution:
    """按 ``LLM_MODE`` 合并数据库提供方与 .env；返回可直接装配客户端的变量视图。

    * ``live`` / ``record``：库里有默认（或显式选中）的提供方就用库，否则用 .env；
    * ``replay`` 与未配置模式：完全不碰数据库，回放保持离线可重复；
    * 显式选中的提供方不存在或已停用时直接失败，不回落 .env 掩盖选择错误；
    * ``store`` / ``settings_store`` 仅用于测试注入，生产由平台数据库构造。
    """

    source = dict(env)
    mode = (source.get(ENV_MODE) or "").strip().lower()
    if mode not in (LLMMode.LIVE.value, LLMMode.RECORD.value):
        return LLMResolution(
            env=source, source="env", max_calls=_budget_from_env(source)
        )

    tenant = _tenant(tenant_id or source.get(ENV_PROVIDER_TENANT) or DEFAULT_TENANT)
    database: PlatformDatabase | None = None
    if store is None:
        settings = PlatformSettings.from_env(source)
        if settings is None:
            return LLMResolution(
                env=source, source="env", max_calls=_budget_from_env(source)
            )
        database = PlatformDatabase(settings)
        store = ProviderStore(
            database,
            box=SecretBox.from_env(source),
            policy=EndpointPolicy.from_env(source),
            catalog=ModelCatalog.from_env(source) if source.get("CDA_MODEL_POLICY_FILE") else None,
        )
        # 库里有密文而进程没有主密钥：在装配期失败，而不是把密钥读成空。
        store.ensure_key_ready()

    explicit = (provider_id or source.get(ENV_PROVIDER) or "").strip()
    catalog = getattr(store, "catalog", None)
    if catalog is not None and not explicit:
        default = store.default_provider(tenant)
        explicit = default.provider_id if default else ""
    snapshot = store.resolve_snapshot(tenant, explicit or None) if explicit or catalog is None else None

    if settings_store is None and database is not None:
        settings_store = SettingsStore(database)
    max_calls = _budget_from_env(source)
    if settings_store is not None:
        configured = settings_store.read(tenant, BUDGET_KEY)
        if configured is not None:
            max_calls = int(configured)

    if snapshot is None:
        return LLMResolution(env=source, source="env", max_calls=max_calls)

    row, key, target = snapshot
    if target is not None:
        if mode != LLMMode.LIVE.value:
            raise ConfigurationError("受管组织凭据仅支持 live，不允许共享录制")
        from app.agent.llm_factory import selected_llm
        from app.agent.model_protocols import ProtocolClient
        selection = selected_llm(ProtocolClient(catalog, target, row.model, key), source="organization", revision=row.revision)
        return LLMResolution(source, "database", row.provider_id, row.model, max_calls, row.revision, selection)
    merged = dict(source)
    merged[ENV_BASE_URL] = row.base_url
    merged[ENV_MODEL] = row.model
    merged[ENV_API_KEY] = key
    return LLMResolution(
        env=merged,
        source="database",
        provider_id=row.provider_id,
        model=row.model,
        max_calls=max_calls,
        provider_revision=row.revision,
    )


def _budget_from_env(env: Mapping[str, str]) -> int | None:
    raw = (env.get(ENV_MAX_CALLS_PER_RUN) or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(
            f"{ENV_MAX_CALLS_PER_RUN} 必须是正整数", value=raw
        ) from exc
    if value < 1:
        raise ConfigurationError(f"{ENV_MAX_CALLS_PER_RUN} 必须 >= 1", value=value)
    return value


def _record_from_row(row: dict[str, Any]) -> ProviderRecord:
    provider_id = str(row.get("provider_id") or "")
    base_url = str(row.get("base_url") or "").strip()
    model = str(row.get("model") or "").strip()
    token = row.get("api_key_token")
    if not provider_id or not base_url or not model or not token:
        raise StorageBackendError(
            "模型提供方记录不完整",
            provider=provider_id or None,
            has_base_url=bool(base_url),
            has_model=bool(model),
            has_token=bool(token),
        )
    return ProviderRecord(
        tenant_id=str(row["tenant_id"]),
        provider_id=provider_id,
        display_name=str(row.get("display_name") or ""),
        base_url=base_url,
        model=model,
        hint=str(row.get("api_key_hint") or ""),
        enabled=bool(row.get("enabled")),
        is_default=bool(row.get("is_default")),
        revision=int(row.get("revision") or 0),
        updated_at=_utc(row["updated_at"]),
        updated_by=str(row.get("updated_by") or ""),
        target_id=row.get("target_id"),
        protocol=row.get("protocol"),
        binding_id=str(row.get("binding_id") or ""),
        verified_at=_utc(row["verified_at"]) if row.get("verified_at") else None,
    )


# --------------------------------------------------------------------------- CLI


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="模型提供方：显式导入与查看")
    parser.add_argument(
        "--profile",
        choices=tuple(profile.value for profile in DatabaseProfile),
        default=None,
        help="目标 profile；默认读取 CDA_MYSQL_PROFILE，未设置时为 main",
    )
    parser.add_argument("--tenant", default=DEFAULT_TENANT, help="目标租户（默认 local）")
    sub = parser.add_subparsers(dest="command", required=True)

    importer = sub.add_parser("import", help="把 .env 的 LLM_BASE_URL/LLM_MODEL/LLM_API_KEY 写入数据库")
    importer.add_argument("--provider-id", required=True, help="提供方标识（小写稳定 id）")
    importer.add_argument("--display-name", default=None, help="显示名（可省略）")
    importer.add_argument("--make-default", action="store_true", help="同时设为本租户默认")
    importer.add_argument("--disable", action="store_true", help="导入后保持停用")
    importer.add_argument("--target-id", help="受管目录中的批准目标 ID")
    importer.add_argument("--expected-revision", type=int, help="新建为 0；更新为当前版本")
    adopt = sub.add_parser("adopt-organization", help="显式接管同地址和同模型的旧组织凭据")
    adopt.add_argument("--provider-id", required=True)
    adopt.add_argument("--target-id", required=True)
    adopt.add_argument("--expected-revision", required=True, type=int)
    migrate = sub.add_parser("migrate-personal", help="检查或迁移完整的旧个人三元组")
    migrate.add_argument("--apply", action="store_true", help="缺省仅 dry-run，输出聚合数量")
    migrate.add_argument("--allow-production", action="store_true", help="显式批准在 main 对个人迁移写入")

    lister = sub.add_parser("list", help="列出本租户的提供方（不含明文密钥）")
    lister.add_argument("--json", action="store_true", help="以 JSON 输出描述投影")
    return parser


def _open_store(
    env: Mapping[str, str], profile: str | None
) -> tuple[ProviderStore, DatabaseProfile]:
    selected = resolve_profile(profile, env=env)
    settings = PlatformSettings.from_env(env, profile=selected)
    if settings is None or settings.profile is not selected:
        raise ConfigurationError(
            "未配置平台数据库：请设置 CDA_MYSQL_<PROFILE>_HOST/USER/PASSWORD/DATABASE",
            profile=selected.value,
        )
    store = ProviderStore(
        PlatformDatabase(settings),
        box=SecretBox.from_env(env),
        policy=EndpointPolicy.from_env(env),
        catalog=ModelCatalog.from_env(env) if env.get("CDA_MODEL_POLICY_FILE") else None,
    )
    return store, selected


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    loaded = load_env_file(env_path) if env_path is not None else []
    if loaded:
        print(f"已从 .env 读取：{', '.join(loaded)}（值不回显）", file=sys.stderr)

    args = _parser().parse_args(argv)
    store, selected = _open_store(os.environ, args.profile)

    if args.command == "migrate-personal":
        from app.persistence.model_connection_schema import MODEL_MIGRATIONS
        from app.persistence.schema import verify_migrations
        from app.settings.connections import ModelConnectionStore
        if store.catalog is None or not store.catalog.targets:
            raise ConfigurationError("迁移个人连接需要已批准的模型目录")
        if args.apply:
            from app.persistence.db_profiles import require_disposable
            require_disposable(store._db.settings.database, profile=selected, allow_production=args.allow_production)
        with store._db.connection(autocommit=True) as conn:
            verify_migrations(conn, MODEL_MIGRATIONS, scope="个人模型连接迁移")
        counts = ModelConnectionStore(store._db, store._box, store.catalog).migrate_legacy(apply=args.apply)
        print(json.dumps({"mode": "apply" if args.apply else "dry-run", "counts": counts}, sort_keys=True))
        return 0

    if args.command == "adopt-organization":
        row = store.get(args.tenant, args.provider_id)
        if row is None or store.catalog is None:
            raise ConfigurationError("找不到待接管的提供方或批准目录")
        store.put(args.tenant, args.provider_id, base_url=None, model=row.model,
                  target_id=args.target_id, expected_revision=args.expected_revision,
                  updated_by="cli:adopt", adopt_legacy=True)
        print("已按批准目录重封 1 条组织凭据")
        return 0

    if args.command == "import":
        missing = [
            name
            for name in (ENV_BASE_URL, ENV_MODEL, ENV_API_KEY)
            if not (os.environ.get(name) or "").strip()
        ]
        if missing:
            raise ConfigurationError(
                "导入来源不完整：请先在环境中提供这些变量（不打印其值）",
                missing=missing,
            )
        record = store.put(
            args.tenant,
            args.provider_id,
            base_url=os.environ[ENV_BASE_URL],
            model=os.environ[ENV_MODEL],
            api_key=os.environ[ENV_API_KEY],
            display_name=args.display_name,
            enabled=not args.disable,
            make_default=args.make_default,
            updated_by="cli:import",
            target_id=args.target_id,
            expected_revision=args.expected_revision,
        )
        print(
            f"导入完成：profile={selected.value} tenant={record.tenant_id} "
            f"provider={record.provider_id} model={record.model} "
            f"hint={record.hint or '（无）'} default={record.is_default} "
            f"enabled={record.enabled} revision={record.revision}"
        )
        return 0

    records = store.list(args.tenant)
    if args.json:
        print(json.dumps([item.describe() for item in records], ensure_ascii=False, indent=2))
        return 0
    for item in records:
        print(
            f"tenant={item.tenant_id} provider={item.provider_id} "
            f"model={item.model} default={item.is_default} enabled={item.enabled} "
            f"hint={item.hint or '（无）'} revision={item.revision}"
        )
    print(f"共 {len(records)} 条（profile={selected.value}）")
    return 0


def cli(argv: list[str] | None = None) -> int:
    try:
        return main(argv)
    except ChipDesignError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())


__all__ = [
    "BUDGET_KEY",
    "DEFAULT_TENANT",
    "ENV_MAX_CALLS_PER_RUN",
    "ENV_PROVIDER",
    "ENV_PROVIDER_TENANT",
    "LLMResolution",
    "ProviderRecord",
    "ProviderStore",
    "SecretProviderRow",
    "cli",
    "main",
    "purpose_for",
    "resolve_llm_config",
]
