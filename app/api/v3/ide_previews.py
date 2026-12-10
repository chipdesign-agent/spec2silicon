"""Verify 预检（verification-previews）的 IDE v1 路由。

只有一个端点，而且它**什么都不写**：本模块不 import 任何 Run 提交入口，
注入的 ``VerificationPreflightService`` 也只读 Task/Plan/Workflow/Profile 与
工具探测结果。返回体里的 ``created_run`` 由域层写死为 ``false``——
这是给用户的证据，不是服务端一个可以翻转的开关（方案 §5.4）。

诚实性边界（红线 1/9）：

* 能力、许可证、资源上限的结论全部来自注入的探测函数；没注入 = ``unknown``，
  本路由不会为了让页面显示「可以跑」而补默认值；
* 旧 Plan（只有 schema 1 正文）走 legacy 分支：照样返回阻塞原因，
  而不是 404/500，也不伪造一个 Revision ID；
* 预检响应只有 ``Vary``/``Cache-Control: no-store``，**不给 ETag**：它是当下
  一次探测的快照，重取可能不同，能被条件请求缓存等于缓存一个过期的能力结论。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI, Request, Response

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
    request_id,
)
from app.api.v3.designs import WORKSPACE_DESIGNS, _workspace_scope
from app.api.v3.ide_contract import EntityId
from app.api.v3.ide_designs import set_ide_headers
from app.api.v3.ide_routing import IdeJSONResponse, install_ide_routes
from app.api.v3.ide_verification_schemas import (
    VerificationPreviewRequest,
    VerificationPreviewView,
)
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.verification.preflight_service import PreflightReport, VerificationPreflightService

PREVIEWS = f"{WORKSPACE_DESIGNS}/{{design_id}}/verification-previews"


def preview_view(report: PreflightReport) -> VerificationPreviewView:
    """域层 payload → DTO。

    这里刻意不做任何「补全」：键对不上就让校验报错，
    宁可 500 也不把缺失的判定静默变成前端可见的 ready。
    """

    return VerificationPreviewView.model_validate(report.payload())


def register_ide_preview_routes(
    app: FastAPI,
    *,
    preflight: VerificationPreflightService,
) -> None:
    """提交前的完整输入展开；只读，不创建 Run、不写任何表。"""

    router = APIRouter(tags=["IDE Verification Preview"], default_response_class=IdeJSONResponse)

    def access(request: Request, identity: Identity, context: EnterpriseContext,
               design_id: str) -> ResourceScope:
        """预检等价于「准备提交一次运行」：门槛与真实提交入口一致。"""

        params = request.path_params
        scope = _workspace_scope(context, params["tenant"], params["project"], params["workspace"])
        context.authz.authorize(
            identity.principal, scope, Action.CREATE_RUN,
            target_type="design", target_id=design_id, request_id=request_id(request),
        )
        return scope

    @router.post(PREVIEWS, response_model=VerificationPreviewView)
    def create_preview(request: Request, response: Response, design_id: EntityId,
                       payload: VerificationPreviewRequest,
                       identity: Identity = Depends(get_identity),
                       context: EnterpriseContext = Depends(get_context)
                       ) -> VerificationPreviewView:
        # 无副作用，因此用读身份（与 structure/validate 同一先例），但权限仍按 CREATE_RUN 判。
        scope = access(request, identity, context, design_id)
        report = preflight.preview(
            scope=scope, design_id=design_id, task_id=payload.task_id,
            plan_version_id=payload.plan_version_id, revision_id=payload.design_revision_id,
        )
        set_ide_headers(response)
        return preview_view(report)

    install_ide_routes(app, router)


__all__ = ["PREVIEWS", "register_ide_preview_routes"]
