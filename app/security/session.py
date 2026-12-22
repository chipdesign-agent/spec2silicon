"""服务端会话（A 批）。

浏览器只持有不透明会话 Cookie，令牌本身留在服务端：

* 会话令牌 32 字节随机，数据库只存 SHA-256；
* Cookie 为 ``HttpOnly; Secure; SameSite=Lax``，作用域限制在 ``/api/v3``；
* 变更请求必须带 ``X-CSRF-Token``（与会话内的随机值比较），防止跨站提交；
* 绝对过期后不再续期；权限在每次请求按目录重新装配，撤权立即生效。

该模块不依赖 FastAPI：Cookie 参数以字典返回，由 API 层写入响应。
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.errors import AuthenticationError
from app.security.identity import Principal, PrincipalKind
from app.security.scope import SUBJECT_PATTERN

SESSION_COOKIE = "cda_session"
CSRF_HEADER = "X-CSRF-Token"
CSRF_COOKIE = "cda_csrf"
SESSION_PATH = "/api/v3"

#: 登录回调前就把 state 写进 Cookie，回调时比对，防止 login CSRF。
LOGIN_STATE_COOKIE = "cda_login"
LOGIN_STATE_PATH = "/api/v3/auth"
LOGIN_STATE_TTL_S = 600

DEFAULT_SESSION_TTL_S = 8 * 3600
MAX_SESSION_TTL_S = 24 * 3600
TOKEN_BYTES = 32
_CSRF_BYTES = 32


def hash_session_token(token: str) -> str:
    return "sha256:" + hashlib.sha256(token.encode("utf-8")).hexdigest()


class SessionRecord(BaseModel):
    """服务端会话快照；不含 IdP 访问令牌或刷新令牌。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    token_hash: str
    csrf_token: str
    subject: str
    kind: PrincipalKind
    issuer: str = ""
    display_name: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime
    last_seen_at: datetime | None = None
    revoked_at: datetime | None = None

    @property
    def active(self) -> bool:
        return self.revoked_at is None


class SessionStore(Protocol):
    """会话存储；生产实现落 MySQL，测试可用内存实现。"""

    def create(self, record: SessionRecord) -> None: ...

    def get(self, token_hash: str) -> SessionRecord | None: ...

    def touch(self, token_hash: str, *, now: datetime) -> None: ...

    def revoke(self, token_hash: str, *, now: datetime) -> None: ...

    def revoke_all(self, subject: str, *, now: datetime) -> int: ...

    def purge_expired(self, *, now: datetime) -> int: ...


class MemorySessionStore:
    """单进程实现：服务重启即失效（用户重新登录，不引入不安全回退）。"""

    def __init__(self) -> None:
        self._items: dict[str, SessionRecord] = {}

    def create(self, record: SessionRecord) -> None:
        self._items[record.token_hash] = record

    def get(self, token_hash: str) -> SessionRecord | None:
        return self._items.get(token_hash)

    def touch(self, token_hash: str, *, now: datetime) -> None:
        record = self._items.get(token_hash)
        if record is not None:
            self._items[token_hash] = record.model_copy(update={"last_seen_at": now})

    def revoke(self, token_hash: str, *, now: datetime) -> None:
        record = self._items.get(token_hash)
        if record is not None:
            self._items[token_hash] = record.model_copy(update={"revoked_at": now})

    def revoke_all(self, subject: str, *, now: datetime) -> int:
        changed = 0
        for key, record in list(self._items.items()):
            if record.subject == subject and record.revoked_at is None:
                self._items[key] = record.model_copy(update={"revoked_at": now})
                changed += 1
        return changed

    def purge_expired(self, *, now: datetime) -> int:
        expired = [key for key, item in self._items.items() if item.expires_at <= now]
        for key in expired:
            self._items.pop(key, None)
        return len(expired)


