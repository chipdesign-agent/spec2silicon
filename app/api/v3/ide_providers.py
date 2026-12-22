"""Remote EDA Provider 的 IDE v1 路由（方案 §5.4）。

薄控制器：鉴权、幂等回执、DTO 投影在这里；四个事实的判定、端点审批对账、
能力批准规则全部在 ``EdaProviderService`` 里。与租户 LLM
``/api/v3/settings/{tenant}/providers`` 是两套东西，不复用路径也不复用 DTO。

不得越过的边界：

* **作用域**：provider 的身份来自注册表条目，目标来自已审批端点，二者都住在
  *项目级*；URL 仍挂在工作区前缀下（产品入口统一），因此鉴权按工作区判
  （更深的门），而数据作用域取项目。反过来做会让同一端点在每个工作区里
  变成一个新的 provider 身份。
* **不做 If-Match**：这三个写入口的期望值都随请求体/存储层走，不在 HTTP 层
  拿实时状态卡客户端——approve 成功后 checksum 必然变化，带 If-Match 会让
  "原样重试读回同一结果"永远拿不到回执；``connection-tests`` 同理，重放必须
  先读到回执才轮得到服务层的 running 行。真实 CAS 在 ``set_status`` 的事务里。
* ``POST .../connection-tests`` 用 ``Idempotency-Key``：探测行主键是 uuid，
  没有幂等键时客户端重试一次就是两次真实网络往返。
* 202 只表示"探测已被受理"，绝不表示连通；结论只在 ``GET .../{probe_id}`` 里，
  且响应体的 ``facts.simulation_passed`` 在类型层面恒为 ``false``。
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
    require_csrf,
)
from app.api.v3.designs import _workspace_scope
from app.api.v3.ide_contract import DraftPrecondition, EntityId, resource_etag
from app.api.v3.ide_designs import set_ide_headers
from app.api.v3.ide_provider_schemas import (
    ProviderApproveRequest,
    ProviderDetailView,
    ProviderListItemView,
    ProviderListPage,
    ProviderProbePage,
    ProviderProbeView,
    ProviderRegisterRequest,
    ProviderStatusRequest,
)
from app.api.v3.ide_routing import IdeJSONResponse, install_ide_routes
from app.api.v3.verification_tasks import WORKSPACE
from app.errors import InvalidRequestError, ProbeBackpressureError, ResourceNotFoundError
from app.persistence.ide_operations import IdeOperation, IdeOperationStore
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.verification.provider_models import (
    ProbeState,
    ProviderProbeRecord,
    ProviderStatus,
    ProviderVersionRecord,
)
from app.verification.provider_service import EdaProviderService, probe_view

PROVIDERS = f"{WORKSPACE}/eda-providers"
PROVIDER = f"{PROVIDERS}/{{provider_id}}"
PROVIDER_VERSIONS = f"{PROVIDER}/versions"
CONNECTION_TESTS = f"{PROVIDER}/connection-tests"
CONNECTION_TEST = f"{CONNECTION_TESTS}/{{probe_id}}"
APPROVAL = f"{PROVIDER}/approvals"
STATUS_CHANGE = f"{PROVIDER}/status"

#: 一次列表最多读多少个版本行（存储层硬上界），超出用 ``truncated`` 明说。
VERSION_WINDOW = 200
#: 后台探测的并发与排队上界：一次探测是真实网络往返，最坏占线程
#: ``PROBE_DEADLINE_S`` 秒，不能随客户端点击无限增长。
PROBE_WORKERS = 2
PROBE_PENDING = 8

_StatusQuery = Literal["pending", "active", "blocked", "disabled", "archived"]


class BoundedProbeDispatcher:
    """有界后台派发：HTTP 立刻拿到 202，真实网络在池子里跑。

    ``full()`` 让路由在**写 running 行之前**就拒绝，避免留下没人认领的探测；
    真正的并发挤兑仍可能穿过预检，那时 :meth:`submit` 自己抛 429，
    该行由读路径的超期收割判为 ``lost``——"进行中"永远是有人真的在跑。
    """

    def __init__(self, *, workers: int = PROBE_WORKERS, pending: int = PROBE_PENDING) -> None:
        if workers < 1 or pending < 1:
            raise ValueError("探测池的并发与排队数都必须至少为 1")
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="eda-probe")
        self._limit = workers + pending
        self._lock = threading.Lock()
        self._inflight = 0
        self._stopped = False

    @property
    def limit(self) -> int:
        """并发＋排队的总名额；给 429 的上下文用，不让调用方摸私有字段。"""

        return self._limit

    @property
    def stopped(self) -> bool:
        """池是否已收口；收口后不再认领任何新探测。"""

        return self._stopped

    def full(self) -> bool:
        with self._lock:
            # 收口 = 没有线程会来跑这条探测，与"排队满"走同一个拒绝入口：
            # 预检必须在写 running 行之前挡住，否则"进行中"就成了谎话。
            return self._stopped or self._inflight >= self._limit

    def submit(self, task: Callable[[], None]) -> None:
        def run() -> None:
            try:
                task()
            finally:
                with self._lock:
                    self._inflight -= 1

        with self._lock:
            if self._stopped:
                raise ProbeBackpressureError("连接探测池已收口，不再接受新的探测")
            if self._inflight >= self._limit:
                raise ProbeBackpressureError("连接探测队列已满，请稍后重试", limit=self._limit)
            self._inflight += 1
        try:
            self._pool.submit(run)
        except BaseException:  # pragma: no cover - 池已关闭等极端情形
            with self._lock:
                self._inflight -= 1
            raise

    def shutdown(self) -> None:
        """不等在跑的探测：进程退出时没给出结论的行按超期收割，不伪造终态。"""

        self._stopped = True
        self._pool.shutdown(wait=False, cancel_futures=True)


def _attach_pool_shutdown(app: FastAPI, dispatcher: BoundedProbeDispatcher) -> None:
    """把探测池收口接进 lifespan（Starlette 1.x 已删除 ``add_event_handler``）。

    收口时仍在跑的探测**不写终态**：进程都要走了，此时落下的 passed/failed 都是
    编造。那一行留给下一次读路径的超期收割判 ``lost``。
    """

    inner = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(scope: FastAPI):
        async with inner(scope):
            try:
                yield
            finally:
                dispatcher.shutdown()

    app.router.lifespan_context = lifespan


def provider_etag(scope: ResourceScope, record: ProviderVersionRecord) -> str:
    return resource_etag(
        resource=f"{scope.scope_key}/eda-providers/{record.provider_id}/versions/{record.version}",
        precondition=DraftPrecondition(version=record.version, checksum=record.checksum),
    )


def list_item(record: ProviderVersionRecord) -> ProviderListItemView:
    """列表项：只暴露配置身份与已批准阶段，探测细节留给详情。"""

    return ProviderListItemView(
        provider_version_id=record.provider_version_id,
        provider_id=record.provider_id,
        version=record.version,
        status=record.status.value,
        vendor=record.spec.vendor,
        protocol=record.spec.protocol,
        endpoint_id=record.spec.endpoint_id,
        granted_stages=tuple(str(item) for item in record.granted_stages),
        unified_stages=record.unified_stages,
        source_probe_id=record.source_probe_id,
        created_by=record.created_by,
        created_at=record.created_at,
    )


def probe_item(probe: ProviderProbeRecord) -> ProviderProbeView:
    return ProviderProbeView.model_validate(probe_view(probe))


def register_ide_provider_routes(
    app: FastAPI,
    *,
    providers: EdaProviderService,
    operations: IdeOperationStore,
    dispatcher: BoundedProbeDispatcher,
) -> None:
    """EDA provider 的产品视图与探测入口；本模块不执行任何 EDA 工具。"""

    router = APIRouter(tags=["IDE EDA Providers"], default_response_class=IdeJSONResponse)

    def access(request: Request, identity: Identity, context: EnterpriseContext,
               action: Action, *, target_id: str | None = None) -> ResourceScope:
        params = request.path_params
        workspace = _workspace_scope(
            context, params["tenant"], params["project"], params["workspace"]
        )
        context.authz.authorize(
            identity.principal, workspace, action, target_type="eda_provider",
            target_id=target_id if target_id is not None else workspace.scope_key,
            request_id=request_id(request),
        )
        return ResourceScope.project_scope(workspace.tenant, workspace.project)

    def owned(scope: ResourceScope, provider_id: str,
              provider_version_id: str | None) -> ProviderVersionRecord:
        """把 URL 里的 provider 与请求指定的版本对上；对不上统一 404。"""

        if provider_version_id is None:
            record = providers.latest_version(
                scope=scope, tenant_id=scope.tenant, provider_id=provider_id
            )
            if record is None:
                raise ResourceNotFoundError("该作用域内没有登记过 provider",
                                           provider_id=provider_id)
            return record
        record = providers.get_version(scope=scope, provider_version_id=provider_version_id)
        if record.provider_id != provider_id or record.tenant_id != scope.tenant:
            # 换前缀取别人的版本：与"不存在"给同一个 404，不泄漏存在性。
            raise ResourceNotFoundError("EDA Provider 版本不存在",
                                        provider_version_id=provider_version_id)
        return record

    def detail(scope: ResourceScope, record: ProviderVersionRecord) -> ProviderDetailView:
        return ProviderDetailView.model_validate({
            **providers.describe(scope=scope, provider_version_id=record.provider_version_id),
            "unified_stages": record.unified_stages,
        })

    def key_or_fail(key: str | None) -> str:
        if key is None:
            raise InvalidRequestError("发起连接探测需要 Idempotency-Key")
        return key

    # ---------------------------------------------------------------- 列表/详情

    @router.get(PROVIDERS, response_model=ProviderListPage)
    def list_providers(request: Request, response: Response,
                       status: Annotated[_StatusQuery | None, Query()] = None,
                       limit: Annotated[int, Query(ge=1, le=VERSION_WINDOW)] = 50,
                       identity: Identity = Depends(get_identity),
                       context: EnterpriseContext = Depends(get_context)) -> ProviderListPage:
        scope = access(request, identity, context, Action.READ)
        # 每个 provider 只露最新版本：配置历史走 versions 子资源，避免列表里
        # 出现"看起来能用其实是三个版本前"的歧义。
        rows = providers.list_versions(
            scope=scope, tenant_id=scope.tenant,
            status=None if status is None else ProviderStatus(status), limit=VERSION_WINDOW,
        )
        heads: dict[str, ProviderVersionRecord] = {}
        for record in rows:
            heads.setdefault(record.provider_id, record)  # 版本倒序扫描，首个即头版
        items = sorted(heads.values(), key=lambda item: item.provider_id)[:limit]
        set_ide_headers(response)
        return ProviderListPage(
            items=tuple(list_item(item) for item in items),
            truncated=len(rows) >= VERSION_WINDOW,
        )

    @router.get(PROVIDER, response_model=ProviderDetailView)
    def get_provider(request: Request, response: Response, provider_id: str,
                     provider_version_id: Annotated[EntityId | None, Query()] = None,
                     identity: Identity = Depends(get_identity),
                     context: EnterpriseContext = Depends(get_context)) -> ProviderDetailView:
        scope = access(request, identity, context, Action.READ, target_id=provider_id)
        record = owned(scope, provider_id, provider_version_id)
        set_ide_headers(response, etag=provider_etag(scope, record))
        return detail(scope, record)

    @router.get(PROVIDER_VERSIONS, response_model=ProviderListPage)
    def list_versions(request: Request, response: Response, provider_id: str,
                      limit: Annotated[int, Query(ge=1, le=VERSION_WINDOW)] = 50,
                      identity: Identity = Depends(get_identity),
                      context: EnterpriseContext = Depends(get_context)) -> ProviderListPage:
        scope = access(request, identity, context, Action.READ, target_id=provider_id)
        probe = VERSION_WINDOW if limit >= VERSION_WINDOW else limit + 1
        rows = providers.list_versions(
            scope=scope, tenant_id=scope.tenant, provider_id=provider_id, limit=probe,
        )
        if not rows:
            raise ResourceNotFoundError("该作用域内没有登记过 provider", provider_id=provider_id)
        set_ide_headers(response)
        return ProviderListPage(
            items=tuple(list_item(item) for item in rows[:limit]),
            truncated=len(rows) > limit if probe > limit else len(rows) == limit,
        )

    # ---------------------------------------------------------------- 写入配置

    @router.post(PROVIDERS, response_model=ProviderDetailView, status_code=201,
                 responses={200: {"model": ProviderDetailView}})
    def register_provider(request: Request, response: Response, payload: ProviderRegisterRequest,
                          identity: Identity = Depends(require_csrf),
                          context: EnterpriseContext = Depends(get_context)) -> ProviderDetailView:
        """登记一个 provider 版本。

        成功只意味着"这样一份配置被接受了"：能力快照恒为空，``status`` 从
        ``pending`` 起步（红线 2）。正文相同由存储层去重成同一条版本，因此这里
        不需要幂等键，也不给客户端 CAS 的机会。
        """

        scope = access(request, identity, context, Action.MANAGE_REGISTRY,
                       target_id=payload.provider_id)
        record, created = providers.register(
            scope=scope, tenant_id=scope.tenant, provider_id=payload.provider_id,
            spec=payload.spec, actor=identity.principal.subject, now=datetime.now(UTC),
        )
        response.status_code = 201 if created else 200
        set_ide_headers(response, etag=provider_etag(scope, record))
        return detail(scope, record)

    # ---------------------------------------------------------------- 连接探测

    @router.post(CONNECTION_TESTS, response_model=ProviderProbeView, status_code=202,
                 responses={200: {"model": ProviderProbeView}})
    def start_connection_test(request: Request, response: Response, provider_id: str,
                              provider_version_id: Annotated[EntityId | None, Query()] = None,
                              key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
                              identity: Identity = Depends(require_csrf),
                              context: EnterpriseContext = Depends(get_context)
                              ) -> ProviderProbeView:
        """受理一次探测并立刻 202；真实网络往返在后台跑，结论靠轮询取。"""

        scope = access(request, identity, context, Action.MANAGE_REGISTRY, target_id=provider_id)
        idempotency_key = key_or_fail(key)
        target = owned(scope, provider_id, provider_version_id)
        if dispatcher.full():
            raise ProbeBackpressureError(
                "连接探测队列已满，请稍后重试", limit=dispatcher.limit,
            )
        operation = IdeOperation.bind(
            scope_key=scope.scope_key, actor=identity.principal.subject,
            operation="start_connection_test",
            resource=f"{scope.scope_key}/eda-providers/{provider_id}/connection-tests",
            key=idempotency_key, request={"provider_version_id": target.provider_version_id},
        )
        prior = operations.read(operation)
        if prior is not None:
            # 重放读回**当前**状态而不是当初那份回执快照：探测早就跑完了，
            # 再回一个 running 会把客户端永久卡在轮询里。
            response.status_code = 200
            set_ide_headers(response)
            return probe_item(
                providers.get_probe(scope=scope, probe_id=str(prior["probe_id"]))
            )
        probe = providers.start_connection_test(
            scope=scope, tenant_id=scope.tenant, provider_id=provider_id,
            provider_version_id=target.provider_version_id,
            actor=identity.principal.subject, now=datetime.now(UTC),
        )
        receipt = {"probe_id": probe.probe_id,
                   "provider_version_id": target.provider_version_id}
        if not operations.insert_once(operation, receipt, datetime.now(UTC)):
            # 并发同键：以先到者为准，本条探测照样跑完并进历史，只是不再对外认领。
            prior = operations.read(operation)
            if prior is None:  # pragma: no cover - 冲突方必然已写入回执
                raise InvalidRequestError("幂等回执写入冲突，请重试")
            response.status_code = 200
            set_ide_headers(response)
            return probe_item(providers.get_probe(scope=scope, probe_id=str(prior["probe_id"])))
        response.status_code = 202
        response.headers["Retry-After"] = str(
            max(1, math.ceil(target.spec.timeouts.poll_interval_s))
        )
        set_ide_headers(response)
        return probe_item(probe)

    @router.get(CONNECTION_TESTS, response_model=ProviderProbePage)
    def list_connection_tests(request: Request, response: Response, provider_id: str,
                              provider_version_id: Annotated[EntityId | None, Query()] = None,
                              limit: Annotated[int, Query(ge=1, le=VERSION_WINDOW)] = 20,
                              identity: Identity = Depends(get_identity),
                              context: EnterpriseContext = Depends(get_context)
                              ) -> ProviderProbePage:
        scope = access(request, identity, context, Action.READ, target_id=provider_id)
        target = (None if provider_version_id is None
                  else owned(scope, provider_id, provider_version_id))
        probe = VERSION_WINDOW if limit >= VERSION_WINDOW else limit + 1
        rows = providers.list_probes(
            scope=scope, provider_id=provider_id,
            provider_version_id=None if target is None else target.provider_version_id,
            limit=probe,
        )
        set_ide_headers(response)
        return ProviderProbePage(
            items=tuple(probe_item(item) for item in rows[:limit]),
            truncated=len(rows) > limit if probe > limit else len(rows) == limit,
        )

    @router.get(CONNECTION_TEST, response_model=ProviderProbeView)
    def get_connection_test(request: Request, response: Response, provider_id: str,
                            probe_id: EntityId,
                            identity: Identity = Depends(get_identity),
                            context: EnterpriseContext = Depends(get_context)) -> ProviderProbeView:
        """轮询一条探测：running / passed / failed + 四层事实与时间。"""

        scope = access(request, identity, context, Action.READ, target_id=provider_id)
        probe = providers.get_probe(scope=scope, probe_id=probe_id)
        if probe.provider_id != provider_id:
            raise ResourceNotFoundError("provider 探测不存在", probe_id=probe_id)
        if probe.state is ProbeState.RUNNING:
            response.headers["Retry-After"] = "1"
        set_ide_headers(response)
        return probe_item(probe)

    # ---------------------------------------------------------------- 批准与启停

    @router.post(APPROVAL, response_model=ProviderDetailView)
    def approve_provider(request: Request, response: Response, provider_id: str,
                         payload: ProviderApproveRequest,
                         identity: Identity = Depends(require_csrf),
                         context: EnterpriseContext = Depends(get_context)) -> ProviderDetailView:
        """唯一能让 provider 变成 ``active`` 的入口，且必须点名一条已终结的探测。"""

        scope = access(request, identity, context, Action.MANAGE_REGISTRY, target_id=provider_id)
        owned(scope, provider_id, payload.provider_version_id)
        record = providers.approve(
            scope=scope, provider_version_id=payload.provider_version_id,
            probe_id=payload.probe_id, actor=identity.principal.subject, now=datetime.now(UTC),
        )
        set_ide_headers(response, etag=provider_etag(scope, record))
        return detail(scope, record)

    @router.post(STATUS_CHANGE, response_model=ProviderDetailView)
    def set_provider_status(request: Request, response: Response, provider_id: str,
                            payload: ProviderStatusRequest,
                            identity: Identity = Depends(require_csrf),
                            context: EnterpriseContext = Depends(get_context)) -> ProviderDetailView:
        """启停/归档。``active`` 不在可请求的状态里——那是批准的结果，不是开关。"""

        scope = access(request, identity, context, Action.MANAGE_REGISTRY, target_id=provider_id)
        owned(scope, provider_id, payload.provider_version_id)
        record = providers.transition(
            scope=scope, provider_version_id=payload.provider_version_id,
            status=ProviderStatus(payload.status), actor=identity.principal.subject,
            now=datetime.now(UTC),
            expected_status=(None if payload.expected_status is None
                             else ProviderStatus(payload.expected_status)),
        )
        set_ide_headers(response, etag=provider_etag(scope, record))
        return detail(scope, record)

    _attach_pool_shutdown(app, dispatcher)
    install_ide_routes(app, router)


__all__ = [
    "APPROVAL",
    "CONNECTION_TEST",
    "CONNECTION_TESTS",
    "PROVIDERS",
    "PROVIDER",
    "PROVIDER_VERSIONS",
    "STATUS_CHANGE",
    "BoundedProbeDispatcher",
    "register_ide_provider_routes",
]
