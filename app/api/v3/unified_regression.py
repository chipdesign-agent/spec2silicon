"""工作区 Regression 路由：授权后仅使用固定 Suite、Run Manifest 与基线。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI, Path, Query, Request
from pydantic import Field

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id, require_csrf
from app.api.v3.designs import _workspace_scope
from app.api.v3.unified_runs import IDEMPOTENCY_KEY, WORKSPACE, ManifestVersion
from app.design.ledger import RevisionLedgerStore
from app.errors import ResourceNotFoundError
from app.persistence.unified_regression import (
    BaselineKey,
    Generation,
    RegressionBaseline,
    RegressionBatch,
    RegressionCase,
    RegressionLedger,
    RegressionSuite,
    ResultPin,
    SuiteKey,
)
from app.regression.unified_evidence import RegressionSample
from app.regression.unified_service import Axis, Comparison, RegressionService
from app.security.authorization import Action
from app.security.scope import ResourceScope
from app.workflow.unified.models import Checksum, Contract, Name, StableId

_REG = f"{WORKSPACE}/regression"
_SUITE = f"{_REG}/suites/{{suite_id}}/{{suite_version}}"
_BATCH = f"{_REG}/batches/{{batch_id}}"
_RESULT = f"{_BATCH}/cases/{{case_id}}/results/{{version}}"
_BASE = f"{_REG}/baselines/{{baseline_id}}/{{baseline_version}}"
_Version = Annotated[int, Path(ge=1, le=2**31 - 1)]


class SuiteRequest(Contract):
    cases: tuple[RegressionCase, ...] = Field(min_length=1, max_length=32)


class BaselineRequest(Contract):
    batch_id: StableId
    results: dict[Name, Generation] = Field(min_length=1, max_length=32)


class CompareRequest(Contract):
    baseline: BaselineKey
    batch_id: StableId
    case_id: Name
    version: Generation
    axis: Axis


class RecordedComparison(Contract):
    comparison_sha256: Checksum
    decision: Comparison


def register_unified_regression_routes(app: FastAPI, *, ledger: RegressionLedger, service: RegressionService,
                                       revisions: RevisionLedgerStore) -> None:
    def visible_scope(
        tenant: str, project: str, workspace: str, request: Request,
        identity: Identity = Depends(get_identity), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION, request_id=request_id(request))
        return scope

    def write_scope(
        tenant: str, project: str, workspace: str, request: Request,
        identity: Identity = Depends(require_csrf), context: EnterpriseContext = Depends(get_context),
    ) -> ResourceScope:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.require_executable_workspace(
            identity.principal, scope, Action.CREATE_RUN, target_type="regression", request_id=request_id(request),
        )
        return scope

    @app.put(_SUITE)
    def put_suite(suite_id: Name, suite_version: _Version, payload: SuiteRequest,
                  scope: ResourceScope = Depends(write_scope), identity: Identity = Depends(require_csrf),
                  ) -> RegressionSuite:
        for case in payload.cases:
            revision = revisions.get_revision(scope=scope, revision_id=case.revision_id)
            if revision is None or (revision.scope, revision.design_id) != (scope, case.design_id):
                raise ResourceNotFoundError("回归用例的已提交 Revision 不存在")
        return ledger.put_suite(scope=scope, actor=identity.principal.subject,
                                suite=RegressionSuite(suite_id=suite_id, version=suite_version, cases=payload.cases))

    @app.get(_SUITE)
    def read_suite(suite_id: Name, suite_version: _Version,
                   scope: ResourceScope = Depends(visible_scope)) -> RegressionSuite:
        return ledger.get_suite(scope=scope, suite=SuiteKey(suite_id=suite_id, version=suite_version))

    @app.post(f"{_REG}/batches", status_code=202)
    def submit_batch(payload: SuiteKey, key: Annotated[str, IDEMPOTENCY_KEY],
                     scope: ResourceScope = Depends(write_scope), identity: Identity = Depends(require_csrf),
                     ) -> RegressionBatch:
        from app.security.execution_authorization import delegation
        return service.submit_batch(scope=scope, actor=identity.principal.subject, suite=payload, idempotency_key=key,
                                    authorization=delegation(identity, scope))

    @app.get(f"{_REG}/batches")
    def list_batches(scope: ResourceScope = Depends(visible_scope),
                     limit: int = Query(default=20, ge=1, le=50)) -> tuple[RegressionBatch, ...]:
        return ledger.list_batches(scope=scope, limit=limit)

    @app.get(_BATCH)
    def read_batch(batch_id: StableId, scope: ResourceScope = Depends(visible_scope)) -> RegressionBatch:
        return ledger.get_batch(scope=scope, batch_id=batch_id)

    @app.post(_RESULT)
    def capture_result(batch_id: StableId, case_id: Name, version: ManifestVersion,
                       scope: ResourceScope = Depends(write_scope)) -> ResultPin:
        return service.capture(scope=scope, batch_id=batch_id, case_id=case_id, version=version)

    @app.get(_RESULT)
    def read_result(batch_id: StableId, case_id: Name, version: ManifestVersion,
                    scope: ResourceScope = Depends(visible_scope)) -> RegressionSample:
        return service.read_result(scope=scope, batch_id=batch_id, case_id=case_id, version=version)

    @app.put(_BASE)
    def pin_baseline(baseline_id: Name, baseline_version: _Version, payload: BaselineRequest,
                     scope: ResourceScope = Depends(write_scope), identity: Identity = Depends(require_csrf),
                     ) -> RegressionBaseline:
        return service.pin_baseline(scope=scope, actor=identity.principal.subject,
                                    key=BaselineKey(baseline_id=baseline_id, version=baseline_version),
                                    batch_id=payload.batch_id, versions=payload.results)

    @app.get(_BASE)
    def read_baseline(baseline_id: Name, baseline_version: _Version,
                      scope: ResourceScope = Depends(visible_scope)) -> RegressionBaseline:
        return ledger.get_baseline(scope=scope, key=BaselineKey(baseline_id=baseline_id, version=baseline_version))

    @app.post(f"{_REG}/comparisons")
    def compare(payload: CompareRequest, scope: ResourceScope = Depends(write_scope),
                identity: Identity = Depends(require_csrf)) -> RecordedComparison:
        decision = service.compare(scope=scope, baseline=payload.baseline, batch_id=payload.batch_id,
                                   case_id=payload.case_id, version=payload.version, axis=payload.axis)
        digest = ledger.record_comparison(
            scope=scope, actor=identity.principal.subject, baseline=payload.baseline, batch_id=payload.batch_id,
            case_id=payload.case_id, version=payload.version, decision=decision.model_dump(mode="json"),
        )
        return RecordedComparison(comparison_sha256=digest, decision=decision)
