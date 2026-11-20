"""Artifact 引用模型。

State 只存 ``ArtifactRef``（引用），不存文件内容（AGENTS.md 架构约束）。
每个 Artifact 必须带 version + checksum（红线：所有 Artifact 有 version + checksum）。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import ArtifactKind, Phase

CHECKSUM_PREFIX = "sha256:"
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

NAME_PATTERN = _NAME_RE
FILENAME_PATTERN = _FILENAME_RE
RUN_ID_PATTERN = _RUN_ID_RE


def normalize_checksum(value: str) -> str:
    """接受 ``<hex>`` 或 ``sha256:<hex>``，统一为 ``sha256:<hex>`` 小写形式。"""
    raw = value.strip().lower()
    hex_part = raw[len(CHECKSUM_PREFIX) :] if raw.startswith(CHECKSUM_PREFIX) else raw
    if not _SHA256_HEX_RE.match(hex_part):
        raise ValueError("checksum 必须是 64 位十六进制 SHA-256")
    return f"{CHECKSUM_PREFIX}{hex_part}"


class ArtifactRef(BaseModel):
    """不可变引用：``artifact://<run_id>/<name>/v<version>/<filename>``。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1)
    filename: str = Field(min_length=1, max_length=200)
    checksum: str
    size_bytes: int = Field(ge=0)
    media_type: str = Field(min_length=1, max_length=128)
    kind: ArtifactKind
    phase: Phase | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    duplicate_of: int | None = Field(
        default=None, description="内容与历史版本完全一致时，记录其版本号"
    )

    @field_validator("run_id")
    @classmethod
    def _check_run_id(cls, value: str) -> str:
        if not _RUN_ID_RE.match(value):
            raise ValueError("run_id 只允许字母、数字、点、下划线、连字符")
        return value

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not _NAME_RE.match(value):
            raise ValueError("name 非法：只允许字母、数字、点、下划线、连字符，且不得以符号开头")
        return value

    @field_validator("filename")
    @classmethod
    def _check_filename(cls, value: str) -> str:
        if not _FILENAME_RE.match(value):
            raise ValueError("filename 非法：禁止路径分隔符与 .. 等穿越字符")
        return value

    @field_validator("checksum")
    @classmethod
    def _check_checksum(cls, value: str) -> str:
        return normalize_checksum(value)

    @property
    def uri(self) -> str:
        return f"artifact://{self.run_id}/{self.name}/v{self.version}/{self.filename}"

    @property
    def relative_path(self) -> str:
        """相对 Artifact 根目录的路径（posix 分隔符，便于跨平台）。"""
        return f"{self.run_id}/{self.name}/v{self.version:04d}/{self.filename}"

    def to_manifest(self) -> dict[str, object]:
        return {
            "uri": self.uri,
            "run_id": self.run_id,
            "name": self.name,
            "version": self.version,
            "filename": self.filename,
            "checksum": self.checksum,
            "size_bytes": self.size_bytes,
            "media_type": self.media_type,
            "kind": self.kind.value,
            "phase": None if self.phase is None else self.phase.name,
            "created_at": self.created_at.isoformat(),
            "duplicate_of": self.duplicate_of,
        }

    @classmethod
    def from_manifest(cls, data: dict[str, object]) -> Self:
        """从 meta.json 还原引用；忽略存储层附加的审计字段（如 written_at）。"""
        payload = dict(data)
        payload.pop("uri", None)
        payload.pop("written_at", None)
        phase = payload.get("phase")
        if isinstance(phase, str):
            payload["phase"] = Phase[phase]
        return cls.model_validate(payload)

    @model_validator(mode="after")
    def _check_version_duplicate(self) -> Self:
        if self.duplicate_of is not None and self.duplicate_of >= self.version:
            raise ValueError("duplicate_of 必须小于当前 version")
        return self
