"""独立双草稿服务；Controller 只需授权、解析条件与调用本服务。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from uuid import uuid4

from app.design.asset_store import AssetDraftState, DesignListPage, DesignListQuery, DraftAssetStore
from app.design.draft_assets import DraftArtifacts, DraftDocument, DraftKind
from app.design.models import (
    APPROVED_TEMPLATES,
    AssetDesignCreate,
    AssetDesignPatch,
    AssetDesignView,
    DraftState,
)
from app.design.service import design_namespace
from app.design.source_draft import SourceDraft
from app.design.store import DesignStore
from app.design.structure import StructureDocument
from app.errors import (
    ArtifactIntegrityError,
    ChipDesignError,
    ConflictError,
    InvalidRequestError,
    PreconditionFailedError,
    ResourceNotFoundError,
)
from app.models.design_snapshot import DesignConfiguration, text_digest
from app.models.enums import ArtifactKind
from app.models.workflow_contracts import read_repository_file
from app.persistence.ide_operations import IdeOperation
from app.persistence.platform_db import PlatformDatabase
from app.runtime.workspace import repository_root
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.verification.registry import DesignProfile, design_display_metadata, get_design_profile


def template_logical_path(relative: str) -> str:
    """仓库内模板源码路径 → 设计内逻辑路径；目录与创建共用，避免两处漂移。"""

    return "/".join(relative.split("/")[2:])


@dataclass(frozen=True)
class ApprovedTemplate:
    """批准模板目录条目：registry 展示字段 + 固定 spec 投影；不解析 RTL，不暴露仓库布局。"""

    template: str
    display_name: str
    summary: str
    difficulty: str | None
    profile: DesignProfile

    @property
    def logical_sources(self) -> tuple[str, ...]:
        """模板复制进设计后的逻辑路径，顺序即编译顺序。"""

        return tuple(template_logical_path(item)
                     for item in (self.profile.golden_sources or (self.profile.golden_rtl,)))


def approved_templates() -> tuple[ApprovedTemplate, ...]:
    """批准模板目录：与 ``AssetDesignCreate.template`` 同源，逐个读取固定 spec。"""

    root = repository_root()
    entries: list[ApprovedTemplate] = []
    for name in APPROVED_TEMPLATES:
        profile = get_design_profile(name, root=root)
        display = design_display_metadata(name)
        entries.append(ApprovedTemplate(
            template=name, display_name=str(display["display_name"]), summary=str(display["summary"]),
            difficulty=display["difficulty"], profile=profile,
        ))
    return tuple(entries)


class DraftAssetService:
    def __init__(self, database: PlatformDatabase, artifacts: ArtifactStore) -> None:
        self.store = DraftAssetStore(database)
        self.documents = DraftArtifacts(artifacts)
        self.legacy = DesignStore(database)

    def _design(self, scope: ResourceScope, design_id: str, *, write: bool = False) -> None:
        design = self.legacy.get(scope=scope, design_id=design_id)
        if design is None:
            raise ResourceNotFoundError("设计不存在")
        if write and design.status != "active":
            raise ConflictError("归档设计不能修改")

    @staticmethod
    def _actor(actor: str) -> None:
        if not actor.strip() or len(actor) > 191:
            raise InvalidRequestError("草稿操作必须有有效 actor")

    def create(self, *, scope: ResourceScope, request: AssetDesignCreate, actor: str, now: datetime,
               idempotency_key: str) -> tuple[AssetDesignView, bool]:
        """空白或批准模板新建：同事务登记 Design、metadata、双草稿 head 与审计。"""
        self._actor(actor)
        if not scope.executable:
            raise InvalidRequestError("设计只属于工作区级作用域")
        # 幂等键先绑定：缺键或非法键在上传任何对象之前就被拒绝。
        operation = IdeOperation.bind(
            scope_key=scope.scope_key, actor=actor, operation="create_design",
            resource=f"designs/{request.design_key}", key=idempotency_key,
            request=request.model_dump(
                mode="json", by_alias=True, exclude={"builder"} if not request.builder else set(),
            ),
        )
        design_id = uuid4().hex
        if request.builder:
            from app.design.template_builder import materialize

            draft = materialize(design_id, request.builder, self.documents.artifacts)
            top_module = draft.top_module
        elif request.mode == "template":
            profile = get_design_profile(request.template, root=repository_root())
            top_module = profile.top
            draft = self._template_draft(design_id, profile)
        else:
            top_module = request.top_module
            draft = SourceDraft(design_id=design_id, top_module=top_module,
                                design_configuration=DesignConfiguration(verification_package="legacy"))
        prepared_source = self.documents.prepare(draft)
        prepared_structure = self.documents.prepare(StructureDocument(design_id=design_id))
        return self.store.create_design(
            scope=scope, request=request, design_id=design_id, source=prepared_source,
            structure=prepared_structure, top_module=top_module, operation=operation, actor=actor, now=now,
        )

    def _template_draft(self, design_id: str, profile) -> SourceDraft:
        """按批准 registry 复制 Golden 源码字节；不改测试、不声称已生成或已验证。"""
        root = repository_root()
        sources = profile.golden_sources or (profile.golden_rtl,)
        mapped: dict[str, str] = {}
        files: list[dict[str, object]] = []
        for relative in sources:
            path = template_logical_path(relative)
            data = read_repository_file(root, relative)
            text = data.decode("utf-8")
            ref = self.documents.artifacts.put_bytes(
                run_id=design_namespace(design_id), name=f"source_{text_digest(text)[7:]}",
                data=data, kind=ArtifactKind.RTL, filename=PurePosixPath(path).name,
            )
            if ref.checksum != text_digest(text):
                raise ArtifactIntegrityError("模板源码上传摘要与原始字节不符")
            mapped[relative] = path
            files.append({"path": path, "role": "source", "artifact": ref.model_dump(mode="json"),
                          "size_bytes": ref.size_bytes, "file_digest": ref.checksum})
        if profile.golden_rtl not in mapped:
            raise ArtifactIntegrityError("批准模板缺少入口文件")
        from app.design.source_draft import SourceFile

        return SourceDraft(
            design_id=design_id, top_module=profile.top, entry_file=mapped[profile.golden_rtl],
            files=tuple(SourceFile.model_validate(item) for item in files),
            compile_order=tuple(mapped[item] for item in sources),
            parameters=dict(profile.parameter_values),
            design_configuration=DesignConfiguration(verification_package="legacy"),
        )

    def view(self, *, scope: ResourceScope, design_id: str) -> AssetDesignView:
        self._design(scope, design_id)
        return self.store.design_view(scope=scope, design_id=design_id)

    def list_designs(self, *, scope: ResourceScope, query: DesignListQuery) -> DesignListPage:
        """工作区级设计列表；过滤与排序白名单由存储层独立复验，不信任调用方。"""

        if not scope.executable:
            raise InvalidRequestError("设计只属于工作区级作用域")
        return self.store.list_designs(scope=scope, query=query)

    def patch(self, *, scope: ResourceScope, design_id: str, patch: AssetDesignPatch,
              expected_version: int, expected_checksum: str, actor: str, now: datetime) -> AssetDesignView:
        self._actor(actor)
        return self.store.patch_design(scope=scope, design_id=design_id, patch=patch,
                                       expected_version=expected_version, expected_checksum=expected_checksum,
                                       actor=actor, now=now)

    def _legacy_canvas(self, scope: ResourceScope, design_id: str) -> DraftState:
        try:
            legacy = self.legacy.draft(scope=scope, design_id=design_id)
        except ValueError:
            raise ArtifactIntegrityError("旧草稿损坏，未修改设计") from None
        if legacy is None or legacy.body.diagram is None:
            raise ConflictError("没有已保存的旧结构图，请先从原草稿或备份恢复")
        if legacy.body.design_id != design_id or legacy.body.checksum() != legacy.checksum:
            raise ArtifactIntegrityError("旧草稿身份或摘要不一致，未修改设计")
        return legacy

    @staticmethod
    def _legacy_structure(legacy: DraftState) -> StructureDocument:
        try:
            return StructureDocument.from_canvas(design_id=legacy.body.design_id, document=legacy.body.diagram)
        except ValueError:
            raise InvalidRequestError("旧结构图无法无损读取，未修改设计") from None

    def preview_legacy_canvas(self, *, scope: ResourceScope, design_id: str) -> tuple[DraftState, StructureDocument]:
        if self.view(scope=scope, design_id=design_id).draft_authority != "legacy":
            raise ConflictError("设计已经使用独立草稿，请刷新画布")
        legacy = self._legacy_canvas(scope, design_id)
        return legacy, self._legacy_structure(legacy)

    def upgrade_legacy_canvas(self, *, scope: ResourceScope, design_id: str, actor: str, now: datetime,
                              expected_version: int, expected_checksum: str) -> bool:
        """同一旧快照重复确认无副作用；不同快照不能重放。"""
        self._actor(actor)
        self._design(scope, design_id, write=True)
        def matching_legacy() -> DraftState:
            legacy = self._legacy_canvas(scope, design_id)
            if (legacy.version, legacy.checksum) != (expected_version, expected_checksum):
                raise PreconditionFailedError("旧草稿已变化，请重新预览")
            return legacy

        if self.view(scope=scope, design_id=design_id).draft_authority == "assets":
            matching_legacy()
            return True
        self._legacy_structure(matching_legacy())
        try:
            self.adopt_legacy(scope=scope, design_id=design_id, actor=actor, now=now,
                              expected_version=expected_version, expected_checksum=expected_checksum)
        except ConflictError:
            if self.view(scope=scope, design_id=design_id).draft_authority == "assets":
                matching_legacy()
                return True
            raise
        return False

    def adopt_legacy(self, *, scope: ResourceScope, design_id: str, actor: str, now: datetime,
                     expected_version: int, expected_checksum: str) -> tuple[AssetDraftState, AssetDraftState]:
        """切换 authority；已填写的 metadata 字段原样保留并推进版本。"""
        self._actor(actor)
        self._design(scope, design_id, write=True)
        legacy = self.legacy.draft(scope=scope, design_id=design_id)
        if legacy is None:
            raise ConflictError("没有可迁移的旧草稿")
        if (legacy.version, legacy.checksum) != (expected_version, expected_checksum):
            raise PreconditionFailedError("旧草稿条件不匹配")
        source, structure = self.documents.convert_legacy(legacy.body)
        old = legacy.body.to_identity(design_key="migration")
        if source.source_identity(design_key="migration").snapshot_hash != old.snapshot_hash:
            raise ArtifactIntegrityError("迁移改变了源码字节、编译顺序或设计配置")
        prepared_source = self.documents.prepare(source)
        prepared_structure = self.documents.prepare(structure)
        return self.store.adopt_legacy(
            scope=scope, design_id=design_id, legacy=legacy, source=prepared_source, structure=prepared_structure,
            actor=actor, now=now,
        )

    def migrate_legacy_batch(self, *, scope: ResourceScope, actor: str, now: datetime,
                             limit: int = 100) -> dict[str, object]:
        """按 (updated_at, design_id) 迁移一批 legacy 草稿；逐 Design 原子切换，失败逐条记录不阻塞其余。

        归档与已切换 authority 的设计不选中；重复调用直到 remaining 稳定，再人工处理 failed 项。
        """
        self._actor(actor)
        if not 1 <= int(limit) <= 500:
            raise InvalidRequestError("批次大小必须在 1 到 500 之间")
        pending = (
            "SELECT d.design_id,d.draft_version,d.draft_checksum FROM platform_designs d "
            "LEFT JOIN platform_design_draft_heads h ON h.scope_key=d.scope_key AND h.design_id=d.design_id "
            "WHERE d.scope_key=%s AND d.status='active' AND d.draft_checksum IS NOT NULL "
            "AND h.design_id IS NULL ORDER BY d.updated_at,d.design_id"
        )
        migrated: list[str] = []
        skipped: list[str] = []
        failed: list[dict[str, str]] = []
        with self.store.database.connection() as conn:
            rows = self.store.database.fetch_all(conn, pending + " LIMIT %s", (scope.scope_key, int(limit)))
        for row in rows:
            design_id = str(row["design_id"])
            try:
                self.adopt_legacy(scope=scope, design_id=design_id, actor=actor, now=now,
                                  expected_version=int(row["draft_version"]),
                                  expected_checksum=str(row["draft_checksum"]))
                migrated.append(design_id)
            except ConflictError:
                # 并发迁移已完成，或没有可迁移的旧草稿正文；留给后续批次或人工处理。
                skipped.append(design_id)
            except ChipDesignError as exc:
                failed.append({"design_id": design_id, "error": f"{type(exc).__name__}: {exc}"})
        with self.store.database.connection() as conn:
            remaining = len(self.store.database.fetch_all(conn, pending, (scope.scope_key,)))
        return {"schema": 1, "migrated": migrated, "skipped": skipped, "failed": failed, "remaining": remaining}

    def read(self, *, scope: ResourceScope, design_id: str, kind: DraftKind,
             version: int | None = None) -> tuple[AssetDraftState, DraftDocument]:
        self._design(scope, design_id)
        state = self.store.get(scope=scope, design_id=design_id, kind=kind, version=version)
        return state, self.documents.load(state.prepared)

    def save(self, *, scope: ResourceScope, document: DraftDocument, expected_version: int,
             expected_checksum: str, actor: str, now: datetime) -> AssetDraftState:
        self._actor(actor)
        self._design(scope, document.design_id, write=True)
        kind: DraftKind = "source" if isinstance(document, SourceDraft) else "structure"
        # 先确认 authority 已迁移；不为普通旧设计的错误请求上传新对象。
        self.store.get(scope=scope, design_id=document.design_id, kind=kind)
        prepared = self.documents.prepare(document)
        return self.store.put(scope=scope, design_id=document.design_id, prepared=prepared,
                              expected_version=expected_version, expected_checksum=expected_checksum,
                              actor=actor, now=now)
