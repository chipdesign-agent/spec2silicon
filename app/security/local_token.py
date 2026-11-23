"""本地开发令牌（阶段 2）：仅用于离线演示，明文只在签发时出现一次。

语义：

* 令牌格式 ``cda_lt_<43 字符随机>``，数据库只存 ``sha256:`` 前缀的哈希；
* ``one_time=True`` 的令牌在第一次成功认证时写入 ``used_at``，之后再用来一律
  401（并发重放只有一次能成功，由存储层的条件更新裁决）；
* 首启引导令牌不是"永久管理员密码"：它只用于换取第一个服务令牌；
* 本模块不打印、不记录明文；终端提示由 ``app.api.v3.serve`` 负责，且只打印
  一次。

该模块不依赖 FastAPI，也不直接依赖 MySQL：存储由
:class:`app.persistence.local_token_store.MySQLLocalTokenStore` 提供，测试用
:class:`MemoryLocalTokenStore`。
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from app.errors import AuthenticationError, ConfigurationError
from app.security.scope import SUBJECT_PATTERN
from app.security.session import hash_session_token

TOKEN_PREFIX = "cda_lt_"
_TOKEN_BYTES = 32
_MIN_TOKEN_LENGTH = 40
_MAX_TOKEN_LENGTH = 200

DEFAULT_LOCAL_TOKEN_TTL_S = 7 * 24 * 3600
MAX_LOCAL_TOKEN_TTL_S = 30 * 24 * 3600
BOOTSTRAP_LABEL = "bootstrap-admin"
#: 引导令牌不长期有效：过期后重启会重新打印一个新的（仅当从未被使用过）。
BOOTSTRAP_TTL_S = 24 * 3600
MAX_LABEL_LENGTH = 80


class LocalTokenRecord(BaseModel):
    """令牌元数据；不含明文，也不含哈希（哈希只在存储层按值查找）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    token_id: str
    subject: str
    label: str = ""
    one_time: bool = False
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None = None
    revoked_at: datetime | None = None


