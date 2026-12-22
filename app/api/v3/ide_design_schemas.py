"""IDE v1 设计资源传输模型；旧 v3 DTO 保持原定义。"""

from datetime import datetime
from typing import Literal

from pydantic import Field, StrictInt, StrictStr, field_validator

from app.api.v3.ide_contract import Digest, DraftPrecondition, EntityId, IdeModel
from app.design.diagram_rtl import MAX_REQUIREMENT_CHARS, MIN_REQUIREMENT_CHARS
from app.design.source_draft import SourceDraft
from app.design.structure import StructureDocument
from app.design.template_builder import BuilderOption
from app.models.rtl_bundle import MAX_BUNDLE_FILES, MAX_SOURCE_BYTES


class MigrationFailure(IdeModel):
    """批量迁移中被单个 Design 的原子失败记录；不阻塞同批其余设计。"""

    design_id: EntityId
    error: str = Field(min_length=1, max_length=500)


class BatchMigrationView(IdeModel):
    """legacy 草稿批量迁移回执；同键重放读回原批次结果（replayed 标记来源）。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    migrated: tuple[EntityId, ...]
    skipped: tuple[EntityId, ...]
    failed: tuple[MigrationFailure, ...]
    remaining: int = Field(ge=0)
    replayed: bool = False


class LegacyCanvasPreview(IdeModel):
    design_id: EntityId
    legacy: DraftPrecondition
    draft: StructureDocument


class LegacyCanvasUpgrade(IdeModel):
    legacy: DraftPrecondition
    confirmed: Literal[True]


class LegacyCanvasUpgradeView(IdeModel):
    design_id: EntityId
    draft_authority: Literal["assets"] = "assets"
    replayed: bool


class DesignTemplatePort(IdeModel):
    """批准模板的已登记端口；只来自固定规格声明，不解析 RTL。"""

    name: str = Field(min_length=1, max_length=64)
    #: 与 registry 的 PortContract 同型；窄于注册表会让合法模板变成 500。
    direction: Literal["input", "output", "inout"]
    width: int = Field(ge=1, le=4096, strict=True)


class DesignTemplateParameter(IdeModel):
    """批准模板的已登记参数；字面量类型与 registry 的 ParameterContract 一致。"""

    name: str = Field(min_length=1, max_length=64)
    value: StrictInt | StrictStr

    @field_validator("value")
    @classmethod
    def _bounded(cls, value: int | str) -> int | str:
        if isinstance(value, int) and not -(2**31) <= value < 2**31:
            raise ValueError("模板参数整数超出 32 位范围")
        if isinstance(value, str) and not 1 <= len(value) <= 64:
            raise ValueError("模板参数字符串长度必须在 1 到 64 之间")
        return value


class DesignTemplateClock(IdeModel):
    domain: str = Field(min_length=1, max_length=64)
    clock: str = Field(min_length=1, max_length=64)
    reset: str = Field(min_length=1, max_length=64)
    reset_active: int = Field(ge=0, le=1, strict=True)
    reset_timing: Literal["synchronous", "asynchronous"]


class DesignTemplateView(IdeModel):
    """批准模板目录条目：只投影注册表与固定规格，不暴露仓库路径，也不声称已验证。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    template: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    summary: str = Field(min_length=1, max_length=500)
    difficulty: Literal["beginner", "basic", "intermediate", "advanced"] | None
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    top_module: str = Field(min_length=1, max_length=64)
    ports: tuple[DesignTemplatePort, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    parameters: tuple[DesignTemplateParameter, ...] = Field(max_length=MAX_BUNDLE_FILES)
    clocks: tuple[DesignTemplateClock, ...] = Field(min_length=1, max_length=16)
    #: 设计内逻辑路径（与模板创建同一映射）；不暴露仓库布局。
    source_files: tuple[str, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    spec_checksum: Digest
    verification_package: str = Field(min_length=1, max_length=64)


class DesignTemplateListView(IdeModel):
    """模板入口的权威目录；与 ``AssetDesignCreate.template`` 同源，不接受客户端自造模板。"""

    schema_version: Literal[1] = Field(default=1, alias="schema")
    items: tuple[DesignTemplateView, ...] = Field(min_length=1, max_length=64)
    builder: tuple[BuilderOption, ...] = ()


class SourceDraftView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    source_version: int
    checksum: Digest
    updated_by: str
    updated_at: datetime
    draft: SourceDraft
    divergent_files: tuple[str, ...]


class StructureDraftView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    structure_version: int
    checksum: Digest
    semantic_checksum: Digest
    updated_by: str
    updated_at: datetime
    draft: StructureDocument


class SourceFileWrite(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    text: str = Field(min_length=1, max_length=MAX_SOURCE_BYTES)
    role: Literal["source", "header"] = "source"


class SourceFileRename(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    target: str = Field(min_length=1, max_length=240)


class SourceFileView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    path: str
    role: Literal["source", "header"]
    text: str
    checksum: Digest
    size_bytes: int
    source_version: int | None
    source_checksum: Digest | None
    revision_id: EntityId | None


class IdeRevisionView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    revision_id: EntityId
    seq: int
    identity_schema: Literal[1, 2]
    snapshot_hash: Digest
    parent_revision_id: EntityId | None
    message: str
    created_by: str
    created_at: datetime
    source: SourceDraft
    structure: StructureDocument


class IdeRevisionSummaryView(IdeModel):
    """Revision 历史条目：只投影账本行，不读 manifest，也不返回文件字节。

    ``identity_schema`` 与结构是否 ``legacy_absent`` 只能由 ``GET .../revisions/{id}`` 判定，
    列表不为此逐条读对象存储；``manifest_identity_required`` 是账本行的原样投影。
    """

    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    revision_id: EntityId
    seq: int
    snapshot_hash: Digest
    parent_revision_id: EntityId | None
    restored_from: EntityId | None
    message: str
    created_by: str
    created_at: datetime
    top_module: str
    entry_file: str
    verification_package: str
    file_count: int
    total_bytes: int
    manifest_identity_required: bool


class IdeCommitView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    created: bool
    revision: IdeRevisionView


class IdeRestoreRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    source: DraftPrecondition
    structure: DraftPrecondition
    confirmation: bool = Field(default=False, strict=True)
    accept_legacy_absent: bool = Field(default=False, strict=True)


class IdeDraftPairView(IdeModel):
    source: SourceDraftView
    structure: StructureDraftView
    source_etag: str
    structure_etag: str


class IdeRestorePreviewView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    revision_id: EntityId
    current: IdeDraftPairView
    target_source: SourceDraft
    target_structure: StructureDocument
    requires_legacy_absent_confirmation: bool


class IdeRestoreView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    restored_from: EntityId
    drafts: IdeDraftPairView


class ImportFileEntry(IdeModel):
    path: str = Field(min_length=1, max_length=240)
    role: Literal["source", "header"]
    size_bytes: int = Field(ge=1, le=MAX_SOURCE_BYTES, strict=True)
    checksum: Digest


class ImportPreviewView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    import_id: EntityId
    zip_checksum: Digest
    zip_size: int = Field(ge=1, strict=True)
    files: tuple[ImportFileEntry, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    entry_suggestion: str | None
    total_bytes: int = Field(ge=1, strict=True)
    # conflicts/warnings 按当前草稿动态计算，不入库、不参与预检摘要。
    conflicts: tuple[str, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    warnings: tuple[str, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)


class ImportApplyRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    # 客户端声明期望的源码草稿前置条件；If-Match 绑定该声明，真实 DB CAS 在领域服务内先回放后校验。
    source: DraftPrecondition
    entry_file: str | None = Field(default=None, min_length=1, max_length=240)
    overwrite: bool = Field(default=False, strict=True)


class ImportApplyView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    import_id: EntityId
    applied: tuple[str, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    source_version: int = Field(ge=1, strict=True)
    source_checksum: Digest


class StructureValidateView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    # 固定输入版本：客户端可直接用两个 precondition 发起生成与应用。
    source: DraftPrecondition
    structure: DraftPrecondition
    structure_semantic_checksum: Digest
    ok: bool = Field(strict=True)
    diagnostics: tuple[str, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)


class GenerationFileView(IdeModel):
    path: str = Field(min_length=1, max_length=240)
    role: Literal["source"]
    size_bytes: int = Field(ge=1, le=MAX_SOURCE_BYTES, strict=True)
    checksum: Digest
    text: str = Field(min_length=1, max_length=MAX_SOURCE_BYTES)


class GenerationPreviewRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    requirement: str = Field(min_length=MIN_REQUIREMENT_CHARS, max_length=MAX_REQUIREMENT_CHARS)


class GenerationPreviewView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    generation_id: EntityId
    generator_version: str = Field(min_length=1, max_length=128)
    source: DraftPrecondition
    structure: DraftPrecondition
    structure_semantic_checksum: Digest
    files: tuple[GenerationFileView, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    entry_suggestion: str | None
    checks: tuple[str, ...] = Field(default=(), max_length=200)
    # 生成器警告最多每顶层端口一条；冲突提示动态拼接，上限与文件数解耦。
    warnings: tuple[str, ...] = Field(default=(), max_length=200)
    # conflicts 按当前草稿动态计算，不入库、不参与预览摘要。
    conflicts: tuple[str, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    provenance: str = Field(min_length=1, max_length=191)
    model: str | None
    spec_source: Literal["registry", "requirement"]
    attempts: int = Field(ge=1, strict=True)


class GenerationApplyRequest(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    # 客户端声明期望的双草稿前置条件；If-Match 绑定该声明，真实 DB CAS 在领域服务内先回放后校验。
    generation_id: EntityId
    source: DraftPrecondition
    structure: DraftPrecondition
    entry_file: str | None = Field(default=None, min_length=1, max_length=240)
    overwrite: bool = Field(default=False, strict=True)


class GenerationApplyView(IdeModel):
    schema_version: Literal[1] = Field(default=1, alias="schema")
    design_id: EntityId
    generation_id: EntityId
    applied: tuple[str, ...] = Field(min_length=1, max_length=MAX_BUNDLE_FILES)
    replaced: tuple[str, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    divergent: tuple[str, ...] = Field(default=(), max_length=MAX_BUNDLE_FILES)
    source_version: int = Field(ge=1, strict=True)
    source_checksum: Digest
