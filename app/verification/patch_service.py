"""Agent Debug 补丁的服务端事实链：登记 → 审批 → 派生子 Run（P5b）。

四条不可越过的边界（红线 1/4/6/9 的服务端化）：

* **登记只认真实失败证据**：父 Run 必须终态 FAILED 且已发布 Manifest，提案必须
  挂在真实失败的阶段上；base/protected 摘要一律由服务端从冻结输入与 Revision
  真实字节复算，不接受调用方自报。
* **批准是两阶段**：锁外复验（读 MinIO 字节）→ 短事务行锁内只做 MySQL 的
  CAS + 幂等 + 落决定。``refused`` 也是一行真实记录；父 Run 被取消后迟到的
  批准必须拒（方案 §3.4 第 79 行）。
* **reverify 不改写父 Run**：批准后派生新 Revision（不覆盖用户草稿）＋新 Plan
  版本＋子 Run；``UNIQUE(parent_run_id, proposal_id, reverify_operation)`` 保证
  重复点击只拿到同一个子 Run。父 Run 的失败结论原样保留。
* **本域没有 PASS**：补丁是否修好只由子 Run 的 ``results.xml`` 说；本服务的
  任何返回值都不含验证结论。

子 Run 走统一执行链；identity1/identity2 显式分派，派生操作身份支持中断恢复，
不会将 identity2 降级写回旧草稿，也不把当前工作区文件作为补丁基准。
"""

from __future__ import annotations

import difflib
import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

from app.design.asset_revision_service import AssetRevisionService
from app.design.ledger import RevisionLedgerStore, RevisionOperation
from app.design.ledger_service import RevisionLedgerService
from app.design.models import DraftFile
from app.design.service import RevisionSnapshot
from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import MAX_SOURCE_BYTES, text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.verification.patch_models import (
    MAX_FIX_GENERATIONS,
    DecisionOutcome,
    PatchAction,
    PatchDecision,
    PatchFile,
    PatchProposal,
    ProposalState,
    ProtectedInput,
    ProtectedRole,
    ReverifyReceipt,
    RunLineageEdge,
    proposal_allows,
    protected_digest,
)
from app.verification.patch_store import PatchStore
from app.verification.plan_models import AssetRole, parse_plan_pin
from app.verification.task_service import VerificationTaskService
from app.verification.workflow_store import VerificationWorkflowStore
from app.workflow.unified.input_pin import RunInputPin
from app.workflow.unified.models import LogicalRun, RunState, StageState
from app.workflow.unified.profiles import ManagedRunSubmission
from app.workflow.unified.runs import LogicalRunStore

#: 补丁只允许改动 RTL 源文件；验证包角色由 PROTECTED_ROLES 单独看守。
_RTL_SUFFIXES = frozenset({".sv", ".v", ".svh"})
_ROLE_MAP = {
    AssetRole.TESTBENCH: ProtectedRole.TEST,
    AssetRole.REFERENCE_MODEL: ProtectedRole.REFERENCE_MODEL,
    AssetRole.ASSERTIONS: ProtectedRole.ASSERTION,
}
#: 补丁正文 bundle 的 schema；与 patch_ref 指向的 JSON 同源。
BUNDLE_SCHEMA = 1


def _hex24(digest: str) -> str:
    return digest.split(":", 1)[1][:24]


