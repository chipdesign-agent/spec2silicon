"""IDE v1 的公共传输契约；由版本化路由显式调用，不改写旧 v3 语义。

游标签名不代替授权。调用方每次必须重新鉴权，并在数据库事务内重验 CAS。
本模块不保存幂等结果；持久化服务必须在同一事务中登记操作身份和结果。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from app.errors import (
    ConfigurationError,
    InvalidRequestError,
    NotAcceptableError,
    PreconditionFailedError,
    PreconditionRequiredError,
)
from app.models.rtl_bundle import text_bundle_digest

IDE_MEDIA_TYPE = "application/vnd.chipdesign.ide.v1+json"
DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 200
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
EntityId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class IdeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class DraftPrecondition(IdeModel):
    version: int = Field(ge=0, strict=True)
    checksum: Digest


class RevisionCommitRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    source: DraftPrecondition
    structure: DraftPrecondition
    message: str = Field(default="", max_length=500)


class VerificationInputRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    task_id: EntityId
    plan_version_id: EntityId
    design_revision_id: EntityId
    input_checksum: Digest
    accept_clamp: bool = Field(default=False, strict=True)


class PageQuery(IdeModel):
    limit: int = Field(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT, strict=True)
    cursor: str | None = Field(default=None, min_length=1, max_length=4096)


class Page[T](IdeModel):
    items: tuple[T, ...] = Field(max_length=MAX_PAGE_LIMIT)
    next_cursor: str | None = Field(default=None, min_length=1, max_length=4096)
    has_more: bool
    count: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode="after")
    def _consistent(self) -> Page[T]:
        if self.has_more != (self.next_cursor is not None):
            raise ValueError("has_more 必须与 next_cursor 一致")
        if self.has_more and not self.items:
            raise ValueError("空页不能继续分页")
        if self.count is not None and self.count < len(self.items):
            raise ValueError("精确总量不能小于本页数量")
        return self


class CursorPosition(IdeModel):
    """稳定 keyset：时间与 ID，或版本序号与 ID；不接受 SQL/offset。"""

    id: str = Field(min_length=1, max_length=191, pattern=r"^[A-Za-z0-9._:-]+$")
    created_at: datetime | None = None
    version: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode="after")
    def _one_order(self) -> CursorPosition:
        if (self.created_at is None) == (self.version is None):
            raise ValueError("cursor 需要且只能有一种排序坐标")
        if self.created_at is not None and self.created_at.utcoffset() is None:
            raise ValueError("cursor 时间必须含时区")
        return self


class CursorBinding(IdeModel):
    scope_key: str = Field(min_length=1, max_length=191)
    subject: str = Field(min_length=1, max_length=191)
    resource: str = Field(min_length=1, max_length=240)
    filters: dict[str, JsonValue] = Field(default_factory=dict)
    sort: str = Field(min_length=1, max_length=128)

    @field_validator("filters")
    @classmethod
    def _bounded_filters(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if len(_canonical(value)) > 8192:
            raise ValueError("cursor 过滤条件过大")
        return value


class _CursorPayload(IdeModel):
    schema_version: Literal[1] = 1
    binding: Digest
    position: CursorPosition


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def uses_ide_contract(accept: str | None) -> bool:
    """仅显式 opt-in 使用新契约；未知 IDE 版本不静默降级。"""
    if accept is None:
        return False
    supported = False
    requested_ide = False
    for part in accept.split(","):
        media, *parameters = part.strip().lower().split(";")
        if not media.startswith("application/vnd.chipdesign.ide."):
            continue
        requested_ide = True
        quality = 1.0
        for parameter in parameters:
            key, separator, value = parameter.strip().partition("=")
            if separator and key == "q":
                if not re.fullmatch(r"(?:0(?:\.\d{0,3})?|1(?:\.0{0,3})?)", value):
                    raise NotAcceptableError("IDE Accept 参数非法")
                quality = float(value)
        supported |= media == IDE_MEDIA_TYPE and quality > 0
    if requested_ide and not supported:
        raise NotAcceptableError("不支持请求的 IDE 契约版本")
    return supported


def ide_response_headers(*, etag: str | None = None, vary: str = "") -> dict[str, str]:
    values = [value.strip() for value in vary.split(",") if value.strip()]
    if not any(value.lower() == "accept" or value == "*" for value in values):
        values.append("Accept")
    headers = {"Vary": ", ".join(values), "Cache-Control": "no-store", "Content-Type": IDE_MEDIA_TYPE}
    if etag is not None:
        headers["ETag"] = etag
    return headers


def resource_etag(*, resource: str, precondition: DraftPrecondition) -> str:
    digest = text_bundle_digest({"resource": resource, **precondition.model_dump(mode="json")})
    return '"ide-v1-' + digest.removeprefix("sha256:") + '"'


def require_if_match(value: str | None, *, current_etag: str) -> None:
    if value is None:
        raise PreconditionRequiredError("写入需要 If-Match")
    # 禁止 *、弱 ETag 或列表绕开单一资源版本的 CAS。
    if not re.fullmatch(r'"ide-v1-[0-9a-f]{64}"', value):
        raise InvalidRequestError("If-Match 必须是读取该资源获得的强 ETag")
    if not hmac.compare_digest(value, current_etag):
        raise PreconditionFailedError("资源已变化，请重新加载")


@dataclass(frozen=True)
class OperationIdentity:
    key_digest: str
    request_digest: str


def operation_identity(
    *, scope_key: str, subject: str, operation: str, key: str | None, request: Mapping[str, JsonValue],
) -> OperationIdentity:
    if key is None or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
        raise InvalidRequestError("需要合法的 Idempotency-Key")
    if not scope_key or not subject or not operation:
        raise InvalidRequestError("操作身份必须绑定 scope、actor 和 operation")
    identity = {"schema": 1, "scope": scope_key, "actor": subject, "operation": operation}
    return OperationIdentity(
        key_digest=text_bundle_digest({**identity, "key": key}),
        request_digest="sha256:" + hashlib.sha256(_canonical({**identity, "request": dict(request)})).hexdigest(),
    )


class CursorCodec:
    """显式注入签名密钥，不落盘、不输出密钥，不信任客户端查询上下文。"""

    def __init__(self, signing_key: bytes) -> None:
        if not isinstance(signing_key, bytes) or len(signing_key) < 32:
            raise ConfigurationError("游标签名需要至少 32 字节密钥")
        self._key = signing_key

    @staticmethod
    def _encode(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    @classmethod
    def _decode(cls, data: str) -> bytes:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", data):
            raise ValueError("非规范 base64url")
        result = base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True)
        if cls._encode(result) != data:
            raise ValueError("非规范 base64url")
        return result

    def encode(self, position: CursorPosition, *, binding: CursorBinding) -> str:
        payload = _CursorPayload(binding=text_bundle_digest(binding.model_dump(mode="json")), position=position)
        raw = _canonical(payload.model_dump(mode="json"))
        signature = hmac.digest(self._key, b"ide-cursor-v1\x00" + raw, "sha256")
        return self._encode(raw) + "." + self._encode(signature)

    def decode(self, cursor: str, *, binding: CursorBinding) -> CursorPosition:
        try:
            if not 1 <= len(cursor) <= 4096:
                raise ValueError("cursor 长度非法")
            payload, signature = cursor.split(".")
            raw = self._decode(payload)
            provided = self._decode(signature)
            expected = hmac.digest(self._key, b"ide-cursor-v1\x00" + raw, "sha256")
            if not hmac.compare_digest(provided, expected):
                raise ValueError("cursor 签名非法")
            decoded = _CursorPayload.model_validate_json(raw)
            if decoded.binding != text_bundle_digest(binding.model_dump(mode="json")):
                raise ValueError("cursor 查询上下文不匹配")
            return decoded.position
        except (ValueError, binascii.Error) as exc:
            raise InvalidRequestError("分页游标无效，请重新查询") from exc