class IssuedLocalToken(BaseModel):
    """签发结果；``token`` 只在此刻返回给调用方。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    token: str
    record: LocalTokenRecord


class LocalTokenStore(Protocol):
    """最小存储契约；实现必须保证 ``mark_used`` 的条件更新是原子的。"""

    def create(self, record: LocalTokenRecord, token_hash: str) -> None: ...

    def get(self, token_hash: str) -> LocalTokenRecord | None: ...

    def mark_used(self, token_id: str, *, now: datetime) -> bool: ...

    def revoke(self, token_id: str, *, now: datetime) -> bool: ...

    def usable_count(self, subject: str, *, now: datetime) -> int: ...

    def consumed_count(self, subject: str) -> int: ...


class MemoryLocalTokenStore:
    """单进程实现（测试与本地演练）；不含任何持久化保证。"""

    def __init__(self) -> None:
        self._items: dict[str, LocalTokenRecord] = {}

    def create(self, record: LocalTokenRecord, token_hash: str) -> None:
        if token_hash in self._items:
            raise ConfigurationError("本地令牌哈希重复")
        self._items[token_hash] = record

    def get(self, token_hash: str) -> LocalTokenRecord | None:
        return self._items.get(token_hash)

    def mark_used(self, token_id: str, *, now: datetime) -> bool:
        for key, record in list(self._items.items()):
            if record.token_id != token_id or record.used_at is not None:
                continue
            if record.revoked_at is not None:
                return False
            self._items[key] = record.model_copy(update={"used_at": now})
            return True
        return False

    def revoke(self, token_id: str, *, now: datetime) -> bool:
        for key, record in list(self._items.items()):
            if record.token_id != token_id or record.revoked_at is not None:
                continue
            self._items[key] = record.model_copy(update={"revoked_at": now})
            return True
        return False

    def usable_count(self, subject: str, *, now: datetime) -> int:
        return sum(
            1
            for record in self._items.values()
            if record.subject == subject
            and record.used_at is None
            and record.revoked_at is None
            and record.expires_at > now
        )

    def consumed_count(self, subject: str) -> int:
        return sum(
            1
            for record in self._items.values()
            if record.subject == subject and record.used_at is not None
        )

    def snapshot(self) -> dict[str, LocalTokenRecord]:
        """只读快照（测试断言"库里有哈希、没有明文"）。"""

        return dict(self._items)


def looks_like_local_token(token: str) -> bool:
    """先做格式判断再查库；不匹配的令牌（例如服务令牌）不会被误查。"""

    return (
        token.startswith(TOKEN_PREFIX)
        and _MIN_TOKEN_LENGTH <= len(token) <= _MAX_TOKEN_LENGTH
    )


class LocalTokenService:
    """签发、认证、撤销与首启引导令牌。"""

    def __init__(
        self,
        store: LocalTokenStore,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._clock = clock or (lambda: datetime.now(UTC))

    def issue(
        self,
        subject: str,
        *,
        label: str = "",
        one_time: bool = False,
        ttl_s: int = DEFAULT_LOCAL_TOKEN_TTL_S,
    ) -> IssuedLocalToken:
        if not SUBJECT_PATTERN.match(subject or ""):
            raise ConfigurationError("本地令牌主体必须是 user:/service: 形式", subject=subject)
        if len(label) > MAX_LABEL_LENGTH:
            raise ConfigurationError("本地令牌标签过长", length=len(label))
        if not 300 <= ttl_s <= MAX_LOCAL_TOKEN_TTL_S:
            raise ConfigurationError(
                f"本地令牌有效期必须在 300..{MAX_LOCAL_TOKEN_TTL_S} 秒之间"
            )
        now = self._clock()
        token = TOKEN_PREFIX + secrets.token_urlsafe(_TOKEN_BYTES)
        record = LocalTokenRecord(
            token_id=secrets.token_hex(16),
            subject=subject,
            label=label,
            one_time=one_time,
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_s),
        )
        self._store.create(record, hash_session_token(token))
        return IssuedLocalToken(token=token, record=record)

    def authenticate(self, token: str, *, now: datetime | None = None) -> LocalTokenRecord:
        if not looks_like_local_token(token):
            raise AuthenticationError("本地令牌格式非法")
        record = self._store.get(hash_session_token(token))
        if record is None:
            raise AuthenticationError("本地令牌无效")
        moment = now or self._clock()
        if record.revoked_at is not None:
            raise AuthenticationError("本地令牌已撤销")
        if record.expires_at <= moment:
            raise AuthenticationError("本地令牌已过期")
        if record.used_at is not None:
            raise AuthenticationError("本地令牌已被使用")
        if record.one_time and not self._store.mark_used(record.token_id, now=moment):
            # 并发重放：另一个请求先完成了条件更新。
            raise AuthenticationError("本地令牌已被使用")
        return record

    def revoke(self, token_id: str, *, now: datetime | None = None) -> bool:
        return self._store.revoke(token_id, now=now or self._clock())

    def ensure_bootstrap(self, subject: str) -> IssuedLocalToken | None:
        """首启引导：从未签发过可用令牌时发一个一次性管理员令牌。

        规则：该主体只要已经消费过任何令牌就不再打印（避免把它当永久密码）；
        从未被消费、但存在未使用且未过期的令牌时也不重复签发（终端只显示一次，
        重启不会无限刷出新令牌）。
        """

        now = self._clock()
        if self._store.consumed_count(subject) > 0:
            return None
        if self._store.usable_count(subject, now=now) > 0:
            return None
        return self.issue(
            subject,
            label=BOOTSTRAP_LABEL,
            one_time=True,
            ttl_s=BOOTSTRAP_TTL_S,
        )


__all__ = [
    "BOOTSTRAP_LABEL",
    "BOOTSTRAP_TTL_S",
    "DEFAULT_LOCAL_TOKEN_TTL_S",
    "IssuedLocalToken",
    "LocalTokenRecord",
    "LocalTokenService",
    "LocalTokenStore",
    "MAX_LABEL_LENGTH",
    "MAX_LOCAL_TOKEN_TTL_S",
    "MemoryLocalTokenStore",
    "TOKEN_PREFIX",
    "looks_like_local_token",
]
