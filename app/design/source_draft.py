"""源码草稿 schema4：只有清单、配置与固定 ArtifactRef，不含文件正文或结构图。"""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, StrictInt, model_validator

from app.design.models import DesignModel
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import (
    ConstraintDigest,
    DeclaredPort,
    DesignConfiguration,
    DesignSnapshotIdentity,
    SnapshotFile,
    artifact_identity,
)
from app.models.design_snapshot_v2 import DesignAssetIdentity
from app.models.rtl_bundle import MAX_BUNDLE_BYTES, MAX_BUNDLE_FILES, text_bundle_digest

DesignId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class SourceFile(SnapshotFile):
    artifact: ArtifactRef

    @model_validator(mode="after")
    def _reference(self) -> Self:
        if self.artifact.checksum != self.file_digest or self.artifact.size_bytes != self.size_bytes:
            raise ValueError("文件清单与 ArtifactRef 的大小或摘要不一致")
        if self.artifact.kind.value != "RTL":
            raise ValueError("源码文件必须引用 RTL Artifact")
        return self


class SourceAsset(DesignAssetIdentity):
    artifact: ArtifactRef

    @model_validator(mode="after")
    def _reference(self) -> Self:
        if self.artifact.checksum != self.checksum or self.artifact.size_bytes != self.size_bytes:
            raise ValueError("验证资产与 ArtifactRef 不一致")
        return self


class GenerationBinding(DesignModel):
    path: str = Field(min_length=1, max_length=240)
    source_checksum: Digest
    structure_semantic_checksum: Digest
    generator_version: str = Field(min_length=1, max_length=128)
    mapping: ArtifactRef


class SourceDraft(DesignModel):
    schema_version: Literal[4] = Field(default=4, alias="schema")
    design_id: DesignId
    base_revision_id: DesignId | None = None
    top_module: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=128)
    entry_file: str | None = None
    files: tuple[SourceFile, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    compile_order: tuple[str, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    include_dirs: tuple[str, ...] = Field(default=(".",), max_length=MAX_BUNDLE_FILES)
    parameters: dict[str, StrictInt] = Field(default_factory=dict, max_length=256)
    declared_ports: tuple[DeclaredPort, ...] | None = None
    constraints: tuple[ConstraintDigest, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    design_configuration: DesignConfiguration
    generation: tuple[GenerationBinding, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    legacy_toolchain: dict[str, JsonValue] | None = None
    assets: tuple[SourceAsset, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        namespace = f"design-{self.design_id}"
        if any(file.artifact.run_id != namespace for file in self.files):
            raise ValueError("源码 Artifact 不属于当前 Design")
        if self.files:
            self.source_identity(design_key="draft")
        else:
            if self.entry_file is not None or self.compile_order or self.include_dirs != (".",):
                raise ValueError("空白草稿不能引用不存在的入口或编译目录")
            if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) for key in self.parameters):
                raise ValueError("编译参数名称非法")
            if any(not -(2**31) <= value < 2**31 for value in self.parameters.values()):
                raise ValueError("编译参数超过32位整数范围")
            if self.declared_ports is not None and (
                not self.declared_ports or len(self.declared_ports) > 256
                or len({port.name for port in self.declared_ports}) != len(self.declared_ports)
            ):
                raise ValueError("端口声明为空、重复或超过上限")
            constraints = {item.name for item in self.constraints}
            if len(constraints) != len(self.constraints):
                raise ValueError("约束名称重复")
            formal = self.design_configuration.formal
            if formal is not None and not set(formal.tasks) <= constraints:
                raise ValueError("形式任务引用不存在的约束")
        if (self.legacy_toolchain is not None
                and len(json.dumps(self.legacy_toolchain, allow_nan=False).encode("utf-8")) > 8192):
            raise ValueError("旧工具配置超过迁移上限，需先显式整理")
        files = {file.path: file for file in self.files}
        paths = [file.path.casefold() for file in self.files] + [asset.path.casefold() for asset in self.assets]
        if len(set(paths)) != len(paths):
            raise ValueError("源码与验证资产路径冲突")
        if any(asset.artifact.run_id != namespace for asset in self.assets):
            raise ValueError("验证资产必须属于当前 Design")
        if sum(asset.size_bytes for asset in self.assets) > MAX_BUNDLE_BYTES:
            raise ValueError("验证资产超过总配额")
        constraints = {item.name: item.digest for item in self.constraints}
        references = [asset for asset in self.assets if asset.role == "constraint"]
        if (len({asset.constraint_name for asset in references}) != len(references)
                or any(constraints.get(asset.constraint_name) != asset.checksum for asset in references)):
            raise ValueError("约束资产与声明不一致")
        if len({binding.path for binding in self.generation}) != len(self.generation):
            raise ValueError("生成映射的文件路径重复")
        for binding in self.generation:
            if binding.path not in files or binding.mapping.run_id != namespace:
                raise ValueError("生成映射必须属于当前 Design 和文件清单")
        return self

    def _identity_payload(self, design_key: str) -> dict[str, object]:
        payload = self.model_dump(
            mode="json", exclude={"base_revision_id", "generation", "legacy_toolchain", "assets"}, by_alias=False,
        )
        payload["schema_version"] = 1
        payload["design_key"] = design_key
        payload["files"] = [file.model_dump(mode="json", exclude={"artifact"}) for file in self.files]
        return payload

    def source_identity(self, *, design_key: str) -> DesignSnapshotIdentity:
        """只用于源码投影和旧兼容检查，不是新 Revision 的完整 identity。"""
        return DesignSnapshotIdentity.model_validate(self._identity_payload(design_key))

    def payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", by_alias=True)

    @property
    def checksum(self) -> str:
        payload = self.payload()
        for row, file in zip(payload["files"], self.files, strict=True):
            row["artifact"] = artifact_identity(file.artifact)
        for row, binding in zip(payload["generation"], self.generation, strict=True):
            row["mapping"] = artifact_identity(binding.mapping)
        for row, asset in zip(payload["assets"], self.assets, strict=True):
            row["artifact"] = artifact_identity(asset.artifact)
        return text_bundle_digest(payload)

    @property
    def divergent_files(self) -> tuple[str, ...]:
        files = {file.path: file for file in self.files}
        return tuple(binding.path for binding in self.generation
                     if files[binding.path].file_digest != binding.source_checksum)
