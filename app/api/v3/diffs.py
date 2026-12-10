"""v3 的两个 Diff 端点（阶段十三 P1-B）。

刻意分成两条互不复用的数据路径：

* ``GET {ws}/designs/{id}/revisions/{a}/diff/{b}`` —— 比较设计**输入**，
  只读两侧 revision 快照（verify-on-read），不碰任何 run 证据；
* ``GET {ws}/regression/diff?base=&compare=`` —— 比较执行**结果**，
  只读 ``platform_run_design_bindings`` + 归档报告 + 依赖清单。

两个处理器没有共享函数、没有共享响应模型；唯一共用的 ``load_report`` 只服务于
"读归档报告"这一件事，不携带任何 revision 数据。

口径来源：``docs/design-provenance-and-revision-diff.md`` §5/§6 与
``docs/canvas-persistence-design.md`` §4.2。
"""

from __future__ import annotations

from fastapi import Depends, FastAPI, Query, Request

from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
)
from app.api.v3.designs import (
    WORKSPACE_DESIGNS,
    _authorize,
    _design,
    _design_id,
    _workspace_scope,
)
from app.api.v3.run_evidence import load_dependency, load_report
from app.design.binding import BindingStore
from app.design.diff import diff_snapshots
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import ConfigurationError, InvalidRequestError, ResourceNotFoundError
from app.models.design_diff import RevisionDiff
from app.models.regression_diff import RegressionDiff
from app.persistence.platform_db import PlatformDatabase
from app.regression.diff import RunEvidence, compare_evidence
from app.scheduling.models import JOB_ID_PATTERN
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.storage.scoped import ScopedArtifactStore

WORKSPACE_REGRESSION_DIFF = "/api/v3/workspaces/{tenant}/{project}/{workspace}/regression/diff"


def register_diff_routes(
    app: FastAPI,
    *,
    database: PlatformDatabase | None = None,
    artifacts: ArtifactStore | None = None,
    store: DesignStore | None = None,
    service: DesignService | None = None,
    bindings: BindingStore | None = None,
) -> None:
    """挂载两个 Diff 路由；形参仅作为测试注入点。"""

    if store is None:
        if database is None:
            raise ConfigurationError("Diff 路由缺少平台库配置", mode="enterprise")
        store = DesignStore(database)
    if service is None:
        if artifacts is None:
            raise ConfigurationError("Diff 路由缺少 ArtifactStore", mode="enterprise")
        service = DesignService(store, artifacts)
    if bindings is None:
        if database is None:
            raise ConfigurationError("Regression Diff 缺少平台库配置", mode="enterprise")
        bindings = BindingStore(database)

    @app.get(
        f"{WORKSPACE_DESIGNS}/{{design_id}}/revisions/{{base_revision_id}}/diff/{{compare_revision_id}}",
        response_model=RevisionDiff,
    )
    def revision_diff(
        tenant: str,
        project: str,
        workspace: str,
        design_id: str,
        base_revision_id: str,
        compare_revision_id: str,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> RevisionDiff:
        scope = _workspace_scope(context, tenant, project, workspace)
        _design_id(design_id)
        _design_id(base_revision_id, field="base_revision_id")
        _design_id(compare_revision_id, field="compare_revision_id")
        _authorize(identity, context, scope, Action.READ, "design", design_id, request)
        _design(store, scope, design_id)
        left = service.read_revision(scope=scope, revision_id=base_revision_id)
        right = service.read_revision(scope=scope, revision_id=compare_revision_id)
        for snapshot in (left, right):
            if snapshot.revision.design_id != design_id:
                raise ResourceNotFoundError(
                    "revision 不属于该设计", revision_id=snapshot.revision.design_revision_id
                )
        return diff_snapshots(left, right)

    @app.get(WORKSPACE_REGRESSION_DIFF, response_model=RegressionDiff)
    def regression_diff(
        tenant: str,
        project: str,
        workspace: str,
        request: Request,
        base: str = Query(min_length=1, max_length=128),
        compare: str = Query(min_length=1, max_length=128),
        attempt_base: int = Query(default=1, ge=1, le=999),
        attempt_compare: int = Query(default=1, ge=1, le=999),
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
    ) -> RegressionDiff:
        scope = _workspace_scope(context, tenant, project, workspace)
        _run_id(base)
        _run_id(compare)
        _authorize(identity, context, scope, Action.READ, "run", base, request)
        _authorize(identity, context, scope, Action.READ, "run", compare, request)
        left = _evidence(context, scope, base, attempt_base, bindings)
        right = _evidence(context, scope, compare, attempt_compare, bindings)
        return compare_evidence(left, right)


# --------------------------------------------------------------------------- 内部工具


def _run_id(value: str) -> str:
    candidate = (value or "").strip()
    if not JOB_ID_PATTERN.match(candidate):
        raise InvalidRequestError("run_id 非法", value=value)
    return candidate


def _evidence(
    context: EnterpriseContext,
    scope: ResourceScope,
    base_run_id: str,
    attempt: int,
    bindings: BindingStore,
) -> RunEvidence:
    """一份 run 的比较输入：绑定行（可缺）+ 归档报告 + 依赖清单。"""

    scoped = ScopedArtifactStore(
        context.artifacts, scope=scope, base_run_id=base_run_id, attempt=attempt
    )
    report = load_report(scoped)
    dependency = load_dependency(scoped, report)
    binding = bindings.get(run_id=base_run_id, scope=scope)
    return RunEvidence(
        run_id=base_run_id,
        attempt=attempt,
        report=report,
        binding=binding,
        dependency=dependency,
    )


__all__ = ["WORKSPACE_REGRESSION_DIFF", "register_diff_routes"]
