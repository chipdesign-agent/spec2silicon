"""OIDC 验签、刷新令牌与管理员配置读取的安全测试。

不连真实 IdP：用自签 RSA 密钥对当场签 id_token，再让被测代码走完整验签路径。
任何跳过验签的改动都会让测试失败；伪造的 issuer/aud/exp 也一律拒绝。
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

import pytest

from app.errors import AuthenticationError, ConfigurationError
from app.security.oidc import (
    MemoryLoginAttemptStore,
    OidcClient,
    OidcSettings,
    OidcTokenPair,
    PkcePair,
    subject_for_claims,
)

jwt = pytest.importorskip("jwt")
crypto = pytest.importorskip("cryptography")
# rsa 子模块同样要走 importorskip：依赖缺失时记为 skip，而不是导入失败
rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")

# --------------------------------------------------------------------------- 密钥工具


def _generate_rsa_keypair() -> tuple[Any, Any]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


def _public_key_to_jwk(public_key: Any, *, kid: str = "test-kid-1") -> dict[str, Any]:
    numbers = public_key.public_numbers()
    import base64

    def _b64url(num: int, length: int) -> str:
        return base64.urlsafe_b64encode(num.to_bytes(length, "big")).rstrip(b"=").decode("ascii")

    return {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": kid,
        "n": _b64url(numbers.n, 256),
        "e": _b64url(numbers.e, 3),
    }


def _sign_id_token(
    private_key: Any,
    *,
    kid: str = "test-kid-1",
    issuer: str = "https://idp.example.com",
    audience: str = "chipdesign-client",
    sub: str = "user-42",
    nonce: str | None = None,
    groups: list[str] | None = None,
    exp_offset: int = 3600,
    iat_offset: int = 0,
    extra: dict[str, Any] | None = None,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": issuer,
        "aud": audience,
        "sub": sub,
        "exp": now + exp_offset,
        "iat": now + iat_offset,
    }
    if nonce is not None:
        payload["nonce"] = nonce
    if groups is not None:
        payload["groups"] = groups
    if extra:
        payload.update(extra)
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": kid})


# --------------------------------------------------------------------------- 测试夹具


ISSUER = "https://idp.example.com"
CLIENT_ID = "chipdesign-client"
REDIRECT_URI = "https://app.example.com/api/v3/auth/callback"


def _settings(**overrides: Any) -> OidcSettings:
    base = dict(
        issuer=ISSUER,
        client_id=CLIENT_ID,
        redirect_uri=REDIRECT_URI,
        client_secret="test-secret",
    )
    base.update(overrides)
    return OidcSettings(**base)


class _FakeHttp:
    """假 HTTP 客户端：按 URL 返回预置响应，不触网。"""

    def __init__(
        self,
        *,
        discovery: dict[str, Any] | None = None,
        jwks: dict[str, Any] | None = None,
        token_response: dict[str, Any] | None = None,
    ) -> None:
        self._discovery = discovery
        self._jwks = jwks
        self._token_response = token_response
        self.get_calls: list[str] = []
        self.post_calls: list[tuple[str, dict[str, str]]] = []

    def get_json(self, url: str, *, timeout: float) -> dict[str, Any]:
        self.get_calls.append(url)
        if url.endswith("/.well-known/openid-configuration"):
            if self._discovery is None:
                raise AuthenticationError("discovery 不可用")
            return self._discovery
        if self._jwks is not None:
            return self._jwks
        raise AuthenticationError("JWKS 不可用")

    def post_form(
        self, url: str, form: Mapping[str, str], *, headers: Mapping[str, str], timeout: float
    ) -> dict[str, Any]:
        self.post_calls.append((url, dict(form)))
        if self._token_response is None:
            raise AuthenticationError("token 端点不可用")
        return self._token_response


def _discovery_payload() -> dict[str, Any]:
    return {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "jwks_uri": f"{ISSUER}/jwks",
    }


# --------------------------------------------------------------------------- 验签


class TestIdTokenVerification:
    """完整验签路径：RS256 + iss/aud/exp/iat/sub + nonce。"""

    def test_valid_token_passes(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        token = _sign_id_token(private_key, nonce="test-nonce")
        http = _FakeHttp(discovery=_discovery_payload(), jwks={"keys": [jwk]})
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        claims = client.verify_id_token(token, nonce="test-nonce")
        assert claims.sub == "user-42"
        assert claims.iss == ISSUER
        assert claims.aud == CLIENT_ID

    def test_wrong_issuer_rejected(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        token = _sign_id_token(private_key, issuer="https://evil.example.com")
        http = _FakeHttp(discovery=_discovery_payload(), jwks={"keys": [jwk]})
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="验签"):
            client.verify_id_token(token)

    def test_wrong_audience_rejected(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        token = _sign_id_token(private_key, audience="other-client")
        http = _FakeHttp(discovery=_discovery_payload(), jwks={"keys": [jwk]})
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="验签"):
            client.verify_id_token(token)

    def test_expired_token_rejected(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        token = _sign_id_token(private_key, exp_offset=-7200)
        http = _FakeHttp(discovery=_discovery_payload(), jwks={"keys": [jwk]})
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="验签"):
            client.verify_id_token(token)

    def test_nonce_mismatch_rejected(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        token = _sign_id_token(private_key, nonce="expected-nonce")
        http = _FakeHttp(discovery=_discovery_payload(), jwks={"keys": [jwk]})
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="nonce"):
            client.verify_id_token(token, nonce="different-nonce")

    def test_missing_sub_rejected(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        now = int(time.time())
        payload = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "exp": now + 3600,
            "iat": now,
        }
        token = jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": "test-kid-1"})
        http = _FakeHttp(discovery=_discovery_payload(), jwks={"keys": [jwk]})
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="验签"):
            client.verify_id_token(token)

    def test_unknown_kid_rejected(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key, kid="real-kid")
        token = _sign_id_token(private_key, kid="wrong-kid")
        http = _FakeHttp(discovery=_discovery_payload(), jwks={"keys": [jwk]})
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="kid"):
            client.verify_id_token(token)

    def test_groups_claim_extracted(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        token = _sign_id_token(private_key, groups=["admin", "developer"])
        http = _FakeHttp(discovery=_discovery_payload(), jwks={"keys": [jwk]})
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        claims = client.verify_id_token(token)
        assert claims.groups == ("admin", "developer")


# --------------------------------------------------------------------------- 刷新


class TestRefreshAccessToken:
    """刷新令牌路径：不伪造成功，IdP 拒绝即失败。"""

    def test_refresh_success(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        new_token = _sign_id_token(private_key)
        http = _FakeHttp(
            discovery=_discovery_payload(),
            jwks={"keys": [jwk]},
            token_response={
                "id_token": new_token,
                "refresh_token": "new-refresh-token",
            },
        )
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        result = client.refresh_access_token("old-refresh-token")
        assert isinstance(result, OidcTokenPair)
        assert result.claims.sub == "user-42"
        assert result.refresh_token == "new-refresh-token"
        assert http.post_calls
        form = http.post_calls[0][1]
        assert form["grant_type"] == "refresh_token"
        assert form["refresh_token"] == "old-refresh-token"

    def test_refresh_empty_token_rejected(self) -> None:
        http = _FakeHttp(discovery=_discovery_payload())
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="刷新令牌为空"):
            client.refresh_access_token("")

    def test_refresh_idp_error(self) -> None:
        http = _FakeHttp(
            discovery=_discovery_payload(),
            token_response=None,
        )
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="token 端点不可用"):
            client.refresh_access_token("some-refresh-token")

    def test_refresh_no_id_token_in_response(self) -> None:
        http = _FakeHttp(
            discovery=_discovery_payload(),
            token_response={"access_token": "at", "refresh_token": "rt"},
        )
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        with pytest.raises(AuthenticationError, match="刷新响应缺少 id_token"):
            client.refresh_access_token("some-refresh-token")

    def test_refresh_without_rotation(self) -> None:
        private_key, public_key = _generate_rsa_keypair()
        jwk = _public_key_to_jwk(public_key)
        new_token = _sign_id_token(private_key)
        http = _FakeHttp(
            discovery=_discovery_payload(),
            jwks={"keys": [jwk]},
            token_response={"id_token": new_token},
        )
        client = OidcClient(_settings(), attempts=MemoryLoginAttemptStore(), http=http)
        result = client.refresh_access_token("old-refresh-token")
        assert result.refresh_token == ""


# --------------------------------------------------------------------------- from_store


class TestOidcSettingsFromStore:
    """管理员配置中心优先；缺省项回落环境变量。"""

    def test_store_values_take_precedence(self) -> None:
        class _Store:
            def read(self, tenant_id: str, key: str, *, owner: str = "") -> Any | None:
                values = {
                    "identity.oidc_issuer": "https://db-idp.example.com",
                    "identity.oidc_client_id": "db-client",
                    "identity.oidc_redirect_uri": "https://app.example.com/callback",
                    "identity.oidc_client_secret": "db-secret",
                    "identity.oidc_scopes": "openid profile",
                    "identity.oidc_groups_claim": "roles",
                    "identity.oidc_token_auth_method": "client_secret_post",
                }
                return values.get(key)

        settings = OidcSettings.from_store(_Store(), "acme")
        assert settings.issuer == "https://db-idp.example.com"
        assert settings.client_id == "db-client"
        assert settings.client_secret == "db-secret"
        assert settings.scopes == ("openid", "profile")
        assert settings.groups_claim == "roles"
        assert settings.token_auth_method == "client_secret_post"

    def test_falls_back_to_env_when_store_empty(self) -> None:
        class _EmptyStore:
            def read(self, tenant_id: str, key: str, *, owner: str = "") -> Any | None:
                return None

        env = {
            "CDA_OIDC_ISSUER": ISSUER,
            "CDA_OIDC_CLIENT_ID": CLIENT_ID,
            "CDA_OIDC_REDIRECT_URI": REDIRECT_URI,
            "CDA_OIDC_CLIENT_SECRET": "env-secret",
        }
        settings = OidcSettings.from_store(_EmptyStore(), "acme", env=env)
        assert settings.issuer == ISSUER
        assert settings.client_secret == "env-secret"

    def test_missing_everywhere_fails_closed(self) -> None:
        class _EmptyStore:
            def read(self, tenant_id: str, key: str, *, owner: str = "") -> Any | None:
                return None

        with pytest.raises(ConfigurationError, match="未配置"):
            OidcSettings.from_store(_EmptyStore(), "acme", env={})

    def test_scopes_without_openid_rejected(self) -> None:
        class _Store:
            def read(self, tenant_id: str, key: str, *, owner: str = "") -> Any | None:
                values = {
                    "identity.oidc_issuer": ISSUER,
                    "identity.oidc_client_id": CLIENT_ID,
                    "identity.oidc_redirect_uri": REDIRECT_URI,
                    "identity.oidc_scopes": "profile email",
                }
                return values.get(key)

        with pytest.raises(ConfigurationError, match="openid"):
            OidcSettings.from_store(_Store(), "acme")


# --------------------------------------------------------------------------- subject


class TestSubjectForClaims:
    def test_clean_sub_is_issuer_namespaced(self) -> None:
        subject = subject_for_claims(ISSUER, "abc-123")
        assert subject.startswith("user:oidc-")
        assert subject != subject_for_claims("https://another.example.com", "abc-123")
        assert subject != "user:abc-123"

    def test_dirty_sub_gets_hashed(self) -> None:
        result = subject_for_claims(ISSUER, "user|with|pipes")
        assert result.startswith("user:oidc-")
        assert "|" not in result

    def test_same_input_same_output(self) -> None:
        a = subject_for_claims(ISSUER, "opaque-id")
        b = subject_for_claims(ISSUER, "opaque-id")
        assert a == b

    def test_different_issuer_different_output(self) -> None:
        sub_with_pipes = "auth0|idp123|user456"
        a = subject_for_claims("https://idp1.example.com", sub_with_pipes)
        b = subject_for_claims("https://idp2.example.com", sub_with_pipes)
        assert a != b


# --------------------------------------------------------------------------- PKCE


class TestPkcePair:
    def test_verifier_length_in_range(self) -> None:
        pair = PkcePair.generate()
        assert 43 <= len(pair.verifier) <= 128

    def test_challenge_is_sha256_of_verifier(self) -> None:
        import base64
        import hashlib

        pair = PkcePair.generate()
        expected = base64.urlsafe_b64encode(
            hashlib.sha256(pair.verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode("ascii")
        assert pair.challenge == expected
