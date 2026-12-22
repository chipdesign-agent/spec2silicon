"""P4-5：把七个远程动作变成有类型、可对账、不可覆写的回执。

本模块是"编排 + 留痕"层：向 :class:`~app.verification.provider_service.EdaProviderService`
要调用上下文，向 :class:`~app.tools.eda.remote_adapter.McpBridgeAdapter` 发动作，把每一步
的结论交给 :class:`~app.verification.execution_store.RemoteExecutionStore` 落库。SQL 语义
不在这里，网络也不在这里。

不得越过的边界：

* **一条 attempt 只有一个远程作业**。:meth:`RemoteExecutionService.submit` 先按
  ``attempt_id`` 查已有行：已有作业身份就**一次请求都不发**；还没有作业身份就先
  ``recover``（方案 §5.4 第 164 行）。超时不返回"失败"也不返回"成功"，而是
  ``uncertain`` —— 之后由恢复扫描接着判；
* **证据必须可归因**。``collect`` 带回的文件必须能对上该 provider 版本**已批准**的
  工具身份（``native_report`` + adapter 白名单），对不上就不写 ``succeeded``，
  也不把这份文件当成证据发布；
* **``outcome_code`` 是执行终结的成因，不是动作有没有跑通**：作业自己失败 → ``failed``；
  结果未知 → ``uncertain``；``succeeded`` 只能配 ``ok`` 且必须带 ``result_digest``
  （由 :class:`~app.verification.execution_store.RemoteExecutionStore` 读回时再验一遍）。
  本模块全程不出现 "PASS"：仿真结论仍只来自 ``results.xml`` 的解析（红线 1/9）；
* **桥侧异常不许被翻译成失败**。任何逃逸异常都落成 ``uncertain`` + 脱敏 detail，
  由后续 ``reconcile`` 定论——把网络中断写成"作业失败"会导致重复提交；
* ``logs`` 动作**不产生执行回执**：它是诊断输出，不是可发布证据，落进回执表会让
  审计误以为"有一次可核对的动作结论"。

租约（:meth:`acquire` / :meth:`heartbeat` / :meth:`release`）只回答"这个远程作业当前
归谁收尾"，不替代统一调度自己的 Job/Attempt 租约。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.models.rtl_bundle import text_bundle_digest
from app.observability.logging import get_logger
from app.security.redaction import redact_text
from app.security.scope import ResourceScope
from app.tools.eda.remote_adapter import (
    AdapterStatus,
    QueryResult,
    RemoteFile,
    SubmitRequest,
)
from app.verification.execution_models import (
    TRANSPORT_LOCAL,
    TRANSPORT_REMOTE,
    ExecutionLease,
    ExecutionReceiptRow,
    ExecutionState,
    LeaseState,
    LocalContainerReceipt,
    ReceiptTool,
    ReconcileHint,
    RemoteExecutionRecord,
    RemoteProviderReceipt,
    submit_identity_of,
)
from app.verification.execution_store import DEFAULT_LEASE_TTL_S, RemoteExecutionStore
from app.verification.provider_models import ProviderVersionRecord
from app.verification.provider_service import EdaProviderService
from app.workflow.unified.models import Checksum, StageKind

logger = get_logger("verification.execution_service")

#: 桥侧作业状态 → 本域执行状态。``unknown`` 不在表里：不知道就什么都不改。
JOB_STATE_TO_EXECUTION: dict[str, ExecutionState] = {
    "queued": ExecutionState.SUBMITTED,
    "running": ExecutionState.RUNNING,
    #: 桥说"跑完了"不等于我们拿到了证据；还得 ``collect`` 一次才算数。
    "succeeded": ExecutionState.COLLECTING,
    "failed": ExecutionState.FAILED,
    "canceled": ExecutionState.CANCELLED,
}

#: 让执行进入这些状态时的成因归类；其余状态沿用动作自己的结论。
_TERMINAL_OUTCOME: dict[ExecutionState, AdapterStatus] = {
    ExecutionState.SUCCEEDED: AdapterStatus.OK,
    ExecutionState.LOST: AdapterStatus.UNCERTAIN,
}

_DETAIL_LIMIT = 500

#: 台账里的身份字段形状：容器执行 id 是 32 位十六进制，痕迹是完整 sha256 摘要。
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass(frozen=True)
class ExecutionOutcome:
    """一次编排的结果：最新执行行 + 这次追加的回执 + 一句话说明。"""

    record: RemoteExecutionRecord
    receipts: tuple[ExecutionReceiptRow, ...] = ()
    detail: str = ""
    # Raw provider files are returned only for a verified successful collect.
    # The database keeps digests and typed receipts; bytes are handed to the
    # unified worker so it can stage them under the current attempt namespace.
    files: tuple[RemoteFile, ...] = ()

    @property
    def state(self) -> ExecutionState:
        return self.record.state

    @property
    def last(self) -> ExecutionReceiptRow | None:
        return self.receipts[-1] if self.receipts else None


class RemoteExecutionService:
    def __init__(
        self, *, store: RemoteExecutionStore, providers: EdaProviderService,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._providers = providers
        self._clock = clock or (lambda: datetime.now(UTC))

    # ------------------------------------------------------------------ 提交

    def submit(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        stage_id: str,
        attempt_id: str,
        provider_version_id: str,
        stage: StageKind,
        request: SubmitRequest,
        fencing_token: int,
        actor: str,
        unified: bool = False,
        now: datetime | None = None,
    ) -> ExecutionOutcome:
        """确保这条 attempt 有一个远程作业；重放时宁可什么都不发。"""

        moment = now or self._clock()
        if request.fencing_token != fencing_token:
            raise InvalidRequestError(
                "提交携带的 fence 与派发 fence 不符",
                request_fence=request.fencing_token, fencing_token=fencing_token,
            )
        existing = self._store.find_by_attempt(scope=scope, attempt_id=attempt_id)
        if existing is not None:
            return self._replay(
                existing, scope=scope, stage=stage, fencing_token=fencing_token,
                actor=actor, now=moment,
            )
        provider, ctx, adapter = self._providers.execution_context(
            scope=scope, provider_version_id=provider_version_id, stage=stage, now=moment
        )
        if unified and str(stage) not in provider.unified_stages:
            raise ConflictError("Provider lacks an approved native evidence contract for this stage",
                                stage=str(stage), provider_version_id=provider_version_id)
        record, created = self._store.begin(
            scope=scope, run_id=run_id, stage_id=stage_id, attempt_id=attempt_id,
            provider_version_id=provider_version_id, identity=submit_identity_of(request),
            input_digest=request.input_digest, attempt_identity=request.attempt_identity,
            fencing_token=fencing_token, now=moment,
        )
        if not created:
            return self._replay(
                record, scope=scope, stage=stage, fencing_token=fencing_token,
                actor=actor, now=moment,
            )
        try:
            result = adapter.submit(ctx, request)
        except Exception as exc:  # noqa: BLE001 - 桥侧异常只能落成"结果未知"
            return self._unknown(
                record, kind="submit", actor=actor, now=moment, error=exc,
                request=request, response=None,
            )
        if result.status is AdapterStatus.OK:
            return self._submitted(record, provider=provider, result=result, request=request,
                                   fencing_token=fencing_token, actor=actor, now=moment)
        if result.status is AdapterStatus.UNCERTAIN:
            job = result.remote_job_id
            current = record
            if job and current.remote_job_id is None:
                current = self._store.attach_job(scope=scope, execution_id=current.execution_id,
                                                 remote_job_id=job, fencing_token=fencing_token,
                                                 now=moment)
            receipt = self._append(
                current, kind="submit", outcome=AdapterStatus.UNCERTAIN, actor=actor, now=moment,
                request=request, response=result, remote_job_id=job,
                detail=result.detail or "提交结果未定，按幂等键回查后再决定",
            )
            if current.state is ExecutionState.UNCERTAIN:
                return ExecutionOutcome(current, (receipt,), receipt.receipt.detail)
            updated = self._store.advance(
                scope=scope, execution_id=current.execution_id, state=ExecutionState.UNCERTAIN,
                outcome=AdapterStatus.UNCERTAIN, fencing_token=fencing_token, now=moment,
            )
            return ExecutionOutcome(updated, (receipt,), "提交结果未知，未创建第二个作业")
        # 桥侧明确没给出作业身份：attempt 到此为止，**成因原样入库**——把
        # NOT_INSTALLED 洗成 FAILED 就再也看不出是工具缺还是作业挂。
        receipt = self._append(
            record, kind="submit", outcome=result.status, actor=actor, now=moment,
            request=request, response=result, remote_job_id=result.remote_job_id,
            detail=result.detail or f"提交未通过：{result.status.value}",
        )
        updated = self._store.advance(
            scope=scope, execution_id=record.execution_id, state=ExecutionState.FAILED,
            outcome=_outcome_for(ExecutionState.FAILED, result.status),
            fencing_token=fencing_token, now=moment,
        )
        return ExecutionOutcome(updated, (receipt,), receipt.receipt.detail)

    def _submitted(
        self, record: RemoteExecutionRecord, *, provider: ProviderVersionRecord,
        result: Any, request: SubmitRequest, fencing_token: int, actor: str,
        now: datetime,
    ) -> ExecutionOutcome:
        """桥侧收下作业：先验回显身份，再落作业身份，最后才写回执。"""

        scope = record.scope
        if result.echoed_identity is not None \
                and result.echoed_identity != request.attempt_identity:
            #: 回显对不上说明这是别人的作业；采用它就是把别人的产物算到本次 attempt 上。
            receipt = self._append(
                record, kind="submit", outcome=AdapterStatus.REJECTED, actor=actor, now=now,
                request=request, response=result, remote_job_id=None,
                detail="桥侧回显的 attempt 身份与提交不符，未采用该作业身份",
            )
            updated = self._store.advance(
                scope=scope, execution_id=record.execution_id,
                state=ExecutionState.UNCERTAIN, outcome=AdapterStatus.UNCERTAIN,
                fencing_token=fencing_token, now=now,
            )
            return ExecutionOutcome(updated, (receipt,), receipt.receipt.detail)
        job = result.remote_job_id
        if not job:
            raise ArtifactIntegrityError("submit=ok 却没带回远程作业身份")
        attached = self._store.attach_job(
            scope=scope, execution_id=record.execution_id, remote_job_id=job,
            fencing_token=fencing_token, now=now,
        )
        receipt = self._append(
            attached, kind="submit", outcome=AdapterStatus.OK, actor=actor, now=now,
            request=request, response=result, remote_job_id=job, detail="远程作业已建立",
        )
        return ExecutionOutcome(attached, (receipt,), f"已提交远程作业 {job}")

    def _replay(
        self, record: RemoteExecutionRecord, *, scope: ResourceScope, stage: StageKind,
        fencing_token: int, actor: str, now: datetime,
    ) -> ExecutionOutcome:
        """重放/崩溃恢复：有作业身份就不发第二次提交，没身份就先回查。"""

        if record.remote_job_id is not None:
            return ExecutionOutcome(
                record, (), f"该 attempt 已绑定远程作业 {record.remote_job_id}，未重复提交"
            )
        return self.reconcile(
            scope=scope, execution_id=record.execution_id, stage=stage,
            fencing_token=fencing_token, actor=actor, now=now,
        )

    # ------------------------------------------------------------------ 查询

    def query(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        stage: StageKind,
        fencing_token: int,
        actor: str,
        now: datetime | None = None,
    ) -> ExecutionOutcome:
        moment = now or self._clock()
        record = self._store.require(scope=scope, execution_id=execution_id)
        job = _require_job(record)
        provider, ctx, adapter = self._providers.execution_context(
            scope=scope, provider_version_id=record.provider_version_id, stage=stage,
            now=moment,
        )
        try:
            result = adapter.query(ctx, job)
        except Exception as exc:  # noqa: BLE001
            return self._unknown(record, kind="query", actor=actor, now=moment, error=exc,
                                 request={"job": job}, response=None)
        evidence = _query_evidence(provider, result)
        detail = result.detail or f"桥侧作业状态：{result.state}"
        if result.evidence_ready and "evidence_digest" not in evidence:
            detail = f"{detail}；报告无法归属到已批准工具，证据仍待 collect 核对"
        receipt = self._append(
            record, kind="query", outcome=result.status, actor=actor, now=moment,
            request={"job": job}, response=result, remote_job_id=result.remote_job_id,
            detail=detail, **evidence,
        )
        if record.terminal:
            return ExecutionOutcome(record, (receipt,), "执行已终结，查询只留痕")
        target = (ExecutionState.UNCERTAIN if result.status is AdapterStatus.UNCERTAIN
                  else JOB_STATE_TO_EXECUTION.get(result.state))
        # A nonzero simulator exit can still produce a valid Cocotb report with
        # failed testcases. Keep it collectable; the XML parser, not the bridge
        # process status, determines the unified stage verdict.
        query_tool = evidence.get("tool")
        if (result.status is AdapterStatus.OK and result.state == "failed"
                and evidence.get("evidence_ref") == "results.xml"
                and query_tool is not None and query_tool.parser == "results-xml"):
            target = ExecutionState.COLLECTING
        if target is None or target is record.state:
            return ExecutionOutcome(record, (receipt,), "作业状态未变")
        updated = self._store.advance(
            scope=scope, execution_id=execution_id, state=target,
            outcome=_outcome_for(target, result.status), fencing_token=fencing_token,
            now=moment,
        )
        return ExecutionOutcome(updated, (receipt,), f"作业状态 {result.state}")

    # ------------------------------------------------------------------ 收集

    def collect(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        stage: StageKind,
        fencing_token: int,
        actor: str,
        expected_names: Sequence[str] = (),
        now: datetime | None = None,
    ) -> ExecutionOutcome:
        """取回原生报告并核对归因；只有证据可用时才 ``succeeded``。"""

        moment = now or self._clock()
        record = self._store.require(scope=scope, execution_id=execution_id)
        job = _require_job(record)
        provider, ctx, adapter = self._providers.execution_context(
            scope=scope, provider_version_id=record.provider_version_id, stage=stage,
            now=moment,
        )
        receipts: list[ExecutionReceiptRow] = []
        current = record
        if not current.terminal and current.state is not ExecutionState.COLLECTING:
            current = self._store.advance(
                scope=scope, execution_id=execution_id, state=ExecutionState.COLLECTING,
                fencing_token=fencing_token, now=moment,
            )
        try:
            result = adapter.collect(ctx, job, expected_names=tuple(expected_names))
        except Exception as exc:  # noqa: BLE001
            return self._unknown(current, kind="collect", actor=actor, now=moment, error=exc,
                                 request={"job": job}, response=None, receipts=receipts)
        if result.status is not AdapterStatus.OK:
            target = (ExecutionState.UNCERTAIN if result.status is AdapterStatus.UNCERTAIN
                      else ExecutionState.FAILED)
            receipts.append(self._append(
                current, kind="collect", outcome=result.status, actor=actor, now=moment,
                request={"job": job}, response=result, remote_job_id=result.remote_job_id,
                detail=result.detail or f"收集未通过：{result.status.value}",
            ))
            if current.terminal:
                return ExecutionOutcome(current, tuple(receipts), "执行已终结，收集只留痕")
            updated = self._store.advance(
                scope=scope, execution_id=execution_id, state=target,
                outcome=_outcome_for(target, result.status), fencing_token=fencing_token,
                now=moment,
            )
            return ExecutionOutcome(updated, tuple(receipts), receipts[-1].receipt.detail)
        if result.echoed_input_digest is not None \
                and result.echoed_input_digest != record.input_digest:
            receipts.append(self._append(
                current, kind="collect", outcome=AdapterStatus.REJECTED, actor=actor, now=moment,
                request={"job": job}, response=result, remote_job_id=result.remote_job_id,
                detail="回显的输入摘要与本次 attempt 不符，拒绝采用这批产物",
            ))
            updated = current
            if not current.terminal:
                updated = self._store.advance(
                    scope=scope, execution_id=execution_id, state=ExecutionState.UNCERTAIN,
                    outcome=AdapterStatus.UNCERTAIN, fencing_token=fencing_token, now=moment,
                )
            return ExecutionOutcome(updated, tuple(receipts), "产物不属于本次 attempt")
        picked = _pick_evidence(provider, result.files)
        if current.state is ExecutionState.CANCELLED and picked is not None:
            # A late successful collect acknowledges the provider response, but
            # cancellation remains terminal: do not attach its files or advance
            # the execution into a publishable state.
            native, tool = picked
            receipt = self._append(
                current, kind="collect", outcome=AdapterStatus.OK, actor=actor,
                now=moment, request={"job": job}, response=result,
                remote_job_id=result.remote_job_id,
                evidence_ref=native.name, evidence_digest=native.checksum, tool=tool,
                detail="Late collect acknowledged after cancellation; artifacts ignored",
            )
            return ExecutionOutcome(current, (receipt,), receipt.receipt.detail)
        if picked is None:
            #: 拿得到文件但没人批准过解析它 —— 证据不可归因，不能当成功发布。
            receipts.append(self._append(
                current, kind="collect", outcome=AdapterStatus.UNSUPPORTED, actor=actor,
                now=moment, request={"job": job}, response=result,
                remote_job_id=result.remote_job_id,
                detail="收集到的报告没有对应的已批准工具身份",
            ))
            return ExecutionOutcome(current, tuple(receipts), receipts[-1].receipt.detail)
        native, tool = picked
        if current.terminal:
            if (current.state is ExecutionState.SUCCEEDED
                    and current.result_digest == files_digest(result.files)):
                receipt = self._append(
                    current, kind="collect", outcome=AdapterStatus.OK, actor=actor, now=moment,
                    request={"job": job}, response=result, remote_job_id=result.remote_job_id,
                    evidence_ref=native.name, evidence_digest=native.checksum, tool=tool,
                    detail=f"已重新取回 {native.name}；与终态摘要一致",
                )
                return ExecutionOutcome(current, (receipt,), "终态执行的原始证据已复核", files=result.files)
            receipt = self._append(
                current, kind="collect", outcome=AdapterStatus.REJECTED, actor=actor, now=moment,
                request={"job": job}, response=result, remote_job_id=result.remote_job_id,
                detail="终态执行再次取回的文件与既有摘要不一致",
            )
            return ExecutionOutcome(current, (receipt,), "终态执行的再次取证摘要不一致")
        receipts.append(self._append(
            current, kind="collect", outcome=AdapterStatus.OK, actor=actor, now=moment,
            request={"job": job}, response=result, remote_job_id=result.remote_job_id,
            evidence_ref=native.name, evidence_digest=native.checksum, tool=tool,
            detail=f"已取回 {native.name}",
        ))
        updated = self._store.advance(
            scope=scope, execution_id=execution_id, state=ExecutionState.SUCCEEDED,
            outcome=AdapterStatus.OK, result_digest=files_digest(result.files),
            fencing_token=fencing_token, now=moment,
        )
        return ExecutionOutcome(
            updated, tuple(receipts), f"证据已取回并归属 {tool.name}", files=result.files,
        )

    # ------------------------------------------------------------------ 取消

    def cancel(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        stage: StageKind,
        fencing_token: int,
        actor: str,
        now: datetime | None = None,
    ) -> ExecutionOutcome:
        moment = now or self._clock()
        record = self._store.require(scope=scope, execution_id=execution_id)
        job = _require_job(record)
        if record.terminal:
            raise ConflictError("执行已终结，取消没有意义", state=record.state.value)
        provider, ctx, adapter = self._providers.execution_context(
            scope=scope, provider_version_id=record.provider_version_id, stage=stage,
            now=moment,
        )
        try:
            result = adapter.cancel(ctx, job)
        except Exception as exc:  # noqa: BLE001
            return self._unknown(record, kind="cancel", actor=actor, now=moment, error=exc,
                                 request={"job": job}, response=None)
        receipt = self._append(
            record, kind="cancel", outcome=result.status, actor=actor, now=moment,
            request={"job": job}, response=result, remote_job_id=result.remote_job_id,
            detail=result.detail or ("已取消" if result.cancelled else "取消未生效"),
        )
        if result.cancelled and result.status is AdapterStatus.OK:
            updated = self._store.advance(
                scope=scope, execution_id=execution_id, state=ExecutionState.CANCELLED,
                outcome=AdapterStatus.OK, fencing_token=fencing_token, now=moment,
            )
            return ExecutionOutcome(updated, (receipt,), "远程作业已取消")
        if result.status is AdapterStatus.UNCERTAIN:
            updated = self._store.advance(
                scope=scope, execution_id=execution_id, state=ExecutionState.UNCERTAIN,
                outcome=AdapterStatus.UNCERTAIN, fencing_token=fencing_token, now=moment,
            )
            return ExecutionOutcome(updated, (receipt,), "取消结果未知")
        #: ``cancelled=False`` 通常是"作业已经自己结束了"：状态交给 query/reconcile 判定。
        return ExecutionOutcome(record, (receipt,), receipt.receipt.detail)

    # ------------------------------------------------------------------ 回查

    def reconcile(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        stage: StageKind,
        fencing_token: int,
        actor: str,
        now: datetime | None = None,
    ) -> ExecutionOutcome:
        """按幂等键回查：把"没收到回复"变成"有结论"或"仍未定"。"""

        moment = now or self._clock()
        record = self._store.require(scope=scope, execution_id=execution_id)
        provider, ctx, adapter = self._providers.execution_context(
            scope=scope, provider_version_id=record.provider_version_id, stage=stage,
            now=moment,
        )
        key = record.identity.idempotency_key
        try:
            result = adapter.recover(ctx, idempotency_key=key,
                                     attempt_identity=record.attempt_identity)
        except Exception as exc:  # noqa: BLE001
            return self._unknown(record, kind="recover", actor=actor, now=moment, error=exc,
                                 request={"key": key}, response=None)
        jobs = tuple(result.jobs)
        if len(jobs) > 1:
            self._append(
                record, kind="recover", outcome=AdapterStatus.UNCERTAIN, actor=actor,
                now=moment, request={"key": key}, response=result,
                remote_job_id=record.remote_job_id,
                detail="回查到多个作业身份，证据无法归属",
            )
            raise ConflictError("同一幂等键回查到多个远程作业，需人工核对",
                                execution_id=execution_id, jobs=len(jobs))
        found = jobs[0] if jobs else None
        job = None if found is None else found.remote_job_id
        if record.remote_job_id is not None and job is not None and job != record.remote_job_id:
            raise ConflictError("回查到的作业与已登记身份不符",
                                registered=record.remote_job_id, recovered=job)
        current = record
        if job is not None and current.remote_job_id is None:
            current = self._store.attach_job(
                scope=scope, execution_id=execution_id, remote_job_id=job,
                fencing_token=fencing_token, now=moment,
            )
        receipt = self._append(
            current, kind="recover", outcome=result.status, actor=actor, now=moment,
            request={"key": key}, response=result, remote_job_id=job,
            detail=result.detail or (f"回查到作业 {job}" if job
                                     else "桥侧确认未收到该 attempt"),
        )
        if current.terminal:
            return ExecutionOutcome(current, (receipt,), "执行已终结，回查只留痕")
        if not result.reconciled:
            if current.state is ExecutionState.UNCERTAIN:
                return ExecutionOutcome(current, (receipt,), "回查仍未定论")
            updated = self._store.advance(
                scope=scope, execution_id=execution_id, state=ExecutionState.UNCERTAIN,
                outcome=AdapterStatus.UNCERTAIN, fencing_token=fencing_token, now=moment,
            )
            return ExecutionOutcome(updated, (receipt,), "回查仍未定论")
        if found is None:
            #: 桥侧明确说"没收到过"：这次 attempt 用尽了，重跑必须走新 attempt。
            updated = self._store.advance(
                scope=scope, execution_id=execution_id, state=ExecutionState.FAILED,
                outcome=AdapterStatus.FAILED, fencing_token=fencing_token, now=moment,
            )
            return ExecutionOutcome(updated, (receipt,), "桥侧确认未收到该 attempt")
        target = JOB_STATE_TO_EXECUTION.get(found.state)
        if target is None or target is current.state:
            #: 桥侧说不知道或状态没变：只留痕。猜一个状态就是编结论。
            return ExecutionOutcome(current, (receipt,), f"作业状态 {found.state}")
        #: ``succeeded`` 只推到 ``collecting``：证据还没到手，谈不上成功。
        updated = self._store.advance(
            scope=scope, execution_id=execution_id, state=target,
            outcome=_outcome_for(target, found.status), fencing_token=fencing_token, now=moment,
        )
        return ExecutionOutcome(updated, (receipt,), f"回查后按 {found.state} 继续")

    # ------------------------------------------------------- 恢复、租约、台账

    def mark_lost(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        actor: str,
        reason: str,
        now: datetime | None = None,
    ) -> ExecutionOutcome:
        """把“再也问不出结果”的执行封闭为 ``lost``。

        只有在**桥侧从来没有给出作业身份**时才允许这么做：一旦有
        ``remote_job_id``，作业就还在对方那里跑着，宣告 lost 等于抹掉一条未定的
        事实。``lost`` 的成因恒为 ``uncertain``（从头到尾不知道结果），它既不是
        “失败”也不是“通过”，不得拿它给阶段结论负分。
        """

        moment = now or self._clock()
        record = self._store.require(scope=scope, execution_id=execution_id)
        if record.remote_job_id is not None:
            raise ConflictError("已有远程作业身份，不能宣告丢失",
                                remote_job_id=record.remote_job_id)
        if record.terminal:
            raise ConflictError("执行已终结", state=record.state.value)
        receipt = self._append(
            record, kind="recover", outcome=AdapterStatus.UNCERTAIN, actor=actor, now=moment,
            request={"key": record.identity.idempotency_key}, response=None,
            remote_job_id=None, detail=_clip(reason) or "回查超过保留期仍未定论",
        )
        updated = self._store.advance(
            scope=scope, execution_id=execution_id, state=ExecutionState.LOST,
            outcome=_outcome_for(ExecutionState.LOST, AdapterStatus.UNCERTAIN),
            fencing_token=record.fencing_token, now=moment,
        )
        return ExecutionOutcome(updated, (receipt,), "执行已封闭为 lost")

    def resume(
        self,
        *,
        scope: ResourceScope,
        now: datetime | None = None,
        older_than_s: int = 0,
        exclude_session: str | None = None,
        limit: int = 50,
    ) -> tuple[ReconcileHint, ...]:
        """Worker 重启后先看这里，而不是看内存里"我记得提交过什么"。"""

        return self._store.open_executions(
            scope=scope, now=now or self._clock(), older_than_s=older_than_s,
            exclude_session=exclude_session, limit=limit,
        )

    def receipts(
        self, *, scope: ResourceScope, execution_id: str, kind: str | None = None,
        limit: int = 50,
    ) -> tuple[ExecutionReceiptRow, ...]:
        return self._store.list_receipts(
            scope=scope, execution_id=execution_id, kind=kind, limit=limit
        )

    def lease(self, *, scope: ResourceScope, execution_id: str) -> ExecutionLease | None:
        """Read the persisted owner of a remote execution for safe terminal cleanup."""

        return self._store.get_lease(scope=scope, execution_id=execution_id)

    def acquire(
        self, *, scope: ResourceScope, execution_id: str, worker_id: str, session_id: str,
        expected_fence: int | None = None, ttl_s: int = DEFAULT_LEASE_TTL_S,
        now: datetime | None = None,
    ) -> ExecutionLease:
        return self._store.acquire_lease(
            scope=scope, execution_id=execution_id, worker_id=worker_id,
            session_id=session_id, expected_fence=expected_fence, ttl_s=ttl_s,
            now=now or self._clock(),
        )

    def heartbeat(
        self, *, scope: ResourceScope, execution_id: str, session_id: str,
        fencing_token: int, ttl_s: int = DEFAULT_LEASE_TTL_S, now: datetime | None = None,
    ) -> ExecutionLease:
        return self._store.heartbeat_lease(
            scope=scope, execution_id=execution_id, session_id=session_id,
            fencing_token=fencing_token, ttl_s=ttl_s, now=now or self._clock(),
        )

    def release(
        self, *, scope: ResourceScope, execution_id: str, session_id: str,
        fencing_token: int, state: LeaseState = LeaseState.RELEASED,
        now: datetime | None = None,
    ) -> ExecutionLease:
        return self._store.release_lease(
            scope=scope, execution_id=execution_id, session_id=session_id,
            fencing_token=fencing_token, state=state, now=now or self._clock(),
        )

    def expire(self, *, scope: ResourceScope, now: datetime | None = None) -> int:
        return self._store.expire_leases(scope=scope, now=now or self._clock())

    def local_container_receipt(
        self,
        *,
        scope: ResourceScope,
        attempt_id: str,
        evidence_digest: Checksum,
        kind: str = "collect",
        outcome: AdapterStatus = AdapterStatus.OK,
        tool: ReceiptTool | None = None,
        command_key: str | None = None,
        now: datetime | None = None,
    ) -> LocalContainerReceipt:
        """从**真实容器台账**投影出本地回执；台账为空就直接报错。

        本地执行不落远程执行三张表（那里没有 provider 版本可指），但它同样是
        typed receipt：``container_execution_id`` / ``image_id`` / ``command_key`` /
        ``trace_sha256`` 一律取自 ``platform_unified_tool_executions``，不接受调用方
        手工填 id —— 这正是方案 §5.4 第 165 行要堵的假 container ID。

        一个 attempt 写了多少工具调用就有多少行台账，但容器只有一个（发布时
        整次执行共享同一个容器）；多个容器身份说明台账已被并发改写。``command_key``
        不传时默认指向最后一次调用（证据由它产生）；传了就必须能在台账里查到。
        """

        rows = self._store.container_ledger(scope=scope, attempt_id=attempt_id)
        if not rows:
            raise ConflictError(
                "该 attempt 没有容器执行台账，无法生成本地回执", attempt_id=attempt_id
            )
        distinct = {str(row["container_execution_id"]) for row in rows}
        if len(distinct) != 1:
            raise ArtifactIntegrityError("一次 attempt 出现多个容器执行身份",
                                         containers=sorted(distinct))
        if command_key is None:
            row = rows[-1]
        else:
            matched = [item for item in rows if str(item["command_key"]) == command_key]
            if not matched:
                raise ConflictError(
                    "该命令键没有对应的容器执行台账",
                    command_key=command_key,
                    recorded=[str(item["command_key"]) for item in rows],
                )
            row = matched[-1]
        container = str(row["container_execution_id"])
        image_id = str(row["image_id"] or "")
        key = str(row["command_key"] or "")
        trace = str(row["trace_sha256"] or "")
        if not _HEX32.fullmatch(container) or not _SHA256.fullmatch(trace) \
                or not image_id or not key:
            raise ArtifactIntegrityError("容器台账缺少可用于回执的身份字段", attempt_id=attempt_id)
        try:
            return LocalContainerReceipt(
                transport=TRANSPORT_LOCAL,  # type: ignore[arg-type]
                kind=kind,  # type: ignore[arg-type]
                outcome=outcome, occurred_at=now or self._clock(), detail=f"容器 {container}",
                container_execution_id=container, image_id=image_id, command_key=key,
                trace_sha256=trace, evidence_digest=evidence_digest, tool=tool,
            )
        except ValidationError as exc:
            raise InvalidRequestError("本地回执字段不符合契约", error=str(exc)) from exc

    # ------------------------------------------------------------------ 内部

    def _append(
        self,
        record: RemoteExecutionRecord,
        *,
        kind: str,
        outcome: AdapterStatus,
        actor: str,
        now: datetime,
        request: object,
        response: object,
        remote_job_id: str | None,
        detail: str = "",
        evidence_digest: Checksum | None = None,
        evidence_ref: str | None = None,
        tool: ReceiptTool | None = None,
    ) -> ExecutionReceiptRow:
        receipt = RemoteProviderReceipt(
            transport=TRANSPORT_REMOTE,  # type: ignore[arg-type]
            kind=kind,  # type: ignore[arg-type]
            outcome=outcome,
            detail=_clip(detail), occurred_at=now, execution_id=record.execution_id,
            provider_version_id=record.provider_version_id, remote_job_id=remote_job_id,
            input_digest=record.input_digest, attempt_identity=record.attempt_identity,
            evidence_digest=evidence_digest, tool=tool, evidence_ref=evidence_ref,
        )
        logger.info(
            "execution receipt run_id=%s stage_id=%s kind=%s outcome=%s",
            record.run_id, record.stage_id, kind, outcome.value,
        )
        return self._store.append_receipt(
            scope=record.scope, execution_id=record.execution_id, receipt=receipt,
            request_digest=_request_digest(kind, record, request),
            response_digest=_response_digest(response, detail=receipt.detail),
            actor=actor,
        )

    def _unknown(
        self,
        record: RemoteExecutionRecord,
        *,
        kind: str,
        actor: str,
        now: datetime,
        error: BaseException,
        request: object,
        response: object,
        receipts: list[ExecutionReceiptRow] | None = None,
    ) -> ExecutionOutcome:
        """动作抛异常 = 结果未知：既不写成功也不写失败，交给后续回查。"""

        detail = f"动作 {kind} 异常，结果未定"
        receipt = self._append(
            record, kind=kind, outcome=AdapterStatus.UNCERTAIN, actor=actor, now=now,
            request=request, response=response, remote_job_id=record.remote_job_id,
            detail=f"{detail}：{_clip(redact_text(str(error)))}",
        )
        collected = tuple(receipts or ()) + (receipt,)
        if record.terminal:
            return ExecutionOutcome(record, collected, "执行已终结，异常只留痕")
        if record.state is ExecutionState.UNCERTAIN:
            return ExecutionOutcome(record, collected, detail)
        updated = self._store.advance(
            scope=record.scope, execution_id=record.execution_id,
            state=ExecutionState.UNCERTAIN, outcome=AdapterStatus.UNCERTAIN,
            fencing_token=record.fencing_token, now=now,
        )
        return ExecutionOutcome(updated, collected, detail)


def _require_job(record: RemoteExecutionRecord) -> str:
    if record.remote_job_id is None:
        raise ConflictError(
            "该执行还没有远程作业身份，必须先按幂等键回查", execution_id=record.execution_id
        )
    return record.remote_job_id


def _tool_for(provider: ProviderVersionRecord, filename: str) -> ReceiptTool | None:
    """证据归属只认已批准能力；查不到就返回 ``None``，不编一个工具出来。"""

    tool = provider.tool_for_report(filename)
    if tool is None:
        return None
    return ReceiptTool(name=tool.name, version=tool.version, adapter=tool.adapter,
                       parser=tool.parser)


def _query_evidence(provider: ProviderVersionRecord, result: QueryResult) -> dict[str, Any]:
    """把一次 ``query`` 的报告描述翻成可归因的证据字段；归不了因就一个都不带。

    ``evidence_digest`` 与 ``tool`` 必须成对出现（见 ``ReceiptHead._attributable``），
    而“已批准的工具身份”只属于 provider 目录：查不到身份时宁可留空，状态推进照旧，
    证据能不能发布仍然由 :meth:`RemoteExecutionService.collect` 定。
    """

    name = result.native_report
    checksum = result.native_report_checksum
    if result.status is not AdapterStatus.OK or not result.evidence_ready \
            or name is None or checksum is None:
        return {}
    tool = _tool_for(provider, name)
    if tool is None:
        return {}
    return {"evidence_ref": name, "evidence_digest": checksum, "tool": tool}


def _pick_evidence(
    provider: ProviderVersionRecord, files: Sequence[RemoteFile]
) -> tuple[RemoteFile, ReceiptTool] | None:
    """按文件名字典序取第一个有已批准解析器的产物；结果必须可重现。"""

    for item in sorted(files, key=lambda ref: ref.name):
        tool = _tool_for(provider, item.name)
        if tool is not None:
            return item, tool
    return None


def files_digest(files: Sequence[RemoteFile]) -> str:
    """一批产物的整体摘要：名称 + 单文件 checksum 全进指纹，与返回顺序无关。"""

    return text_bundle_digest({
        "files": [
            {"name": item.name, "checksum": item.checksum}
            for item in sorted(files, key=lambda ref: ref.name)
        ]
    })


def _outcome_for(target: ExecutionState, action: AdapterStatus) -> AdapterStatus:
    """终结成因：作业失败不能记成 ``ok``，未知不能记成结论。"""

    fixed = _TERMINAL_OUTCOME.get(target)
    if fixed is not None:
        return fixed
    if target is ExecutionState.FAILED and action is AdapterStatus.OK:
        return AdapterStatus.FAILED
    return action


def _request_value(request: object) -> Any:
    """请求的可摘要表示：结果对象走 ``model_dump``，其余退化成字符串，不静默丢弃。"""

    if isinstance(request, BaseModel):
        return request.model_dump(mode="json")
    if request is None or isinstance(request, str | int | float | bool):
        return request
    if isinstance(request, dict):
        return {str(key): _request_value(value) for key, value in request.items()}
    if isinstance(request, list | tuple):
        return [_request_value(value) for value in request]
    return repr(request)


def _request_digest(kind: str, record: RemoteExecutionRecord, request: object) -> str:
    """请求摘要：记下“这次是按什么身份问的桥”，与响应摘要配成一对。"""

    return text_bundle_digest({
        "kind": kind, "execution_id": record.execution_id,
        "idempotency_key": record.identity.idempotency_key,
        "attempt_identity": record.attempt_identity, "fencing_token": record.fencing_token,
        "request": _request_value(request),
    })


def _response_digest(response: object, *, detail: str) -> str:
    """响应摘要：桥侧结果对象原样进指纹；没有结果时只记一句话。"""

    if isinstance(response, BaseModel):
        body: Any = response.model_dump(mode="json")
    elif response is None:
        body = {"detail": detail}
    else:
        body = {"value": _request_value(response)}
    if not isinstance(body, dict):
        body = {"value": body}
    return text_bundle_digest(body)


def _clip(text: str) -> str:
    return redact_text(text)[:_DETAIL_LIMIT]


__all__ = ["ExecutionOutcome", "RemoteExecutionService", "files_digest"]
