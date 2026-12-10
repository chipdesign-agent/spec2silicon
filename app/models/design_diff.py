"""Revision Diff（比较设计**输入**）的契约模型（阶段十三 P1-B）。

口径来源：``docs/design-provenance-and-revision-diff.md`` §5。

三件不可妥协的事：

* ``identical`` 只由 ``snapshot_hash`` 决定；一旦为真，任何差异段都必须为空
  （文本 diff 的噪声不能推翻哈希结论）；
* ``structure`` 只允许 ``declared`` / ``unknown`` 两种来源——当前没有
  ``ToolTopology`` 的持久化通道，绝不用正则从 RTL 必推端口与层次；
* 文件 diff 有上限（32 文件 / 单文件 64 KiB / 总量 512 KiB），超出只给文件级
  摘要并置 ``truncated``，不静默截断成"看起来一致"。

本模块是纯模型：不读库、不读 Artifact、不执行 EDA。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.design_snapshot import ConstraintDigest
from app.models.rtl_bundle import text_bundle_digest

DIFF_SCHEMA_VERSION = 1

#: 最多对多少个改动文件生成行级 diff；其余只给文件级摘要。
MAX_DIFF_FILES = 32
#: 单个文件 diff 的 UTF-8 字节上限。
MAX_FILE_DIFF_BYTES = 64 * 1024
#: 一次响应的 diff 总字节上限。
MAX_TOTAL_DIFF_BYTES = 512 * 1024
#: 统一 diff 的上下文行数。
DIFF_CONTEXT_LINES = 3


class DiffModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RevisionSide(DiffModel):
    """一侧 revision 的身份摘要；不暴露 manifest 与 ``ArtifactRef``。"""

    revision_id: str
    seq: int
    snapshot_hash: str
    files_digest: str
    design_config_hash: str
    top_module: str
    verification_package: str


class DiffHashes(DiffModel):
    """Diff 的权威结论：三个哈希的相等关系，而不是文本比较结果。"""

    snapshot_equal: bool
    files_digest_equal: bool
    design_config_equal: bool


class FileChange(DiffModel):
    """一个被修改文件；``hunks`` 为空但 ``truncated`` 为真时只有文件级摘要。"""

    path: str
    hunks: tuple[str, ...] = ()
    size_a: int
    size_b: int
    digest_a: str
    digest_b: str
    binary: bool = False
    truncated: bool = False


class FileDiff(DiffModel):
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    modified: tuple[FileChange, ...] = ()
    truncated: bool = False


class ModuleDiff(DiffModel):
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    renamed: tuple[str, ...] = ()


class PortEntry(DiffModel):
    module: str
    name: str
    direction: Literal["input", "output", "inout"]
    width: int


class PortChange(DiffModel):
    """同名端口的属性变化；缺的一侧为 ``None``。"""

    module: str
    name: str
    direction_a: str | None = None
    direction_b: str | None = None
    width_a: int | None = None
    width_b: int | None = None


class PortDiff(DiffModel):
    added: tuple[PortEntry, ...] = ()
    removed: tuple[PortEntry, ...] = ()
    changed: tuple[PortChange, ...] = ()
    #: 集合相同但声明顺序不同：顺序进 ``snapshot_hash``，不能静默忽略。
    reordered: bool = False


class HierarchyDiff(DiffModel):
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    #: 当前没有可信的层次来源（无 ``ToolTopology`` 快照），恒为真。
    unverified: bool = True


class StructureDiff(DiffModel):
    source: Literal["declared", "tool", "unknown"] = "unknown"
    unverified: bool = False
    reason: str | None = None
    modules: ModuleDiff = Field(default_factory=ModuleDiff)
    ports: PortDiff = Field(default_factory=PortDiff)
    hierarchy: HierarchyDiff = Field(default_factory=HierarchyDiff)


class ConstraintChange(DiffModel):
    name: str
    kind_a: str | None = None
    kind_b: str | None = None
    digest_a: str | None = None
    digest_b: str | None = None


class ConstraintDiff(DiffModel):
    added: tuple[ConstraintDigest, ...] = ()
    removed: tuple[ConstraintDigest, ...] = ()
    changed: tuple[ConstraintChange, ...] = ()


class ParameterChange(DiffModel):
    name: str
    a: int | None = None
    b: int | None = None


class ParameterDiff(DiffModel):
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    changed: tuple[ParameterChange, ...] = ()


class ConfigurationChange(DiffModel):
    """扁平化后的设计配置项变化，例如 ``formal.depth`` / ``verification_package``。"""

    key: str
    a: Any = None
    b: Any = None


class DesignConfigurationDiff(DiffModel):
    changed: tuple[ConfigurationChange, ...] = ()
    #: ``parameters`` 进 ``design_config_hash`` 但不属于 ``design_configuration`` 对象。
    parameters: ParameterDiff = Field(default_factory=ParameterDiff)


class RevisionDiff(DiffModel):
    schema_version: Literal[1] = DIFF_SCHEMA_VERSION
    a: RevisionSide
    b: RevisionSide
    identical: bool
    hashes: DiffHashes
    files: FileDiff = Field(default_factory=FileDiff)
    structure: StructureDiff = Field(default_factory=StructureDiff)
    constraints: ConstraintDiff = Field(default_factory=ConstraintDiff)
    design_configuration: DesignConfigurationDiff = Field(
        default_factory=DesignConfigurationDiff
    )
    #: 整个响应体的 canonical hash（剔除本字段）；同一对输入必须稳定。
    diff_digest: str = ""

    def computed_digest(self) -> str:
        return text_bundle_digest(self.model_dump(mode="json", exclude={"diff_digest"}))

    def sealed(self) -> RevisionDiff:
        """返回填好 ``diff_digest`` 的副本（frozen 模型只能 ``model_copy``）。"""

        return self.model_copy(update={"diff_digest": self.computed_digest()})


__all__ = [
    "DIFF_CONTEXT_LINES",
    "DIFF_SCHEMA_VERSION",
    "MAX_DIFF_FILES",
    "MAX_FILE_DIFF_BYTES",
    "MAX_TOTAL_DIFF_BYTES",
    "ConfigurationChange",
    "ConstraintChange",
    "ConstraintDiff",
    "DesignConfigurationDiff",
    "DiffHashes",
    "FileChange",
    "FileDiff",
    "HierarchyDiff",
    "ModuleDiff",
    "ParameterChange",
    "ParameterDiff",
    "PortChange",
    "PortDiff",
    "PortEntry",
    "RevisionDiff",
    "RevisionSide",
    "StructureDiff",
]
