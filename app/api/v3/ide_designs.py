"""版本化源码/结构、文件、Revision 产品 API；业务和对象 IO 留在领域服务。"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.agent.llm import StructuredLLM
from app.api.v3.config import IDE_CURSOR_KEY_ENV
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, require_csrf
from app.api.v3.designs import WORKSPACE_DESIGNS, _authorize, _workspace_scope
from app.api.v3.ide_contract import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    CursorBinding,
    CursorCodec,
    CursorPosition,
    DraftPrecondition,
    EntityId,
    Page,
    RevisionCommitRequest,
    ide_response_headers,
    require_if_match,
    resource_etag,
)
from app.api.v3.ide_design_schemas import (
    BatchMigrationView,
    DesignTemplateClock,
    DesignTemplateListView,
    DesignTemplateParameter,
    DesignTemplatePort,
    DesignTemplateView,
    GenerationApplyRequest,
    GenerationApplyView,
    GenerationFileView,
    GenerationPreviewRequest,
    GenerationPreviewView,
    IdeCommitView,
    IdeDraftPairView,
    IdeRestorePreviewView,
    IdeRestoreRequest,
    IdeRestoreView,
    IdeRevisionSummaryView,
    IdeRevisionView,
    ImportApplyRequest,
    ImportApplyView,
    ImportFileEntry,
    ImportPreviewView,
    LegacyCanvasPreview,
    LegacyCanvasUpgrade,
    LegacyCanvasUpgradeView,
    SourceDraftView,
    SourceFileRename,
    SourceFileView,
    SourceFileWrite,
    StructureDraftView,
    StructureValidateView,
)
from app.api.v3.ide_routing import IdeJSONResponse, install_ide_routes
from app.design.asset_diff import AssetDiffService, AssetRevisionDiff
from app.design.asset_files import AssetFileService, file_path
from app.design.asset_generation import AssetGenerationService, GenerationSession
from app.design.asset_import import MAX_IMPORT_ARCHIVE_BYTES, AssetImportService, ImportSession
from app.design.asset_revision_service import AssetRevisionService
from app.design.asset_rtl_index import AssetRtlIndexService, RtlIndexView
from app.design.asset_service import ApprovedTemplate, approved_templates
from app.design.asset_store import AssetDraftState, DesignListQuery
from app.design.draft_assets import DraftKind
from app.design.models import (
    AssetDesignCreate,
    AssetDesignPatch,
    AssetDesignView,
    DesignRevisionRecord,
    TemplateSelection,
)
from app.design.region_advice import RegionAdvice, RegionAdviceService, RegionConfirmation, RegionQuestion
from app.design.revision_assets import AssetCommitRequest, DraftPreconditions
from app.design.source_draft import SourceDraft
from app.design.store import REVISION_LIST_LIMIT
from app.design.structure import StructureDocument
from app.design.template_advice import AdviceRequest, BuilderAdvice, advise
from app.design.template_builder import TemplatePreview, builder_options, preview
from app.errors import ConfigurationError, ConflictError, InvalidRequestError
from app.models.rtl_bundle import SourceText, text_bundle_digest
from app.persistence.ide_operations import IdeOperation
from app.security.authorization import Action
from app.security.scope import ResourceScope

_BASE = WORKSPACE_DESIGNS + "/{design_id}"
#: 模板目录走 workspace 级独立路径：不与旧 ``/designs/{design_id}`` 争匹配顺序。
WORKSPACE_DESIGN_TEMPLATES = "/api/v3/workspaces/{tenant}/{project}/{workspace}/design-templates"

#: 列表排序白名单：只有能稳定 keyset 的列可排序（时间与 ID，或版本序号与 ID）。
_DESIGN_SORTS = Literal["created_at:desc", "created_at:asc", "head_seq:desc", "head_seq:asc"]
_DESIGN_STATUSES = Literal["active", "archived", "all"]


def template_view(entry: ApprovedTemplate) -> DesignTemplateView:
    """注册表条目 → 目录 DTO；只投影固定规格，不解析 RTL，也不声称已验证。"""

    profile = entry.profile
    return DesignTemplateView(
        template=entry.template, display_name=entry.display_name, summary=entry.summary,
        difficulty=entry.difficulty, level=profile.level, top_module=profile.top,
        ports=tuple(DesignTemplatePort(name=port.name, direction=port.direction, width=port.width)
                    for port in profile.ports),
        parameters=tuple(DesignTemplateParameter(name=item.name, value=item.value)
                         for item in profile.parameters),
        clocks=tuple(DesignTemplateClock(domain=domain.name, clock=domain.clock, reset=domain.reset,
                                         reset_active=domain.reset_active,
                                         reset_timing=domain.reset_timing)
                     for domain in profile.clocks),
        source_files=entry.logical_sources,
        spec_checksum=profile.spec_checksum,
        verification_package=profile.verification_package,
    )


def design_etag(scope: ResourceScope, view: AssetDesignView) -> str:
    # ETag 覆盖共享 Design 行与 metadata 版本；旧入口改名称、状态或 head 也会失效。
    return resource_etag(resource=f"{scope.scope_key}/designs/{view.design_id}", precondition=DraftPrecondition(
        version=view.metadata_version, checksum=view.checksum,
    ))


def draft_etag(scope: ResourceScope, state: AssetDraftState, *, path: str | None = None) -> str:
    resource = f"{scope.scope_key}/designs/{state.prepared.design_id}/{state.prepared.kind}"
    if path is not None:
        resource += "/files/" + file_path(path)
    return resource_etag(resource=resource, precondition=DraftPrecondition(
        version=state.version, checksum=state.prepared.checksum,
    ))


def restore_etag(scope: ResourceScope, design_id: str, revision_id: str, expected: DraftPreconditions) -> str:
    return resource_etag(
        resource=f"{scope.scope_key}/designs/{design_id}/restore/{revision_id}",
        precondition=DraftPrecondition(version=0, checksum=text_bundle_digest(expected.model_dump(mode="json"))),
    )


def import_etag(scope: ResourceScope, design_id: str, import_id: str, checksum: str) -> str:
    return resource_etag(
        resource=f"{scope.scope_key}/designs/{design_id}/imports/{import_id}",
        precondition=DraftPrecondition(version=0, checksum=checksum),
    )


def apply_etag(scope: ResourceScope, design_id: str, expected: DraftPrecondition) -> str:
    # 与 restore 同构：If-Match 复用源码草稿 ETag（资源键 .../designs/{id}/source），但绑定请求声明的期望版本；
    # 真实 DB CAS 与幂等回放都在领域服务内完成，故草稿推进后的重试仍能读回原回执。
    return resource_etag(resource=f"{scope.scope_key}/designs/{design_id}/source", precondition=expected)


def generation_etag(scope: ResourceScope, design_id: str, generation_id: str, checksum: str) -> str:
    return resource_etag(
        resource=f"{scope.scope_key}/designs/{design_id}/generations/{generation_id}",
        precondition=DraftPrecondition(version=0, checksum=checksum),
    )


async def _bounded_body(request: Request, *, limit: int) -> bytes:
    """流式读取原始正文；超过限额立即拒绝，不缓存完整请求。"""
    length = request.headers.get("content-length")
    if length is not None and (not length.isdigit() or int(length) > limit):
        raise InvalidRequestError("请求正文超过大小上限")
    chunks: list[bytes] = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > limit:
            raise InvalidRequestError("请求正文超过大小上限")
        chunks.append(chunk)
    if received == 0:
        raise InvalidRequestError("需要非空请求正文")
    return b"".join(chunks)


def set_ide_headers(response: Response, *, etag: str | None = None) -> None:
    headers = ide_response_headers(etag=etag)
    # Content-Type 由最终 IdeJSONResponse 生成，不能在 FastAPI 的临时响应里重复追加。
    headers.pop("Content-Type")
    response.headers.update(headers)


def _path_context(tenant: str, project: str, workspace: str) -> tuple[str, str, str]:
    return tenant, project, workspace


def register_ide_design_routes(app: FastAPI, *, revisions: AssetRevisionService,
                               generation_llm: StructuredLLM | None = None,
                               rtl_index_image: str | None = None,
                               cursor_key: bytes | None = None) -> None:
    router = APIRouter(tags=["IDE Design"], dependencies=[Depends(_path_context)],
                       default_response_class=IdeJSONResponse)
    drafts = revisions.drafts
    files = AssetFileService(revisions)
    imports = AssetImportService(drafts)
    generations = AssetGenerationService(drafts, llm=generation_llm)
    rtl_index = AssetRtlIndexService(revisions, rtl_index_image)

    def cursor_codec() -> CursorCodec:
        # 未配置密钥时 fail-closed：不退化为无签名游标，也不改用其他密钥。
        if cursor_key is None:
            raise ConfigurationError("设计列表分页需要配置游标签名密钥", env=IDE_CURSOR_KEY_ENV)
        return CursorCodec(cursor_key)

    def access(request: Request, identity: Identity, context: EnterpriseContext, action: Action) -> ResourceScope:
        params = request.path_params
        scope = _workspace_scope(context, params["tenant"], params["project"], params["workspace"])
        _authorize(identity, context, scope, action, "design", params["design_id"], request)
        return scope

    def draft_view(scope: ResourceScope, state: AssetDraftState, response: Response):
        document = drafts.documents.load(state.prepared)
        set_ide_headers(response, etag=draft_etag(scope, state))
        common = dict(design_id=state.prepared.design_id, checksum=state.prepared.checksum,
                      updated_by=state.updated_by, updated_at=state.updated_at, draft=document)
        if state.prepared.kind == "source":
            return SourceDraftView(**common, source_version=state.version, divergent_files=document.divergent_files)
        return StructureDraftView(**common, structure_version=state.version,
                                  semantic_checksum=state.prepared.semantic_checksum)

    def current(request: Request, scope: ResourceScope, design_id: str, kind: DraftKind,
                *, path: str | None = None) -> AssetDraftState:
        drafts._design(scope, design_id, write=True)
        state = drafts.store.get(scope=scope, design_id=design_id, kind=kind)
        # 新建文件可使用已读取的整个 Source Draft ETag，避免不存在的文件无法取得前置条件。
        expected_etag = draft_etag(scope, state, path=path)
        if path is not None and request.headers.get("if-match") == draft_etag(scope, state):
            expected_etag = draft_etag(scope, state)
        require_if_match(request.headers.get("if-match"), current_etag=expected_etag)
        return state

    @router.get(WORKSPACE_DESIGNS, response_model=Page[AssetDesignView])
    def list_designs(tenant: str, project: str, workspace: str, request: Request, response: Response,
                     q: Annotated[str | None, Query(max_length=128)] = None,
                     status: Annotated[_DESIGN_STATUSES, Query()] = "active",
                     category: Annotated[str | None, Query(max_length=64)] = None,
                     tag: Annotated[str | None, Query(max_length=64)] = None,
                     sort: Annotated[_DESIGN_SORTS, Query()] = "created_at:desc",
                     limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
                     cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
                     identity: Identity = Depends(get_identity),
                     context: EnterpriseContext = Depends(get_context)):
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.VIEW_DESIGN, "design", scope.scope_key, request)
        codec = cursor_codec()
        # 游标绑定 scope、主体、过滤与排序；换任一条件都必须重新查询，不能续翻。
        binding = CursorBinding(
            scope_key=scope.scope_key, subject=identity.principal.subject,
            resource=f"{scope.scope_key}/designs",
            filters={"q": q, "status": status, "category": category, "tag": tag}, sort=sort,
        )
        position = codec.decode(cursor, binding=binding) if cursor is not None else None
        by_version = sort.startswith("head_seq")
        if position is not None and (position.version is not None) != by_version:
            raise InvalidRequestError("分页游标与排序不匹配，请重新查询")
        page = drafts.list_designs(scope=scope, query=DesignListQuery(
            query=q, status=status, category=category, tag=tag, sort=sort, limit=limit,
            after_id=position.id if position is not None else None,
            after_created_at=position.created_at if position is not None else None,
            after_version=position.version if position is not None else None,
        ))
        next_cursor = None
        if page.next_id is not None:
            next_cursor = codec.encode(CursorPosition(
                id=page.next_id, created_at=None if by_version else page.next_created_at,
                version=page.next_version if by_version else None,
            ), binding=binding)
        set_ide_headers(response)
        return Page[AssetDesignView](items=page.items, next_cursor=next_cursor,
                                     has_more=next_cursor is not None, count=page.total)

    @router.get(WORKSPACE_DESIGN_TEMPLATES, response_model=DesignTemplateListView)
    def list_design_templates(tenant: str, project: str, workspace: str, request: Request, response: Response,
                              identity: Identity = Depends(get_identity),
                              context: EnterpriseContext = Depends(get_context)):
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.VIEW_DESIGN, "design", scope.scope_key, request)
        set_ide_headers(response)
        return DesignTemplateListView(items=tuple(template_view(entry) for entry in approved_templates()),
                                      builder=tuple(builder_options()))

    @router.post(WORKSPACE_DESIGN_TEMPLATES + "/preview", response_model=TemplatePreview)
    def preview_template(tenant: str, project: str, workspace: str, payload: TemplateSelection,
                         request: Request, response: Response, identity: Identity = Depends(require_csrf),
                         context: EnterpriseContext = Depends(get_context)) -> TemplatePreview:
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.EDIT_DESIGN, "design", scope.scope_key, request)
        set_ide_headers(response)
        return preview(payload)

    @router.post(WORKSPACE_DESIGN_TEMPLATES + "/template-advice", response_model=BuilderAdvice)
    def template_advice(tenant: str, project: str, workspace: str, payload: AdviceRequest,
                        request: Request, response: Response, identity: Identity = Depends(require_csrf),
                        context: EnterpriseContext = Depends(get_context)) -> BuilderAdvice:
        from app.api.v3.model_connections import web_selection

        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.EDIT_DESIGN, "design", scope.scope_key, request)
        action = Action.REFINE_RTL if payload.task == "variant" else Action.EDIT_DESIGN
        set_ide_headers(response)
        return advise(payload, lambda: web_selection(request, context, identity, scope, action))

    @router.post(WORKSPACE_DESIGNS, response_model=AssetDesignView, status_code=201,
                 responses={200: {"model": AssetDesignView}})
    def create_design(tenant: str, project: str, workspace: str, payload: AssetDesignCreate,
                      request: Request, response: Response,
                      key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                      identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.EDIT_DESIGN, "design", scope.scope_key, request)
        view, created = drafts.create(scope=scope, request=payload, actor=identity.principal.subject,
                                      now=datetime.now(UTC), idempotency_key=key or "")
        response.status_code = 201 if created else 200
        set_ide_headers(response, etag=design_etag(scope, view))
        return view

    @router.get(_BASE, response_model=AssetDesignView)
    def get_design(design_id: EntityId, request: Request, response: Response,
                   identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        view = drafts.view(scope=scope, design_id=design_id)
        set_ide_headers(response, etag=design_etag(scope, view))
        return view

    @router.patch(_BASE, response_model=AssetDesignView)
    def patch_design(design_id: EntityId, request: Request, response: Response, payload: AssetDesignPatch,
                     identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        current = drafts.view(scope=scope, design_id=design_id)
        require_if_match(request.headers.get("if-match"), current_etag=design_etag(scope, current))
        saved = drafts.patch(scope=scope, design_id=design_id, patch=payload,
                             expected_version=current.metadata_version, expected_checksum=current.checksum,
                             actor=identity.principal.subject, now=datetime.now(UTC))
        set_ide_headers(response, etag=design_etag(scope, saved))
        return saved

    def revision_view(scope: ResourceScope, design_id: str, revision_id: str) -> IdeRevisionView:
        snapshot = revisions.read(scope=scope, design_id=design_id, revision_id=revision_id)
        source, structure = revisions.documents(snapshot)
        record = snapshot.revision
        return IdeRevisionView(design_id=design_id, revision_id=revision_id, seq=record.seq,
                               identity_schema=snapshot.manifest["schema_version"], snapshot_hash=record.snapshot_hash,
                               parent_revision_id=record.parent_revision_id, message=record.message,
                               created_by=record.created_by, created_at=record.created_at,
                               source=source, structure=structure)

    @router.get(_BASE + "/draft", response_model=SourceDraftView)
    def get_source(design_id: EntityId, request: Request, response: Response,
                   version: int | None = Query(default=None, ge=0),
                   identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        drafts._design(scope, design_id)
        state = drafts.store.get(scope=scope, design_id=design_id, kind="source", version=version)
        return draft_view(scope, state, response)

    @router.put(_BASE + "/draft", response_model=SourceDraftView)
    def put_source(design_id: EntityId, request: Request, response: Response, payload: SourceDraft,
                   identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        if payload.design_id != design_id:
            raise InvalidRequestError("草稿 Design 与 URL 不一致")
        state = current(request, scope, design_id, "source")
        saved = drafts.save(scope=scope, document=payload, expected_version=state.version,
                            expected_checksum=state.prepared.checksum, actor=identity.principal.subject,
                            now=datetime.now(UTC))
        return draft_view(scope, saved, response)

    @router.get(_BASE + "/structure/legacy-upgrade", response_model=LegacyCanvasPreview)
    def preview_legacy_canvas(design_id: EntityId, request: Request, response: Response,
                              identity: Identity = Depends(get_identity),
                              context: EnterpriseContext = Depends(get_context)) -> LegacyCanvasPreview:
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        legacy, structure = drafts.preview_legacy_canvas(scope=scope, design_id=design_id)
        set_ide_headers(response)
        return LegacyCanvasPreview(design_id=design_id, draft=structure,
                                   legacy=DraftPrecondition(version=legacy.version, checksum=legacy.checksum))

    @router.post(_BASE + "/structure/legacy-upgrade", response_model=LegacyCanvasUpgradeView)
    def upgrade_legacy_canvas(design_id: EntityId, request: Request, response: Response,
                              payload: LegacyCanvasUpgrade, identity: Identity = Depends(require_csrf),
                              context: EnterpriseContext = Depends(get_context)) -> LegacyCanvasUpgradeView:
        scope = access(request, identity, context, Action.MANAGE_ASSETS)
        replayed = drafts.upgrade_legacy_canvas(
            scope=scope, design_id=design_id, actor=identity.principal.subject, now=datetime.now(UTC),
            expected_version=payload.legacy.version, expected_checksum=payload.legacy.checksum,
        )
        set_ide_headers(response)
        return LegacyCanvasUpgradeView(design_id=design_id, replayed=replayed)

    @router.get(_BASE + "/structure/draft", response_model=StructureDraftView)
    def get_structure(design_id: EntityId, request: Request, response: Response,
                      version: int | None = Query(default=None, ge=0),
                      identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        drafts._design(scope, design_id)
        state = drafts.store.get(scope=scope, design_id=design_id, kind="structure", version=version)
        return draft_view(scope, state, response)

    @router.put(_BASE + "/structure/draft", response_model=StructureDraftView)
    def put_structure(design_id: EntityId, request: Request, response: Response, payload: StructureDocument,
                      identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        if payload.design_id != design_id:
            raise InvalidRequestError("结构 Design 与 URL 不一致")
        state = current(request, scope, design_id, "structure")
        saved = drafts.save(scope=scope, document=payload, expected_version=state.version,
                            expected_checksum=state.prepared.checksum, actor=identity.principal.subject,
                            now=datetime.now(UTC))
        return draft_view(scope, saved, response)

    @router.post(_BASE + "/region-advice", response_model=RegionAdvice)
    def region_advice(design_id: EntityId, request: Request, response: Response, payload: RegionQuestion,
                      identity: Identity = Depends(require_csrf),
                      context: EnterpriseContext = Depends(get_context)) -> RegionAdvice:
        from app.api.v3.model_connections import web_selection

        scope = access(request, identity, context, Action.REFINE_RTL)
        access(request, identity, context, Action.VIEW_DESIGN)
        result = RegionAdviceService(revisions).advise(
            scope=scope, design_id=design_id, actor=identity.principal.subject, request=payload,
            select_model=lambda: web_selection(request, context, identity, scope, Action.REFINE_RTL),
            now=datetime.now(UTC),
        )
        set_ide_headers(response)
        return result

    @router.post(_BASE + "/region-proposals/{proposal_id}/confirm", response_model=IdeCommitView, status_code=201,
                 responses={200: {"model": IdeCommitView}})
    def confirm_region_proposal(design_id: EntityId, proposal_id: EntityId, request: Request, response: Response,
                                payload: RegionConfirmation,
                                key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                                identity: Identity = Depends(require_csrf),
                                context: EnterpriseContext = Depends(get_context)) -> IdeCommitView:
        scope = access(request, identity, context, Action.COMMIT_DESIGN_REVISION)
        access(request, identity, context, Action.REFINE_RTL)
        result = RegionAdviceService(revisions).confirm(
            scope=scope, design_id=design_id, proposal_id=proposal_id, actor=identity.principal.subject,
            request=payload, key=key or "", now=datetime.now(UTC),
        )
        response.status_code = 201 if result.created else 200
        set_ide_headers(response)
        return IdeCommitView(created=result.created, revision=revision_view(
            scope, design_id, result.revision.design_revision_id,
        ))

    @router.post(_BASE + "/revisions", response_model=IdeCommitView, status_code=201,
                 responses={200: {"model": IdeCommitView}})
    def commit(design_id: EntityId, request: Request, response: Response, payload: RevisionCommitRequest,
               key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
               identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.COMMIT_DESIGN_REVISION)
        result = revisions.commit(scope=scope, design_id=design_id, request=AssetCommitRequest(
            source_version=payload.source.version, source_checksum=payload.source.checksum,
            structure_version=payload.structure.version, structure_checksum=payload.structure.checksum,
            message=payload.message,
        ), idempotency_key=key or "", actor=identity.principal.subject, now=datetime.now(UTC))
        response.status_code = 201 if result.created else 200
        set_ide_headers(response)
        return IdeCommitView(created=result.created, revision=revision_view(
            scope, design_id, result.revision.design_revision_id,
        ))

    def revision_summary(record: DesignRevisionRecord) -> IdeRevisionSummaryView:
        return IdeRevisionSummaryView(
            design_id=record.design_id, revision_id=record.design_revision_id, seq=record.seq,
            snapshot_hash=record.snapshot_hash, parent_revision_id=record.parent_revision_id,
            restored_from=record.restored_from, message=record.message, created_by=record.created_by,
            created_at=record.created_at, top_module=record.top_module, entry_file=record.entry_file,
            verification_package=record.verification_package, file_count=record.file_count,
            total_bytes=record.total_bytes, manifest_identity_required=record.manifest_identity_required,
        )

    @router.get(_BASE + "/revisions", response_model=Page[IdeRevisionSummaryView])
    def list_revisions(design_id: EntityId, request: Request, response: Response,
                       limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
                       cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
                       identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        drafts._design(scope, design_id)
        codec = cursor_codec()
        # 游标绑定 scope、主体、设计与排序；历史只按 seq 降序稳定 keyset，不能用 offset。
        binding = CursorBinding(
            scope_key=scope.scope_key, subject=identity.principal.subject,
            resource=f"{scope.scope_key}/designs/{design_id}/revisions", filters={}, sort="seq:desc",
        )
        position = codec.decode(cursor, binding=binding) if cursor is not None else None
        if position is not None and position.version is None:
            raise InvalidRequestError("分页游标与排序不匹配，请重新查询")
        # 多取一条探测下一页；limit 已到存储上限时无法探测，退化为「满页即可能还有下一页」。
        probe = limit + 1 if limit < REVISION_LIST_LIMIT else limit
        records = revisions.store.list_revisions_page(
            scope=scope, design_id=design_id, limit=probe,
            before_seq=position.version if position is not None else None,
        )
        has_more = len(records) > limit if probe > limit else len(records) == limit
        items = records[:limit]
        next_cursor = None
        if has_more and items:
            next_cursor = codec.encode(
                CursorPosition(id=items[-1].design_revision_id, version=items[-1].seq), binding=binding)
        set_ide_headers(response)
        return Page[IdeRevisionSummaryView](
            items=tuple(revision_summary(record) for record in items), next_cursor=next_cursor,
            has_more=has_more, count=revisions.store.count_revisions(scope=scope, design_id=design_id),
        )

    @router.get(_BASE + "/revisions/{revision_id}", response_model=IdeRevisionView)
    def get_revision(design_id: EntityId, revision_id: EntityId, request: Request, response: Response,
                     identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        set_ide_headers(response)
        return revision_view(scope, design_id, revision_id)

    @router.get(_BASE + "/revisions/{revision_id}/rtl-index", response_model=RtlIndexView)
    def get_rtl_index(design_id: EntityId, revision_id: EntityId, request: Request, response: Response,
                      identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        set_ide_headers(response)
        return rtl_index.analyze(scope=scope, design_id=design_id, revision_id=revision_id)

    @router.post(_BASE + "/revisions/{revision_id}/rtl-index", response_model=RtlIndexView)
    def build_rtl_index(design_id: EntityId, revision_id: EntityId, request: Request, response: Response,
                        identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.CREATE_RUN)
        set_ide_headers(response)
        return rtl_index.analyze(scope=scope, design_id=design_id, revision_id=revision_id,
                                 actor=identity.principal.subject)

    @router.get(_BASE + "/revisions/{base_revision_id}/diff/{compare_revision_id}", response_model=AssetRevisionDiff)
    def revision_diff(design_id: EntityId, base_revision_id: EntityId, compare_revision_id: EntityId,
                      request: Request, response: Response, identity: Identity = Depends(get_identity),
                      context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        result = AssetDiffService(revisions).compare(scope=scope, design_id=design_id,
                                                    before=base_revision_id, after=compare_revision_id)
        set_ide_headers(response)
        return result

    def pair_view(scope: ResourceScope, source: AssetDraftState, structure: AssetDraftState) -> IdeDraftPairView:
        return IdeDraftPairView(
            source=draft_view(scope, source, Response()), structure=draft_view(scope, structure, Response()),
            source_etag=draft_etag(scope, source), structure_etag=draft_etag(scope, structure),
        )

    def pair_precondition(source: AssetDraftState, structure: AssetDraftState) -> DraftPreconditions:
        return DraftPreconditions(source_version=source.version, source_checksum=source.prepared.checksum,
                                  structure_version=structure.version, structure_checksum=structure.prepared.checksum)

    @router.post(_BASE + "/revisions/{revision_id}/restore-preview", response_model=IdeRestorePreviewView)
    def restore_preview(design_id: EntityId, revision_id: EntityId, request: Request, response: Response,
                        identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        preview = revisions.preview_restore(scope=scope, design_id=design_id, revision_id=revision_id)
        expected = pair_precondition(preview.source_state, preview.structure_state)
        set_ide_headers(response, etag=restore_etag(scope, design_id, revision_id, expected))
        return IdeRestorePreviewView(
            design_id=design_id, revision_id=revision_id,
            current=pair_view(scope, preview.source_state, preview.structure_state),
            target_source=preview.target_source, target_structure=preview.target_structure,
            requires_legacy_absent_confirmation=preview.target_structure.presence == "legacy_absent",
        )

    @router.post(_BASE + "/revisions/{revision_id}/restore", response_model=IdeRestoreView)
    def restore(design_id: EntityId, revision_id: EntityId, request: Request, response: Response,
                payload: IdeRestoreRequest, key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        expected = DraftPreconditions(source_version=payload.source.version, source_checksum=payload.source.checksum,
                                      structure_version=payload.structure.version,
                                      structure_checksum=payload.structure.checksum)
        # 验证预览绑定；领域服务对新操作事务双 CAS，对重放读取原结果，不被后续 head 干扰。
        require_if_match(request.headers.get("if-match"),
                         current_etag=restore_etag(scope, design_id, revision_id, expected))
        source, structure = revisions.restore(
            scope=scope, design_id=design_id, revision_id=revision_id, expected=expected,
            confirmation=payload.confirmation, accept_legacy_absent=payload.accept_legacy_absent,
            actor=identity.principal.subject, now=datetime.now(UTC), idempotency_key=key or "",
        )
        set_ide_headers(response, etag=restore_etag(
            scope, design_id, revision_id, pair_precondition(source, structure)))
        return IdeRestoreView(design_id=design_id, restored_from=revision_id,
                              drafts=pair_view(scope, source, structure))

    @router.get(_BASE + "/files/{logical_path:path}", response_model=SourceFileView)
    def get_file(design_id: EntityId, logical_path: str, request: Request, response: Response,
                 revision_id: EntityId | None = None,
                 identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        result = files.read(scope=scope, design_id=design_id, path=logical_path, revision_id=revision_id)
        state = result.source_state
        etag = draft_etag(scope, state, path=logical_path) if state else resource_etag(
            resource=f"{scope.scope_key}/{design_id}/{revision_id}/{logical_path}",
            precondition=DraftPrecondition(version=0, checksum=result.checksum),
        )
        set_ide_headers(response, etag=etag)
        return SourceFileView(design_id=design_id, path=result.path, role=result.role, text=result.text,
                              checksum=result.checksum, size_bytes=result.size_bytes,
                              source_version=state.version if state else None,
                              source_checksum=state.prepared.checksum if state else None, revision_id=revision_id)

    def file_precondition(request: Request, scope: ResourceScope, design_id: str, path: str) -> AssetDraftState:
        if "revision_id" in request.query_params:
            raise InvalidRequestError("Revision 文件只读，不能在历史文件入口写入")
        return current(request, scope, design_id, "source", path=file_path(path))

    @router.put(_BASE + "/files/{logical_path:path}", response_model=SourceDraftView)
    def put_file(design_id: EntityId, logical_path: str, request: Request, response: Response, payload: SourceFileWrite,
                 identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        state = file_precondition(request, scope, design_id, logical_path)
        try:
            content = SourceText(path=logical_path, role=payload.role, text=payload.text)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc
        saved = files.put(scope=scope, design_id=design_id, content=content, expected_version=state.version,
                          expected_checksum=state.prepared.checksum, actor=identity.principal.subject,
                          now=datetime.now(UTC))
        return draft_view(scope, saved, response)

    @router.patch(_BASE + "/files/{logical_path:path}", response_model=SourceDraftView)
    def rename_file(design_id: EntityId, logical_path: str, request: Request, response: Response,
                    payload: SourceFileRename, identity: Identity = Depends(require_csrf),
                    context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        state = file_precondition(request, scope, design_id, logical_path)
        saved = files.rename(scope=scope, design_id=design_id, path=logical_path, target=payload.target,
                             expected_version=state.version, expected_checksum=state.prepared.checksum,
                             actor=identity.principal.subject, now=datetime.now(UTC))
        return draft_view(scope, saved, response)

    @router.delete(_BASE + "/files/{logical_path:path}", response_model=SourceDraftView)
    def delete_file(design_id: EntityId, logical_path: str, request: Request, response: Response,
                    identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        state = file_precondition(request, scope, design_id, logical_path)
        saved = files.remove(scope=scope, design_id=design_id, path=logical_path,
                             expected_version=state.version, expected_checksum=state.prepared.checksum,
                             actor=identity.principal.subject, now=datetime.now(UTC))
        return draft_view(scope, saved, response)

    @router.get(_BASE + "/exports", response_class=Response,
                responses={200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}})
    def export(design_id: EntityId, revision_id: EntityId, request: Request,
               identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        context.authz.authorize(identity.principal, scope, Action.EXPORT, target_id=design_id)
        data = files.export(scope=scope, design_id=design_id, revision_id=revision_id)
        headers = ide_response_headers()
        headers.update({"Content-Type": "application/zip", "X-Content-Type-Options": "nosniff",
                        "Content-Disposition": f'attachment; filename="design-{design_id}-{revision_id}.zip"',
                        "ETag": '"sha256-' + hashlib.sha256(data).hexdigest() + '"'})
        return Response(data, media_type="application/zip", headers=headers)

    def import_view(session: ImportSession) -> ImportPreviewView:
        plan = session.plan
        return ImportPreviewView(
            design_id=session.design_id, import_id=session.import_id,
            zip_checksum=plan.archive_checksum, zip_size=plan.archive_size,
            files=tuple(ImportFileEntry(path=item.path, role=item.role, size_bytes=item.size_bytes,
                                        checksum=item.checksum) for item in plan.files),
            entry_suggestion=plan.entry_suggestion, total_bytes=plan.total_bytes,
            conflicts=session.conflicts, warnings=session.warnings,
        )

    @router.post(_BASE + "/imports", response_model=ImportPreviewView, status_code=201)
    async def import_preview(design_id: EntityId, request: Request, response: Response,
                             identity: Identity = Depends(require_csrf),
                             context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        data = await _bounded_body(request, limit=MAX_IMPORT_ARCHIVE_BYTES)
        session = imports.preview(scope=scope, design_id=design_id, data=data,
                                  actor=identity.principal.subject, now=datetime.now(UTC))
        set_ide_headers(response, etag=import_etag(scope, design_id, session.import_id,
                                                   session.preview_checksum))
        return import_view(session)

    @router.get(_BASE + "/imports/{import_id}", response_model=ImportPreviewView)
    def get_import(design_id: EntityId, import_id: EntityId, request: Request, response: Response,
                   identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        session = imports.get(scope=scope, design_id=design_id, import_id=import_id)
        set_ide_headers(response, etag=import_etag(scope, design_id, import_id, session.preview_checksum))
        return import_view(session)

    @router.post(_BASE + "/imports/{import_id}/apply", response_model=ImportApplyView)
    def apply_import(design_id: EntityId, import_id: EntityId, request: Request, response: Response,
                     payload: ImportApplyRequest, key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                     identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        # If-Match 绑定请求声明的期望草稿版本；真实 DB CAS 与幂等回放都在领域服务内完成，
        # 所以失败重试在草稿已推进后仍能读回原回执，而不被实时状态挡成 412。
        require_if_match(request.headers.get("if-match"),
                         current_etag=apply_etag(scope, design_id, payload.source))
        result = imports.apply(scope=scope, design_id=design_id, import_id=import_id,
                               entry_file=payload.entry_file, overwrite=payload.overwrite,
                               expected_version=payload.source.version, expected_checksum=payload.source.checksum,
                               actor=identity.principal.subject, now=datetime.now(UTC), idempotency_key=key or "")
        set_ide_headers(response)
        return ImportApplyView(design_id=design_id, import_id=import_id, applied=result.applied,
                               source_version=result.source_version, source_checksum=result.source_checksum)

    def generation_view(session: GenerationSession) -> GenerationPreviewView:
        plan = session.plan
        return GenerationPreviewView(
            design_id=session.design_id, generation_id=session.generation_id,
            generator_version=plan.generator_version,
            source=DraftPrecondition(version=plan.source_version, checksum=plan.source_checksum),
            structure=DraftPrecondition(version=plan.structure_version, checksum=plan.structure_checksum),
            structure_semantic_checksum=plan.structure_semantic_checksum,
            files=tuple(GenerationFileView(path=item.path, role=item.role, size_bytes=item.size_bytes,
                                           checksum=item.checksum, text=item.text) for item in session.files),
            entry_suggestion=plan.entry_suggestion, checks=plan.checks,
            warnings=(*plan.warnings, *session.warnings), conflicts=session.conflicts,
            provenance=plan.provenance, model=plan.model, spec_source=plan.spec_source,
            attempts=plan.attempts,
        )

    @router.post(_BASE + "/structure/validate", response_model=StructureValidateView)
    def validate_structure(design_id: EntityId, request: Request, response: Response,
                           identity: Identity = Depends(get_identity),
                           context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        result = generations.validate_structure(scope=scope, design_id=design_id)
        set_ide_headers(response)
        return StructureValidateView(
            design_id=design_id, ok=result["ok"], diagnostics=result["diagnostics"],
            source=DraftPrecondition(version=result["source_version"], checksum=result["source_checksum"]),
            structure=DraftPrecondition(version=result["structure_version"],
                                        checksum=result["structure_checksum"]),
            structure_semantic_checksum=result["structure_semantic_checksum"],
        )

    @router.post(_BASE + "/generate", response_model=GenerationPreviewView, status_code=201)
    def generate(design_id: EntityId, request: Request, response: Response, payload: GenerationPreviewRequest,
                 key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                 identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        # 生成调用真实模型；幂等键保证同请求重试读回同一预览，不重复消耗 LLM。
        from app.api.v3.model_connections import requested_model, web_selection
        session = generations.preview(
            scope=scope, design_id=design_id, requirement=payload.requirement,
            actor=identity.principal.subject, now=datetime.now(UTC), idempotency_key=key or "",
            model_request=requested_model(request).model_dump() if generation_llm is None else None,
            select_model=(lambda: web_selection(request, context, identity, scope, Action.EDIT_DESIGN))
            if generation_llm is None else None,
        )
        if session.replayed:
            # 幂等重放返回既有会话：与 create 契约一致，用 200 而非 201。
            response.status_code = 200
        set_ide_headers(response, etag=generation_etag(scope, design_id, session.generation_id,
                                                       session.preview_checksum))
        return generation_view(session)

    @router.get(_BASE + "/generations/{generation_id}", response_model=GenerationPreviewView)
    def get_generation(design_id: EntityId, generation_id: EntityId, request: Request, response: Response,
                       identity: Identity = Depends(get_identity),
                       context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.VIEW_DESIGN)
        session = generations.get(scope=scope, design_id=design_id, generation_id=generation_id)
        set_ide_headers(response, etag=generation_etag(scope, design_id, generation_id, session.preview_checksum))
        return generation_view(session)

    @router.post(_BASE + "/generation-applications", response_model=GenerationApplyView)
    def apply_generation(design_id: EntityId, request: Request, response: Response,
                         payload: GenerationApplyRequest,
                         key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                         identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context)):
        scope = access(request, identity, context, Action.EDIT_DESIGN)
        # If-Match 绑定请求声明的源码草稿期望版本；真实双草稿 CAS 与幂等回放都在领域服务内完成。
        require_if_match(request.headers.get("if-match"),
                         current_etag=apply_etag(scope, design_id, payload.source))
        result = generations.apply(
            scope=scope, design_id=design_id, generation_id=payload.generation_id,
            entry_file=payload.entry_file, overwrite=payload.overwrite,
            expected_source_version=payload.source.version, expected_source_checksum=payload.source.checksum,
            expected_structure_version=payload.structure.version,
            expected_structure_checksum=payload.structure.checksum,
            actor=identity.principal.subject, now=datetime.now(UTC), idempotency_key=key or "",
        )
        set_ide_headers(response)
        return GenerationApplyView(design_id=design_id, generation_id=payload.generation_id,
                                   applied=result.applied, replaced=result.replaced, divergent=result.divergent,
                                   source_version=result.source_version, source_checksum=result.source_checksum)

    @router.post(WORKSPACE_DESIGNS + "/migrate-legacy", response_model=BatchMigrationView)
    def migrate_legacy(tenant: str, project: str, workspace: str, request: Request, response: Response,
                       limit: Annotated[int, Query(ge=1, le=50)] = 50,
                       key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                       identity: Identity = Depends(require_csrf),
                       context: EnterpriseContext = Depends(get_context)):
        if key is None:
            raise InvalidRequestError("批量迁移需要 Idempotency-Key 防重复触发")
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.MANAGE_ASSETS, "design", scope.scope_key, request)
        # 回执有界：limit ≤ 50 时结果最坏 ~13KiB < 16KiB；超限时 insert fail-closed，缩小批次重试。
        operation = IdeOperation.bind(scope_key=scope.scope_key, actor=identity.principal.subject,
                                      operation="migrate_batch", resource=f"{scope.scope_key}/designs",
                                      key=key, request={"limit": limit})
        prior = revisions.store.operations.read(operation)
        if prior is not None:
            set_ide_headers(response)
            return BatchMigrationView.model_validate({**prior, "replayed": True})
        result = drafts.migrate_legacy_batch(scope=scope, actor=identity.principal.subject,
                                             now=datetime.now(UTC), limit=limit)
        # 迁移可重入：并发同键时先到者写入回执，本批已执行但无害，读回原回执。
        if not revisions.store.operations.insert_once(operation, result, datetime.now(UTC)):
            prior = revisions.store.operations.read(operation)
            if prior is None:
                raise ConflictError("幂等回执丢失，请重试")
            result = prior
        set_ide_headers(response)
        return BatchMigrationView.model_validate({**result, "replayed": False})

    install_ide_routes(app, router)
