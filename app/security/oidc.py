"""OIDC 登录（Authorization Code + PKCE）与组到角色的显式映射（A 批）。

安全边界：

* 只信任固定登记的 issuer；discovery、JWKS 与 token 端点都必须与该 issuer 对应；
* ``state`` 一次性、带过期、只存哈希；``nonce`` 参与 id_token 校验；
* id_token 必须验签（RS256）并校验 ``iss/aud/exp/iat/sub``；
* 组映射必须显式配置：未知组不赋予任何权限，不能"看到 admin 就送权限"；
* PyJWT + cryptography 缺失时直接 :class:`ConfigurationError`（fail closed），
  绝不跳过验签接受令牌；
* LDAP 不在这里处理：目录密码由企业 IdP 校验，本服务只接收 OIDC 声明。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import AuthenticationError, ConfigurationError
from app.observability.logging import get_logger
from app.security.identity import RoleBinding
from app.security.scope import ResourceScope, Role

logger = get_logger("security.oidc")


class SettingsReader(Protocol):
    """设置存储的最小读面；只接受已登记的键，敏感项在此解密。"""

    def read(self, tenant_id: str, key: str, *, owner: str = "") -> Any | None: ...

ISSUER_ENV = "CDA_OIDC_ISSUER"
CLIENT_ID_ENV = "CDA_OIDC_CLIENT_ID"
CLIENT_SECRET_ENV = "CDA_OIDC_CLIENT_SECRET"
REDIRECT_URI_ENV = "CDA_OIDC_REDIRECT_URI"
SCOPES_ENV = "CDA_OIDC_SCOPES"
GROUPS_CLAIM_ENV = "CDA_OIDC_GROUPS_CLAIM"
DISPLAY_CLAIM_ENV = "CDA_OIDC_DISPLAY_CLAIM"
ROLE_MAP_FILE_ENV = "CDA_OIDC_ROLE_MAP_FILE"
AUTH_METHOD_ENV = "CDA_OIDC_TOKEN_AUTH_METHOD"
HTTP_TIMEOUT_ENV = "CDA_OIDC_HTTP_TIMEOUT_S"
JWKS_TTL_ENV = "CDA_OIDC_JWKS_TTL_S"
CLOCK_SKEW_ENV = "CDA_OIDC_CLOCK_SKEW_S"

DEFAULT_SCOPES = ("openid", "profile", "email")
DEFAULT_GROUPS_CLAIM = "groups"
DEFAULT_DISPLAY_CLAIM = "name"
DEFAULT_HTTP_TIMEOUT_S = 10.0
DEFAULT_JWKS_TTL_S = 600.0
DEFAULT_CLOCK_SKEW_S = 60
LOGIN_ATTEMPT_TTL_S = 600
MAX_HTTP_BYTES = 1024 * 1024

_ALLOWED_AUTH_METHODS = frozenset({"client_secret_basic", "client_secret_post", "none"})


# --------------------------------------------------------------------------- 配置


def _require_https(url: str, *, field: str) -> str:
    """只接受 https；本地回环允许 http，便于开发联调（不静默放宽到任意主机）。"""

    parts = urllib.parse.urlsplit((url or "").strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError(f"{field} 必须是绝对 URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError(f"{field} 不得内置用户名/密码")
    if parts.scheme == "http" and parts.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError(f"{field} 必须使用 https（仅回环地址允许 http）")
    return url.strip()


class OidcSettings(BaseModel):
    """企业 IdP 的固定登记项；全部来自环境变量（红线 7）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    issuer: str
    client_id: str
    redirect_uri: str
    client_secret: str = ""
    scopes: tuple[str, ...] = DEFAULT_SCOPES
    groups_claim: str = DEFAULT_GROUPS_CLAIM
    display_claim: str = DEFAULT_DISPLAY_CLAIM
    token_auth_method: str = ""
    http_timeout_s: float = DEFAULT_HTTP_TIMEOUT_S
    jwks_ttl_s: float = DEFAULT_JWKS_TTL_S
    clock_skew_s: int = Field(default=DEFAULT_CLOCK_SKEW_S, ge=0, le=120)
    allowed_algorithms: tuple[str, ...] = ("RS256", "PS256", "ES256")

    @field_validator("scopes")
    @classmethod
    def _check_scopes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if "openid" not in value:
            raise ValueError("OIDC scopes 必须包含 openid")
        return value

    @field_validator("allowed_algorithms")
    @classmethod
    def _check_algorithms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or not set(value) <= {"RS256", "PS256", "ES256"}:
            raise ValueError("OIDC 签名算法不在部署白名单内")
        return value

    @field_validator("issuer")
    @classmethod
    def _check_issuer(cls, value: str) -> str:
        return _require_https(value, field=ISSUER_ENV)

    @field_validator("redirect_uri")
    @classmethod
    def _check_redirect(cls, value: str) -> str:
        return _require_https(value, field=REDIRECT_URI_ENV)

    @field_validator("client_id")
    @classmethod
    def _check_client_id(cls, value: str) -> str:
        candidate = (value or "").strip()
        if not candidate or len(candidate) > 256:
            raise ValueError(f"{CLIENT_ID_ENV} 不能为空且不超过 256 字符")
        return candidate

    @field_validator("token_auth_method")
    @classmethod
    def _check_auth_method(cls, value: str) -> str:
        candidate = (value or "").strip()
        if candidate and candidate not in _ALLOWED_AUTH_METHODS:
            raise ValueError(
                f"{AUTH_METHOD_ENV} 只允许 client_secret_basic / client_secret_post / none"
            )
        return candidate

    @field_validator("jwks_ttl_s", "http_timeout_s")
    @classmethod
    def _check_positive(cls, value: float) -> float:
        if not 1.0 <= value <= 86400.0:
            raise ValueError("OIDC 缓存/超时参数必须在 1..86400 秒之间")
        return value

    @model_validator(mode="after")
    def _check_secret(self) -> OidcSettings:
        method = self.auth_method
        if method in {"client_secret_basic", "client_secret_post"} and not self.client_secret:
            raise ValueError(f"{method} 需要同时配置 {CLIENT_SECRET_ENV}")
        if method == "none" and self.client_secret:
            raise ValueError(f"{CLIENT_SECRET_ENV} 只在机密客户端下配置")
        return self

    @property
    def auth_method(self) -> str:
        if self.token_auth_method:
            return self.token_auth_method
        return "client_secret_basic" if self.client_secret else "none"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> OidcSettings:
        source = os.environ if env is None else env

        def _required(key: str) -> str:
            value = (source.get(key) or "").strip()
            if not value:
                raise ConfigurationError(
                    "企业 OIDC 未配置", env=key, hint="未配置时不应启用 enterprise 模式"
                )
            return value

        raw_scopes = (source.get(SCOPES_ENV) or "").strip()
        scopes = (
            tuple(item for item in raw_scopes.split() if item)
            if raw_scopes
            else DEFAULT_SCOPES
        )
        if "openid" not in scopes:
            raise ConfigurationError(f"{SCOPES_ENV} 必须包含 openid", value=raw_scopes)
        try:
            timeout = float(source.get(HTTP_TIMEOUT_ENV) or DEFAULT_HTTP_TIMEOUT_S)
            ttl = float(source.get(JWKS_TTL_ENV) or DEFAULT_JWKS_TTL_S)
            skew = int(source.get(CLOCK_SKEW_ENV) or DEFAULT_CLOCK_SKEW_S)
        except ValueError as exc:
            raise ConfigurationError("OIDC 数值型配置非法", error=str(exc)) from exc
        return cls(
            issuer=_required(ISSUER_ENV),
            client_id=_required(CLIENT_ID_ENV),
            redirect_uri=_required(REDIRECT_URI_ENV),
            client_secret=(source.get(CLIENT_SECRET_ENV) or "").strip(),
            scopes=scopes,
            groups_claim=(source.get(GROUPS_CLAIM_ENV) or DEFAULT_GROUPS_CLAIM).strip(),
            display_claim=(source.get(DISPLAY_CLAIM_ENV) or DEFAULT_DISPLAY_CLAIM).strip(),
            token_auth_method=(source.get(AUTH_METHOD_ENV) or "").strip(),
            http_timeout_s=timeout,
            jwks_ttl_s=ttl,
            clock_skew_s=skew,
        )

    @classmethod
    def from_store(
        cls,
        reader: SettingsReader,
        tenant_id: str,
        *,
        env: Mapping[str, str] | None = None,
    ) -> OidcSettings:
        """从管理员配置中心读取 OIDC 设置；缺省项回落环境变量。

        数据库优先：只要库里有非空值就用库里的，不再拼 .env。两处各取一部分
        会让"到底在调哪个 IdP"无法回答。敏感项由存储层解密，本方法不接触明文密钥。
        """

        source = dict(os.environ if env is None else env)

        def _read(key: str, default: str = "") -> str:
            value = reader.read(tenant_id, key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            return default

        issuer = _read("identity.oidc_issuer") or _required_from(ISSUER_ENV, source)
        client_id = _read("identity.oidc_client_id") or _required_from(CLIENT_ID_ENV, source)
        redirect_uri = _read("identity.oidc_redirect_uri") or _required_from(
            REDIRECT_URI_ENV, source
        )
        client_secret = _read("identity.oidc_client_secret") or (
            source.get(CLIENT_SECRET_ENV) or ""
        ).strip()
        raw_scopes = _read("identity.oidc_scopes") or (source.get(SCOPES_ENV) or "").strip()
        scopes = (
            tuple(item for item in raw_scopes.split() if item)
            if raw_scopes
            else DEFAULT_SCOPES
        )
        if "openid" not in scopes:
            raise ConfigurationError("OIDC scopes 必须包含 openid", value=raw_scopes)
        groups_claim = _read("identity.oidc_groups_claim") or (
            source.get(GROUPS_CLAIM_ENV) or DEFAULT_GROUPS_CLAIM
        ).strip()
        auth_method = _read("identity.oidc_token_auth_method") or (
            source.get(AUTH_METHOD_ENV) or ""
        ).strip()
        timeout = float(source.get(HTTP_TIMEOUT_ENV) or DEFAULT_HTTP_TIMEOUT_S)
        ttl = float(source.get(JWKS_TTL_ENV) or DEFAULT_JWKS_TTL_S)
        skew = int(source.get(CLOCK_SKEW_ENV) or DEFAULT_CLOCK_SKEW_S)
        return cls(
            issuer=issuer,
            client_id=client_id,
            redirect_uri=redirect_uri,
            client_secret=client_secret,
            scopes=scopes,
            groups_claim=groups_claim,
            display_claim=(source.get(DISPLAY_CLAIM_ENV) or DEFAULT_DISPLAY_CLAIM).strip(),
            token_auth_method=auth_method,
            http_timeout_s=timeout,
            jwks_ttl_s=ttl,
            clock_skew_s=skew,
        )


def _required_from(key: str, source: Mapping[str, str]) -> str:
    value = (source.get(key) or "").strip()
    if not value:
        raise ConfigurationError(
            "企业 OIDC 未配置", env=key, hint="未配置时不应启用 enterprise 模式"
        )
    return value


# --------------------------------------------------------------------------- HTTP


class HttpJsonClient(Protocol):
    """OIDC 所需的两个最小 HTTP 动作；测试可注入假实现，不触网。"""

    def get_json(self, url: str, *, timeout: float) -> dict[str, Any]: ...

    def post_form(
        self, url: str, form: Mapping[str, str], *, headers: Mapping[str, str], timeout: float
    ) -> dict[str, Any]: ...


class UrllibJsonClient:
    """标准库实现：带大小上限、超时与 scheme 校验，避免引入额外依赖。"""

    def get_json(self, url: str, *, timeout: float) -> dict[str, Any]:
        return self._request(url, data=None, headers={}, timeout=timeout)

    def post_form(
        self, url: str, form: Mapping[str, str], *, headers: Mapping[str, str], timeout: float
    ) -> dict[str, Any]:
        body = urllib.parse.urlencode(dict(form)).encode("utf-8")
        merged = {"Content-Type": "application/x-www-form-urlencoded", **headers}
        return self._request(url, data=body, headers=merged, timeout=timeout)

    def _request(
        self,
        url: str,
        *,
        data: bytes | None,
        headers: Mapping[str, str],
        timeout: float,
    ) -> dict[str, Any]:
        from app.security.oidc_network import OidcNetwork
        return OidcNetwork()._request(url, data, headers, timeout)


# --------------------------------------------------------------------------- discovery


class OidcDiscovery(BaseModel):
    """按 issuer 固定校验的 discovery 结果。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    end_session_endpoint: str | None = None
    id_token_signing_alg_values_supported: tuple[str, ...] = ("RS256",)

    @model_validator(mode="after")
    def _check_endpoints(self) -> OidcDiscovery:
        for field, value in (
            ("authorization_endpoint", self.authorization_endpoint),
            ("token_endpoint", self.token_endpoint),
            ("jwks_uri", self.jwks_uri),
        ):
            _require_https(value, field=f"discovery.{field}")
        if self.end_session_endpoint:
            _require_https(self.end_session_endpoint, field="discovery.end_session_endpoint")
        return self

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any], *, expected_issuer: str) -> OidcDiscovery:
        issuer = str(payload.get("issuer") or "")
        if issuer != expected_issuer:
            raise AuthenticationError("discovery.issuer 与登记值不一致")
        try:
            return cls(
                issuer=issuer,
                authorization_endpoint=str(payload["authorization_endpoint"]),
                token_endpoint=str(payload["token_endpoint"]),
                jwks_uri=str(payload["jwks_uri"]),
                end_session_endpoint=payload.get("end_session_endpoint"),  # type: ignore[arg-type]
                id_token_signing_alg_values_supported=tuple(payload.get("id_token_signing_alg_values_supported", ["RS256"])),
            )
        except KeyError as exc:
            raise AuthenticationError("discovery 缺少必需端点", field=str(exc)) from exc
        except (ValueError, TypeError):
            raise AuthenticationError("discovery 响应结构或端点非法") from None


# --------------------------------------------------------------------------- PKCE / state


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class PkcePair(BaseModel):
    """S256 PKCE：verifier 43..128 字符，challenge 为其 SHA-256。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verifier: str
    challenge: str

    @classmethod
    def generate(cls) -> PkcePair:
        verifier = secrets.token_urlsafe(64)
        if not 43 <= len(verifier) <= 128:  # pragma: no cover - token_urlsafe 固定长度
            raise ConfigurationError("PKCE verifier 长度异常")
        return cls(
            verifier=verifier,
            challenge=_b64url(hashlib.sha256(verifier.encode("ascii")).digest()),
        )


def _hash_state(state: str) -> str:
    return "sha256:" + hashlib.sha256(state.encode("utf-8")).hexdigest()


def _safe_return_to(value: str) -> str:
    """只允许站内相对路径，避免开放重定向。"""

    candidate = (value or "/").strip()
    if (
        not candidate.startswith("/")
        or candidate.startswith("//")
        or "\\" in candidate
        or "\r" in candidate
        or "\n" in candidate
    ):
        return "/"
    return candidate[:512]


class LoginAttempt(BaseModel):
    """一次性登录尝试；只持久化 ``state`` 的哈希。"""
    model_config = ConfigDict(frozen=True, extra="forbid")

    state_hash: str
    nonce: str
    code_verifier: str
    return_to: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime


class LoginAttemptStore(Protocol):
    def create(self, attempt: LoginAttempt) -> None: ...

    def consume(self, state_hash: str, *, now: datetime) -> LoginAttempt | None:
        """原子取用：返回后同一 state 不可再次使用；过期视为不存在。"""

    def purge_expired(self, *, now: datetime) -> int: ...


class MemoryLoginAttemptStore:
    """单进程实现；重启会丢弃进行中的登录（用户重新登录即可，不降级安全）。"""

    def __init__(self) -> None:
        self._items: dict[str, LoginAttempt] = {}

    def create(self, attempt: LoginAttempt) -> None:
        self._items[attempt.state_hash] = attempt

    def consume(self, state_hash: str, *, now: datetime) -> LoginAttempt | None:
        attempt = self._items.pop(state_hash, None)
        if attempt is None or attempt.expires_at <= now:
            return None
        return attempt

    def purge_expired(self, *, now: datetime) -> int:
        expired = [key for key, item in self._items.items() if item.expires_at <= now]
        for key in expired:
            self._items.pop(key, None)
        return len(expired)


class AuthorizationRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str
    state: str


def subject_for_claims(issuer: str, sub: str) -> str:
    """所有外部身份始终包含 issuer；不与开发或其他 IdP 主体共用命名。"""
    if not issuer or not sub:
        raise AuthenticationError("OIDC 身份缺少 issuer/sub")
    parts = (issuer.encode("utf-8"), sub.encode("utf-8"))
    digest = hashlib.sha256(b"".join(len(part).to_bytes(4, "big") + part for part in parts)).hexdigest()
    return f"user:oidc-{digest}"


# --------------------------------------------------------------------------- role mapping


class RoleGrant(BaseModel):
    """一条组映射：命中 ``groups`` 中任一组即授予该绑定。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant: str
    role: Role
    project: str | None = None
    workspace: str | None = None
    owner: str | None = None
    groups: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_shape(self) -> RoleGrant:
        if self.workspace is not None and (self.project is None or self.owner is None):
            raise ValueError("workspace 级映射必须同时给出 project 与 owner")
        if self.workspace is None and self.owner is not None:
            raise ValueError("只有 workspace 级映射可以给出 owner")
        return self

    def to_binding(self) -> RoleBinding:
        if self.workspace is not None:
            if self.project is None or self.owner is None:
                raise ValueError("workspace 级映射必须同时给出 project 与 owner")
            scope = ResourceScope.workspace_scope(
                self.tenant, self.project, self.workspace, self.owner
            )
        elif self.project is not None:
            scope = ResourceScope.project_scope(self.tenant, self.project)
        else:
            scope = ResourceScope.tenant_scope(self.tenant)
        return RoleBinding(scope=scope, role=self.role)


def distinct_bindings(bindings: tuple[RoleBinding, ...]) -> tuple[RoleBinding, ...]:
    """Identical mappings coalesce. Different roles or owners are ambiguous."""
    by_scope: dict[str, RoleBinding] = {}
    for binding in bindings:
        if by_scope.setdefault(binding.scope.scope_key, binding) != binding:
            raise ValueError("同一范围存在冲突的组授权")
    return tuple(by_scope.values())


class GroupRoleMapping:
    """``{ "grants": [{tenant, project?, workspace?, owner?, role, groups: []}] }``。"""

    def __init__(self, grants: tuple[RoleGrant, ...]) -> None:
        self._grants = grants

    @classmethod
    def empty(cls) -> GroupRoleMapping:
        return cls(())

    @classmethod
    def from_file(cls, path: Path | str) -> GroupRoleMapping:
        source = Path(path).expanduser()
        if not source.is_file():
            raise ConfigurationError("OIDC 角色映射文件不存在", path=str(source))
        try:
            payload = json.loads(source.read_bytes())
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigurationError("OIDC 角色映射文件无法解析", error=str(exc)) from exc
        raw_grants = payload.get("grants") if isinstance(payload, dict) else None
        if not isinstance(raw_grants, list):
            raise ConfigurationError("OIDC 角色映射必须包含 grants 数组")
        grants: list[RoleGrant] = []
        for index, item in enumerate(raw_grants):
            try:
                grants.append(RoleGrant.model_validate(item))
            except Exception as exc:  # noqa: BLE001 - 显式指出第几条非法
                raise ConfigurationError(
                    "OIDC 角色映射条目非法", index=index, error=str(exc)
                ) from exc
        return cls(tuple(grants))

    def bindings_for(self, groups: tuple[str, ...]) -> tuple[RoleBinding, ...]:
        """只命中显式列出的组；未知组不产生任何绑定。"""

        if not groups:
            return ()
        present = set(groups)
        bindings: list[RoleBinding] = []
        for grant in self._grants:
            if present.intersection(grant.groups):
                bindings.append(grant.to_binding())
        try:
            return distinct_bindings(tuple(bindings))
        except ValueError as exc:
            raise ConfigurationError("组授权规则冲突") from exc


# --------------------------------------------------------------------------- JWT / JWKS


class JwksCache:
    """按 ``kid`` 取公钥，缓存 ``jwks_ttl_s``；未命中刷新一次。"""

    def __init__(
        self,
        fetcher: Callable[[], dict[str, Any]],
        *,
        ttl_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetcher = fetcher
        self._ttl = ttl_s
        self._clock = clock
        self._keys: dict[str, Any] | None = None
        self._fetched_at = 0.0
        self._miss_at = float("-inf")
        self._lock = threading.Lock()

    def key_for(self, kid: str) -> Any:
        with self._lock:
            key = self._lookup(kid)
            if key is not None:
                return key
            if self._clock() - self._miss_at < 30:
                raise AuthenticationError("未知 kid 刷新过于频繁")
            payload = self._fetch()
            key = self._select(payload, kid)
            if key is None:
                self._miss_at = self._clock()
                raise AuthenticationError("id_token 的 kid 不在 IdP JWKS 中")
            return key

    def _lookup(self, kid: str) -> Any:
        if self._keys is None or self._clock() - self._fetched_at >= self._ttl:
            return None
        return self._select(self._keys, kid)

    @staticmethod
    def _select(payload: Mapping[str, Any], kid: str) -> Any:
        keys = payload.get("keys")
        if not isinstance(keys, list) or not 1 <= len(keys) <= 64:
            raise AuthenticationError("JWKS keys 数量或结构非法")
        for item in keys:
            if not isinstance(item, dict):
                continue
            if item.get("kid") != kid:
                continue
            if item.get("use") not in {None, "sig"}:
                continue
            if item.get("alg") not in {None, "RS256", "PS256", "ES256"}:
                continue
            if item.get("kty") not in {"RSA", "EC"}:
                continue
            return item
        return None

    def _fetch(self) -> dict[str, Any]:
        payload = self._fetcher()
        self._keys = payload
        self._fetched_at = self._clock()
        return payload


def _jwt_module() -> Any:
    """惰性导入 PyJWT；缺失即明确失败，绝不跳过验签。"""

    try:
        import jwt  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - 取决于部署环境
        raise ConfigurationError(
            "OIDC 令牌验签依赖不可用：请安装 PyJWT[crypto]（缺失时不接受任何令牌）"
        ) from exc
    return jwt


class IdTokenClaims(BaseModel):
    """只保留本服务需要的声明；其余声明不进入 Principal 与会话。"""

    model_config = ConfigDict(frozen=True, extra="ignore")

    sub: str
    iss: str
    aud: str | tuple[str, ...]
    exp: int
    iat: int
    nonce: str | None = None
    groups: tuple[str, ...] = ()
    display_name: str | None = None
    auth_time: int | None = None

    @field_validator("aud", mode="before")
    @classmethod
    def _normalize_aud(cls, value: object) -> object:
        if isinstance(value, list):
            return tuple(str(item) for item in value)
        return value

    @field_validator("groups", mode="before")
    @classmethod
    def _normalize_groups(cls, value: object) -> object:
        if isinstance(value, list):
            return tuple(value)
        return value


# --------------------------------------------------------------------------- 客户端


class OidcLoginResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    claims: IdTokenClaims
    bindings: tuple[RoleBinding, ...]
    return_to: str


class OidcTokenPair(BaseModel):
    """刷新令牌换来的新 id_token；refresh_token 为空表示 IdP 未轮换。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    claims: IdTokenClaims
    refresh_token: str = ""


class OidcClient:
    """登录编排：discovery、授权跳转、code 交换与 id_token 校验。"""

    def __init__(
        self,
        settings: OidcSettings,
        *,
        attempts: LoginAttemptStore,
        role_mapping: GroupRoleMapping | None = None,
        http: HttpJsonClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._attempts = attempts
        self._roles = role_mapping or GroupRoleMapping.empty()
        self._http = http or UrllibJsonClient()
        self._now = clock or (lambda: datetime.now(UTC))
        self._discovery: OidcDiscovery | None = None
        self._discovery_at = 0.0
        self._jwks: JwksCache | None = None

    # ------------------------------------------------------------------ 发现

    def discovery(self) -> OidcDiscovery:
        if self._discovery is not None and time.monotonic() - self._discovery_at < 3600:
            return self._discovery
        url = f"{self._settings.issuer.rstrip('/')}/.well-known/openid-configuration"
        payload = self._http.get_json(url, timeout=self._settings.http_timeout_s)
        discovery = OidcDiscovery.from_payload(
            payload, expected_issuer=self._settings.issuer
        )
        self._discovery = discovery
        self._discovery_at = time.monotonic()
        return discovery

    def _jwks_cache(self) -> JwksCache:
        if self._jwks is None:
            discovery = self.discovery()
            self._jwks = JwksCache(
                lambda: self._http.get_json(
                    discovery.jwks_uri, timeout=self._settings.http_timeout_s
                ),
                ttl_s=self._settings.jwks_ttl_s,
            )
        return self._jwks

    # ------------------------------------------------------------------ 登录

    def begin_login(self, return_to: str = "/", *, reauthenticate: bool = False) -> AuthorizationRequest:
        discovery = self.discovery()
        pair = PkcePair.generate()
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        now = self._now()
        self._attempts.create(
            LoginAttempt(
                state_hash=_hash_state(state),
                nonce=nonce,
                code_verifier=pair.verifier,
                return_to=_safe_return_to(return_to),
                created_at=now,
                expires_at=now + timedelta(seconds=LOGIN_ATTEMPT_TTL_S),
            )
        )
        self._attempts.purge_expired(now=now)
        query = urllib.parse.urlencode(
            {
                "response_type": "code",
                "client_id": self._settings.client_id,
                "redirect_uri": self._settings.redirect_uri,
                "scope": " ".join(self._settings.scopes),
                "state": state,
                "nonce": nonce,
                "code_challenge": pair.challenge,
                "code_challenge_method": "S256",
            }
        )
        if reauthenticate:
            query += "&prompt=login&max_age=0"
        separator = "&" if "?" in discovery.authorization_endpoint else "?"
        return AuthorizationRequest(url=f"{discovery.authorization_endpoint}{separator}{query}", state=state)

    def complete_login(self, code: str, state: str) -> OidcLoginResult:
        now = self._now()
        attempt = self._attempts.consume(_hash_state(state), now=now)
        if attempt is None:
            raise AuthenticationError("登录 state 无效、过期或已被使用")
        discovery = self.discovery()
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._settings.redirect_uri,
            "client_id": self._settings.client_id,
            "code_verifier": attempt.code_verifier,
        }
        headers: dict[str, str] = {"Accept": "application/json"}
        method = self._settings.auth_method
        if method == "client_secret_basic":
            credentials = (
                f"{urllib.parse.quote(self._settings.client_id, safe='')}:"
                f"{urllib.parse.quote(self._settings.client_secret, safe='')}"
            )
            headers["Authorization"] = "Basic " + base64.b64encode(
                credentials.encode("utf-8")
            ).decode("ascii")
        elif method == "client_secret_post":
            form["client_secret"] = self._settings.client_secret
        payload = self._http.post_form(
            discovery.token_endpoint,
            form,
            headers=headers,
            timeout=self._settings.http_timeout_s,
        )
        token = payload.get("id_token")
        if not isinstance(token, str) or not token:
            raise AuthenticationError("token 响应缺少 id_token")
        claims = self.verify_id_token(
            token, nonce=attempt.nonce, discovery=discovery, now=now
        )
        return OidcLoginResult(
            claims=claims,
            bindings=self._roles.bindings_for(claims.groups),
            return_to=attempt.return_to,
        )

    # ------------------------------------------------------------------ 校验

    def verify_id_token(
        self,
        token: str,
        *,
        nonce: str | None = None,
        discovery: OidcDiscovery | None = None,
        now: datetime | None = None,
    ) -> IdTokenClaims:
        jwt = _jwt_module()
        active = discovery or self.discovery()
        try:
            header = jwt.get_unverified_header(token)
        except Exception as exc:  # noqa: BLE001 - 结构非法统一视为认证失败
            raise AuthenticationError("id_token 头部无法解析") from exc
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise AuthenticationError("id_token 缺少 kid，无法定位签名公钥")
        jwk = self._jwks_cache().key_for(kid)
        try:
            algorithm = header.get("alg")
            if algorithm not in set(self._settings.allowed_algorithms).intersection(active.id_token_signing_alg_values_supported):
                raise AuthenticationError("ID Token 算法未被允许")
            if any(field in header for field in ("jku", "x5u", "jwk")):
                raise AuthenticationError("ID Token 不允许自带远程公钥")
            if jwk.get("alg") not in {None, algorithm}:
                raise AuthenticationError("JWKS 算法与 ID Token 不一致")
            key = jwt.PyJWK(jwk, algorithm=algorithm).key
            raw = jwt.decode(
                token,
                key=key,
                algorithms=[algorithm],
                audience=self._settings.client_id,
                issuer=active.issuer,
                leeway=self._settings.clock_skew_s,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except Exception as exc:  # noqa: BLE001 - 任何验签失败都是认证失败
            logger.warning("id_token verification failed", extra={"error": type(exc).__name__})
            raise AuthenticationError("id_token 验签或声明校验失败") from exc
        audience = raw.get("aud")
        if isinstance(audience, list) and len(audience) > 1 and raw.get("azp") != self._settings.client_id:
            raise AuthenticationError("多 audience 的 azp 与客户端不匹配")
        if "azp" in raw and raw["azp"] != self._settings.client_id:
            raise AuthenticationError("azp 与客户端不匹配")
        if not isinstance(raw.get("sub"), str) or not raw["sub"]:
            raise AuthenticationError("ID Token sub 为空")
        token_nonce = raw.get("nonce")
        if nonce is not None and token_nonce != nonce:
            raise AuthenticationError("id_token nonce 与登录请求不一致")
        moment = now or self._now()
        # PyJWT 已校验 exp/iat；这里再按本地时钟做一次宽松边界检查。
        if int(raw["exp"]) + self._settings.clock_skew_s < int(moment.timestamp()):
            raise AuthenticationError("id_token 已过期")
        groups = raw.get(self._settings.groups_claim, ())
        if isinstance(groups, str):
            group_tuple = (groups,)
        elif isinstance(groups, list) and all(isinstance(item, str) for item in groups):
            group_tuple = tuple(groups)
        else:
            group_tuple = ()
        display = raw.get(self._settings.display_claim)
        return IdTokenClaims(
            sub=str(raw["sub"]),
            iss=str(raw["iss"]),
            aud=raw["aud"],
            exp=int(raw["exp"]),
            iat=int(raw["iat"]),
            nonce=token_nonce if isinstance(token_nonce, str) else None,
            groups=group_tuple,
            display_name=display if isinstance(display, str) else None,
            auth_time=raw.get("auth_time"),
        )

    # ------------------------------------------------------------------ 刷新

    def refresh_access_token(self, refresh_token: str) -> OidcTokenPair:
        """用 refresh_token 换取新 id_token；refresh_token 为空或 IdP 拒绝则失败。

        刷新不携带 nonce（RFC 6749 §12.2 允许）；新 id_token 仍走完整验签。
        IdP 可能在响应里轮换 refresh_token，此时返回新值供调用方更新存储。
        """

        token = (refresh_token or "").strip()
        if not token:
            raise AuthenticationError("刷新令牌为空，无法续期")
        discovery = self.discovery()
        form = {
            "grant_type": "refresh_token",
            "refresh_token": token,
            "client_id": self._settings.client_id,
        }
        headers: dict[str, str] = {"Accept": "application/json"}
        method = self._settings.auth_method
        if method == "client_secret_basic":
            credentials = (
                f"{urllib.parse.quote(self._settings.client_id, safe='')}"
                f":{urllib.parse.quote(self._settings.client_secret, safe='')}"
            )
            headers["Authorization"] = "Basic " + base64.b64encode(
                credentials.encode("utf-8")
            ).decode("ascii")
        elif method == "client_secret_post":
            form["client_secret"] = self._settings.client_secret
        payload = self._http.post_form(
            discovery.token_endpoint,
            form,
            headers=headers,
            timeout=self._settings.http_timeout_s,
        )
        new_id = payload.get("id_token")
        if not isinstance(new_id, str) or not new_id:
            raise AuthenticationError("刷新响应缺少 id_token")
        claims = self.verify_id_token(new_id, discovery=discovery)
        new_refresh = payload.get("refresh_token")
        return OidcTokenPair(
            claims=claims,
            refresh_token=new_refresh if isinstance(new_refresh, str) and new_refresh else "",
        )


__all__ = [
    "AuthorizationRequest",
    "GroupRoleMapping",
    "HttpJsonClient",
    "IdTokenClaims",
    "JwksCache",
    "LoginAttempt",
    "LoginAttemptStore",
    "MemoryLoginAttemptStore",
    "OidcClient",
    "OidcDiscovery",
    "OidcLoginResult",
    "OidcSettings",
    "OidcTokenPair",
    "PkcePair",
    "RoleGrant",
    "SettingsReader",
    "UrllibJsonClient",
    "subject_for_claims",
]