class IssuedSession(BaseModel):
    """一次签发结果：``token`` 只在此刻返回给客户端。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    token: str
    record: SessionRecord

    @property
    def csrf_token(self) -> str:
        return self.record.csrf_token

    @property
    def expires_at(self) -> datetime:
        return self.record.expires_at


class SessionService:
    """签发、解析、CSRF 校验与撤销。"""

    def __init__(
        self,
        store: SessionStore,
        *,
        ttl_s: int = DEFAULT_SESSION_TTL_S,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not 300 <= ttl_s <= MAX_SESSION_TTL_S:
            raise ValueError("会话 TTL 必须在 300..86400 秒之间")
        self._store = store
        self._ttl_s = ttl_s
        self._clock = clock or (lambda: datetime.now(UTC))

    def issue(self, principal: Principal) -> IssuedSession:
        now = self._clock()  # type: ignore[operator]
        token = secrets.token_urlsafe(TOKEN_BYTES)
        record = SessionRecord(
            token_hash=hash_session_token(token),
            csrf_token=secrets.token_urlsafe(_CSRF_BYTES),
            subject=principal.subject,
            kind=principal.kind,
            issuer=principal.issuer,
            display_name=principal.display_name,
            created_at=now,
            expires_at=now + timedelta(seconds=self._ttl_s),
        )
        self._store.create(record)
        self._store.purge_expired(now=now)
        return IssuedSession(token=token, record=record)

    def resolve(self, token: str | None, *, touch: bool = True) -> SessionRecord:
        if not token:
            raise AuthenticationError("缺少会话 Cookie")
        record = self._store.get(hash_session_token(token))
        now = self._clock()  # type: ignore[operator]
        if record is None or not record.active or record.expires_at <= now:
            raise AuthenticationError("会话不存在、已撤销或已过期")
        if touch:
            self._store.touch(record.token_hash, now=now)
        return record

    def verify_csrf(self, record: SessionRecord, provided: str | None) -> None:
        if not provided or not secrets.compare_digest(provided.encode("utf-8"), record.csrf_token.encode("utf-8")):
            raise AuthenticationError("CSRF 令牌缺失或不匹配")

    def revoke(self, token: str | None) -> None:
        if not token:
            return
        self._store.revoke(hash_session_token(token), now=self._clock())  # type: ignore[operator]

    def revoke_all(self, subject: str) -> int:
        return self._store.revoke_all(subject, now=self._clock())  # type: ignore[operator]


def validate_subject(subject: str) -> str:
    """会话记录来自存储，仍要防止被外部写入非法主体。"""

    if not SUBJECT_PATTERN.match(subject):
        raise AuthenticationError("会话中的主体标识非法")
    return subject


def session_cookie_kwargs(*, max_age: int | None = None, secure: bool = True) -> dict[str, object]:
    """写 Cookie 的参数；生产默认 HTTPS，只有受控回环开发调用方可关闭 Secure。"""

    return {
        "key": SESSION_COOKIE,
        "httponly": True,
        "secure": secure,
        "samesite": "lax",
        "path": SESSION_PATH,
        "max_age": DEFAULT_SESSION_TTL_S if max_age is None else max_age,
    }


def clear_session_cookie_kwargs(*, secure: bool = True) -> dict[str, object]:
    return {
        "key": SESSION_COOKIE,
        "httponly": True,
        "secure": secure,
        "samesite": "lax",
        "path": SESSION_PATH,
        "max_age": 0,
    }


def csrf_cookie_kwargs(*, max_age: int | None = None, secure: bool = True) -> dict[str, object]:
    """CSRF Cookie 要能被同源脚本读取并转发到请求头，因此不是 HttpOnly。"""

    return {
        "key": CSRF_COOKIE,
        "httponly": False,
        "secure": secure,
        "samesite": "lax",
        "path": SESSION_PATH,
        "max_age": DEFAULT_SESSION_TTL_S if max_age is None else max_age,
    }


def clear_csrf_cookie_kwargs(*, secure: bool = True) -> dict[str, object]:
    return {
        "key": CSRF_COOKIE,
        "httponly": False,
        "secure": secure,
        "samesite": "lax",
        "path": SESSION_PATH,
        "max_age": 0,
    }


def login_state_cookie_kwargs() -> dict[str, object]:
    return {
        "key": LOGIN_STATE_COOKIE,
        "httponly": True,
        "secure": True,
        "samesite": "lax",
        "path": LOGIN_STATE_PATH,
        "max_age": LOGIN_STATE_TTL_S,
    }


def clear_login_state_cookie_kwargs() -> dict[str, object]:
    return {
        "key": LOGIN_STATE_COOKIE,
        "httponly": True,
        "secure": True,
        "samesite": "lax",
        "path": LOGIN_STATE_PATH,
        "max_age": 0,
    }


__all__ = [
    "CSRF_COOKIE",
    "CSRF_HEADER",
    "DEFAULT_SESSION_TTL_S",
    "IssuedSession",
    "LOGIN_STATE_COOKIE",
    "LOGIN_STATE_PATH",
    "LOGIN_STATE_TTL_S",
    "MAX_SESSION_TTL_S",
    "MemorySessionStore",
    "SESSION_COOKIE",
    "SESSION_PATH",
    "SessionRecord",
    "SessionService",
    "SessionStore",
    "clear_csrf_cookie_kwargs",
    "clear_login_state_cookie_kwargs",
    "clear_session_cookie_kwargs",
    "csrf_cookie_kwargs",
    "hash_session_token",
    "login_state_cookie_kwargs",
    "session_cookie_kwargs",
    "validate_subject",
]
