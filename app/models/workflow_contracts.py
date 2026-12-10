"""工作流共用的值类型与受限文件读取；不依赖旧执行链。"""
from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.errors import ConfigurationError

DesignId = Literal["fifo", "async_fifo", "apb", "uart", "spi", "axi_lite"]
Visibility = Literal["visible", "hidden"]
TraceFormat = Literal["none", "vcd", "fst"]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")]
Sha256 = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class FrozenModel(BaseModel):
    """容器字段使用 tuple，避免 frozen 模型内部仍可修改列表或字典。"""

    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)


def relative_file(value: str) -> str:
    """只接受规范化的仓库相对文件名；不接受 Windows 别名、URI 或路径穿越。"""
    if not value or len(value) > 240 or "\\" in value or ":" in value:
        raise ValueError("需要受控的 POSIX 相对文件路径")
    for part in value.split("/"):
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part) or part.endswith("."):
            raise ValueError("路径包含空段、特殊字符或非规范化路径段")
        if part.split(".", 1)[0].upper() in {
            "CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)),
            *(f"LPT{i}" for i in range(10)),
        }:
            raise ValueError("路径包含设备名")
    return value


RelativeFile = Annotated[str, AfterValidator(relative_file)]


def content_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def stable_digest(payload: object) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return content_digest(encoded)


def read_repository_file(root: Path, relative: str, *, limit: int = 16 * 1024 * 1024) -> bytes:
    """读取明确登记的文件；逐段拒绝链接/联接点，限制内存并保留原始字节。"""
    try:
        relative_file(relative)
        base = root.resolve(strict=True)
        target = base
        for part in relative.split("/"):
            target = target / part
            if target.is_symlink() or target.is_junction():
                raise ConfigurationError("依赖文件路径不允许链接", asset=relative)
        resolved = target.resolve(strict=True)
        if not resolved.is_relative_to(base) or not stat.S_ISREG(resolved.stat().st_mode):
            raise ConfigurationError("依赖必须是根目录内的普通文件", asset=relative)
        with resolved.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ConfigurationError("依赖文件超过读取预算", asset=relative, limit=limit)
        return data
    except (OSError, ValueError) as exc:
        raise ConfigurationError("无法读取登记依赖", asset=relative) from exc


__all__ = [
    "DesignId", "FrozenModel", "Identifier", "RelativeFile", "Sha256", "TraceFormat",
    "Visibility", "content_digest", "read_repository_file", "relative_file", "stable_digest",
]
