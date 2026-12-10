"""P4-5：typed receipts 服务层的故障注入用例。

这里盯的是**编排不许越过的线**（方案 §5.4 第 164/165 行、§7.2）：

* 一条 attempt 只有一个远程作业：重复提交必须命中已有行，且**一次请求都不发**；
* 提交超时/桥侧异常落成 ``uncertain``，不是 ``failed``——把网络中断写成失败会诱发
  第二次提交，从而在 provider 侧造出两个作业；
* 证据必须可归因：``collect`` 带回的报告查不到已批准工具身份时不得写 ``succeeded``；
* 回显身份不符（别人的作业）不得采用；回执指向别的作业被存储层拒绝；
* 终态不可回退：迟到的 collect 只追加回执；
* 租约被他人接管后 fence 递增，旧 Worker 的写入全部撞墙；
* 本地回执的身份只能来自真实容器台账，台账为空就明确拒绝。

SQL 语义（``UNIQUE(attempt_id)``、``UNIQUE(execution_id,seq)``、``FOR UPDATE``、
fence 的 CAS UPDATE）由 :class:`FakeStore` 按 :mod:`app.verification.execution_store`
的同名规则复刻，真实数据库上的行为在
``tests/integration/test_eda_executions_mysql.py`` 覆盖。假件是手写的，不用
``Mock``：它必须像真存储一样拒绝不合规则的写入，否则故障注入就失去意义。
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.protocols.models import (
    EndpointApproval,
    EndpointState,
    EndpointTarget,
    ProtocolKind,
)
from app.security.scope import ResourceScope
from app.tools.eda.remote_adapter import (
    AdapterStatus,
    CancelResult,
    CollectResult,
    ProviderContext,
    QueryResult,
    RecoverResult,
    RemoteFile,
    SubmitRequest,
    SubmitResult,
)
from app.verification.execution_models import (
    TERMINAL_STATES,
    ExecutionLease,
    ExecutionReceiptRow,
    ExecutionState,
    LeaseState,
    ReceiptTool,
    ReconcileHint,
    RemoteExecutionRecord,
    SubmitIdentity,
    container_execution_id,
    digest_idempotency_key,
    receipt_payload,
    receipt_row_digest,
    state_allows,
    submit_identity_of,
)
from app.verification.execution_service import (
    ExecutionOutcome,
    RemoteExecutionService,
    files_digest,
)
from app.verification.execution_store import _hint_for
from app.verification.provider_models import (
    DiscoveredTool,
    LicenseState,
    ProviderStatus,
    ProviderVersionRecord,
    RemoteProviderSpec,
)
from app.workflow.unified.models import StageKind

TENANT = "acme"
ACTOR = "worker-1"
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
#: resume 的“现在”必须晚于写入时间；机钟与 NOW 无关，这里显式传而不是依赖当前时间。
LATER = NOW + timedelta(minutes=5)
SCOPE = ResourceScope.tenant_scope(TENANT)
ENDPOINT_ID = "acme-eda"
URI = "https://eda.example.com:443/bridge"
RUN_ID = "11" * 16
ATTEMPT_ID = "22" * 16
PROVIDER_VERSION = "33" * 16
STAGE_ID = "simulation"
JOB = "job-77"
IDEMPOTENCY = "idem-2026-12-05-0001"
#: 已批准的 adapter/parser 组合；不在白名单里的组合永远查不到工具身份。
REPORT = "results.xml"


def digest(seed: str) -> str:
    return text_bundle_digest({"seed": seed})


def approval() -> EndpointApproval:
    return EndpointApproval(
        endpoint_id=ENDPOINT_ID, protocol=ProtocolKind.MCP, scope=SCOPE,
        target=EndpointTarget(scheme="https", host="eda.example.com", port=443, path="/bridge"),
        state=EndpointState.APPROVED, requested_by=ACTOR, approved_by="user:bob",
        approved_at=NOW, expires_at=None, note="测试端点", created_at=NOW, updated_at=NOW,
    )


def provider_record(
    *, report: str = REPORT, adapter: str = "cocotb", parser: str = "results-xml",
    version: str = "U-2023.03",
) -> ProviderVersionRecord:
    spec = RemoteProviderSpec.model_validate({
        "vendor": "vcs", "protocol": "mcp", "adapter_version": "bridge-1",
        "endpoint_id": ENDPOINT_ID, "endpoint": URI, "secret_ref": "eda-bridge",
    })
    granted = DiscoveredTool(
        name="vcs", version=version, adapter=adapter, parser=parser,
        stages=(StageKind.SIMULATION,), native_report=report,
        license_state=LicenseState.AVAILABLE,
    )
    return ProviderVersionRecord(
        provider_version_id=PROVIDER_VERSION, tenant_id=TENANT, provider_id="eda-acme",
        scope=SCOPE, version=1, spec=spec, status=ProviderStatus.ACTIVE,
        capabilities={
            "schema": 1, "vendor": "vcs", "protocol": "mcp",
            "granted": [StageKind.SIMULATION.value], "tools": [granted.model_dump(mode="json")],
            "source_probe_id": "probe-1", "capability_digest": digest("caps"),
            "approved_by": "user:bob", "license_state": LicenseState.AVAILABLE.value,
        },
        checksum=digest("row"), created_by=ACTOR, created_at=NOW,
    )


def submit_request(**overrides: object) -> SubmitRequest:
    base: dict[str, Any] = {
        "design": "counter", "top": "counter_top", "entry_file": "counter.sv",
        "bundle_digest": digest("bundle"), "verification_digest": digest("verify"),
        "input_digest": digest("input"), "attempt_identity": digest(ATTEMPT_ID),
        "fencing_token": 1, "idempotency_key": IDEMPOTENCY, "timeout_s": 600.0,
        "expected_tests": 12,
    }
    base.update(overrides)
    return SubmitRequest.model_validate(base)


def remote_file(name: str = REPORT, body: str = "<testsuite/>") -> RemoteFile:
    """带正文的远程产物；checksum 必须是正文的裸 sha256，模型会自己对账。"""

    return RemoteFile.model_validate({
        "name": name, "content": body,
        "checksum": "sha256:" + hashlib.sha256(body.encode()).hexdigest(),
    })


def tool_label(receipt: ExecutionReceiptRow) -> str:
    assert receipt.receipt.tool is not None
    return f"{receipt.receipt.tool.name}@{receipt.receipt.tool.version}/{receipt.receipt.tool.parser}"


# --------------------------------------------------------------------- 假件


class FakeAdapter:
    """按脚本回话的桥：每次调用取该动作队列里的第一项，队列空时用默认值。"""

    def __init__(self, **scripts: list[Any]) -> None:
        self.scripts: dict[str, list[Any]] = {key: list(value) for key, value in scripts.items()}
        self.calls: list[str] = []

    def _take(self, action: str, default: Any) -> Any:
        self.calls.append(action)
        queued = self.scripts.get(action) or []
        if not queued:
            return default
        item = queued.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def count(self, action: str) -> int:
        return sum(1 for item in self.calls if item == action)

    def submit(self, ctx: ProviderContext, request: SubmitRequest) -> SubmitResult:
        del ctx, request
        return self._take("submit", SubmitResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                                 echoed_identity=digest(ATTEMPT_ID)))

    def query(self, ctx: ProviderContext, remote_job_id: str) -> QueryResult:
        del ctx
        return self._take("query", QueryResult(status=AdapterStatus.OK, remote_job_id=remote_job_id,
                                               state="running"))

    def cancel(self, ctx: ProviderContext, remote_job_id: str) -> CancelResult:
        del ctx
        return self._take("cancel", CancelResult(status=AdapterStatus.OK,
                                                 remote_job_id=remote_job_id, cancelled=True))

    def collect(self, ctx: ProviderContext, remote_job_id: str,
                *, expected_names: tuple[str, ...] = ()) -> CollectResult:
        del ctx, expected_names
        return self._take("collect", CollectResult(status=AdapterStatus.OK,
                                                   remote_job_id=remote_job_id,
                                                   files=(remote_file(),),
                                                   echoed_input_digest=digest("input")))

    def recover(self, ctx: ProviderContext, *, idempotency_key: str,
                attempt_identity: str) -> RecoverResult:
        del ctx, idempotency_key, attempt_identity
        return self._take("recover", RecoverResult(status=AdapterStatus.OK, jobs=(), reconciled=True))


class FakeProviders:
    """只提供 ``execution_context``：绑定复核发生在 provider 服务里。"""

    def __init__(
        self, record: ProviderVersionRecord | None = None, *,
        adapter: FakeAdapter | None = None, error: Exception | None = None,
    ) -> None:
        self.record = record if record is not None else provider_record()
        self.adapter = adapter if adapter is not None else FakeAdapter()
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def execution_context(
        self, *, scope: ResourceScope, provider_version_id: str, stage: StageKind, now: datetime
    ) -> tuple[ProviderVersionRecord, ProviderContext, FakeAdapter]:
        del now
        self.calls.append((provider_version_id, str(stage)))
        if self.error is not None:
            raise self.error
        ctx = ProviderContext(
            tenant_id=scope.tenant, provider_id="eda-acme",
            provider_version_id=provider_version_id, spec=self.record.spec,
            approval=approval(), protocol=ProtocolKind.MCP,
        )
        return self.record, ctx, self.adapter


class FakeStore:
    """按真实 store 的规则复刻的内存实现：fence、唯一键、终态、回执父行校验都在。"""

    def __init__(self) -> None:
        self.executions: dict[str, RemoteExecutionRecord] = {}
        self.receipts: list[ExecutionReceiptRow] = []
        self.leases: dict[str, ExecutionLease] = {}
        self.ledger: tuple[dict[str, Any], ...] = ()
        self.writes: list[str] = []
        self._counter = 0

    # ---------------------------------------------------------- 基础

    def new_id(self) -> str:
        self._counter += 1
        return f"{self._counter:032x}"

    def put(self, record: RemoteExecutionRecord) -> RemoteExecutionRecord:
        self.executions[record.execution_id] = record
        return record

    def get(self, *, scope: ResourceScope, execution_id: str) -> RemoteExecutionRecord | None:
        row = self.executions.get(execution_id)
        return None if row is None or row.scope.scope_key != scope.scope_key else row

    def require(self, *, scope: ResourceScope, execution_id: str) -> RemoteExecutionRecord:
        row = self.get(scope=scope, execution_id=execution_id)
        if row is None:
            raise ResourceNotFoundError("远程执行不存在", execution_id=execution_id)
        return row

    def find_by_attempt(
        self, *, scope: ResourceScope, attempt_id: str
    ) -> RemoteExecutionRecord | None:
        return next((row for row in self.executions.values()
                     if row.attempt_id == attempt_id and row.scope.scope_key == scope.scope_key),
                    None)

    def container_ledger(self, *, scope: ResourceScope, attempt_id: str) -> tuple[dict[str, Any], ...]:
        del scope, attempt_id
        return self.ledger

    def list_receipts(
        self, *, scope: ResourceScope, execution_id: str, kind: str | None = None, limit: int = 50
    ) -> tuple[ExecutionReceiptRow, ...]:
        rows = [row for row in self.receipts
                if row.execution_id == execution_id and row.scope.scope_key == scope.scope_key
                and (kind is None or row.receipt.kind == kind)]
        rows.sort(key=lambda item: item.seq, reverse=True)
        return tuple(rows[:limit])

    def get_lease(self, *, scope: ResourceScope, execution_id: str) -> ExecutionLease | None:
        del scope
        return self.leases.get(execution_id)

    # ---------------------------------------------------------- 写入

    def begin(
        self, *, scope: ResourceScope, run_id: str, stage_id: str, attempt_id: str,
        provider_version_id: str, identity: SubmitIdentity, input_digest: str,
        attempt_identity: str, fencing_token: int, now: datetime,
    ) -> tuple[RemoteExecutionRecord, bool]:
        existing = self.find_by_attempt(scope=scope, attempt_id=attempt_id)
        if existing is not None:
            if existing.provider_version_id != provider_version_id:
                raise ConflictError("该 attempt 已绑定到别的 provider 版本，不能改投")
            if existing.input_digest != input_digest \
                    or existing.attempt_identity != attempt_identity:
                raise ArtifactIntegrityError("该 attempt 的输入或身份与已登记执行不一致")
            if existing.fencing_token != fencing_token:
                raise ConflictError("该 attempt 已由当前 fence 登记，传入的 fence 已过期")
            self.writes.append("begin:replay")
            return existing, False
        record = RemoteExecutionRecord(
            execution_id=self.new_id(), scope=scope, run_id=run_id, stage_id=stage_id,
            attempt_id=attempt_id, provider_version_id=provider_version_id,
            state=ExecutionState.SUBMITTED, identity=identity, transport="remote_provider",
            remote_job_id=None,
            idempotency_key_sha256=digest_idempotency_key(identity.idempotency_key),
            input_digest=input_digest, attempt_identity=attempt_identity,
            fencing_token=fencing_token, outcome_code=None, result_digest=None,
            submitted_at=now, updated_at=now, finished_at=None,
        )
        self.writes.append("begin")
        return self.put(record), True

    def attach_job(
        self, *, scope: ResourceScope, execution_id: str, remote_job_id: str,
        fencing_token: int, now: datetime,
    ) -> RemoteExecutionRecord:
        current = self.require(scope=scope, execution_id=execution_id)
        self.writes.append("attach_job")
        if current.fencing_token != fencing_token:
            raise ConflictError("fence 已失效，拒绝回写作业身份")
        if current.terminal:
            raise ConflictError("执行已终结，不再改写作业身份")
        held = current.remote_job_id
        if held is not None:
            if held != remote_job_id:
                raise ConflictError("该执行已绑定别的远程作业", remote_job_id=held)
            return current
        return self.put(replace(current, remote_job_id=remote_job_id, updated_at=now))

    def advance(
        self, *, scope: ResourceScope, execution_id: str, state: ExecutionState,
        fencing_token: int, outcome: AdapterStatus | None = None, result_digest: str | None = None,
        now: datetime,
    ) -> RemoteExecutionRecord:
        current = self.require(scope=scope, execution_id=execution_id)
        self.writes.append(f"advance:{state.value}")
        if current.fencing_token != fencing_token:
            raise ConflictError("fence 已失效，迟到的 Worker 不能改写执行状态")
        if current.state is state and current.outcome_code is outcome \
                and current.result_digest == result_digest:
            return current
        if current.terminal:
            raise ConflictError("执行已进入终态，迟到结论只能另开回执")
        if not state_allows(current.state, state):
            raise ConflictError("不允许的状态迁移")
        if state is ExecutionState.SUCCEEDED and (
            current.remote_job_id is None or result_digest is None or outcome is not AdapterStatus.OK
        ):
            raise InvalidRequestError("成功必须带结果摘要且结论为 ok")
        updated = self.put(replace(
            current, state=state, outcome_code=outcome, result_digest=result_digest,
            updated_at=now, finished_at=now if state in TERMINAL_STATES else None,
        ))
        if state in TERMINAL_STATES:
            lease = self.leases.get(execution_id)
            if lease is not None and lease.state is LeaseState.HELD:
                self.leases[execution_id] = replace(lease, state=LeaseState.RELEASED,
                                                    released_at=now)
        return updated

    def append_receipt(
        self, *, scope: ResourceScope, execution_id: str, receipt: Any, request_digest: str,
        response_digest: str, actor: str,
    ) -> ExecutionReceiptRow:
        if container_execution_id(receipt) is not None:
            raise InvalidRequestError("本地容器回执不落远程执行表，请走容器台账")
        parent = self.require(scope=scope, execution_id=execution_id)
        if receipt.execution_id != parent.execution_id:
            raise InvalidRequestError("回执引用的执行与父行不符")
        if receipt.provider_version_id != parent.provider_version_id:
            raise ArtifactIntegrityError("回执的 provider 版本与执行行不一致")
        if receipt.input_digest != parent.input_digest:
            raise ArtifactIntegrityError("回执的输入摘要与执行行不一致")
        if parent.remote_job_id is not None and receipt.remote_job_id != parent.remote_job_id:
            raise ConflictError("回执指向别的远程作业", remote_job_id=parent.remote_job_id)
        if parent.remote_job_id is None and receipt.kind not in {"submit", "recover"}:
            raise ConflictError("执行还没拿到远程作业身份，只能先登记 submit/recover 回执")
        payload = receipt_payload(receipt)
        row = ExecutionReceiptRow(
            receipt_id=self.new_id(), execution_id=execution_id, run_id=parent.run_id,
            stage_id=parent.stage_id,
            seq=1 + sum(1 for item in self.receipts if item.execution_id == execution_id),
            scope=scope, receipt=receipt, request_digest=request_digest,
            response_digest=response_digest, actor=actor,
            payload_checksum=receipt_row_digest(payload),
        )
        self.receipts.append(row)
        self.writes.append(f"receipt:{receipt.kind}")
        return row

    # ---------------------------------------------------------- 租约

    def acquire_lease(
        self, *, scope: ResourceScope, execution_id: str, worker_id: str, session_id: str,
        expected_fence: int | None = None, ttl_s: int = 900, now: datetime,
    ) -> ExecutionLease:
        current = self.require(scope=scope, execution_id=execution_id)
        if current.terminal:
            raise ConflictError("执行已终结，无需租约")
        if expected_fence is not None and expected_fence != current.fencing_token:
            raise ConflictError("观察到的 fence 已过期")
        lease = self.leases.get(execution_id)
        fencing = current.fencing_token
        if lease is not None and lease.session_id != session_id:
            if lease.state is LeaseState.HELD and lease.expires_at > now:
                raise ConflictError("该远程执行正由其他会话收尾", worker_id=lease.worker_id)
            fencing = current.fencing_token + 1
            current = self.put(replace(current, fencing_token=fencing, updated_at=now))
        self.writes.append("acquire_lease")
        held = ExecutionLease(
            execution_id=execution_id, scope=scope, run_id=current.run_id,
            stage_id=current.stage_id, attempt_id=current.attempt_id, worker_id=worker_id,
            session_id=session_id, fencing_token=fencing, state=LeaseState.HELD,
            heartbeat_at=now, expires_at=now + timedelta(seconds=ttl_s), released_at=None,
        )
        self.leases[execution_id] = held
        return held

    def heartbeat_lease(
        self, *, scope: ResourceScope, execution_id: str, session_id: str, fencing_token: int,
        ttl_s: int = 900, now: datetime,
    ) -> ExecutionLease:
        del scope
        lease = self.leases.get(execution_id)
        if lease is None or lease.session_id != session_id \
                or lease.fencing_token != fencing_token or lease.state is not LeaseState.HELD:
            raise ConflictError("租约已不属于该会话", execution_id=execution_id)
        renewed = replace(lease, heartbeat_at=now, expires_at=now + timedelta(seconds=ttl_s))
        self.leases[execution_id] = renewed
        return renewed

    def release_lease(
        self, *, scope: ResourceScope, execution_id: str, session_id: str, fencing_token: int,
        state: LeaseState = LeaseState.RELEASED, now: datetime,
    ) -> ExecutionLease:
        if state not in {LeaseState.RELEASED, LeaseState.EXPIRED}:
            raise InvalidRequestError("释放租约只能落到 released/expired")
        current = self.require(scope=scope, execution_id=execution_id)
        if current.fencing_token != fencing_token:
            raise ConflictError("fence 已失效，不能替别人释放租约")
        lease = self.leases.get(execution_id)
        if lease is None or lease.session_id != session_id:
            raise ConflictError("租约不在此会话手中", execution_id=execution_id)
        if lease.state is not LeaseState.HELD:
            return lease
        released = replace(lease, state=state, released_at=now)
        self.leases[execution_id] = released
        return released

    def expire_leases(self, *, scope: ResourceScope, now: datetime) -> int:
        del scope
        expired = 0
        for key, lease in list(self.leases.items()):
            if lease.state is LeaseState.HELD and lease.expires_at <= now:
                self.leases[key] = replace(lease, state=LeaseState.EXPIRED)
                expired += 1
        return expired

    def open_executions(
        self, *, scope: ResourceScope, now: datetime, older_than_s: int = 0,
        exclude_session: str | None = None, limit: int = 50,
    ) -> tuple[ReconcileHint, ...]:
        hints: list[ReconcileHint] = []
        rows = sorted(
            (row for row in self.executions.values()
             if row.scope.scope_key == scope.scope_key and not row.terminal
             and row.updated_at <= now + timedelta(seconds=1)),
            key=lambda item: (item.updated_at, item.execution_id),
        )
        for record in rows[:limit]:
            lease = self.leases.get(record.execution_id)
            if (lease is not None and lease.state is LeaseState.HELD
                    and lease.expires_at > now and lease.session_id != exclude_session):
                hints.append(ReconcileHint(execution=record, action="stop",
                                           reason=f"租约仍由会话 {lease.session_id} 持有"))
                continue
            hints.append(_hint_for(record))
        return tuple(hints)


def make_service(
    adapter: FakeAdapter | None = None, *, providers: FakeProviders | None = None,
    store: FakeStore | None = None,
) -> tuple[RemoteExecutionService, FakeStore, FakeAdapter]:
    bucket = store if store is not None else FakeStore()
    hosts = providers if providers is not None else FakeProviders()
    bridge = adapter if adapter is not None else hosts.adapter
    hosts.adapter = bridge
    return RemoteExecutionService(store=bucket, providers=hosts), bucket, bridge


def seeded(
    adapter: FakeAdapter | None = None, **kwargs: Any
) -> tuple[RemoteExecutionService, FakeStore, FakeAdapter, ExecutionOutcome]:
    """先把一次提交走完，再让用例接着驱动后续动作。"""

    service, store, bridge = make_service(adapter, **kwargs)
    outcome = service.submit(
        scope=SCOPE, run_id=RUN_ID, stage_id=STAGE_ID, attempt_id=ATTEMPT_ID,
        provider_version_id=PROVIDER_VERSION, stage=StageKind.SIMULATION,
        request=submit_request(), fencing_token=1, actor=ACTOR, now=NOW,
    )
    return service, store, bridge, outcome


# --------------------------------------------------------------------- 动作参数


def do_submit(
    service: RemoteExecutionService, *, fence: int = 1, request: SubmitRequest | None = None,
    at: datetime = NOW, attempt: str = ATTEMPT_ID, provider: str = PROVIDER_VERSION,
) -> ExecutionOutcome:
    return service.submit(
        scope=SCOPE, run_id=RUN_ID, stage_id=STAGE_ID, attempt_id=attempt,
        provider_version_id=provider, stage=StageKind.SIMULATION,
        request=request or submit_request(), fencing_token=fence, actor=ACTOR, now=at,
    )


def do_query(
    service: RemoteExecutionService, execution_id: str, *, fence: int = 1, at: datetime = NOW,
) -> ExecutionOutcome:
    return service.query(scope=SCOPE, execution_id=execution_id, stage=StageKind.SIMULATION,
                         fencing_token=fence, actor=ACTOR, now=at)


def do_collect(
    service: RemoteExecutionService, execution_id: str, *, fence: int = 1, at: datetime = NOW,
    expected: tuple[str, ...] = (),
) -> ExecutionOutcome:
    return service.collect(scope=SCOPE, execution_id=execution_id, stage=StageKind.SIMULATION,
                           fencing_token=fence, actor=ACTOR, expected_names=expected, now=at)


def do_cancel(
    service: RemoteExecutionService, execution_id: str, *, fence: int = 1, at: datetime = NOW,
) -> ExecutionOutcome:
    return service.cancel(scope=SCOPE, execution_id=execution_id, stage=StageKind.SIMULATION,
                          fencing_token=fence, actor=ACTOR, now=at)


def do_reconcile(
    service: RemoteExecutionService, execution_id: str, *, fence: int = 1, at: datetime = NOW,
) -> ExecutionOutcome:
    return service.reconcile(scope=SCOPE, execution_id=execution_id, stage=StageKind.SIMULATION,
                             fencing_token=fence, actor=ACTOR, now=at)


def orphan(store: FakeStore, *, at: datetime = NOW, fence: int = 1) -> RemoteExecutionRecord:
    """造一条"已登记但桥侧从没回过话"的执行：Worker 崩溃后的真实形状。"""

    record, created = store.begin(
        scope=SCOPE, run_id=RUN_ID, stage_id=STAGE_ID, attempt_id=ATTEMPT_ID,
        provider_version_id=PROVIDER_VERSION, identity=submit_identity_of(submit_request()),
        input_digest=digest("input"), attempt_identity=digest(ATTEMPT_ID),
        fencing_token=fence, now=at,
    )
    assert created and record.remote_job_id is None
    return record


# --------------------------------------------------------------------- 提交


def test_submit_registers_job_and_one_receipt() -> None:
    service, store, bridge = make_service()
    outcome = do_submit(service)
    assert outcome.state is ExecutionState.SUBMITTED
    assert outcome.record.remote_job_id == JOB
    assert outcome.record.finished_at is None
    assert bridge.count("submit") == 1
    assert len(store.executions) == 1
    assert len(outcome.receipts) == 1
    row = outcome.receipts[0]
    assert row.receipt.kind == "submit" and row.receipt.outcome is AdapterStatus.OK
    assert row.receipt.remote_job_id == JOB
    assert row.receipt.evidence_digest is None and row.receipt.tool is None
    assert row.payload_checksum == receipt_row_digest(receipt_payload(row.receipt))
    assert row.seq == 1 and row.actor == ACTOR


def test_submit_replay_never_touches_bridge() -> None:
    service, store, bridge, first = seeded()
    again = do_submit(service, at=NOW + timedelta(seconds=5))
    assert bridge.count("submit") == 1
    assert bridge.count("recover") == 0
    assert again.record.execution_id == first.record.execution_id
    assert again.receipts == ()
    assert len(store.executions) == 1


def test_orphan_attempt_is_reconciled_instead_of_resubmitted() -> None:
    adapter = FakeAdapter(recover=[RecoverResult(status=AdapterStatus.OK, reconciled=True,
                                                 jobs=(QueryResult(status=AdapterStatus.OK,
                                                                    remote_job_id=JOB,
                                                                    state="running"),))])
    service, store, bridge = make_service(adapter)
    record = orphan(store)
    outcome = do_submit(service)
    assert bridge.count("submit") == 0
    assert bridge.count("recover") == 1
    assert outcome.record.execution_id == record.execution_id
    assert outcome.record.remote_job_id == JOB
    assert outcome.state is ExecutionState.RUNNING
    assert len(store.executions) == 1


def test_submit_timeout_never_creates_second_job() -> None:
    adapter = FakeAdapter(submit=[SubmitResult(status=AdapterStatus.UNCERTAIN,
                                               detail="提交超时，桥侧没有回复")])
    service, store, bridge = make_service(adapter)
    outcome = do_submit(service)
    assert bridge.count("submit") == 1
    assert len(store.executions) == 1
    assert outcome.state is ExecutionState.UNCERTAIN
    assert outcome.record.remote_job_id is None
    assert outcome.record.outcome_code is AdapterStatus.UNCERTAIN
    #: 超时不是终态：还欠一次回查，不能被当成"已经失败"。
    assert outcome.record.finished_at is None
    assert outcome.receipts[0].receipt.kind == "submit"


def test_submit_timeout_with_job_keeps_job_and_uncertainty() -> None:
    adapter = FakeAdapter(submit=[SubmitResult(status=AdapterStatus.UNCERTAIN, remote_job_id=JOB,
                                               detail="已入队但状态未知")])
    service, store, _ = make_service(adapter)
    outcome = do_submit(service)
    assert outcome.record.remote_job_id == JOB
    assert outcome.state is ExecutionState.UNCERTAIN
    assert outcome.receipts[0].receipt.remote_job_id == JOB
    assert store.executions[outcome.record.execution_id].finished_at is None


def test_submit_refusal_keeps_not_installed_cause() -> None:
    adapter = FakeAdapter(submit=[SubmitResult(status=AdapterStatus.NOT_INSTALLED,
                                               detail="桥侧没有装 verilator")])
    service, _, _ = make_service(adapter)
    outcome = do_submit(service)
    assert outcome.state is ExecutionState.FAILED
    #: NOT_INSTALLED 不许被洗成 FAILED：排查方向完全不同。
    assert outcome.record.outcome_code is AdapterStatus.NOT_INSTALLED
    assert outcome.receipts[0].receipt.outcome is AdapterStatus.NOT_INSTALLED
    assert outcome.record.finished_at is not None


def test_submit_rejects_foreign_echoed_identity_without_adopting_job() -> None:
    adapter = FakeAdapter(submit=[SubmitResult(status=AdapterStatus.OK, remote_job_id="job-other",
                                               echoed_identity=digest("someone-else"))])
    service, store, _ = make_service(adapter)
    outcome = do_submit(service)
    assert outcome.record.remote_job_id is None
    assert outcome.state is ExecutionState.UNCERTAIN
    row = outcome.receipts[0]
    assert row.receipt.outcome is AdapterStatus.REJECTED
    assert row.receipt.remote_job_id is None
    assert store.executions[outcome.record.execution_id].remote_job_id is None


def test_submit_exception_is_uncertain_and_redacted() -> None:
    secret = "e" * 64
    adapter = FakeAdapter(submit=[RuntimeError(f"bridge refused https://eda.example.com:443/x?t={secret}")])
    service, store, _ = make_service(adapter)
    outcome = do_submit(service)
    assert outcome.state is ExecutionState.UNCERTAIN
    detail = outcome.receipts[0].receipt.detail
    assert "结果未定" in detail
    assert "eda.example.com" not in detail and secret not in detail
    assert len(detail) <= 500
    assert store.executions[outcome.record.execution_id].finished_at is None


def test_submit_refuses_stale_fence_before_any_write() -> None:
    service, store, bridge = make_service()
    with pytest.raises(InvalidRequestError):
        do_submit(service, fence=1, request=submit_request(fencing_token=2))
    assert store.executions == {} and store.receipts == []
    assert bridge.calls == []


def test_submit_needs_a_usable_bridge_and_writes_nothing_otherwise() -> None:
    providers = FakeProviders(error=ConflictError("当前部署没有可用的 EDA 桥，不能发起远程执行"))
    service, store, bridge = make_service(providers=providers)
    with pytest.raises(ConflictError):
        do_submit(service)
    assert store.executions == {} and store.receipts == []
    assert bridge.calls == []
    assert providers.calls == [(PROVIDER_VERSION, StageKind.SIMULATION.value)]


# --------------------------------------------------------------------- 查询


def test_query_maps_running_state_without_inventing_success() -> None:
    adapter = FakeAdapter(query=[QueryResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                            state="running", exit_code=None)])
    service, store, bridge, first = seeded(adapter)
    outcome = do_query(service, first.record.execution_id)
    assert bridge.count("query") == 1
    assert outcome.state is ExecutionState.RUNNING
    assert outcome.record.result_digest is None
    assert outcome.receipts[0].receipt.kind == "query"
    assert not outcome.record.terminal


def test_query_reports_attributable_evidence_but_still_needs_collect() -> None:
    adapter = FakeAdapter(query=[QueryResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                            state="succeeded", native_report=REPORT,
                                            native_report_checksum=digest("xml"))])
    service, _, _, first = seeded(adapter)
    outcome = do_query(service, first.record.execution_id)
    #: 桥说跑完了不等于拿到证据：状态停在 collecting，等 collect 定论。
    assert outcome.state is ExecutionState.COLLECTING
    row = outcome.receipts[0]
    assert row.receipt.evidence_digest == digest("xml")
    assert row.receipt.evidence_ref == REPORT
    assert tool_label(row) == "vcs@U-2023.03/results-xml"


def test_query_drops_evidence_that_cannot_be_attributed() -> None:
    adapter = FakeAdapter(query=[QueryResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                            state="running", native_report="other.log",
                                            native_report_checksum=digest("log"))])
    service, _, _, first = seeded(adapter)
    outcome = do_query(service, first.record.execution_id)
    receipt = outcome.receipts[0].receipt
    assert receipt.evidence_digest is None and receipt.tool is None
    assert "无法归属" in receipt.detail


def test_query_answer_about_another_job_is_refused() -> None:
    adapter = FakeAdapter(query=[QueryResult(status=AdapterStatus.OK, remote_job_id="job-999",
                                            state="running")])
    service, store, _, first = seeded(adapter)
    with pytest.raises(ConflictError, match="别的远程作业"):
        do_query(service, first.record.execution_id)
    #: 只能有 seeded 那一条 submit 回执；指向别人作业的回答落不了库。
    assert [row.receipt.kind for row in store.receipts] == ["submit"]


def test_query_without_job_identity_is_refused() -> None:
    service, store, bridge = make_service()
    record = orphan(store)
    with pytest.raises(ConflictError, match="先按幂等键回查"):
        do_query(service, record.execution_id)
    assert bridge.calls == []


def test_query_after_terminal_only_appends_receipt() -> None:
    adapter = FakeAdapter(
        cancel=[CancelResult(status=AdapterStatus.OK, remote_job_id=JOB, cancelled=True)],
        query=[QueryResult(status=AdapterStatus.OK, remote_job_id=JOB, state="running")],
    )
    service, store, _, first = seeded(adapter)
    eid = first.record.execution_id
    assert do_cancel(service, eid).state is ExecutionState.CANCELLED
    outcome = do_query(service, eid)
    assert outcome.state is ExecutionState.CANCELLED
    assert [row.receipt.kind for row in outcome.receipts] == ["query"]
    assert "advance:running" not in store.writes


def test_query_exception_marks_uncertain() -> None:
    adapter = FakeAdapter(query=[TimeoutError("query timed out after 15s")])
    service, _, _, first = seeded(adapter)
    outcome = do_query(service, first.record.execution_id)
    assert outcome.state is ExecutionState.UNCERTAIN
    assert outcome.record.outcome_code is AdapterStatus.UNCERTAIN


def test_query_unknown_state_changes_nothing() -> None:
    adapter = FakeAdapter(query=[QueryResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                            state="unknown")])
    service, _, _, first = seeded(adapter)
    outcome = do_query(service, first.record.execution_id)
    assert outcome.state is first.state
    assert len(outcome.receipts) == 1


# --------------------------------------------------------------------- 收集


def test_collect_success_needs_attributable_evidence() -> None:
    adapter = FakeAdapter(collect=[CollectResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                                files=(remote_file(),),
                                                echoed_input_digest=digest("input"))])
    service, _, _, first = seeded(adapter)
    outcome = do_collect(service, first.record.execution_id)
    assert outcome.state is ExecutionState.SUCCEEDED
    assert outcome.record.result_digest == files_digest((remote_file(),))
    assert outcome.record.outcome_code is AdapterStatus.OK
    row = outcome.receipts[-1]
    assert row.receipt.evidence_digest == remote_file().checksum
    assert row.receipt.evidence_ref == REPORT
    assert tool_label(row) == "vcs@U-2023.03/results-xml"


def test_collect_unattributable_report_never_succeeds() -> None:
    adapter = FakeAdapter(collect=[CollectResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                                files=(remote_file(name="coverage.dat"),),
                                                echoed_input_digest=digest("input"))])
    service, store, _, first = seeded(adapter)
    outcome = do_collect(service, first.record.execution_id)
    #: 拿得到文件但没人批准过解析它 —— 不能当成成功发布。
    assert outcome.state is ExecutionState.COLLECTING
    assert outcome.record.result_digest is None
    row = outcome.receipts[-1]
    assert row.receipt.outcome is AdapterStatus.UNSUPPORTED
    assert row.receipt.evidence_digest is None
    assert store.executions[first.record.execution_id].finished_at is None


def test_collect_foreign_input_digest_is_not_adopted() -> None:
    adapter = FakeAdapter(collect=[CollectResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                                files=(remote_file(),),
                                                echoed_input_digest=digest("other-input"))])
    service, _, _, first = seeded(adapter)
    outcome = do_collect(service, first.record.execution_id)
    assert outcome.state is ExecutionState.UNCERTAIN
    assert outcome.receipts[-1].receipt.outcome is AdapterStatus.REJECTED
    assert outcome.record.result_digest is None


def test_collect_failure_records_bridge_status() -> None:
    adapter = FakeAdapter(collect=[CollectResult(status=AdapterStatus.FAILED, remote_job_id=JOB,
                                                detail="工作目录已被清理")])
    service, _, _, first = seeded(adapter)
    outcome = do_collect(service, first.record.execution_id)
    assert outcome.state is ExecutionState.FAILED
    assert outcome.record.outcome_code is AdapterStatus.FAILED
    assert outcome.record.result_digest is None


def test_collect_exception_leaves_uncertain() -> None:
    adapter = FakeAdapter(collect=[RuntimeError("gateway connection reset")])
    service, _, _, first = seeded(adapter)
    outcome = do_collect(service, first.record.execution_id)
    assert outcome.state is ExecutionState.UNCERTAIN
    assert [row.receipt.kind for row in outcome.receipts] == ["collect"]


def test_late_collect_after_terminal_appends_only() -> None:
    adapter = FakeAdapter(
        cancel=[CancelResult(status=AdapterStatus.OK, remote_job_id=JOB, cancelled=True)],
        collect=[CollectResult(status=AdapterStatus.OK, remote_job_id=JOB, files=(remote_file(),),
                              echoed_input_digest=digest("input"))],
    )
    service, store, _, first = seeded(adapter)
    eid = first.record.execution_id
    do_cancel(service, eid)
    outcome = do_collect(service, eid)
    assert outcome.state is ExecutionState.CANCELLED
    assert outcome.receipts[-1].receipt.outcome is AdapterStatus.OK
    assert "advance:succeeded" not in store.writes
    assert outcome.record.result_digest is None


# --------------------------------------------------------------------- 取消


def test_cancel_confirmed_closes_execution() -> None:
    adapter = FakeAdapter(cancel=[CancelResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                              cancelled=True)])
    service, _, bridge, first = seeded(adapter)
    outcome = do_cancel(service, first.record.execution_id)
    assert bridge.count("cancel") == 1
    assert outcome.state is ExecutionState.CANCELLED
    assert outcome.record.finished_at is not None
    #: cancel 成功不是"验证通过"，它只是把作业从队列里撤下来。
    assert outcome.record.outcome_code is AdapterStatus.OK
    assert outcome.record.result_digest is None


def test_cancel_not_confirmed_leaves_state_to_query() -> None:
    adapter = FakeAdapter(cancel=[CancelResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                              cancelled=False, detail="作业已经自己结束了")])
    service, store, _, first = seeded(adapter)
    outcome = do_cancel(service, first.record.execution_id)
    assert outcome.state is ExecutionState.SUBMITTED
    assert store.receipts[-1].receipt.kind == "cancel"
    assert outcome.record.finished_at is None


def test_cancel_uncertain_marks_uncertain() -> None:
    adapter = FakeAdapter(cancel=[CancelResult(status=AdapterStatus.UNCERTAIN, remote_job_id=JOB)])
    service, _, _, first = seeded(adapter)
    outcome = do_cancel(service, first.record.execution_id)
    assert outcome.state is ExecutionState.UNCERTAIN


def test_cancel_on_terminal_is_refused_without_calling_bridge() -> None:
    adapter = FakeAdapter(
        cancel=[CancelResult(status=AdapterStatus.OK, remote_job_id=JOB, cancelled=True)],
    )
    service, _, bridge, first = seeded(adapter)
    eid = first.record.execution_id
    do_cancel(service, eid)
    with pytest.raises(ConflictError, match="已终结"):
        do_cancel(service, eid)
    assert bridge.count("cancel") == 1


def test_cancel_exception_marks_uncertain() -> None:
    adapter = FakeAdapter(cancel=[RuntimeError("cancel channel closed")])
    service, _, _, first = seeded(adapter)
    outcome = do_cancel(service, first.record.execution_id)
    assert outcome.state is ExecutionState.UNCERTAIN


# --------------------------------------------------------------------- 回查与丢失


def test_reconcile_recovers_job_and_state() -> None:
    adapter = FakeAdapter(recover=[RecoverResult(status=AdapterStatus.OK, reconciled=True,
                                                jobs=(QueryResult(status=AdapterStatus.OK,
                                                                  remote_job_id=JOB,
                                                                  state="succeeded",
                                                                  native_report=REPORT,
                                                                  native_report_checksum=digest("xml")),))])
    service, store, _ = make_service(adapter)
    record = orphan(store)
    outcome = do_reconcile(service, record.execution_id)
    assert outcome.record.remote_job_id == JOB
    assert outcome.state is ExecutionState.COLLECTING
    assert outcome.receipts[0].receipt.kind == "recover"


def test_reconcile_confirmed_absent_fails_attempt() -> None:
    service, store, bridge = make_service(FakeAdapter(recover=[RecoverResult(
        status=AdapterStatus.OK, reconciled=True, jobs=(), detail="桥侧查无此 attempt")]))
    record = orphan(store)
    outcome = do_reconcile(service, record.execution_id)
    assert bridge.count("submit") == 0
    assert outcome.state is ExecutionState.FAILED
    assert outcome.record.outcome_code is AdapterStatus.FAILED
    assert outcome.record.finished_at is not None


def test_reconcile_inconclusive_keeps_attempt_open() -> None:
    service, store, _ = make_service(FakeAdapter(recover=[RecoverResult(
        status=AdapterStatus.UNCERTAIN, reconciled=False, detail="桥侧正在重启")]))
    record = orphan(store)
    outcome = do_reconcile(service, record.execution_id)
    assert outcome.state is ExecutionState.UNCERTAIN
    assert outcome.record.finished_at is None


def test_reconcile_multiple_jobs_is_refused_after_tracing() -> None:
    adapter = FakeAdapter(recover=[RecoverResult(status=AdapterStatus.OK, reconciled=True,
                                                jobs=(QueryResult(status=AdapterStatus.OK,
                                                                  remote_job_id="job-a",
                                                                  state="running"),
                                                      QueryResult(status=AdapterStatus.OK,
                                                                  remote_job_id="job-b",
                                                                  state="running")))])
    service, store, _ = make_service(adapter)
    record = orphan(store)
    with pytest.raises(ConflictError, match="多个远程作业"):
        do_reconcile(service, record.execution_id)
    assert len(store.receipts) == 1
    assert store.receipts[0].receipt.kind == "recover"
    assert record.remote_job_id is None


def test_reconcile_conflicting_identity_is_refused() -> None:
    adapter = FakeAdapter(recover=[RecoverResult(status=AdapterStatus.OK, reconciled=True,
                                                jobs=(QueryResult(status=AdapterStatus.OK,
                                                                  remote_job_id="job-999",
                                                                  state="running"),))])
    service, _, _, first = seeded(adapter)
    with pytest.raises(ConflictError, match="与已登记身份不符"):
        do_reconcile(service, first.record.execution_id)


def test_reconcile_unknown_state_changes_nothing() -> None:
    adapter = FakeAdapter(recover=[RecoverResult(status=AdapterStatus.OK, reconciled=True,
                                                jobs=(QueryResult(status=AdapterStatus.OK,
                                                                  remote_job_id=JOB,
                                                                  state="unknown"),))])
    service, _, _, first = seeded(adapter)
    outcome = do_reconcile(service, first.record.execution_id)
    assert outcome.state is first.state
    assert len(outcome.receipts) == 1


def test_reconcile_exception_is_uncertain_and_traceable() -> None:
    service, store, _ = make_service(FakeAdapter(recover=[RuntimeError("recover channel down")]))
    record = orphan(store)
    outcome = do_reconcile(service, record.execution_id)
    assert outcome.state is ExecutionState.UNCERTAIN
    #: 没有作业身份时 recover 回执仍然落得下去——否则这次故障在库里没有痕迹。
    assert store.receipts[-1].receipt.kind == "recover"
    assert store.receipts[-1].receipt.remote_job_id is None


def test_mark_lost_closes_attempt_that_can_never_be_answered() -> None:
    adapter = FakeAdapter(submit=[SubmitResult(status=AdapterStatus.UNCERTAIN,
                                              detail="提交超时，桥侧没有回复")])
    service, store, _ = make_service(adapter)
    outcome = do_submit(service)
    eid = outcome.record.execution_id
    lost = service.mark_lost(scope=SCOPE, execution_id=eid, actor=ACTOR,
                            reason="回查窗口已过，桥侧仍无该作业", now=NOW + timedelta(hours=1))
    assert lost.state is ExecutionState.LOST
    #: lost 的成因恒为 uncertain：我们自始至终不知道结果，不能替工具下结论。
    assert lost.record.outcome_code is AdapterStatus.UNCERTAIN
    assert lost.record.finished_at is not None
    assert [row.receipt.kind for row in store.receipts] == ["submit", "recover"]


def test_mark_lost_refuses_known_job_and_terminal_rows() -> None:
    service, store, _, first = seeded()
    with pytest.raises(ConflictError, match="已有远程作业身份"):
        service.mark_lost(scope=SCOPE, execution_id=first.record.execution_id, actor=ACTOR,
                          reason="想抹掉", now=NOW)
    dead = FakeAdapter(submit=[SubmitResult(status=AdapterStatus.NOT_INSTALLED, detail="缺工具")])
    service2, store2, _ = make_service(dead)
    gone = do_submit(service2, attempt="55" * 16)
    assert gone.state is ExecutionState.FAILED
    with pytest.raises(ConflictError, match="已终结"):
        service2.mark_lost(scope=SCOPE, execution_id=gone.record.execution_id, actor=ACTOR,
                          reason="再来一次", now=NOW)
    assert len(store2.receipts) == 1
    assert [row.receipt.kind for row in store.receipts] == ["submit"]


# --------------------------------------------------------------------- 恢复与租约


def test_resume_hints_reconcile_for_a_jobless_attempt() -> None:
    service, store, _ = make_service(FakeAdapter(recover=[RecoverResult(
        status=AdapterStatus.OK, reconciled=True, jobs=(), detail="桥侧查无此 attempt")]))
    record = orphan(store)
    hints = service.resume(scope=SCOPE, now=LATER, exclude_session="aaaa")
    assert [hint.action for hint in hints] == ["reconcile"]
    assert "回查" in hints[0].reason
    outcome = do_reconcile(service, record.execution_id)
    #: 回查定论之后执行已终结，恢复队列不再列出它。
    assert outcome.state is ExecutionState.FAILED
    assert service.resume(scope=SCOPE, now=LATER, exclude_session="aaaa") == ()


def test_resume_hints_query_then_collect_then_stop() -> None:
    adapter = FakeAdapter(
        query=[QueryResult(status=AdapterStatus.OK, remote_job_id=JOB, state="succeeded",
                          native_report=REPORT, native_report_checksum=digest("xml"))],
    )
    service, _, bridge, first = seeded(adapter)
    eid = first.record.execution_id
    assert [hint.action for hint in service.resume(scope=SCOPE, now=LATER)][0] == "query"
    do_query(service, eid)
    assert [hint.action for hint in service.resume(scope=SCOPE, now=LATER)][0] == "collect"
    service.acquire(scope=SCOPE, execution_id=eid, worker_id="w-other", session_id="ffff",
                    ttl_s=600, now=NOW)
    assert [hint.action for hint in service.resume(scope=SCOPE, now=LATER,
                                                  exclude_session="aaaa")][0] == "stop"
    assert [hint.action for hint in service.resume(scope=SCOPE, now=LATER,
                                                  exclude_session="ffff")][0] == "collect"
    assert bridge.count("query") == 1


def test_takeover_bumps_fence_and_blocks_the_stale_worker() -> None:
    service, store, bridge, first = seeded()
    eid = first.record.execution_id
    old = service.acquire(scope=SCOPE, execution_id=eid, worker_id="w1", session_id="aaaa",
                          ttl_s=60, now=NOW)
    with pytest.raises(ConflictError, match="其他会话收尾"):
        service.acquire(scope=SCOPE, execution_id=eid, worker_id="w2", session_id="bbbb",
                        ttl_s=60, now=NOW + timedelta(seconds=10))
    fresh = service.acquire(scope=SCOPE, execution_id=eid, worker_id="w2", session_id="bbbb",
                            ttl_s=60, now=NOW + timedelta(seconds=120))
    assert fresh.fencing_token == old.fencing_token + 1
    assert store.executions[eid].fencing_token == fresh.fencing_token
    with pytest.raises(ConflictError, match="fence"):
        do_query(service, eid, fence=old.fencing_token, at=NOW + timedelta(seconds=121))
    with pytest.raises(ConflictError):
        service.heartbeat(scope=SCOPE, execution_id=eid, session_id="aaaa",
                          fencing_token=old.fencing_token, now=NOW + timedelta(seconds=121))
    #: 旧 Worker 把桥问了个遍，但一行也没改成。
    assert store.executions[eid].state is first.state
    assert bridge.count("query") == 1


def test_terminal_advance_releases_the_lease() -> None:
    adapter = FakeAdapter(cancel=[CancelResult(status=AdapterStatus.OK, remote_job_id=JOB,
                                              cancelled=True)])
    service, store, _, first = seeded(adapter)
    eid = first.record.execution_id
    lease = service.acquire(scope=SCOPE, execution_id=eid, worker_id="w1", session_id="aaaa",
                            ttl_s=600, now=NOW)
    do_cancel(service, eid)
    assert store.leases[eid].state is LeaseState.RELEASED
    with pytest.raises(ConflictError):
        service.heartbeat(scope=SCOPE, execution_id=eid, session_id="aaaa",
                          fencing_token=lease.fencing_token, now=NOW + timedelta(seconds=1))


def test_release_is_idempotent_and_cannot_be_done_for_others() -> None:
    service, _, _, first = seeded()
    eid = first.record.execution_id
    lease = service.acquire(scope=SCOPE, execution_id=eid, worker_id="w1", session_id="aaaa",
                            ttl_s=600, now=NOW)
    again = service.release(scope=SCOPE, execution_id=eid, session_id="aaaa",
                           fencing_token=lease.fencing_token, now=NOW + timedelta(seconds=1))
    assert again.state is LeaseState.RELEASED
    assert service.release(scope=SCOPE, execution_id=eid, session_id="aaaa",
                           fencing_token=lease.fencing_token,
                           now=NOW + timedelta(seconds=2)).released_at == again.released_at
    with pytest.raises(ConflictError):
        service.release(scope=SCOPE, execution_id=eid, session_id="bbbb",
                        fencing_token=lease.fencing_token, now=NOW + timedelta(seconds=3))


def test_expire_leases_marks_only_dead_leases() -> None:
    service, store, _, first = seeded()
    eid = first.record.execution_id
    service.acquire(scope=SCOPE, execution_id=eid, worker_id="w1", session_id="aaaa",
                    ttl_s=60, now=NOW)
    assert service.expire(scope=SCOPE, now=NOW) == 0
    assert service.expire(scope=SCOPE, now=NOW + timedelta(seconds=61)) == 1
    assert store.leases[eid].state is LeaseState.EXPIRED


def test_receipts_are_ordered_and_filterable() -> None:
    adapter = FakeAdapter(
        query=[QueryResult(status=AdapterStatus.OK, remote_job_id=JOB, state="running"),
               QueryResult(status=AdapterStatus.OK, remote_job_id=JOB, state="running")],
    )
    service, _, _, first = seeded(adapter)
    eid = first.record.execution_id
    do_query(service, eid)
    do_query(service, eid)
    rows = service.receipts(scope=SCOPE, execution_id=eid)
    assert [row.seq for row in rows] == [3, 2, 1]
    assert {row.receipt.kind for row in service.receipts(scope=SCOPE, execution_id=eid,
                                                         kind="submit")} == {"submit"}


# --------------------------------------------------------------------- 本地容器台账


def ledger_row(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "ordinal": 1, "job_id": "77" * 16, "fencing_token": 1, "session_id": "aa",
        "worker_id": "w1", "container_execution_id": "cc" * 16, "command_key": "verilator-sim",
        "image_id": "sha256:eda-bundle-1", "trace_sha256": digest("trace"),
    }
    base.update(overrides)
    return base


def test_local_receipt_refuses_missing_ledger() -> None:
    service, store, _ = make_service()
    assert store.ledger == ()
    with pytest.raises(ConflictError, match="没有容器执行台账"):
        service.local_container_receipt(scope=SCOPE, attempt_id=ATTEMPT_ID,
                                        evidence_digest=digest("xml"), now=NOW)


def test_local_receipt_fields_come_from_the_ledger() -> None:
    tool = ReceiptTool(name="vcs", version="U-2023.03", adapter="cocotb", parser="results-xml")
    service, store, _ = make_service()
    store.ledger = (
        ledger_row(command_key="verilator-compile"),
        ledger_row(ordinal=2, command_key="cocotb-sim"),
    )
    receipt = service.local_container_receipt(
        scope=SCOPE, attempt_id=ATTEMPT_ID, evidence_digest=digest("xml"), tool=tool, now=NOW,
    )
    assert receipt.transport == "local_container"
    assert receipt.container_execution_id == "cc" * 16
    assert receipt.command_key == "cocotb-sim" and receipt.image_id == "sha256:eda-bundle-1"
    assert receipt.trace_sha256 == digest("trace")
    assert receipt.evidence_digest == digest("xml")
    assert container_execution_id(receipt) == "cc" * 16
    picked = service.local_container_receipt(
        scope=SCOPE, attempt_id=ATTEMPT_ID, evidence_digest=digest("xml"),
        command_key="verilator-compile", tool=tool, now=NOW,
    )
    assert picked.command_key == "verilator-compile"


def test_local_receipt_refuses_two_containers_and_unknown_command() -> None:
    service, store, _ = make_service()
    store.ledger = (ledger_row(), ledger_row(ordinal=2, container_execution_id="dd" * 16))
    with pytest.raises(ArtifactIntegrityError, match="多个容器执行身份"):
        service.local_container_receipt(scope=SCOPE, attempt_id=ATTEMPT_ID,
                                        evidence_digest=digest("xml"), now=NOW)
    store.ledger = (ledger_row(),)
    with pytest.raises(ConflictError, match="没有对应的容器执行台账"):
        service.local_container_receipt(scope=SCOPE, attempt_id=ATTEMPT_ID,
                                        evidence_digest=digest("xml"),
                                        command_key="never-ran", now=NOW)


def test_local_receipt_rejects_garbage_ledger_and_bad_caller_input() -> None:
    service, store, _ = make_service()
    store.ledger = (ledger_row(trace_sha256="sha256:short"),)
    with pytest.raises(ArtifactIntegrityError, match="缺少可用于回执的身份字段"):
        service.local_container_receipt(scope=SCOPE, attempt_id=ATTEMPT_ID,
                                        evidence_digest=digest("xml"), now=NOW)
    store.ledger = (ledger_row(image_id=""),)
    with pytest.raises(ArtifactIntegrityError):
        service.local_container_receipt(scope=SCOPE, attempt_id=ATTEMPT_ID,
                                        evidence_digest=digest("xml"), now=NOW)
    store.ledger = (ledger_row(),)
    #: submit 动作不产生证据：调用方硬塞就被拒，不落库。
    with pytest.raises(InvalidRequestError):
        service.local_container_receipt(scope=SCOPE, attempt_id=ATTEMPT_ID,
                                        evidence_digest=digest("xml"), kind="submit", now=NOW)


def test_local_receipt_cannot_be_stored_as_remote_proof() -> None:
    tool = ReceiptTool(name="vcs", version="U-2023.03", adapter="cocotb", parser="results-xml")
    service, store, _, first = seeded()
    store.ledger = (ledger_row(),)
    local = service.local_container_receipt(scope=SCOPE, attempt_id=ATTEMPT_ID,
                                           evidence_digest=digest("xml"), tool=tool, now=NOW)
    before = [row.receipt.kind for row in store.receipts]
    with pytest.raises(InvalidRequestError, match="本地容器回执"):
        store.append_receipt(scope=SCOPE, execution_id=first.record.execution_id, receipt=local,
                             request_digest=digest("req"), response_digest=digest("res"),
                             actor=ACTOR)
    #: 拒绝必须是“一行都没多”，而不是“回滚后看起来没多”。
    assert [row.receipt.kind for row in store.receipts] == before
