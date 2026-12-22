"""企业身份的小型结构化模型，敏感字段没有公开投影。"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.security.oidc import OidcSettings, RoleGrant, distinct_bindings


class IdentityModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IdentityUser(IdentityModel):
    subject: str = Field(max_length=120, pattern=r"^user:[A-Za-z0-9][A-Za-z0-9._:@-]{0,119}$")
    username: str | None = None
    username_key: str | None = None
    password_hash: SecretStr | None = None
    display_name: str = ""
    enabled: bool = True
    credential_version: int = 1
    must_change_password: bool = False
    is_instance_admin: bool = False

    def stored(self) -> dict:
        value = self.model_dump(mode="json")
        value["password_hash"] = self.password_hash.get_secret_value() if self.password_hash else None
        return value

    def public(self) -> dict:
        return self.model_dump(mode="json", exclude={"password_hash", "username_key"}) | {
            "local_account": self.password_hash is not None,
        }


class AuthPolicy(IdentityModel):
    policy_revision: int = 1
    active_version: str | None = None
    draft_version: str | None = None
    local_enabled: bool = True
    oidc_epoch: int = 1
    local_epoch: int = 1
    activated_versions: list[str] = Field(default_factory=list)
    needs_retest: bool = False


class OidcDraft(IdentityModel):
    issuer: str = Field(max_length=512)
    client_id: str = Field(max_length=256)
    scopes: str = "openid profile email"
    groups_claim: str = Field(default="groups", max_length=128)
    token_auth_method: Literal["client_secret_basic", "client_secret_post", "none"] = "client_secret_basic"
    secret_action: Literal["keep", "replace", "clear"] = "keep"
    client_secret: SecretStr | None = Field(default=None, max_length=512)
    grants: list[RoleGrant] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def valid_grants(self):
        distinct_bindings(tuple(grant.to_binding() for grant in self.grants))
        return self

    @field_validator("issuer")
    @classmethod
    def issuer_shape(cls, value: str) -> str:
        from urllib.parse import urlsplit
        parts = urlsplit(value)
        if parts.query or parts.fragment or value != value.strip():
            raise ValueError("issuer 不得含 query、fragment 或外侧空格")
        return value


class OidcVersion(IdentityModel):
    version: str
    config: dict
    secret_token: SecretStr | None = None
    secret_hint: str = ""
    source: str = "database"
    created_by: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def stored(self) -> dict:
        value = self.model_dump(mode="json")
        value["secret_token"] = self.secret_token.get_secret_value() if self.secret_token else None
        return value

    def public(self) -> dict:
        return self.model_dump(mode="json", exclude={"secret_token"}) | {"secret_present": bool(self.secret_token)}

    def settings(self, secret: str, redirect_uri: str) -> OidcSettings:
        value = {key: val for key, val in self.config.items() if key != "grants"}
        value["scopes"] = tuple(value["scopes"].split())
        return OidcSettings(**value, client_secret=secret, redirect_uri=redirect_uri)


class SessionContext(IdentityModel):
    token_hash: str
    subject: str
    method: Literal["local", "oidc", "recovery"]
    credential_version: int = 0
    epoch: int
    version: str | None = None
    reauthenticated_at: datetime | None = None
    restricted: bool = False
    client_ip: str = ""
    session_id: str = ""
    user_agent: str = ""


def username_key(username: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", username):
        raise ValueError("用户名格式非法")
    return hashlib.sha256(username.lower().encode("ascii")).hexdigest()


def pair_digest(issuer: str, sub: str) -> str:
    values = (issuer.encode("utf-8"), sub.encode("utf-8"))
    return hashlib.sha256(b"".join(len(value).to_bytes(4, "big") + value for value in values)).hexdigest()
