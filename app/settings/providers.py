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
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.agent.provenance import ENV_API_KEY, ENV_BASE_URL, ENV_MODE, ENV_MODEL
from app.errors import (
    ChipDesignError,
    ConfigurationError,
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
from app.settings.store import SettingsStore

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
    ) -> None:
        self._db = database
        self._db.ensure_schema()
        self._box = box
        self._policy = policy or EndpointPolicy()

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
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, (tenant,))
        return tuple(_record_from_row(row) for row in rows)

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
        base_url: str,
        model: str,
        api_key: str | None = None,
        display_name: str | None = None,
        enabled: bool | None = None,
        make_default: bool = False,
        updated_by: str = "",
    ) -> ProviderRecord:
        """新增或覆盖一条提供方；``api_key`` 为空表示沿用旧密文。

        ``enabled`` / ``display_name`` 为 ``None`` 时保持旧值（新建时分别取
        ``True`` / 空串），避免"只换密钥"把停用项意外打开。
        """

        tenant = _tenant(tenant_id)
        pid = _provider_id(provider_id)
        url = self._checked_url(base_url)
        model_text = _bounded(model, label="模型名", limit=MODEL_MAX)
        if not model_text:
            raise InvalidRequestError("模型名不能为空", provider=pid)
        name = (
            _bounded(display_name, label="显示名", limit=DISPLAY_NAME_MAX)
            if display_name is not None
            else None
        )
        actor = _bounded(updated_by, label="修改者标识", limit=ACTOR_MAX)
        key_text = (api_key or "").strip()
        if len(key_text) > API_KEY_MAX:
            raise InvalidRequestError("API Key 过长", limit=API_KEY_MAX)
        moment = datetime.now(UTC)

        with self._db.transaction() as conn:
            existing = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = %s",
                (tenant, pid),
            )
            if key_text:
                token = self._require_box().encrypt(key_text, purpose=purpose_for(tenant, pid))
                hint = mask_secret(key_text)
            elif existing is not None:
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
            row = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = %s",
                (tenant, pid),
            )
        if row is None:
            raise StorageBackendError("保存提供方后未能读回", provider=pid, tenant=tenant)
        return _record_from_row(row)

    def set_default(
        self, tenant_id: str, provider_id: str, *, updated_by: str = ""
    ) -> ProviderRecord:
        """切换默认提供方；只允许启用中的项，且同事务内清掉旧默认。"""

        tenant = _tenant(tenant_id)
        pid = _provider_id(provider_id)
        actor = _bounded(updated_by, label="修改者标识", limit=ACTOR_MAX)
        moment = datetime.now(UTC)
        with self._db.transaction() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = %s",
                (tenant, pid),
            )
            if row is None:
                raise ResourceNotFoundError("模型提供方不存在", provider=pid, tenant=tenant)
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
            updated = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_llm_providers "
                "WHERE tenant_id = %s AND provider_id = %s",
                (tenant, pid),
            )
        if updated is None:
            raise StorageBackendError("切换默认后未能读回", provider=pid, tenant=tenant)
        return _record_from_row(updated)

    def delete(self, tenant_id: str, provider_id: str) -> bool:
        """删除一条提供方；未命中不报错。删除默认项后回落到 .env，不静默改选。"""

        tenant = _tenant(tenant_id)
        pid = _provider_id(provider_id)
        with self._db.transaction() as conn:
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
                endpoint=url,
                denial=str(exc.context.get("denial") or exc.code),
                reason=exc.message,
            ) from exc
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

    env: Mapping[str, str]
    source: str
    provider_id: str | None = None
    model: str | None = None
    max_calls: int | None = None
    provider_revision: int | None = None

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
        )
        # 库里有密文而进程没有主密钥：在装配期失败，而不是把密钥读成空。
        store.ensure_key_ready()

    explicit = (provider_id or source.get(ENV_PROVIDER) or "").strip()
    if explicit:
        row = store.get(tenant, explicit)
        if row is None:
            raise ConfigurationError(
                "显式选择的模型提供方不存在", provider=explicit, tenant=tenant
            )
        if not row.enabled:
            raise ConfigurationError(
                "显式选择的模型提供方已停用", provider=explicit, tenant=tenant
            )
    else:
        row = store.default_provider(tenant)

    if settings_store is None and database is not None:
        settings_store = SettingsStore(database)
    max_calls = _budget_from_env(source)
    if settings_store is not None:
        configured = settings_store.read(tenant, BUDGET_KEY)
        if configured is not None:
            max_calls = int(configured)

    if row is None:
        return LLMResolution(env=source, source="env", max_calls=max_calls)

    merged = dict(source)
    merged[ENV_BASE_URL] = row.base_url
    merged[ENV_MODEL] = row.model
    merged[ENV_API_KEY] = store.read_api_key(tenant, row.provider_id)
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
