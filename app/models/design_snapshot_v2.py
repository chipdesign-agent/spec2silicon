"""Revision identity2：扩展旧身份而不改变 schema1 的字节或哈希算法。"""

from typing import Literal, Self

from pydantic import Field, model_validator

from app.models.design_snapshot import DesignSnapshotIdentity, SnapshotModel
from app.models.rtl_bundle import MAX_BUNDLE_FILES, logical_path


class StructureIdentity(SnapshotModel):
    schema_version: Literal["rtl-structure@1"] = "rtl-structure@1"
    presence: Literal["present", "legacy_absent"]
    semantic_checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    document_checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class GenerationIdentity(SnapshotModel):
    path: str = Field(min_length=1, max_length=240)
    source_checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    structure_semantic_checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    generator_version: str = Field(min_length=1, max_length=128)
    mapping_checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class DesignAssetIdentity(SnapshotModel):
    path: str = Field(min_length=1, max_length=240)
    role: Literal["constraint", "testbench", "reference_model", "assertion", "verification_config"]
    checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    size_bytes: int = Field(ge=1, le=1024 * 1024, strict=True)
    constraint_name: str | None = Field(default=None, min_length=1, max_length=120)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        logical_path(self.path)
        if (self.role == "constraint") != (self.constraint_name is not None):
            raise ValueError("约束资产必须且只能声明对应约束名")
        return self


class DesignSnapshotIdentityV2(DesignSnapshotIdentity):
    schema_version: Literal[2] = 2
    structure: StructureIdentity
    generation: tuple[GenerationIdentity, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    assets: tuple[DesignAssetIdentity, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)

    @model_validator(mode="after")
    def _attachments(self) -> Self:
        paths = {file.path for file in self.files}
        if len({item.path for item in self.generation}) != len(self.generation):
            raise ValueError("生成映射路径重复")
        if any(item.path not in paths for item in self.generation):
            raise ValueError("生成映射引用不存在的源文件")
        all_paths = [file.path.casefold() for file in self.files] + [asset.path.casefold() for asset in self.assets]
        if len(set(all_paths)) != len(all_paths):
            raise ValueError("源码与验证资产路径冲突")
        if sum(asset.size_bytes for asset in self.assets) > 8 * 1024 * 1024:
            raise ValueError("验证资产总内容超过 8 MiB")
        expected = {constraint.name: constraint.digest for constraint in self.constraints}
        actual = {asset.constraint_name: asset.checksum for asset in self.assets if asset.role == "constraint"}
        if expected != actual or len(actual) != sum(asset.role == "constraint" for asset in self.assets):
            raise ValueError("新 Revision 必须固定全部约束正文，不能只保存摘要")
        return self

    def identity_payload(self) -> dict[str, object]:
        return {
            **super().identity_payload(),
            "structure": self.structure.model_dump(mode="json"),
            "generation": [item.model_dump(mode="json") for item in sorted(self.generation, key=lambda x: x.path)],
            "assets": [item.model_dump(mode="json") for item in sorted(self.assets, key=lambda x: x.path.casefold())],
        }
