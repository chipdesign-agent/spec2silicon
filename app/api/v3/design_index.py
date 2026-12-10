"""v3 派生文件索引与提案关联端点（阶段十三 P2-A）。

三个端点，都是派生读/重建，**没有**写 revision 的路径：

* ``GET  {ws}/designs/{id}/files?path=&digest=`` —— 跨 revision 查文件
  （派生索引；权威仍是 revision manifest）；
* ``POST {ws}/designs/{id}/files/rebuild`` —— 巡检/重建索引（``dry_run`` 只报告）；
* ``GET  {ws}/designs/{id}/proposals?revision_id=`` —— LLM 提案与 revision 的
  关联结论（``valid`` / ``dangling`` / ``invalid``；无 binding 的 run 不参与）。

口径来源：``docs/design-provenance-and-revision-diff.md`` §4.4 与
``docs/canvas-persistence-design.md`` §4.3。
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, Query, Request

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    require_csrf,
)
from app.api.v3.designs import (
    WORKSPACE_DESIGNS,
    _authorize,
    _design,
    _design_id,
    _workspace_scope,
)
from app.api.v3.schemas import (
    DesignFileIndexItemV3,
    DesignFileIndexListV3,
    DesignFileIndexRebuildRequest,
    DesignFileIndexRebuildV3,
    DesignProposalLinkV3,
    DesignProposalListV3,
)
from app.canvas.store import PROPOSAL_LIST_LIMIT, CanvasStore
from app.design.asset_revision_service import AssetRevisionService
from app.design.binding import BindingStore
from app.design.file_index import INDEX_LIST_LIMIT, DesignFileIndexStore, DesignIndexService
from app.design.proposal_link import ProposalLinkService
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import ConfigurationError, InvalidRequestError, ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.security.authorization import Action
from app.storage.artifact_store import ArtifactStore


def register_design_index_routes(
    app: FastAPI,
    *,
    database: PlatformDatabase | None = None,
    artifacts: ArtifactStore | None = None,
    store: DesignStore | None = None,
    service: DesignService | None = None,
    index: DesignFileIndexStore | None = None,
    bindings: BindingStore | None = None,
    canvases: CanvasStore | None = None,
    assets: AssetRevisionService | None = None,
) -> None:
    """挂载索引与提案路由；形参仅作为测试注入点。"""

    if store is None:
        if database is None:
            raise ConfigurationError("设计索引路由缺少平台库配置", mode="enterprise")
        store = DesignStore(database)
    if service is None:
        if artifacts is None:
            raise ConfigurationError("设计索引路由缺少 ArtifactStore（重建需要读 blob）", mode="enterprise")
        service = DesignService(store, artifacts)
    if index is None:
        if database is None:
            raise ConfigurationError("设计索引路由缺少平台库配置", mode="enterprise")
        index = DesignFileIndexStore(database)
    if bindings is None:
        if database is None:
            raise ConfigurationError("提案关联缺少平台库配置", mode="enterprise")
        bindings = BindingStore(database)
    if canvases is None:
        if database is None:
            raise ConfigurationError("提案关联缺少平台库配置", mode="enterprise")
        canvases = CanvasStore(database)
    index_service = DesignIndexService(designs=service, store=store, index=index, revisions=assets)
    link_service = ProposalLinkService(
        designs=store, index=index, bindings=bindings, canvases=canvases
    )

    @app.get(f"{WORKSPACE_DESIGNS}/{{design_id}}/files", response_model=DesignFileIndexListV3)
    def list_design_files(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        request: Request,
        path: str | None = Query(default=None, min_length=1, max_length=240),
        digest: str | None = Query(default=None, min_length=1, max_length=71),
        limit: int = Query(default=100, ge=1, le=INDEX_LIST_LIMIT),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignFileIndexListV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.READ, "design", design_id, request)
        _design(store, scope, design_id)
        if path is None and digest is None:
            # 不做全表扫：至少一个过滤条件，两个都缺直接 422。
            raise InvalidRequestError("至少给出 path 或 digest 过滤条件")
        records = index.query(
            scope=scope, design_id=design_id, path=path, digest=digest, limit=limit
        )
        return DesignFileIndexListV3(
            design_id=design_id,
            items=[DesignFileIndexItemV3.from_indexed(item) for item in records],
            total=index.count(scope=scope, design_id=design_id, path=path, digest=digest),
        )

    @app.post(
        f"{WORKSPACE_DESIGNS}/{{design_id}}/files/rebuild",
        response_model=DesignFileIndexRebuildV3,
    )
    def rebuild_design_index(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        request: Request,
        payload: DesignFileIndexRebuildRequest | None = None,
        identity: Identity = Depends(require_csrf),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignFileIndexRebuildV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.REFINE_RTL, "design", design_id, request)
        _design(store, scope, design_id)
        report = index_service.rebuild(
            scope=scope, design_id=design_id, dry_run=bool(payload and payload.dry_run)
        )
        return DesignFileIndexRebuildV3.from_report(report)

    @app.get(
        f"{WORKSPACE_DESIGNS}/{{design_id}}/proposals",
        response_model=DesignProposalListV3,
    )
    def list_design_proposals(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        request: Request,
        revision_id: str | None = Query(default=None, min_length=32, max_length=32),
        limit: int = Query(default=50, ge=1, le=PROPOSAL_LIST_LIMIT),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> DesignProposalListV3:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _authorize(identity, context, scope, Action.READ, "design", design_id, request)
        _design(store, scope, design_id)
        if revision_id is not None:
            _design_id(revision_id, field="revision_id")
            revision = store.get_revision(scope=scope, revision_id=revision_id)
            if revision is None or revision.design_id != design_id:
                raise ResourceNotFoundError("revision 不属于该设计", revision_id=revision_id)
        links = link_service.for_design(
            scope=scope, design_id=design_id, revision_id=revision_id, limit=limit
        )
        return DesignProposalListV3(
            design_id=design_id,
            revision_id=revision_id,
            items=[DesignProposalLinkV3.from_link(link) for link in links],
            total=len(links),
        )


__all__ = ["register_design_index_routes"]
