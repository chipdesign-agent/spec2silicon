"""Simulator Profile 与批准目录的 IDE v1 路由。

薄控制器：鉴权、CAS、幂等回执、DTO 投影在这里；仿真器能力判定全在
``SimulatorProfileService`` + ``app/tools/eda`` 的批准目录里。

不得越过的边界（方案 §5.2 / §5.4）：

* 仿真器只能从服务端批准目录里选，客户端传不进任意可执行文件名；
* ``availability`` / ``local_runnable`` 来自**本次**注入的探测，没探测过就是
  ``unknown``，绝不复用写库时缓存的那份结论（红线 1/9）；
* Profile 正文不可编辑：改配置只能新增版本；``PATCH`` 只碰命名、默认指针与启停；
* 归档不是删除：历史 Run 仍要能解析出当时的配方，因此只走 ``archive`` 路径；
* ``POST`` 新建用 ``Idempotency-Key`` 兜住 uuid 主键的非幂等性，重放读回原回执，
  不再二次落库。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, Path, Query, Request, Response

from app.api.v3.config import IDE_CURSOR_KEY_ENV
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.designs import _workspace_scope
from app.api.v3.ide_contract import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    CursorBinding,
    CursorCodec,
    CursorPosition,
    DraftPrecondition,
    EntityId,
    Page,
    require_if_match,
    resource_etag,
)
from app.api.v3.ide_designs import set_ide_headers
from app.api.v3.ide_routing import IdeJSONResponse, install_ide_routes
from app.api.v3.ide_verification_schemas import (
    ProfileDiagnosticView,
    ProfileValidationView,
    ProfileVersionView,
    ResourceClampView,
    SimulatorCatalogueEntry,
    SimulatorCatalogueView,
    SimulatorProfileCreatedView,
    SimulatorProfileCreateRequest,
    SimulatorProfileDetailView,
    SimulatorProfilePatchRequest,
    SimulatorProfilePreviewRequest,
    SimulatorProfileVersionCreatedView,
    SimulatorProfileVersionRequest,
    SimulatorProfileVersionStatusRequest,
    SimulatorProfileView,
)
from app.api.v3.verification_tasks import WORKSPACE
from app.errors import ConfigurationError, InvalidRequestError
from app.persistence.ide_operations import IdeOperation, IdeOperationStore
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.verification.profile_models import (
    ProfileStatus,
    ProfileVersionRecord,
    SimulatorProfileRecord,
    VersionStatus,
)
from app.verification.profile_service import (
    ProfileValidationReport,
    SimulatorProfileService,
)

PROFILES = f"{WORKSPACE}/simulator-profiles"
PROFILE = f"{PROFILES}/{{profile_id}}"
PROFILE_VERSIONS = f"{PROFILE}/versions"
PROFILE_VERSION = f"{PROFILE_VERSIONS}/{{version}}"
CATALOGUE = f"{WORKSPACE}/simulator-catalogue"

_ProfileStatusQuery = Literal["active", "disabled", "archived"]
_STATUS_VALUES: dict[str, ProfileStatus] = {
    "active": ProfileStatus.ACTIVE, "disabled": ProfileStatus.DISABLED,
    "archived": ProfileStatus.ARCHIVED,
}


def profile_etag(scope: ResourceScope, record: SimulatorProfileRecord) -> str:
    return resource_etag(
        resource=f"{scope.scope_key}/simulator-profiles/{record.profile_id}",
        precondition=DraftPrecondition(version=record.version, checksum=record.checksum),
    )


def _version_view(record: ProfileVersionRecord) -> ProfileVersionView:
    return ProfileVersionView(
        profile_version_id=record.profile_version_id, profile_id=record.profile_id,
        version=record.version, simulator=record.simulator, hdl_standard=record.hdl_standard,
        status=str(record.status), checksum=record.checksum, message=record.message,
        created_by=record.created_by, created_at=record.created_at, spec=record.spec,
        capabilities=record.capabilities, resources=record.resources,
        local_runnable=record.local_runnable,
    )


def profile_view(record: SimulatorProfileRecord) -> SimulatorProfileView:
    return SimulatorProfileView(
        profile_id=record.profile_id, name=record.name, display_name=record.display_name,
        description=record.description, status=str(record.status),
        default_version=record.default_version, head_version=record.head_version,
        version=record.version, checksum=record.checksum, created_by=record.created_by,
        created_at=record.created_at, updated_by=record.updated_by,
        updated_at=record.updated_at,
    )


def validation_view(report: ProfileValidationReport) -> ProfileValidationView:
    return ProfileValidationView(
        valid=report.valid,
        errors=tuple(ProfileDiagnosticView(**item.payload()) for item in report.errors),
        warnings=tuple(ProfileDiagnosticView(**item.payload()) for item in report.warnings),
        simulator=report.simulator, local_runnable=report.local_runnable,
        catalogue_digest=report.catalogue_digest, availability=report.availability,
        clamped=tuple(ResourceClampView(**item) for item in report.clamped),
        capabilities=report.capabilities, resources=report.resources,
    )


def detail_view(
    profiles: SimulatorProfileService, scope: ResourceScope, record: SimulatorProfileRecord
) -> SimulatorProfileDetailView:
    """head + 默认版本正文 + **当下**可用性判定。

    没有默认版本时不猜：``validation`` 留 ``None``、``availability`` 留 ``unknown``。
    """

    default = profiles.default_version(scope=scope, profile_id=record.profile_id)
    if default is None:
        return SimulatorProfileDetailView(**profile_view(record).model_dump(),
                                          default_version_view=None, availability="unknown")
    report = profiles.validate(scope=scope, profile_id=record.profile_id, version=default.version)
    return SimulatorProfileDetailView(
        **profile_view(record).model_dump(), default_version_view=_version_view(default),
        availability=report.availability, validation=validation_view(report),
    )


def register_ide_profile_routes(
    app: FastAPI,
    *,
    profiles: SimulatorProfileService,
    operations: IdeOperationStore,
    cursor_key: bytes | None = None,
) -> None:
    """Simulator Profile 管理；本模块不执行 EDA，只做配置与判定。"""

    router = APIRouter(tags=["IDE Simulator Profiles"], default_response_class=IdeJSONResponse)

    def codec() -> CursorCodec:
        # 未配置密钥时 fail-closed：不退化成无签名游标。
        if cursor_key is None:
            raise ConfigurationError("Profile 分页需要配置游标签名密钥", env=IDE_CURSOR_KEY_ENV)
        return CursorCodec(cursor_key)

    def access(request: Request, identity: Identity, context: EnterpriseContext,
               action: Action, *, target_id: str | None = None) -> ResourceScope:
        """Profile 是工作区级资源；写操作要求工作区成员，读操作按最低角色放行。"""

        params = request.path_params
        scope = _workspace_scope(context, params["tenant"], params["project"], params["workspace"])
        context.authz.authorize(
            identity.principal, scope, action,
            target_type="simulator_profile",
            target_id=target_id if target_id is not None else scope.scope_key,
            request_id=request_id(request),
            require_workspace_member=action is Action.MANAGE_SIMULATOR_PROFILES,
        )
        return scope

    def head(scope: ResourceScope, profile_id: str) -> SimulatorProfileRecord:
        return profiles.require(scope=scope, profile_id=profile_id)

    def key_or_fail(key: str | None) -> str:
        if key is None:
            raise InvalidRequestError("新建 Simulator Profile 需要 Idempotency-Key")
        return key

    # ---------------------------------------------------------------- 列表/目录

    @router.get(PROFILES, response_model=Page[SimulatorProfileView])
    def list_profiles(request: Request, response: Response,
                      status: Annotated[_ProfileStatusQuery | None, Query()] = None,
                      limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
                      cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
                      identity: Identity = Depends(get_identity),
                      context: EnterpriseContext = Depends(get_context)
                      ) -> Page[SimulatorProfileView]:
        scope = access(request, identity, context, Action.READ)
        signer = codec()
        binding = CursorBinding(
            scope_key=scope.scope_key, subject=identity.principal.subject,
            resource=f"{scope.scope_key}/simulator-profiles", filters={"status": status},
            sort="updated_at:desc",
        )
        position = signer.decode(cursor, binding=binding) if cursor is not None else None
        if position is not None and position.version is not None:
            raise InvalidRequestError("分页游标与排序不匹配，请重新查询")
        # 多取一条探测下一页；已到存储上限时无法探测，退化为「满页即可能还有下一页」。
        probe = limit + 1 if limit < MAX_PAGE_LIMIT else limit
        records = profiles.search(
            scope=scope, status=None if status is None else _STATUS_VALUES[status], limit=probe,
            before_updated_at=position.created_at if position is not None else None,
            before_profile_id=position.id if position is not None else None,
        )
        has_more = len(records) > limit if probe > limit else len(records) == limit
        items = records[:limit]
        next_cursor = None
        if has_more and items:
            tail = items[-1]
            next_cursor = signer.encode(
                CursorPosition(id=tail.profile_id, created_at=_aware(tail.updated_at)),
                binding=binding,
            )
        set_ide_headers(response)
        return Page[SimulatorProfileView](
            items=tuple(profile_view(record) for record in items), next_cursor=next_cursor,
            has_more=has_more,
        )

    @router.get(CATALOGUE, response_model=SimulatorCatalogueView)
    def get_catalogue(request: Request, response: Response,
                      include_experimental: Annotated[bool, Query()] = True,
                      identity: Identity = Depends(get_identity),
                      context: EnterpriseContext = Depends(get_context)) -> SimulatorCatalogueView:
        access(request, identity, context, Action.READ)
        set_ide_headers(response)
        # 目录条目由服务端硬编码清单产生：前端拿不到任何可自由填写的仿真器名。
        return SimulatorCatalogueView(
            items=tuple(SimulatorCatalogueEntry(**entry)
                        for entry in profiles.catalogue(include_experimental=include_experimental)),
        )

    @router.post(PROFILES + "/preview", response_model=ProfileValidationView)
    def preview_profile(request: Request, response: Response, payload: SimulatorProfilePreviewRequest,
                        identity: Identity = Depends(get_identity),
                        context: EnterpriseContext = Depends(get_context)) -> ProfileValidationView:
        # 不落库的校验：向导页实时提示用；读身份即可，因为没有任何副作用。
        access(request, identity, context, Action.READ)
        set_ide_headers(response)
        return validation_view(profiles.preview(spec=payload.spec))

    # ---------------------------------------------------------------- 单个 head

    @router.post(PROFILES, response_model=SimulatorProfileCreatedView, status_code=201,
                 responses={200: {"model": SimulatorProfileCreatedView}})
    def create_profile(request: Request, response: Response, payload: SimulatorProfileCreateRequest,
                       key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                       identity: Identity = Depends(require_csrf),
                       context: EnterpriseContext = Depends(get_context)) -> SimulatorProfileCreatedView:
        scope = access(request, identity, context, Action.MANAGE_SIMULATOR_PROFILES)
        idempotency_key = key_or_fail(key)
        operation = IdeOperation.bind(
            scope_key=scope.scope_key, actor=identity.principal.subject,
            operation="create_profile", resource=f"{scope.scope_key}/simulator-profiles",
            key=idempotency_key, request=payload.model_dump(mode="json"),
        )
        prior = operations.read(operation)
        if prior is not None:
            # 重放：读回第一次的回执，绝不二次落库（uuid 主键不幂等）。
            response.status_code = 200
            set_ide_headers(response)
            return SimulatorProfileCreatedView.model_validate({**prior, "created": False})
        record, version, report = profiles.create(
            scope=scope, name=payload.name, display_name=payload.display_name,
            description=payload.description, spec=payload.spec,
            actor=identity.principal.subject, now=datetime.now(UTC), message=payload.message,
        )
        result = SimulatorProfileCreatedView(
            created=True, profile=detail_view(profiles, scope, record),
            version=_version_view(version), validation=validation_view(report),
            # 用别名形态落回执：与 HTTP 响应同一形状，重放时才能原样回读。
        ).model_dump(mode="json", by_alias=True)
        if not operations.insert_once(operation, result, datetime.now(UTC)):
            prior = operations.read(operation)
            if prior is None:  # pragma: no cover - 冲突方必然已写入回执
                raise InvalidRequestError("幂等回执写入冲突，请重试")
            response.status_code = 200
            set_ide_headers(response)
            return SimulatorProfileCreatedView.model_validate({**prior, "created": False})
        response.status_code = 201
        set_ide_headers(response, etag=profile_etag(scope, record))
        return SimulatorProfileCreatedView.model_validate(result)

    @router.get(PROFILE, response_model=SimulatorProfileDetailView)
    def get_profile(request: Request, response: Response, profile_id: EntityId,
                    identity: Identity = Depends(get_identity),
                    context: EnterpriseContext = Depends(get_context)) -> SimulatorProfileDetailView:
        scope = access(request, identity, context, Action.READ, target_id=profile_id)
        record = head(scope, profile_id)
        set_ide_headers(response, etag=profile_etag(scope, record))
        return detail_view(profiles, scope, record)

    @router.patch(PROFILE, response_model=SimulatorProfileDetailView)
    def patch_profile(request: Request, response: Response, profile_id: EntityId,
                      payload: SimulatorProfilePatchRequest,
                      identity: Identity = Depends(require_csrf),
                      context: EnterpriseContext = Depends(get_context)) -> SimulatorProfileDetailView:
        scope = access(request, identity, context, Action.MANAGE_SIMULATOR_PROFILES,
                       target_id=profile_id)
        record = head(scope, profile_id)
        require_if_match(request.headers.get("if-match"), current_etag=profile_etag(scope, record))
        now = datetime.now(UTC)
        actor = identity.principal.subject
        if payload.status is not None:
            if any(value is not None for value in
                   (payload.display_name, payload.description, payload.default_version)):
                # 启停与元数据两条写路径的保护规则不同，合并 PATCH 会绕过归档守卫。
                raise InvalidRequestError("改状态与改元数据不能混在同一次请求里")
            if payload.status == "archived":
                updated = profiles.archive(scope=scope, profile_id=profile_id,
                                           expected_version=record.version, actor=actor, now=now)
            else:
                updated = profiles.set_enabled(scope=scope, profile_id=profile_id,
                                               enabled=payload.status == "active",
                                               expected_version=record.version, actor=actor, now=now)
        else:
            updated = profiles.update_meta(
                scope=scope, profile_id=profile_id, expected_version=record.version, actor=actor,
                now=now, display_name=payload.display_name, description=payload.description,
                default_version=payload.default_version,
            )
        set_ide_headers(response, etag=profile_etag(scope, updated))
        return detail_view(profiles, scope, updated)

    # ---------------------------------------------------------------- 版本

    @router.get(PROFILE_VERSIONS, response_model=Page[ProfileVersionView])
    def list_versions(request: Request, response: Response, profile_id: EntityId,
                      limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
                      cursor: Annotated[str | None, Query(min_length=1, max_length=4096)] = None,
                      identity: Identity = Depends(get_identity),
                      context: EnterpriseContext = Depends(get_context)) -> Page[ProfileVersionView]:
        scope = access(request, identity, context, Action.READ, target_id=profile_id)
        head(scope, profile_id)
        signer = codec()
        binding = CursorBinding(
            scope_key=scope.scope_key, subject=identity.principal.subject,
            resource=f"{scope.scope_key}/simulator-profiles/{profile_id}/versions",
            filters={}, sort="version:desc",
        )
        position = signer.decode(cursor, binding=binding) if cursor is not None else None
        if position is not None and position.version is None:
            raise InvalidRequestError("分页游标与排序不匹配，请重新查询")
        probe = limit + 1 if limit < MAX_PAGE_LIMIT else limit
        records = profiles.versions(scope=scope, profile_id=profile_id, limit=probe,
                                    before_version=position.version if position else None)
        has_more = len(records) > limit if probe > limit else len(records) == limit
        items = records[:limit]
        next_cursor = None
        if has_more and items:
            next_cursor = signer.encode(
                CursorPosition(id=items[-1].profile_version_id, version=items[-1].version),
                binding=binding,
            )
        set_ide_headers(response)
        return Page[ProfileVersionView](
            items=tuple(_version_view(record) for record in items), next_cursor=next_cursor,
            has_more=has_more,
        )

    @router.post(PROFILE_VERSIONS, response_model=SimulatorProfileVersionCreatedView, status_code=201,
                 responses={200: {"model": SimulatorProfileVersionCreatedView}})
    def add_version(request: Request, response: Response, profile_id: EntityId,
                    payload: SimulatorProfileVersionRequest,
                    identity: Identity = Depends(require_csrf),
                    context: EnterpriseContext = Depends(get_context)) -> SimulatorProfileVersionCreatedView:
        scope = access(request, identity, context, Action.MANAGE_SIMULATOR_PROFILES,
                       target_id=profile_id)
        record = head(scope, profile_id)
        require_if_match(request.headers.get("if-match"), current_etag=profile_etag(scope, record))
        # 正文相同的服务端去重让重放天然安全，因此这里不需要 Idempotency-Key。
        version, created, report = profiles.add_version(
            scope=scope, profile_id=profile_id, spec=payload.spec,
            expected_version=record.version, actor=identity.principal.subject,
            now=datetime.now(UTC), message=payload.message, set_default=payload.set_default,
        )
        updated = head(scope, profile_id)
        response.status_code = 201 if created else 200
        set_ide_headers(response, etag=profile_etag(scope, updated))
        return SimulatorProfileVersionCreatedView(
            created=created, profile=profile_view(updated), version=_version_view(version),
            validation=validation_view(report),
        )

    @router.patch(PROFILE_VERSION, response_model=ProfileVersionView)
    def set_version_status(request: Request, response: Response, profile_id: EntityId,
                           version: Annotated[int, Path(ge=1)],
                           payload: SimulatorProfileVersionStatusRequest,
                           identity: Identity = Depends(require_csrf),
                           context: EnterpriseContext = Depends(get_context)) -> ProfileVersionView:
        scope = access(request, identity, context, Action.MANAGE_SIMULATOR_PROFILES,
                       target_id=profile_id)
        record = head(scope, profile_id)
        require_if_match(request.headers.get("if-match"), current_etag=profile_etag(scope, record))
        # 退役默认版本由服务层挡住：否则 Plan 会绑到一个声明已退役的配方上。
        updated = profiles.set_version_status(
            scope=scope, profile_id=profile_id, version=version,
            status=VersionStatus(payload.status), expected_version=record.version,
            actor=identity.principal.subject, now=datetime.now(UTC),
        )
        set_ide_headers(response, etag=profile_etag(scope, head(scope, profile_id)))
        return _version_view(updated)

    @router.post(PROFILE + "/validate", response_model=ProfileValidationView)
    def validate_profile(request: Request, response: Response, profile_id: EntityId,
                         version: Annotated[int | None, Query(ge=1)] = None,
                         identity: Identity = Depends(get_identity),
                         context: EnterpriseContext = Depends(get_context)) -> ProfileValidationView:
        # 对已存版本重跑校验：结果反映**本次** catalogue 与本机探测，不是历史缓存。
        scope = access(request, identity, context, Action.READ, target_id=profile_id)
        set_ide_headers(response)
        return validation_view(profiles.validate(scope=scope, profile_id=profile_id, version=version))

    install_ide_routes(app, router)


def _aware(value: datetime) -> datetime:
    """存储列是 naive UTC；游标要求带时区，统一在这里补齐。"""

    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


__all__ = ["CATALOGUE", "PROFILES", "register_ide_profile_routes"]
