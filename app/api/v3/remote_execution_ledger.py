"""Read-only, workspace-scoped projection of the durable remote execution ledger."""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, FastAPI, Request, Query
from pydantic import Field

from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity, request_id
from app.api.v3.designs import _workspace_scope
from app.errors import ResourceNotFoundError
from app.persistence.platform_db import PlatformDatabase
from app.security.authorization import Action
from app.security.redaction import redact_text
from app.verification.execution_models import RemoteExecutionRecord
from app.verification.execution_store import RemoteExecutionStore
from app.workflow.unified.models import Contract, StableId
from app.workflow.unified.runs import LogicalRunStore


class LedgerToolView(Contract):
    name: str
    version: str
    adapter: str
    parser: str


class LedgerReceiptView(Contract):
    seq: int = Field(ge=1)
    kind: str
    outcome: str
    occurred_at: datetime
    detail: str
    request_digest: str
    response_digest: str
    evidence_digest: str | None = None
    tool: LedgerToolView | None = None


class LedgerLeaseView(Contract):
    state: str
    fencing_token: int = Field(ge=1)
    heartbeat_at: datetime
    expires_at: datetime
    released_at: datetime | None = None


class LedgerIdentityView(Contract):
    design: str
    top: str
    entry_file: str
    timeout_s: float
    expected_tests: int | None = None


class RemoteExecutionView(Contract):
    execution_id: StableId
    run_id: StableId
    stage_id: str
    attempt_id: StableId
    provider_version_id: StableId
    state: str
    outcome_code: str | None = None
    remote_job_suffix: str | None = None
    identity: LedgerIdentityView
    idempotency_key_sha256: str
    input_digest: str
    attempt_identity: str
    result_digest: str | None = None
    fencing_token: int = Field(ge=1)
    submitted_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None
    lease: LedgerLeaseView | None = None
    receipts: tuple[LedgerReceiptView, ...]


class RemoteExecutionLedgerView(Contract):
    run_id: StableId
    observed_at: datetime
    items: tuple[RemoteExecutionView, ...]


def _job_suffix(value: str | None) -> str | None:
    if value is None:
        return None
    # Provider job references are opaque external identifiers. The UI only
    # needs a stable suffix to correlate a job without exposing the full value.
    return value[-8:]


def _execution_view(store: RemoteExecutionStore, record: RemoteExecutionRecord) -> RemoteExecutionView:
    receipts = store.list_receipts(scope=record.scope, execution_id=record.execution_id, limit=100)
    lease = store.get_lease(scope=record.scope, execution_id=record.execution_id)
    return RemoteExecutionView(
        execution_id=record.execution_id,
        run_id=record.run_id,
        stage_id=record.stage_id,
        attempt_id=record.attempt_id,
        provider_version_id=record.provider_version_id,
        state=record.state.value,
        outcome_code=None if record.outcome_code is None else record.outcome_code.value,
        remote_job_suffix=_job_suffix(record.remote_job_id),
        identity=LedgerIdentityView(
            design=record.identity.design,
            top=record.identity.top,
            entry_file=record.identity.entry_file,
            timeout_s=record.identity.timeout_s,
            expected_tests=record.identity.expected_tests,
        ),
        idempotency_key_sha256=record.idempotency_key_sha256,
        input_digest=record.input_digest,
        attempt_identity=record.attempt_identity,
        result_digest=record.result_digest,
        fencing_token=record.fencing_token,
        submitted_at=record.submitted_at,
        updated_at=record.updated_at,
        finished_at=record.finished_at,
        lease=None if lease is None else LedgerLeaseView(
            state=lease.state.value,
            fencing_token=lease.fencing_token,
            heartbeat_at=lease.heartbeat_at,
            expires_at=lease.expires_at,
            released_at=lease.released_at,
        ),
        receipts=tuple(
            LedgerReceiptView(
                seq=item.seq,
                kind=item.receipt.kind,
                outcome=item.receipt.outcome.value,
                occurred_at=item.receipt.occurred_at,
                detail=redact_text(item.receipt.detail),
                request_digest=item.request_digest,
                response_digest=item.response_digest,
                evidence_digest=item.receipt.evidence_digest,
                tool=None if item.receipt.tool is None else LedgerToolView(
                    name=item.receipt.tool.name,
                    version=item.receipt.tool.version,
                    adapter=item.receipt.tool.adapter,
                    parser=item.receipt.tool.parser,
                ),
            )
            for item in reversed(receipts)
        ),
    )


def register_remote_execution_ledger_routes(
    app: FastAPI, *, database: PlatformDatabase, runs: LogicalRunStore,
) -> None:
    """Expose only a redacted projection; receipt payloads and session IDs stay private."""
    store = RemoteExecutionStore(database)
    path = "/api/v3/workspaces/{tenant}/{project}/{workspace}/runs/{run_id}/execution-ledger"

    @app.get(path, response_model=RemoteExecutionLedgerView)
    def execution_ledger(
        tenant: str,
        project: str,
        workspace: str,
        run_id: StableId,
        request: Request,
        identity: Identity = Depends(get_identity),
        context: EnterpriseContext = Depends(get_context),
        limit: int = Query(default=50, ge=1, le=100),
    ) -> RemoteExecutionLedgerView:
        scope = _workspace_scope(context, tenant, project, workspace)
        context.authz.authorize(identity.principal, scope, Action.VIEW_EXECUTION,
                                request_id=request_id(request))
        run = runs.get(scope=scope, run_id=run_id)
        if run is None:
            raise ResourceNotFoundError("Logical Run does not exist")
        records = store.list_for_run(scope=scope, run_id=run_id, limit=limit)
        return RemoteExecutionLedgerView(
            run_id=run_id,
            observed_at=datetime.now(UTC),
            items=tuple(_execution_view(store, record) for record in reversed(records)),
        )
