"""版本化 RTL 工程清单：逻辑路径、编译顺序与字节身份，不接收宿主路径。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import PurePosixPath
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind

MAX_BUNDLE_FILES = 32
MAX_SOURCE_BYTES = 1024 * 1024
MAX_BUNDLE_BYTES = 8 * 1024 * 1024
_IDENTIFIER = r"^[A-Za-z_][A-Za-z0-9_]*$"
_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?$", re.I)


def logical_path(value: str, *, directory: bool = False) -> str:
    """只接受不需要 shell/Make 转义的规范相对 POSIX 名称。"""
    if directory and value == ".":
        return value
    if not value or len(value) > 240 or not re.fullmatch(r"[A-Za-z0-9_./-]+", value):
        raise ValueError("工程路径包含不安全字符或超过240字符")
    parts = value.split("/")
    if any(part in {"", ".", ".."} or part.startswith("-") or part.endswith(".")
           or _RESERVED.fullmatch(part) for part in parts):
        raise ValueError("工程路径越界、不是规范路径或使用保留名称")
    if PurePosixPath(value).is_absolute():
        raise ValueError("工程路径不能是绝对路径")
    return value


LogicalFile = Annotated[str, Field(min_length=1, max_length=240)]


class BundleModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceText(BundleModel):
    path: LogicalFile
    role: Literal["source", "header"] = "source"
    text: str = Field(min_length=1, max_length=MAX_SOURCE_BYTES)

    @field_validator("path")
    @classmethod
    def safe_path(cls, value: str) -> str:
        return logical_path(value)

    @model_validator(mode="after")
    def source_size(self) -> Self:
        _check_suffix(self.path, self.role)
        if not 0 < len(self.text.encode("utf-8")) <= MAX_SOURCE_BYTES:
            raise ValueError("单个 RTL 文件必须非空且不超过1 MiB UTF-8字节")
        return self


def _check_suffix(path: str, role: str) -> None:
    suffix = PurePosixPath(path).suffix
    if suffix not in ({".sv", ".v"} if role == "source" else {".svh", ".vh"}):
        raise ValueError("source只接受.sv/.v，header只接受.svh/.vh")


def _check_layout(files: tuple[SourceText | BundleFile, ...], entry: str,
                  include_dirs: tuple[str, ...]) -> None:
    paths = [item.path for item in files]
    if len(paths) != len(set(path.casefold() for path in paths)):
        raise ValueError("工程路径重复或存在大小写碰撞")
    nodes: dict[str, str] = {}
    for path in paths:
        for count in range(1, len(path.split("/")) + 1):
            node = "/".join(path.split("/")[:count])
            previous = nodes.setdefault(node.casefold(), node)
            if previous != node:
                raise ValueError("工程文件或目录存在大小写碰撞")
        if any(other.casefold().startswith(path.casefold() + "/") for other in paths):
            raise ValueError("工程文件与目录名称冲突")
    if entry not in {item.path for item in files if item.role == "source"}:
        raise ValueError("entry_file必须属于source文件清单")
    if len(include_dirs) != len(set(path.casefold() for path in include_dirs)):
        raise ValueError("include_dirs重复")
    for path in include_dirs:
        logical_path(path, directory=True)
        if path != "." and not any(item.startswith(path + "/") for item in paths):
            raise ValueError("include目录不属于工程清单")


class BundleTextInput(BundleModel):
    """HTTP与模型共用的源码输入；列表顺序就是编译顺序。"""
    kind: Literal["bundle"] = "bundle"
    top: str = Field(pattern=_IDENTIFIER)
    entry_file: LogicalFile
    files: tuple[SourceText, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    include_dirs: tuple[str, ...] = Field(default=(".",), max_length=MAX_BUNDLE_FILES)
    parameters: dict[str, StrictInt] = Field(default_factory=dict)

    @field_validator("entry_file")
    @classmethod
    def entry_path(cls, value: str) -> str:
        return logical_path(value)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        _check_layout(self.files, self.entry_file, self.include_dirs)
        if sum(len(item.text.encode("utf-8")) for item in self.files) > MAX_BUNDLE_BYTES:
            raise ValueError("RTL工程总内容超过8 MiB")
        if any(not re.fullmatch(_IDENTIFIER, key) for key in self.parameters):
            raise ValueError("编译参数名称非法")
        if any(not -(2**31) <= value < 2**31 for value in self.parameters.values()):
            raise ValueError("编译参数超过32位整数范围")
        return self


class BundleFile(BundleModel):
    path: LogicalFile
    role: Literal["source", "header"] = "source"
    artifact: ArtifactRef

    @field_validator("path")
    @classmethod
    def safe_path(cls, value: str) -> str:
        return logical_path(value)

    @model_validator(mode="after")
    def typed_source(self) -> Self:
        _check_suffix(self.path, self.role)
        if self.artifact.kind != ArtifactKind.RTL:
            raise ValueError("工程文件必须引用RTL Artifact")
        if not 0 < self.artifact.size_bytes <= MAX_SOURCE_BYTES:
            raise ValueError("工程文件大小不符合契约")
        if self.artifact.filename != PurePosixPath(self.path).name:
            raise ValueError("Artifact文件名与工程逻辑路径不一致")
        return self


class RTLBundle(BundleModel):
    schema_version: Literal[1] = 1
    top: str = Field(pattern=_IDENTIFIER)
    entry_file: LogicalFile
    files: tuple[BundleFile, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    include_dirs: tuple[str, ...] = Field(default=(".",), max_length=MAX_BUNDLE_FILES)
    parameters: dict[str, StrictInt] = Field(default_factory=dict)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        logical_path(self.entry_file)
        _check_layout(self.files, self.entry_file, self.include_dirs)
        if sum(item.artifact.size_bytes for item in self.files) > MAX_BUNDLE_BYTES:
            raise ValueError("RTL工程总内容超过8 MiB")
        if len({item.artifact.run_id for item in self.files}) != 1:
            raise ValueError("工程文件必须属于同一候选run")
        if any(not re.fullmatch(_IDENTIFIER, key) for key in self.parameters):
            raise ValueError("编译参数名称非法")
        if any(not -(2**31) <= value < 2**31 for value in self.parameters.values()):
            raise ValueError("编译参数超过32位整数范围")
        return self

    @property
    def entry(self) -> ArtifactRef:
        return next(item.artifact for item in self.files if item.path == self.entry_file)

    def identity(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version, "top": self.top,
            "entry_file": self.entry_file, "include_dirs": list(self.include_dirs),
            "parameters": dict(self.parameters),
            "files": [{"path": item.path, "role": item.role,
                       "checksum": item.artifact.checksum,
                       "size_bytes": item.artifact.size_bytes} for item in self.files],
        }

    @property
    def digest(self) -> str:
        return text_bundle_digest(self.identity())


def text_bundle_digest(payload: dict[str, object]) -> str:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(data).hexdigest()
