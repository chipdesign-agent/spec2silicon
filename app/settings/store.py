"""``platform_settings`` 的读写面（阶段 7）。

分层口径：

* 键名、作用域、类型、敏感标记全部来自 :mod:`app.settings.catalog`，存储层不
  接受"目录外"的键；
* 敏感值只在 ``secret_token`` 列，AAD 绑定 ``settings/<租户>/<主体或->/<键>``，
  把密文抄到别的租户/主体/键下解不开；
* :meth:`SettingsStore.get` / :meth:`list` 返回的记录**不含明文**（敏感项只有
  末四位提示）；需要明文的内部调用走 :meth:`SettingsStore.read`；
* 库里已有密文而进程没有主密钥时，:meth:`SettingsStore.ensure_key_ready` 让启动
  fail-closed，而不是把字段读成空；
* 读取时发现记录与目录不符（未知键、敏感标记不符、取值越界）一律
  ``StorageBackendError``，不猜测、不跳过。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.errors import ConfigurationError, InvalidRequestError, StorageBackendError
from app.persistence.platform_db import SUBJECT_LENGTH, PlatformDatabase
from app.settings.catalog import SettingSection, require_scope, spec_for
from app.settings.crypto import (
    SECRET_KEY_ENV,
    SecretBox,
    mask_secret,
    require_box_for_existing,
)

TENANT_ID_MAX = 64
OWNER_MAX = SUBJECT_LENGTH

_COLUMNS = (
    "tenant_id, owner, setting_key, value_json, secret_token, secret_hint, "
    "is_secret, revision, updated_at, updated_by"
)


def purpose_for(tenant_id: str, owner: str, key: str) -> str:
    """密文用途：租户 + 主体 + 键名；``-`` 代表租户级。"""

    return f"settings/{tenant_id}/{owner or '-'}/{key}"


def _naive(value: datetime) -> datetime:
    """MySQL DATETIME 不带时区，统一按 UTC 存取。"""

    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _tenant(tenant_id: str) -> str:
    text = (tenant_id or "").strip()
    if not text or len(text) > TENANT_ID_MAX:
        raise InvalidRequestError("租户标识非法", tenant_id=tenant_id)
    return text


def _owner(owner: str) -> str:
    text = (owner or "").strip()
    if len(text) > OWNER_MAX:
        raise InvalidRequestError("设置主体标识过长", limit=OWNER_MAX)
    return text


@dataclass(frozen=True)
class SettingRecord:
    """一条设置的安全投影：敏感项只有遮罩提示，没有明文。"""

    tenant_id: str
    owner: str
    key: str
    is_secret: bool
    value: Any | None
    hint: str
    revision: int
    updated_at: datetime
    updated_by: str

    @property
    def section(self) -> SettingSection:
        return spec_for(self.key).section

    def describe(self) -> dict[str, Any]:
        """给 API 用的投影；敏感项永远不出现明文。"""

        return {
            "key": self.key,
            "section": self.section.value,
            "tenant_id": self.tenant_id,
            "owner": self.owner,
            "is_secret": self.is_secret,
            "value": None if self.is_secret else self.value,
            "hint": self.hint,
            "revision": self.revision,
            "updated_at": self.updated_at.isoformat(),
            "updated_by": self.updated_by,
        }


@dataclass(frozen=True)
class SecretSettingRow:
    """轮换需要的密文行；只承载密文，不含明文。"""

    tenant_id: str
    owner: str
    key: str
    token: str


class SettingsStore:
    """``platform_settings`` 表的最小读写面。"""

    def __init__(self, database: PlatformDatabase, *, box: SecretBox | None = None) -> None:
        self._db = database
        self._db.ensure_schema()
        self._box = box

    # ------------------------------------------------------------------ 主密钥

    @property
    def key_id(self) -> str | None:
        return None if self._box is None else self._box.key_id

    def secret_rows(self) -> tuple[SecretSettingRow, ...]:
        """全部密文行；缺载荷视为记录损坏，不跳过。"""

        sql = (
            "SELECT tenant_id, owner, setting_key, secret_token FROM platform_settings "
            "WHERE is_secret = 1 ORDER BY tenant_id, owner, setting_key"
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql)
        result: list[SecretSettingRow] = []
        for row in rows:
            token = row.get("secret_token")
            if not token:
                raise StorageBackendError(
                    "敏感设置缺少密文载荷", key=str(row.get("setting_key"))
                )
            result.append(
                SecretSettingRow(
                    tenant_id=str(row["tenant_id"]),
                    owner=str(row["owner"]),
                    key=str(row["setting_key"]),
                    token=str(token),
                )
            )
        return tuple(result)

    def ensure_key_ready(self) -> None:
        """启动期自检：有密文就必须有主密钥，否则拒绝以无密钥状态运行。"""

        require_box_for_existing(self._box, (row.token for row in self.secret_rows()))

    def rotate_secrets(self, new_box: SecretBox) -> int:
        """把全部密文换封到新主密钥；先全量验证旧钥可解，再统一写入。

        明文只在内存中短暂存在，不落日志；``revision`` 与 ``updated_at`` 不变——
        轮换不是一次人工修改。任何一行解不开都在写入前中止。
        """

        if self._box is None:
            raise ConfigurationError(
                f"密钥轮换需要旧主密钥：先设置 {SECRET_KEY_ENV} 再执行", env=SECRET_KEY_ENV
            )
        rows = self.secret_rows()
        # 第一阶段：只解密，确认每一行都能被旧钥解开。
        planned: list[tuple[SecretSettingRow, str]] = []
        for row in rows:
            purpose = purpose_for(row.tenant_id, row.owner, row.key)
            plaintext = self._box.decrypt(row.token, purpose=purpose)
            planned.append((row, new_box.encrypt(plaintext, purpose=purpose)))
        # 第二阶段：一个事务内改完全部令牌。
        sql = (
            "UPDATE platform_settings SET secret_token = %s "
            "WHERE tenant_id = %s AND owner = %s AND setting_key = %s AND is_secret = 1"
        )
        with self._db.transaction() as conn:
            for row, token in planned:
                updated = self._db.execute(
                    conn, sql, (token, row.tenant_id, row.owner, row.key)
                )
                if updated != 1:
                    raise StorageBackendError(
                        "轮换时设置行已被改动", key=row.key, tenant_id=row.tenant_id
                    )
        self._box = new_box
        return len(planned)

    # ------------------------------------------------------------------ 查询

    def list(self, tenant_id: str, *, owner: str = "") -> tuple[SettingRecord, ...]:
        """列出某作用域的全部设置；敏感项只带提示。"""

        tenant = _tenant(tenant_id)
        subject = _owner(owner)
        sql = (
            f"SELECT {_COLUMNS} FROM platform_settings "
            "WHERE tenant_id = %s AND owner = %s ORDER BY setting_key"
        )
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, (tenant, subject))
        return tuple(_record_from_row(row) for row in rows)

    def get(self, tenant_id: str, key: str, *, owner: str = "") -> SettingRecord | None:
        tenant = _tenant(tenant_id)
        subject = _owner(owner)
        spec_for(key)
        row = self._fetch_row(tenant, subject, key)
        return None if row is None else _record_from_row(row)

    def read(self, tenant_id: str, key: str, *, owner: str = "") -> Any | None:
        """读取生效值；敏感项在这里解密，仅供服务端内部装配使用。"""

        tenant = _tenant(tenant_id)
        subject = _owner(owner)
        row = self._fetch_row(tenant, subject, key)
        if row is None:
            return None
        record = _record_from_row(row)
        if not record.is_secret:
            return record.value
        token = row.get("secret_token")
        if not token:
            raise StorageBackendError("敏感设置缺少密文载荷", key=key)
        return self._require_box().decrypt(
            str(token), purpose=purpose_for(tenant, subject, key)
        )

    # ------------------------------------------------------------------ 写入

    def put(
        self,
        tenant_id: str,
        key: str,
        value: object,
        *,
        owner: str = "",
        updated_by: str = "",
    ) -> SettingRecord:
        """写入或覆盖一项设置；敏感项必须能拿到主密钥。"""

        tenant = _tenant(tenant_id)
        subject = _owner(owner)
        spec = spec_for(key)
        require_scope(spec, subject)
        normalized = spec.normalize(value)
        actor = (updated_by or "").strip()
        if len(actor) > OWNER_MAX:
            raise InvalidRequestError("修改者标识过长", limit=OWNER_MAX)
        if spec.secret:
            box = self._require_box()
            token = box.encrypt(str(normalized), purpose=purpose_for(tenant, subject, key))
            value_json: str | None = None
            hint: str | None = mask_secret(str(normalized))
        else:
            token = None
            value_json = json.dumps(normalized, ensure_ascii=False)
            hint = None
        moment = datetime.now(UTC)
        sql = (
            "INSERT INTO platform_settings "
            "(tenant_id, owner, setting_key, value_json, secret_token, secret_hint, "
            " is_secret, revision, updated_at, updated_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s, %s) "
            "ON DUPLICATE KEY UPDATE value_json=VALUES(value_json), "
            "secret_token=VALUES(secret_token), secret_hint=VALUES(secret_hint), "
            "is_secret=VALUES(is_secret), revision=revision + 1, "
            "updated_at=VALUES(updated_at), updated_by=VALUES(updated_by)"
        )
        params = (
            tenant,
            subject,
            key,
            value_json,
            token,
            hint,
            1 if spec.secret else 0,
            _naive(moment),
            actor,
        )
        with self._db.transaction() as conn:
            self._db.execute(conn, sql, params)
            row = self._db.fetch_one(
                conn,
                f"SELECT {_COLUMNS} FROM platform_settings "
                "WHERE tenant_id = %s AND owner = %s AND setting_key = %s",
                (tenant, subject, key),
            )
        if row is None:
            raise StorageBackendError("保存设置后未能读回", key=key, tenant_id=tenant)
        return _record_from_row(row)

    def delete(self, tenant_id: str, key: str, *, owner: str = "") -> bool:
        """删除一项设置；返回是否真的删掉了（未命中不报错）。"""

        tenant = _tenant(tenant_id)
        subject = _owner(owner)
        spec_for(key)
        sql = (
            "DELETE FROM platform_settings "
            "WHERE tenant_id = %s AND owner = %s AND setting_key = %s"
        )
        with self._db.transaction() as conn:
            return bool(self._db.execute(conn, sql, (tenant, subject, key)))

    # ------------------------------------------------------------------ 内部

    def _fetch_row(self, tenant: str, owner: str, key: str) -> dict[str, Any] | None:
        sql = (
            f"SELECT {_COLUMNS} FROM platform_settings "
            "WHERE tenant_id = %s AND owner = %s AND setting_key = %s"
        )
        with self._db.connection() as conn:
            return self._db.fetch_one(conn, sql, (tenant, owner, key))

    def _require_box(self) -> SecretBox:
        if self._box is None:
            raise ConfigurationError(
                f"写入或读取敏感设置需要主密钥：{SECRET_KEY_ENV} 未设置",
                env=SECRET_KEY_ENV,
            )
        return self._box


def _record_from_row(row: dict[str, Any]) -> SettingRecord:
    key = str(row["setting_key"])
    try:
        spec = spec_for(key)
    except InvalidRequestError as exc:
        raise StorageBackendError("设置记录使用了未登记的键", key=key) from exc
    is_secret = bool(row["is_secret"])
    if is_secret != spec.secret:
        raise StorageBackendError(
            "设置的敏感标记与登记不符",
            key=key,
            stored=is_secret,
            expected=spec.secret,
        )
    if is_secret:
        if not row.get("secret_token"):
            raise StorageBackendError("敏感设置缺少密文载荷", key=key)
        value: Any | None = None
        hint = str(row.get("secret_hint") or "")
    else:
        value = _decode_value(row.get("value_json"), key)
        hint = ""
    return SettingRecord(
        tenant_id=str(row["tenant_id"]),
        owner=str(row["owner"]),
        key=key,
        is_secret=is_secret,
        value=value,
        hint=hint,
        revision=int(row["revision"]),
        updated_at=_utc(row["updated_at"]),
        updated_by=str(row.get("updated_by") or ""),
    )


def _decode_value(raw: object, key: str) -> Any:
    if raw is None:
        raise StorageBackendError("非敏感设置缺少取值", key=key)
    try:
        parsed = json.loads(str(raw))
    except ValueError as exc:
        raise StorageBackendError("设置取值不是合法 JSON", key=key) from exc
    spec = spec_for(key)
    try:
        return spec.normalize(parsed)
    except InvalidRequestError as exc:
        raise StorageBackendError(
            "设置取值超出登记范围", key=key, error=exc.message
        ) from exc


__all__ = [
    "OWNER_MAX",
    "SecretSettingRow",
    "SettingRecord",
    "SettingsStore",
    "TENANT_ID_MAX",
    "purpose_for",
]
