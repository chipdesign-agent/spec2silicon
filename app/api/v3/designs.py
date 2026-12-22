"""企业 v3 设计管理（阶段十三 P1-A）：服务端 Draft、乐观锁与 Revision 提交。

口径来源：``docs/canvas-persistence-design.md`` §3、§4 与总纲 §10 的 P1-A。

边界（与领域层同一套，不在路由里放宽）：

* Draft 只写 ``platform_designs.draft_*``；Revision 只能由显式提交产生。
  兼容恢复只写 Draft；启用统一账本时可显式恢复并提交新 Revision；
* 客户端不能指定 ``design_id``/``snapshot_hash``/``checksum``：设计 ID 由服务端
  生成，摘要由服务端复算，请求体里对不上的 ``design_id`` 一律 422；
* 修改草稿和提交 Revision 分别授权；个人空间的只读特批不允许写入；
* ``draft.diagram`` 只原样存取；图→RTL 走独立的 ``POST .../generate``：它只返回
  候选源码，不写 Draft、不建 Revision、不产生任何 PASS。
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from pydantic import StrictBool

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.schemas import (
    DesignCommitRequest,
    DesignCommitViewV3,
    DesignCreateRequest,
    DesignDetailV3,
    DesignDraftViewV3,
    DesignListV3,
    DesignRestoreRequest,
    DesignRevisionDetailV3,
    DesignRevisionListV3,
    DesignRevisionSummaryV3,
    DesignSummaryV3,
)
from app.design.diagram_rtl import (
    DiagramGenerateRequest,
    DiagramGenerateView,
    generate_diagram_rtl,
)
from app.design.diagram_sketch import (
    DiagramSketchRequest,
    DiagramSketchView,
    generate_diagram_sketch,
)
from app.design.ledger_service import RevisionLedgerService
from app.design.models import DesignDraftBody, DesignRecord
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import ConfigurationError, ConflictError, InvalidRequestError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.runtime.workspace import repository_root
from app.security.authorization import Action
from app.security.scope import SCOPE_ID_PATTERN, ResourceScope
from app.storage.artifact_store import ArtifactStore

WORKSPACE_DESIGNS = "/api/v3/workspaces/{tenant}/{project}/{workspace}/designs"

_DESIGN_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


class DesignRestoreCommitRequest(DesignCommitRequest):
    confirmation: StrictBool


def register_design_routes(
    app: FastAPI,
    *,
    database: PlatformDatabase | None = None,
    artifacts: ArtifactStore | None = None,
    store: DesignStore | None = None,
    service: DesignService | None = None,
) -> None:
    """挂载设计读写路由；``store``/``service`` 仅作为测试注入点。"""

    if store is None:
        if database is None:
            raise ConfigurationError("设计路由缺少平台库配置", mode="enterprise")
        store = DesignStore(database)
    if service is None:
        if artifacts is None:
            raise ConfigurationError("设计路由缺少 ArtifactStore（提交需要落字节）", mode="enterprise")
        service = DesignService(store, artifacts)

    # ------------------------------------------------------------------ 设计

    @app.get(WORKSPACE_DESIGNS, response_model=DesignListV3)
    def list_designs(
        tenant: str,
        project: str,
        workspace: str,
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        include_archived: bool = False,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignListV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.VIEW_DESIGN, "design", scope.scope_key, request)
        records = store.list(scope=scope, limit=limit, include_archived=include_archived)
        return DesignListV3(
            items=[DesignSummaryV3.from_record(record) for record in records],
            total=len(records),
        )

    @app.post(WORKSPACE_DESIGNS, response_model=DesignDetailV3, status_code=201)
    def create_design(
        tenant: str,
        project: str,
        workspace: str,
        payload: DesignCreateRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignDetailV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _authorize(identity, context, scope, Action.EDIT_DESIGN, "design", scope.scope_key, request)
        now = datetime.now(UTC)
        record = DesignRecord(
            design_id=uuid.uuid4().hex,
            scope=scope,
            design_key=payload.design_key,
            source="user",
            status="active",
            display_name=payload.display_name or payload.design_key,
            top_module=payload.top_module,
            head_revision_id=None,
            head_seq=0,
            draft_version=0,
            draft_checksum=None,
            created_by=identity.principal.subject,
            created_at=now,
            updated_at=now,
        )
        return DesignDetailV3.from_record(store.create(record))

    @app.get(f"{WORKSPACE_DESIGNS}/{{design_id}}", response_model=DesignDetailV3)
    def get_design(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignDetailV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.VIEW_DESIGN, "design", design_id, request)
        design = _design(store, scope, design_id)
        return DesignDetailV3.from_record(design, head=store.head(scope=scope, design_id=design_id))

    # ------------------------------------------------------------------ 草稿

    @app.get(f"{WORKSPACE_DESIGNS}/{{design_id}}/draft", response_model=DesignDraftViewV3)
    def get_draft(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignDraftViewV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.VIEW_DESIGN, "design", design_id, request)
        design = _design(store, scope, design_id)
        state = store.draft(scope=scope, design_id=design_id)
        return DesignDraftViewV3.from_state(
            design_id=design_id, state=state, fallback_version=design.draft_version
        )

    @app.put(f"{WORKSPACE_DESIGNS}/{{design_id}}/draft", response_model=DesignDraftViewV3)
    def put_draft(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        payload: DesignDraftBody,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignDraftViewV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.EDIT_DESIGN, "design", design_id, request)
        expected = _if_match(request.headers.get("if-match"))
        if payload.design_id != design_id:
            raise InvalidRequestError(
                "草稿的 design_id 与路径不一致", design_id=payload.design_id
            )
        state = store.put_draft(
            scope=scope,
            design_id=design_id,
            body=payload,
            expected_version=expected,
            actor=identity.principal.subject,
            now=datetime.now(UTC),
        )
        return DesignDraftViewV3.from_state(design_id=design_id, state=state, fallback_version=expected)

    # ------------------------------------------------------------------ revision

    @app.post(
        f"{WORKSPACE_DESIGNS}/{{design_id}}/revisions",
        response_model=DesignCommitViewV3,
    )
    def commit_revision(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        payload: DesignCommitRequest,
        request: Request,
        response: Response,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignCommitViewV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.COMMIT_DESIGN_REVISION, "design", design_id, request)
        design = _design(store, scope, design_id)
        state = store.draft(scope=scope, design_id=design_id)
        if state is None:
            raise InvalidRequestError("草稿尚未保存，无法提交")
        if state.version != payload.expected_draft_version:
            raise ConflictError(
                "草稿已变化，请重新加载后再提交",
                expected=payload.expected_draft_version,
                actual=state.version,
            )
        result = service.commit(
            scope=scope,
            design=design,
            body=state.body,
            expected_draft_version=payload.expected_draft_version,
            actor=identity.principal.subject,
            now=datetime.now(UTC),
            message=payload.message,
        )
        # 幂等命中返回 200、新 revision 返回 201：客户端不解析 body 也能分辨。
        response.status_code = 201 if result.created else 200
        return DesignCommitViewV3.from_commit(result)

    @app.get(f"{WORKSPACE_DESIGNS}/{{design_id}}/revisions", response_model=DesignRevisionListV3)
    def list_revisions(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
        before_seq: int | None = Query(default=None, ge=1),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignRevisionListV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.VIEW_DESIGN, "design", design_id, request)
        _design(store, scope, design_id)
        records = store.list_revisions(
            scope=scope, design_id=design_id, limit=limit, before_seq=before_seq
        )
        return DesignRevisionListV3(
            items=[DesignRevisionSummaryV3.from_record(record) for record in records],
            total=store.count_revisions(scope=scope, design_id=design_id),
            next_before_seq=records[-1].seq if len(records) == limit else None,
        )

    @app.get(
        f"{WORKSPACE_DESIGNS}/{{design_id}}/revisions/{{revision_id}}",
        response_model=DesignRevisionDetailV3,
    )
    def get_revision(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        revision_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignRevisionDetailV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _design_id(revision_id, field="revision_id")
        _authorize(identity, context, scope, Action.VIEW_DESIGN, "design", design_id, request)
        snapshot = service.read_revision(scope=scope, revision_id=revision_id)
        if snapshot.revision.design_id != design_id:
            raise ResourceNotFoundError("revision 不属于该设计", revision_id=revision_id)
        return DesignRevisionDetailV3.from_snapshot(snapshot)

    @app.post(
        f"{WORKSPACE_DESIGNS}/{{design_id}}/revisions/{{revision_id}}/restore",
        response_model=DesignDraftViewV3,
    )
    def restore_revision(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        revision_id: str,
        payload: DesignRestoreRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignDraftViewV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _design_id(revision_id, field="revision_id")
        _authorize(identity, context, scope, Action.EDIT_DESIGN, "design", design_id, request)
        design = _design(store, scope, design_id)
        state = service.restore(
            scope=scope,
            design=design,
            revision_id=revision_id,
            expected_version=payload.expected_draft_version,
            actor=identity.principal.subject,
            now=datetime.now(UTC),
        )
        return DesignDraftViewV3.from_state(
            design_id=design_id, state=state, fallback_version=payload.expected_draft_version
        )

    # ------------------------------------------------------------------ 图→RTL 候选

    @app.post(
        f"{WORKSPACE_DESIGNS}/{{design_id}}/generate",
        response_model=DiagramGenerateView,
    )
    def generate_candidate(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        payload: DiagramGenerateRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> DiagramGenerateView:
        """生成候选 RTL：不写草稿、不建 revision、不产生任何 PASS。"""

        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.EDIT_DESIGN, "design", design_id, request)
        design = _design(store, scope, design_id)
        if payload.design_key != design.design_key:
            raise InvalidRequestError(
                "请求的 design_key 与该设计不一致", design_key=design.design_key
            )
        if payload.top_module != design.top_module:
            raise InvalidRequestError(
                "请求的 top_module 与该设计不一致", top_module=design.top_module
            )
        state = store.draft(scope=scope, design_id=design_id)
        entry = state.body.entry_file if state is not None else None
        from app.api.v3.model_connections import web_selection
        selection = web_selection(request, context, identity, scope, Action.EDIT_DESIGN)
        return generate_diagram_rtl(
            payload, env={}, root=repository_root(), entry_file=entry, selection=selection,
        )

    @app.post(
        f"{WORKSPACE_DESIGNS}/{{design_id}}/diagram-sketch",
        response_model=DiagramSketchView,
    )
    def generate_diagram_candidate(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        payload: DiagramSketchRequest,
        request: Request,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> DiagramSketchView:
        """Return a structured, validated diagram proposal without saving it."""

        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.EDIT_DESIGN, "design", design_id, request)
        design = _design(store, scope, design_id)
        from app.api.v3.model_connections import web_selection
        selection = web_selection(request, context, identity, scope, Action.EDIT_DESIGN)
        return generate_diagram_sketch(
            payload, design_key=design.design_key, top_module=design.top_module,
            env={}, root=repository_root(), selection=selection,
        )

    if isinstance(service, RevisionLedgerService):
        _register_restore_commit(app, store=store, ledger=service)


def _register_restore_commit(app: FastAPI, *, store: DesignStore, ledger: RevisionLedgerService) -> None:
    @app.post(f"{WORKSPACE_DESIGNS}/{{design_id}}/revisions/{{revision_id}}/restore-commit")
    def restore_commit(
        tenant: str, project: str, workspace: str, design_id: str, revision_id: str,
        payload: DesignRestoreCommitRequest, request: Request, response: Response,
        key: Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._:-]{1,128}$")],
        identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context),
    ) -> DesignCommitViewV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _design_id(revision_id, field="revision_id")
        _authorize(identity, context, scope, Action.COMMIT_DESIGN_REVISION, "design", design_id, request)
        result = ledger.restore_commit(
            scope=scope, design=_design(store, scope, design_id), revision_id=revision_id,
            expected_draft_version=payload.expected_draft_version, confirmation=payload.confirmation,
            idempotency_key=key, actor=identity.principal.subject, now=datetime.now(UTC), message=payload.message,
        )
        response.status_code = 201 if result.created else 200
        return DesignCommitViewV3.from_commit(result)


def _workspace_scope(
    context: EnterpriseContext, tenant: str, project: str, workspace: str
) -> ResourceScope:
    return context.spaces.resolve_workspace(
        _scope_id(tenant), _scope_id(project), _scope_id(workspace)
    )


def _scope_id(value: str) -> str:
    candidate = (value or "").strip()
    if not SCOPE_ID_PATTERN.match(candidate):
        raise InvalidRequestError("作用域标识非法", value=value)
    return candidate


def _design_id(value: str, *, field: str = "design_id") -> str:
    candidate = (value or "").strip()
    if not _DESIGN_ID_PATTERN.match(candidate):
        raise InvalidRequestError(f"{field} 必须是 32 位小写十六进制", value=value)
    return candidate


def _if_match(header: str | None) -> int:
    """``If-Match: <draft_version>``；缺失一律拒绝，绝不"没有版本就覆盖"。"""

    raw = (header or "").strip()
    if raw.startswith("W/"):
        raw = raw[2:].strip()
    raw = raw.strip('"')
    if not raw.isdigit():
        raise InvalidRequestError("保存草稿必须带 If-Match: <draft_version>", header=header)
    return int(raw)


def _design(store: DesignStore, scope: ResourceScope, design_id: str) -> DesignRecord:
    design = store.get(scope=scope, design_id=design_id)
    if design is None:
        raise ResourceNotFoundError("设计不存在", design_id=design_id)
    return design


def _authorize(
    identity: Identity,
    context: EnterpriseContext,
    scope: ResourceScope,
    action: Action,
    target_type: str,
    target_id: str,
    request: Request,
) -> None:
    context.authz.authorize(
        identity.principal,
        scope,
        action,
        target_type=target_type,
        target_id=target_id,
        request_id=request_id(request),
        require_workspace_member=action in {Action.EDIT_DESIGN, Action.COMMIT_DESIGN_REVISION},
    )


__all__ = ["WORKSPACE_DESIGNS", "register_design_routes"]