class PatchService:
    def __init__(
        self, *, database: PlatformDatabase, store: PatchStore, runs: LogicalRunStore,
        ledger: RevisionLedgerStore, designs: RevisionLedgerService,
        tasks: VerificationTaskService, pins: VerificationWorkflowStore,
        submissions: ManagedRunSubmission, artifacts: ArtifactStore,
    ) -> None:
        self._db = database
        self._store = store
        self._runs = runs
        self._ledger = ledger
        self._designs = designs
        self._tasks = tasks
        self._pins = pins
        self._submissions = submissions
        self._artifacts = artifacts

    # ------------------------------------------------------------------ 登记

    def register(
        self, *, scope: ResourceScope, actor: str, run_id: str, stage_id: str,
        proposed: Mapping[str, str], attempt_id: str | None = None,
        trace: Mapping[str, Any] | None = None, llm_calls: int = 0, now: datetime,
        debug_fence: int | None = None,
    ) -> tuple[PatchProposal, bool]:
        """基于真实失败证据登记提案；同内容重放返回既有提案（内容幂等）。"""

        if not scope.executable:
            raise InvalidRequestError("补丁提案必须落在可执行工作区")
        run = self._run(scope, run_id)
        if run.state is not RunState.FAILED or run.cancel_requested_at is not None:
            raise ConflictError("只有真实失败的 Run 才能登记补丁提案",
                                state=run.state.value, reason="RUN_NOT_TERMINAL")
        if run.manifest is None:
            raise ConflictError("Run 尚未发布失败证据，不能登记提案", reason="EVIDENCE_MISSING")
        stages = {item.stage_id: item for item in self._runs.stages(scope=scope, run_id=run_id)}
        stage = stages.get(stage_id)
        if stage is None:
            raise InvalidRequestError("阶段不属于该 Run", stage_id=stage_id)
        if stage.state is not StageState.FAILED:
            raise ConflictError("提案必须挂在真实失败的阶段上", stage_id=stage_id)
        pin = self._plan_pin(run)
        if attempt_id is not None and not self._store.attempt_belongs(
            scope=scope, run_id=run_id, stage_id=stage_id, attempt_id=attempt_id
        ):
            raise InvalidRequestError("attempt 不属于该 Run 的阶段，不能编造证据身份")
        policy = pin.plan_pin.agent
        if not policy.enabled:
            if llm_calls:
                raise ConflictError("Agent 修复未启用，提案不能声明 LLM 调用", reason="BUDGET_EXCEEDED")
            limit = MAX_FIX_GENERATIONS
        else:
            if llm_calls > policy.llm_calls_budget:
                raise ConflictError("提案声明的 LLM 调用超出 Plan 预算", reason="BUDGET_EXCEEDED")
            limit = min(MAX_FIX_GENERATIONS, policy.max_generations)
        edge = self._store.lineage_by_child(scope=scope, child_run_id=run_id)
        generation = (edge.generation if edge is not None else 0) + 1
        if generation > limit:
            raise ConflictError("已达修复世代上限，停止并报告",
                                reason="GENERATION_LIMIT", generation=generation, limit=limit)
        snapshot = self._designs.read_revision(scope=scope, revision_id=run.design_revision_id)
        protected = self._protected_inputs(pin, snapshot.texts)
        for asset in pin.plan_pin.assets.protected_files:
            if asset.path in snapshot.texts and text_digest(snapshot.texts[asset.path]) != asset.checksum:
                raise ConflictError("验证包与 Plan 冻结摘要不一致", reason="PROTECTED_INPUT_CHANGED")
        if not proposed:
            raise InvalidRequestError("补丁不能为空")
        guarded = {item.path for item in protected}
        files: list[PatchFile] = []
        bundle_files: dict[str, str] = {}
        for path, text in sorted(proposed.items()):
            if path not in snapshot.texts:
                raise InvalidRequestError("补丁只能改动基准 Revision 里已有的文件", path=path)
            if path in guarded:
                raise InvalidRequestError("Agent 不得改动受保护输入", path=path)
            if PurePosixPath(path).suffix not in _RTL_SUFFIXES:
                raise InvalidRequestError("补丁只允许 RTL 源文件", path=path)
            if not text or len(text.encode("utf-8")) > MAX_SOURCE_BYTES:
                raise InvalidRequestError("补丁正文必须非空且不超过单文件上限", path=path)
            base_text = snapshot.texts[path]
            base_checksum = text_digest(base_text)
            proposed_checksum = text_digest(text)
            if base_checksum == proposed_checksum:
                raise InvalidRequestError("补丁没有改变任何字节", path=path)
            diff = list(difflib.unified_diff(
                base_text.splitlines(), text.splitlines(),
                fromfile=f"a/{path}", tofile=f"b/{path}", lineterm="",
            ))
            additions = sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
            deletions = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))
            if not additions and not deletions:
                raise InvalidRequestError("补丁没有行级改动，证据不一致", path=path)
            diff_bytes = ("\n".join(diff) + "\n").encode("utf-8")
            diff_ref = self._artifacts.put_bytes(
                run_id=run_id, name=f"patchdiff_{_hex24(sha256_of(diff_bytes))}",
                data=diff_bytes, kind=ArtifactKind.REPORT, media_type="text/x-diff",
                filename=f"{PurePosixPath(path).name}.diff",
            )
            files.append(PatchFile(
                path=path, role="rtl", base_checksum=base_checksum,
                proposed_checksum=proposed_checksum, additions=additions,
                deletions=deletions, diff_ref=diff_ref,
            ))
            bundle_files[path] = text
        bundle = {"schema": BUNDLE_SCHEMA, "run_id": run_id, "files": bundle_files}
        patch_ref = self._artifacts.put_json(
            run_id=run_id, name=f"patch_{_hex24(text_bundle_digest(bundle))}",
            payload=bundle, filename="patch.json",
        )
        trace_ref = None
        if trace is not None:
            payload = dict(trace)
            trace_ref = self._artifacts.put_json(
                run_id=run_id, name=f"agenttrace_{_hex24(text_bundle_digest(payload))}",
                payload=payload, filename="agent-trace.json",
            )
        proposal = PatchProposal(
            proposal_id="0" * 32, scope=scope, run_id=run_id, stage_id=stage_id,
            attempt_id=attempt_id, design_id=run.design_id,
            base_revision_id=run.design_revision_id, base_pin_sha256=pin.checksum,
            protected_inputs=protected, files=tuple(files), trace_ref=trace_ref,
            patch_ref=patch_ref, generation=generation, llm_calls=llm_calls,
            agent_config_digest=text_bundle_digest(policy.model_dump(mode="json")),
            created_by=actor, created_at=now,
        )
        # 主键由内容摘要派生：同一份改动登记两次得到同一个提案，而不是两条。
        proposal = proposal.model_copy(update={
            "proposal_id": sha256_of(proposal.checksum.encode("ascii"))[7:39],
        })
        reasons = () if attempt_id is not None else ("EVIDENCE_MISSING",)
        return self._store.insert(proposal, reasons=reasons, debug_fence=debug_fence)

    # ------------------------------------------------------------------ 审批

    def decide(
        self, *, scope: ResourceScope, actor: str, run_id: str, proposal_id: str,
        action: PatchAction, expected_version: int, comment: str = "", now: datetime,
    ) -> tuple[PatchDecision, PatchProposal]:
        """批准/拒绝：锁外复验字节 → 短事务 CAS + 幂等；refused 也留真实一行。"""

        proposal = self._proposal(scope, run_id, proposal_id)
        request_digest = text_bundle_digest({
            "action": action.value, "expected_version": expected_version,
            "comment": comment, "actor": actor,
        })
        with self._db.connection() as conn:
            prior = self._store.decision_by_request(
                conn, scope=scope, proposal_id=proposal_id, action=action,
                request_digest=request_digest,
            )
        if prior is not None:
            return prior, self._proposal(scope, run_id, proposal_id)
        # 阶段一（无锁）：读真实字节复验。MinIO 读取绝不进入后面的行锁事务。
        run = self._run(scope, run_id)
        pin = self._plan_pin(run)
        snapshot = self._designs.read_revision(scope=scope, revision_id=proposal.base_revision_id)
        observed = protected_digest(self._protected_inputs(pin, snapshot.texts))
        byte_reason = self._byte_reason(proposal, pin, snapshot) if action is PatchAction.APPROVE else ""
        with self._db.transaction() as conn:
            self._store.lock_run(conn, scope=scope, run_id=run_id)
            locked = self._store.lock(conn, scope=scope, proposal_id=proposal_id)
            now = self._store.clock(conn)
            prior = self._store.decision_by_request(
                conn, scope=scope, proposal_id=proposal_id, action=action,
                request_digest=request_digest,
            )
            if prior is not None:
                return prior, locked
            verified_pin = self._pin_checksum(conn, scope=scope, run_id=run_id)
            db_reason = (
                self._db_reason(conn, scope=scope, proposal=locked, run_id=run_id)
                if action is PatchAction.APPROVE else ""
            )
            if locked.state is ProposalState.PROPOSED and locked.approval_deadline <= now:
                reason, target = "PROPOSAL_STALE", ProposalState.EXPIRED
            else:
                reason, target = self._resolve(locked, action, expected_version, byte_reason or db_reason)
            if target is not None:
                moved = self._store.transition(
                    conn, scope=scope, proposal_id=proposal_id,
                    expected_version=locked.decision_version, source=locked.state,
                    target=target, closed_at=now, reasons=(reason,) if reason else (),
                )
                if not moved:  # pragma: no cover - 行锁内 CAS 不应失配
                    raise ConflictError("提案状态并发变化，审批未落地")
            outcome = (
                DecisionOutcome.APPLIED
                if target in (ProposalState.APPROVED, ProposalState.REJECTED)
                else DecisionOutcome.REFUSED
            )
            decision = PatchDecision(
                decision_id=uuid4().hex, scope=scope, proposal_id=proposal_id,
                run_id=locked.run_id, action=action, expected_version=expected_version,
                applied_version=expected_version if outcome is DecisionOutcome.APPLIED
                else locked.decision_version,
                request_digest=request_digest, verified_pin_sha256=verified_pin,
                verified_protected_digest=observed, outcome=outcome,
                reason_code=reason, comment=comment, actor=actor, occurred_at=now,
            )
            if not self._store.insert_decision(conn, decision):
                replay = self._store.decision_by_request(
                    conn, scope=scope, proposal_id=proposal_id, action=action,
                    request_digest=request_digest,
                )
                if replay is None:  # pragma: no cover - 撞键却读不到
                    raise ArtifactIntegrityError("审批决定写入冲突后不可读")
                return replay, locked
        return decision, self._proposal(scope, run_id, proposal_id)

    @staticmethod
    def _resolve(
        locked: PatchProposal, action: PatchAction, expected_version: int, drift: str,
    ) -> tuple[str, ProposalState | None]:
        """行锁内裁决：CAS 优先；漂移可失效；其余按状态机。返回 (异常码, 目标态)。"""

        if expected_version != locked.decision_version:
            return "CAS_MISMATCH", None
        if action is PatchAction.APPROVE:
            if drift:
                target = (
                    ProposalState.CANCELED if drift == "RUN_CANCELED" else ProposalState.INVALIDATED
                )
                if proposal_allows(locked.state, target):
                    return drift, target
                return (drift if locked.state is ProposalState.PROPOSED else "STATE_NOT_APPROVABLE"), None
            if locked.state is ProposalState.PROPOSED:
                return "", ProposalState.APPROVED
            return "STATE_NOT_APPROVABLE", None
        if locked.state is ProposalState.PROPOSED:
            return "", ProposalState.REJECTED
        return "STATE_NOT_APPROVABLE", None

    # ------------------------------------------------------------------ reverify

    def reverify(
        self, *, scope: ResourceScope, actor: str, run_id: str, proposal_id: str, now: datetime,
    ) -> ReverifyReceipt:
        """批准后派生新 Revision＋新 Plan＋子 Run；同一 operation 幂等复用。"""
        self._proposal(scope, run_id, proposal_id)
        with self._store.reverify_guard(scope=scope, proposal_id=proposal_id):
            return self._reverify(scope=scope, actor=actor, run_id=run_id, proposal_id=proposal_id, now=now)

    def _reverify(
        self, *, scope: ResourceScope, actor: str, run_id: str, proposal_id: str, now: datetime,
    ) -> ReverifyReceipt:
        proposal = self._proposal(scope, run_id, proposal_id)
        if proposal.state is not ProposalState.APPROVED:
            raise ConflictError("只有已批准的提案才能派生子 Run", reason="STATE_NOT_APPROVABLE")
        operation = sha256_of(
            f"{run_id}:{proposal_id}:{proposal.checksum}".encode("ascii")
        )[7:39]
        existing = self._store.lineage_by_operation(
            scope=scope, parent_run_id=run_id, proposal_id=proposal_id,
            reverify_operation=operation,
        )
        if existing is not None:
            return self._receipt(existing, reused=True)
        run = self._run(scope, run_id)
        pin = self._plan_pin(run)
        snapshot = self._designs.read_revision(scope=scope, revision_id=proposal.base_revision_id)
        revision_operation = RevisionOperation("commit", f"derived:{operation}", proposal.checksum)
        derived = self._ledger.prior_operation(scope, proposal.design_id, revision_operation)
        if derived is not None:
            self._designs.read_revision(scope=scope, revision_id=derived.design_revision_id)
        reason = self._byte_reason(proposal, pin, snapshot)
        if not reason:
            with self._db.connection() as conn:
                reason = self._db_reason(
                    conn, scope=scope, proposal=proposal, run_id=run_id,
                    derived_revision_id=None if derived is None else derived.design_revision_id,
                )
        if reason:
            with self._db.transaction() as conn:
                locked = self._store.lock(conn, scope=scope, proposal_id=proposal_id)
                if locked.state is ProposalState.APPROVED:
                    self._store.transition(
                        conn, scope=scope, proposal_id=proposal_id,
                        expected_version=locked.decision_version, source=ProposalState.APPROVED,
                        target=ProposalState.INVALIDATED, closed_at=now, reasons=(reason,),
                    )
            raise ConflictError("reverify 前输入已变化，提案失效", reason=reason)
        approval = next(
            (item for item in reversed(self._store.list_decisions(scope=scope, proposal_id=proposal_id))
             if item.action is PatchAction.APPROVE and item.outcome is DecisionOutcome.APPLIED),
            None,
        )
        if approval is None:
            raise ArtifactIntegrityError("已批准提案缺少落地决定，谱系无法绑定")
        bundle = self._bundle(proposal, snapshot)
        if derived is None:
            if snapshot.manifest.get("schema_version") == 2:
                result = AssetRevisionService(self._db, self._artifacts).derive_patch(
                    scope=scope, design_id=proposal.design_id, base_revision_id=proposal.base_revision_id,
                    proposed=bundle, operation=revision_operation, actor=actor, now=now,
                )
            else:
                new_body = snapshot.body.model_copy(update={
                    "files": tuple(
                        DraftFile(path=item.path, role=item.role, text=bundle.get(item.path, item.text))
                        for item in snapshot.body.files
                    ),
                    "base_revision_id": None,
                })
                design = self._ledger.get(scope=scope, design_id=proposal.design_id)
                if design is None:
                    raise ResourceNotFoundError("设计不存在", design_id=proposal.design_id)
                result = self._designs.commit_derived(
                    scope=scope, design=design, body=new_body, actor=actor, now=now,
                    message=f"agent patch {proposal_id}", operation=revision_operation,
                    expected_parent=proposal.base_revision_id,
                )
            derived = result.revision
        new_revision_id = derived.design_revision_id
        if new_revision_id == proposal.base_revision_id:
            raise ArtifactIntegrityError("补丁未产生新的 Revision")
        task_id = pin.task_id
        assert task_id is not None and pin.plan_version_id is not None and pin.plan_pin is not None
        marker = f"reverify:{operation}"
        parent_plan = self._tasks.get_plan(
            scope=scope, design_id=proposal.design_id, task_id=task_id,
            plan_version_id=pin.plan_version_id,
        )
        # 派生版本带来源标记：同配置＋同 operation 的中断重放命中内容去重拿回
        # 同一版本；不同提案的派生各自成版，旁表 UNIQUE(plan_version_id) 不冲突。
        plan, _ = self._tasks.append_plan(
            scope=scope, design_id=proposal.design_id, task_id=task_id,
            body=parent_plan.body.model_copy(update={"derived_from": marker}),
            message=marker, actor=actor, now=now,
        )
        new_pin = pin.plan_pin.model_copy(update={"revision_id": new_revision_id})
        self._pins.pin_plan(
            scope=scope, design_id=proposal.design_id, task_id=task_id,
            plan_version_id=plan.plan_version_id, pin=new_pin, actor=actor, now=now,
        )
        # 子 Run 用父 Run 主体＋确定性幂等键：并发/中断重放都收敛到同一个 Run。
        from app.persistence.identity_directory import IdentityTransaction
        from app.security.execution_authorization import ExecutionAuthorizationGate
        ExecutionAuthorizationGate(self._db).check(run_id, scope)
        with self._db.connection() as conn:
            authorization = IdentityTransaction(self._db, conn).get("executions", run_id)
        submission = self._submissions.submit(
            authorization=authorization,
            scope=scope, actor=run.actor, design_id=proposal.design_id,
            design_revision_id=new_revision_id, profile=parent_plan.body.profile,
            version=parent_plan.body.profile_version, idempotency_key=marker,
            resources=parent_plan.body.resources, accept_clamp=parent_plan.body.accept_clamp,
            top_module=parent_plan.body.top_module, verification_task_id=task_id,
            verification_plan_version_id=plan.plan_version_id,
        )
        edge = RunLineageEdge(
            lineage_id=uuid4().hex, scope=scope, parent_run_id=run_id,
            child_run_id=submission.run.run_id, proposal_id=proposal_id,
            decision_id=approval.decision_id, reverify_operation=operation,
            design_id=proposal.design_id, parent_revision_id=proposal.base_revision_id,
            new_revision_id=new_revision_id, plan_version_id=plan.plan_version_id,
            generation=proposal.generation, created_by=actor, created_at=now,
        )
        if not self._store.insert_lineage(edge):
            existing = self._store.lineage_by_operation(
                scope=scope, parent_run_id=run_id, proposal_id=proposal_id,
                reverify_operation=operation,
            )
            if existing is None:  # pragma: no cover - 撞键却读不到
                raise ArtifactIntegrityError("谱系写入冲突后不可读")
            return self._receipt(existing, reused=True)
        return self._receipt(edge, reused=False)

    @staticmethod
    def _receipt(edge: RunLineageEdge, *, reused: bool) -> ReverifyReceipt:
        return ReverifyReceipt(
            parent_run_id=edge.parent_run_id, child_run_id=edge.child_run_id,
            proposal_id=edge.proposal_id, new_revision_id=edge.new_revision_id,
            plan_version_id=edge.plan_version_id, generation=edge.generation,
            reused_existing=reused, created_at=edge.created_at,
        )

    # ------------------------------------------------------------------ 证据读取

    def patch_bytes(self, *, scope: ResourceScope, run_id: str, proposal_id: str) -> tuple[ArtifactRef, bytes]:
        proposal = self._proposal(scope, run_id, proposal_id)
        return proposal.patch_ref, self._artifacts.read_bytes(proposal.patch_ref)

    def trace_bytes(self, *, scope: ResourceScope, run_id: str, proposal_id: str) -> tuple[ArtifactRef, bytes]:
        proposal = self._proposal(scope, run_id, proposal_id)
        if proposal.trace_ref is None:
            raise ResourceNotFoundError("该提案没有登记 Agent 轨迹", proposal_id=proposal_id)
        return proposal.trace_ref, self._artifacts.read_bytes(proposal.trace_ref)

    def diff_bytes(
        self, *, scope: ResourceScope, run_id: str, proposal_id: str, path: str,
    ) -> tuple[ArtifactRef, bytes]:
        proposal = self._proposal(scope, run_id, proposal_id)
        item = next((file for file in proposal.files if file.path == path), None)
        if item is None:
            raise ResourceNotFoundError("补丁不含该文件", path=path)
        return item.diff_ref, self._artifacts.read_bytes(item.diff_ref)

    # ------------------------------------------------------------------ 内部复验

    def _run(self, scope: ResourceScope, run_id: str) -> LogicalRun:
        run = self._runs.get(scope=scope, run_id=run_id)
        if run is None:
            raise ResourceNotFoundError("逻辑 Run 不存在", run_id=run_id)
        return run

    def _proposal(self, scope: ResourceScope, run_id: str, proposal_id: str) -> PatchProposal:
        proposal = self._store.get(scope=scope, proposal_id=proposal_id)
        if proposal is None or proposal.run_id != run_id:
            raise ResourceNotFoundError("补丁提案不存在", proposal_id=proposal_id)
        return proposal

    def _plan_pin(self, run: LogicalRun) -> RunInputPin:
        pin = self._runs.input_pin(scope=run.scope, run_id=run.run_id)
        if pin is None or pin.source != "plan" or pin.plan_pin is None:
            raise ConflictError("Run 缺少冻结的 Plan 完整输入，无法建立补丁基准",
                                run_id=run.run_id, reason="EVIDENCE_MISSING")
        return pin

    def _protected_inputs(self, pin: RunInputPin, texts: Mapping[str, str]) -> tuple[ProtectedInput, ...]:
        """受保护基准：Revision 内有真实字节的复算摘要；其余用 Plan 冻结的期望摘要。

        验证包可以 baked 在批准镜像里（不在 Revision 内）：此时 Plan 冻结的
        ``PlanAsset.checksum`` 就是期望基准，批准时复验的仍是同一份冻结输入。
        """

        assert pin.plan_pin is not None
        items: list[ProtectedInput] = []
        for asset in pin.plan_pin.assets.protected_files:
            checksum = text_digest(texts[asset.path]) if asset.path in texts else asset.checksum
            items.append(ProtectedInput(path=asset.path, role=_ROLE_MAP[asset.role], checksum=checksum))
        return tuple(items)

    def _byte_reason(self, proposal: PatchProposal, pin: RunInputPin, snapshot: RevisionSnapshot) -> str:
        """锁外字节复验：受保护摘要与逐文件基准都必须与提案一致。"""

        if protected_digest(self._protected_inputs(pin, snapshot.texts)) != proposal.protected_checksum:
            return "PROTECTED_INPUT_CHANGED"
        for item in proposal.files:
            text = snapshot.texts.get(item.path)
            if text is None or text_digest(text) != item.base_checksum:
                return "BASE_PIN_DRIFT"
        return ""

    def _pin_checksum(self, conn: Any, *, scope: ResourceScope, run_id: str) -> str:
        row = self._db.fetch_one(
            conn, "SELECT pin_sha256 FROM platform_run_input_pins WHERE run_id=%s AND scope_key=%s",
            (run_id, scope.scope_key),
        )
        if row is None:
            raise ArtifactIntegrityError("绑定 Plan 的 Run 缺失冻结输入", run_id=run_id)
        return str(row["pin_sha256"])

    def _db_reason(self, conn: Any, *, scope: ResourceScope, proposal: PatchProposal, run_id: str,
                   derived_revision_id: str | None = None) -> str:
        """行锁内只碰 MySQL 的复验：Run 状态、冻结输入、head、Plan 旁表。"""

        run_row = self._db.fetch_one(
            conn, "SELECT state,cancel_requested_at FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s",
            (run_id, scope.scope_key),
        )
        if run_row is None:
            raise ResourceNotFoundError("逻辑 Run 不存在", run_id=run_id)
        state = str(run_row["state"])
        if state == RunState.CANCELED.value or run_row["cancel_requested_at"] is not None:
            return "RUN_CANCELED"
        if state != RunState.FAILED.value:
            return "RUN_NOT_TERMINAL"
        pin_row = self._db.fetch_one(
            conn, "SELECT pin_sha256,plan_version_id FROM platform_run_input_pins "
            "WHERE run_id=%s AND scope_key=%s", (run_id, scope.scope_key),
        )
        if pin_row is None:
            raise ArtifactIntegrityError("绑定 Plan 的 Run 缺失冻结输入", run_id=run_id)
        if str(pin_row["pin_sha256"]) != proposal.base_pin_sha256:
            return "BASE_PIN_DRIFT"
        head = self._db.fetch_one(
            conn, "SELECT head_revision_id FROM platform_unified_design_heads "
            "WHERE design_id=%s AND scope_key=%s", (proposal.design_id, scope.scope_key),
        )
        head_id = None if head is None else head["head_revision_id"]
        if head_id != (derived_revision_id or proposal.base_revision_id):
            return "REVISION_REPLACED"
        binding = self._db.fetch_one(
            conn, "SELECT spec_json,checksum FROM platform_verification_plan_bindings "
            "WHERE plan_version_id=%s AND scope_key=%s",
            (pin_row["plan_version_id"], scope.scope_key),
        )
        if binding is None:
            raise ArtifactIntegrityError("Run 冻结输入指向的 Plan 旁表缺失", run_id=run_id)
        spec = json.loads(str(binding["spec_json"]))
        if text_bundle_digest(spec) != str(binding["checksum"]):
            raise ArtifactIntegrityError("Plan 完整输入与登记摘要不一致", run_id=run_id)
        plan_pin = parse_plan_pin(spec)
        observed = protected_digest(tuple(
            ProtectedInput(path=asset.path, role=_ROLE_MAP[asset.role], checksum=asset.checksum)
            for asset in plan_pin.assets.protected_files
        ))
        if observed != proposal.protected_checksum:
            return "PROTECTED_INPUT_CHANGED"
        return ""

    def _bundle(self, proposal: PatchProposal, snapshot: RevisionSnapshot) -> dict[str, str]:
        """从 MinIO 取补丁全文并逐文件核对摘要；任一不符都是完整性事故。"""

        raw = json.loads(self._artifacts.read_text(proposal.patch_ref))
        if not isinstance(raw, dict) or raw.get("schema") != BUNDLE_SCHEMA or raw.get("run_id") != proposal.run_id:
            raise ArtifactIntegrityError("补丁 bundle 形状无效", proposal_id=proposal.proposal_id)
        files = raw.get("files")
        expected = {item.path: item for item in proposal.files}
        if not isinstance(files, dict) or set(files) != set(expected):
            raise ArtifactIntegrityError("补丁 bundle 文件集与提案不一致", proposal_id=proposal.proposal_id)
        texts: dict[str, str] = {}
        for path, item in expected.items():
            text = files[path]
            if not isinstance(text, str) or text_digest(text) != item.proposed_checksum:
                raise ArtifactIntegrityError("补丁 bundle 字节与提案摘要不一致", path=path)
            base = snapshot.texts.get(path)
            if base is None or text_digest(base) != item.base_checksum:
                raise ArtifactIntegrityError("基准 Revision 字节与提案基准不一致", path=path)
            texts[path] = text
        return texts


__all__ = ["BUNDLE_SCHEMA", "PatchService"]