"""设计管理的领域模型（阶段十三 P0-B）。

口径来源（改口径先改文档，再改这里）：

* 表字段：``docs/design-management-architecture.md`` §4.1
* 草稿结构：``docs/canvas-persistence-design.md`` §3.1
* identity / manifest：``docs/design-revision-and-snapshot-design.md`` §2、§6

一条硬边界：草稿（L2，可变）与 revision（L3，不可变）都只是"输入"，
本模块不执行任何 EDA 动作，也不解析 RTL 端口（``declared_ports`` 必须来自声明）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from app.errors import ArtifactIntegrityError, InvalidRequestError
from app.models.artifacts import ArtifactRef, normalize_checksum
from app.models.design_snapshot import (
    ConstraintDigest,
    DeclaredPort,
    DesignConfiguration,
    DesignSnapshotIdentity,
    text_digest,
)
from app.models.rtl_bundle import (
    _IDENTIFIER,
    MAX_BUNDLE_BYTES,
    MAX_BUNDLE_FILES,
    MAX_SOURCE_BYTES,
    LogicalFile,
    _check_layout,
    _check_suffix,
    logical_path,
    text_bundle_digest,
)
from app.security.scope import ResourceScope

#: 草稿 JSON 的版本号；与 ``CanvasDoc.schema:2``、``DesignGraph`` v1 明确区分。
DRAFT_SCHEMA_VERSION = 3

_DESIGN_ID_RE = r"^[0-9a-f]{32}$"
DESIGN_KEY_RE = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"

DesignSource = Literal["user", "registry"]
DesignStatus = Literal["active", "archived"]
DesignFileRole = Literal["source", "header"]
#: 批准模板 ID；模板目录端点与创建契约共用同一个 Literal，避免两处漂移。
ApprovedTemplateId = Literal["fifo", "async_fifo", "apb", "uart", "spi", "axi_lite"]
#: 由 Literal 反推的目录顺序；新增模板只改上面的 Literal，不改目录实现。
APPROVED_TEMPLATES: tuple[str, ...] = get_args(ApprovedTemplateId)


class DesignModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class DesignMetadata(DesignModel):
    """有界产品属性；成员权限和草稿正文不在此复制。"""

    description: str = Field(default="", max_length=2000)
    category: str = Field(default="", max_length=64)
    tags: tuple[Annotated[str, Field(min_length=1, max_length=64)], ...] = Field(default=(), max_length=32)
    template_source: str | None = Field(default=None, max_length=240)

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(tag != tag.strip() for tag in value) or len({tag.casefold() for tag in value}) != len(value):
            raise ValueError("标签必须非空、无首尾空白且不区分大小写唯一")
        return value

    @property
    def checksum(self) -> str:
        return text_bundle_digest(self.model_dump(mode="json"))


class TemplateConfig(DesignModel):
    template: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    parameters: dict[str, StrictInt] = Field(default_factory=dict, max_length=8)
    clock_period_ns: StrictInt | None = Field(default=None, ge=1, le=100_000)
    enhanced: bool = False


class TemplateSuggestion(DesignModel):
    cases: tuple[Annotated[str, Field(min_length=1, max_length=400)], ...] = Field(min_length=1, max_length=12)
    testbench: str = Field(min_length=1, max_length=12000)
    assertions: str = Field(min_length=1, max_length=8000)
    original: str = Field(default="", max_length=4000)
    replacement: str = Field(default="", max_length=4000)


class TemplateSelection(DesignModel):
    config: TemplateConfig
    suggestion: TemplateSuggestion | None = None


class ReviewedTemplate(TemplateSelection):
    checksum: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class AssetDesignCreate(DesignModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_key: str = Field(pattern=DESIGN_KEY_RE, min_length=1, max_length=64)
    display_name: str = Field(default="", max_length=128)
    mode: Literal["empty", "template", "builder"] = "empty"
    builder: ReviewedTemplate | None = None
    top_module: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=64)
    template: ApprovedTemplateId | None = None
    description: str = Field(default="", max_length=2000)
    category: str = Field(default="", max_length=64)
    tags: tuple[Annotated[str, Field(min_length=1, max_length=64)], ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def _creation(self) -> AssetDesignCreate:
        if (self.mode == "builder") != (self.builder is not None):
            raise ValueError("需要与创建方式一致的已检查规格")
        if self.builder and (self.template is not None or self.top_module is not None):
            raise ValueError("顶层和模板由已检查规格确定")
        if self.mode == "empty" and (self.top_module is None or self.template is not None):
            raise ValueError("空白设计需要 top_module，不能包含模板")
        if self.mode == "template" and (self.template is None or self.top_module is not None):
            raise ValueError("模板设计只选批准模板，不能覆盖其顶层")
        self.metadata()
        return self

    def metadata(self) -> DesignMetadata:
        if self.builder:
            origin = f"builder:{self.builder.config.template}:{self.builder.checksum}"
            return DesignMetadata(description=self.description, category=self.category, tags=self.tags,
                                  template_source=origin)
        return DesignMetadata(description=self.description, category=self.category, tags=self.tags,
                              template_source=None if self.template is None else f"registry:{self.template}:legacy")


class AssetDesignPatch(DesignModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    status: DesignStatus | None = None
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, max_length=64)
    tags: tuple[Annotated[str, Field(min_length=1, max_length=64)], ...] | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _changes(self) -> AssetDesignPatch:
        fields = self.model_fields_set - {"schema_version"}
        if not fields or any(getattr(self, field) is None for field in fields):
            raise ValueError("PATCH 至少指定一个非 null 可变字段")
        if self.display_name is not None and not self.display_name.strip():
            raise ValueError("设计名称不能只有空白")
        if self.tags is not None:
            DesignMetadata(tags=self.tags)
        return self


class AssetDesignView(DesignModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: str = Field(pattern=_DESIGN_ID_RE)
    design_key: str
    display_name: str
    top_module: str
    status: DesignStatus
    metadata: DesignMetadata
    metadata_version: int = Field(ge=0)
    draft_authority: Literal["legacy", "assets"]
    head_revision_id: str | None
    head_seq: int
    created_by: str
    created_at: datetime
    updated_at: datetime

    @property
    def checksum(self) -> str:
        # ETag 覆盖共享 Design 行，旧入口修改名称、状态或 head 也会失效。
        return text_bundle_digest(self.model_dump(mode="json", by_alias=True))


class ProjectMetadata(DesignModel):
    """Project 级产品属性（``platform_project_metadata``）；成员与 RBAC 真相不在此复制。"""

    description: str = Field(default="", max_length=2000)
    status: DesignStatus = "active"

    @property
    def checksum(self) -> str:
        return text_bundle_digest(self.model_dump(mode="json"))


class ProjectMetadataPatch(DesignModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    description: str | None = Field(default=None, max_length=2000)
    status: DesignStatus | None = None

    @model_validator(mode="after")
    def _changes(self) -> ProjectMetadataPatch:
        if not (self.model_fields_set - {"schema_version"}):
            raise ValueError("PATCH 至少指定一个可变字段")
        return self


class ProjectMetadataView(DesignModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    tenant_id: str
    project_id: str
    display_name: str
    metadata: ProjectMetadata
    owner_subject: str | None
    metadata_version: int = Field(ge=0)
    design_count: int = Field(ge=0)
    workspace_count: int = Field(ge=0)
    created_at: datetime
    updated_by: str | None
    updated_at: datetime | None

    @property
    def checksum(self) -> str:
        # ETag 覆盖共享 Project 行与 metadata 版本；新建工作区/设计也会失效。
        return text_bundle_digest(self.model_dump(mode="json", by_alias=True))


class ProjectActivityItem(DesignModel):
    """Project 级活动条目：只投影 scope_level='project' 的审计行。"""

    audit_id: int = Field(ge=1)
    subject: str
    action: str
    target_type: str
    target_id: str
    outcome: str
    context: dict[str, Any]
    created_at: datetime


class ProjectActivityList(DesignModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    items: tuple[ProjectActivityItem, ...]


class DraftFile(DesignModel):
    """草稿里的一个文件：正文在 MySQL，提交时才落 MinIO 并算摘要。"""

    path: LogicalFile
    role: Literal["source", "header"] = "source"
    text: str = Field(min_length=1, max_length=MAX_SOURCE_BYTES)

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return logical_path(value)

    @model_validator(mode="after")
    def _typed_source(self) -> DraftFile:
        _check_suffix(self.path, self.role)
        if not 0 < len(self.text.encode("utf-8")) <= MAX_SOURCE_BYTES:
            raise ValueError("单个设计文件必须非空且不超过1 MiB UTF-8字节")
        return self


class DesignDraftBody(DesignModel):
    """服务端唯一的草稿权威（``platform_designs.draft_json``）。

    设计级字段（``files``/``parameters``/``declared_ports``/``constraints``/
    ``design_configuration``）会进 ``snapshot_hash``；``diagram`` 与 ``toolchain``
    只参与草稿 checksum，不进入不可变执行快照。
    """

    schema_version: Literal[3] = Field(default=DRAFT_SCHEMA_VERSION, alias="schema")
    design_id: str = Field(pattern=_DESIGN_ID_RE)
    base_revision_id: str | None = None
    top_module: str = Field(pattern=_IDENTIFIER)
    entry_file: LogicalFile
    files: tuple[DraftFile, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    include_dirs: tuple[str, ...] = Field(default=(".",), max_length=MAX_BUNDLE_FILES)
    parameters: dict[str, StrictInt] = Field(default_factory=dict)
    declared_ports: tuple[DeclaredPort, ...] | None = None
    constraints: tuple[ConstraintDigest, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    diagram: dict[str, Any] | None = None
    design_configuration: DesignConfiguration
    toolchain: dict[str, Any] | None = None

    @field_validator("entry_file")
    @classmethod
    def _entry_path(cls, value: str) -> str:
        return logical_path(value)

    @model_validator(mode="after")
    def _consistent(self) -> DesignDraftBody:
        # DraftFile 提供 path/role，与 SourceText 同形，复用同一套布局校验。
        _check_layout(self.files, self.entry_file, self.include_dirs)  # type: ignore[arg-type]
        if sum(len(item.text.encode("utf-8")) for item in self.files) > MAX_BUNDLE_BYTES:
            raise ValueError("设计草稿总内容超过8 MiB")
        for key, value in self.parameters.items():
            if not key.isidentifier():
                raise ValueError("编译参数名称非法")
            if not -(2**31) <= value < 2**31:
                raise ValueError("编译参数超过32位整数范围")
        if self.declared_ports is not None:
            if not self.declared_ports:
                raise ValueError("未声明端口请用 null，不能用空数组")
            names = [port.name for port in self.declared_ports]
            if len(set(names)) != len(names):
                raise ValueError("declared_ports 存在同名端口")
        constraint_names = [item.name for item in self.constraints]
        if len(set(constraint_names)) != len(constraint_names):
            raise ValueError("constraints 存在同名约束")
        formal = self.design_configuration.formal
        if formal is not None:
            unknown = set(formal.tasks) - set(constraint_names)
            if unknown:
                raise ValueError(f"formal.tasks 引用了不存在的约束: {sorted(unknown)}")
        return self

    @property
    def compile_order(self) -> tuple[str, ...]:
        """草稿的提交顺序即编译顺序（文档 §2.3：顺序本身是语义）。"""

        return tuple(item.path for item in self.files if item.role == "source")

    def payload(self) -> dict[str, Any]:
        """落库/算 checksum 的规范形式；``schema`` 用文档里的键名。"""

        return self.model_dump(mode="json", by_alias=True)

    def checksum(self) -> str:
        """草稿摘要：同一正文不同时刻保存得到同一值。"""

        return text_bundle_digest(self.payload())

    def to_identity(self, *, design_key: str) -> DesignSnapshotIdentity:
        """草稿 → 不可变 identity；不读 RTL、不反推端口。"""

        return DesignSnapshotIdentity.model_validate(
            {
                "schema_version": 1,
                "design_id": self.design_id,
                "design_key": design_key,
                "top_module": self.top_module,
                "entry_file": self.entry_file,
                "include_dirs": list(self.include_dirs),
                "parameters": dict(self.parameters),
                "declared_ports": (
                    None
                    if self.declared_ports is None
                    else [port.model_dump(mode="json") for port in self.declared_ports]
                ),
                "files": [
                    {
                        "path": item.path,
                        "role": item.role,
                        "size_bytes": len(item.text.encode("utf-8")),
                        "file_digest": text_digest(item.text),
                    }
                    for item in self.files
                ],
                "compile_order": list(self.compile_order),
                "constraints": [item.model_dump(mode="json") for item in self.constraints],
                "design_configuration": self.design_configuration.model_dump(mode="json"),
            }
        )

    @classmethod
    def from_manifest(
        cls,
        manifest: Mapping[str, Any],
        texts: Mapping[str, str],
        *,
        base_revision_id: str | None,
    ) -> DesignDraftBody:
        """revision manifest → 草稿（restore 的语义 B：恢复为草稿，不新建 revision）。

        ``texts`` 必须按 ``path`` 提供正文；缺一个即失败，不允许用摘要占位。

        manifest 的 ``files`` 服务端按 ``path`` 排序（文档 §2.3），而草稿的
        ``compile_order`` 来自文件顺序；这里必须按 ``compile_order`` 复原顺序，
        否则 restore 后再提交会静默改变编译顺序。
        """

        entries = {str(entry["path"]): entry for entry in manifest.get("files", [])}
        ordered: list[str] = []
        for path in manifest.get("compile_order", []):
            if str(path) not in entries:
                raise ValueError(f"compile_order 引用了不存在的文件: {path}")
            ordered.append(str(path))
        ordered.extend(path for path in entries if path not in set(ordered))
        files: list[dict[str, Any]] = []
        for path in ordered:
            entry = entries[path]
            if path not in texts:
                raise ValueError(f"缺少文件正文: {path}")
            files.append({"path": path, "role": entry.get("role", "source"), "text": texts[path]})
        return cls.model_validate(
            {
                "schema": DRAFT_SCHEMA_VERSION,
                "design_id": manifest["design_id"],
                "base_revision_id": base_revision_id,
                "top_module": manifest["top_module"],
                "entry_file": manifest["entry_file"],
                "files": files,
                "include_dirs": list(manifest.get("include_dirs", ["."])),
                "parameters": dict(manifest.get("parameters", {})),
                "declared_ports": manifest.get("declared_ports"),
                "constraints": [
                    {key: item[key] for key in ("name", "kind", "digest") if key in item}
                    for item in manifest.get("constraints", [])
                ],
                "design_configuration": manifest["design_configuration"],
            }
        )


@dataclass(frozen=True)
class DesignRecord:
    """``platform_designs`` 一行。"""

    design_id: str
    scope: ResourceScope
    design_key: str
    source: DesignSource
    status: DesignStatus
    display_name: str
    top_module: str
    head_revision_id: str | None
    head_seq: int
    draft_version: int
    draft_checksum: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    draft_updated_by: str | None = None
    draft_updated_at: datetime | None = None
    archived_at: datetime | None = None

    @property
    def next_seq(self) -> int:
        return self.head_seq + 1


@dataclass(frozen=True)
class DraftState:
    """草稿正文 + 乐观锁版本；``version`` 是下次保存必须带上的值。"""

    body: DesignDraftBody
    checksum: str
    version: int
    updated_by: str | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class DesignRevisionRecord:
    """``platform_design_revisions`` 一行（不可变；无 UPDATE 路径）。"""

    design_revision_id: str
    scope: ResourceScope
    design_id: str
    seq: int
    snapshot_hash: str
    files_digest: str
    design_config_hash: str
    manifest_ref: ArtifactRef
    entry_file: str
    top_module: str
    verification_package: str
    file_count: int
    total_bytes: int
    created_by: str
    created_at: datetime
    parent_revision_id: str | None = None
    message: str = ""
    restored_from: str | None = None
    manifest_identity_required: bool = False


@dataclass(frozen=True)
class CommitResult:
    """提交结果；``created=False`` 表示命中幂等（同内容返回既有 revision）。"""

    revision: DesignRevisionRecord
    created: bool


@dataclass(frozen=True)
class DesignFileRow:
    """派生文件索引的一行（``platform_design_files``，阶段十三 P2-A）。

    权威仍是 revision manifest 的 ``files[]``：本对象只是它的投影，
    构造时立即校验，避免把与 manifest 不一致的行写进索引。
    """

    path: str
    role: DesignFileRole
    file_digest: str
    size_bytes: int
    artifact: ArtifactRef

    def __post_init__(self) -> None:
        try:
            canonical_path = logical_path(self.path)
            canonical_digest = normalize_checksum(self.file_digest)
        except ValueError as exc:
            raise InvalidRequestError(
                "索引行路径或摘要非法", path=self.path, actual=self.file_digest
            ) from exc
        if self.role not in ("source", "header"):
            raise InvalidRequestError("索引行 role 非法", path=self.path, role=self.role)
        if self.size_bytes < 0:
            raise ArtifactIntegrityError(
                "索引行字节数不能为负", path=self.path, size_bytes=self.size_bytes
            )
        if self.artifact.checksum != canonical_digest:
            raise ArtifactIntegrityError(
                "Artifact checksum 与索引 file_digest 不一致",
                path=self.path,
                expected=canonical_digest,
                actual=self.artifact.checksum,
            )
        if self.artifact.size_bytes != self.size_bytes:
            raise ArtifactIntegrityError(
                "Artifact 大小与索引 size_bytes 不一致",
                path=self.path,
                expected=self.size_bytes,
                actual=self.artifact.size_bytes,
            )
        object.__setattr__(self, "path", canonical_path)
        object.__setattr__(self, "file_digest", canonical_digest)


__all__ = [
    "APPROVED_TEMPLATES",
    "ApprovedTemplateId",
    "DESIGN_KEY_RE",
    "DRAFT_SCHEMA_VERSION",
    "CommitResult",
    "DesignDraftBody",
    "DesignFileRole",
    "DesignFileRow",
    "DesignModel",
    "DesignRecord",
    "DesignRevisionRecord",
    "DesignSource",
    "DesignStatus",
    "DraftFile",
    "DraftState",
]
