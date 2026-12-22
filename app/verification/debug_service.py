"""失败 Run → 持久 Debug 图 → 待审批提案；不改变父 Run，不执行模型命令。"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import BoundedSemaphore
from typing import Any

from pydantic import ValidationError

from app.agent.debug_policy import strip_bug_hints
from app.agent.llm_factory import LLMSelection, build_llm
from app.agent.prompt_guard import assert_no_secrets
from app.agent.unified_debug import DebugGraphState, apply_debug_output, build_debug_execution_graph, debug_prompt
from app.design.ledger_service import RevisionLedgerService
from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    LLMUnavailableError,
    ResourceNotFoundError,
)
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import text_bundle_digest
from app.security.scope import ResourceScope
from app.settings.providers import ProviderStore, resolve_llm_config
from app.settings.store import SettingsStore
from app.storage.artifact_store import ArtifactStore
from app.verification.debug_models import (
    TERMINAL_DEBUG,
    DebugExecution,
    DebugModelPin,
    DebugOutput,
)
from app.verification.debug_store import DebugExecutionStore
from app.verification.patch_service import PatchService
from app.verification.patch_store import PatchStore
from app.workflow.unified.evidence import RemoteSimulationEvidence, StagePublication
from app.workflow.unified.input_pin import RunInputPin
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.models import LogicalRun, RunState, StageState
from app.workflow.unified.reports import TestcasePayload, UnifiedReportService
from app.workflow.unified.runs import LogicalRunStore


@dataclass(frozen=True)
class DebugModel:
    selection: LLMSelection
    pin: DebugModelPin
    lease_seconds: int


def resolve_debug_model(*, env: Mapping[str, str], scope: ResourceScope, model_ref: str | None,
                        providers: ProviderStore, settings: SettingsStore) -> DebugModel:
    """租户级模型解析；只冻结非敏感配置，恢复时更换模型/端点/提供方版本直接拒绝。"""
    resolved = resolve_llm_config(env, store=providers, settings_store=settings,
                                 tenant_id=scope.tenant, provider_id=model_ref)
    selection = build_llm(resolved.env)
    model = selection.provenance.model
    if not model:
        raise LLMUnavailableError("Debug 必须明确固定 LLM_MODEL，不允许匿名 replay")
    revision = None
    if resolved.provider_id is not None:
        row = providers.get(scope.tenant, resolved.provider_id)
        if (row is None or not row.enabled or row.revision != resolved.provider_revision
                or row.model != model or row.base_url != resolved.env.get("LLM_BASE_URL")):
            raise ConflictError("模型提供方配置在装配时变化", reason="MODEL_CONFIG_DRIFT")
        revision = row.revision
    elif model_ref is not None and env.get("CDA_LLM_PROVIDER") != model_ref:
        raise LLMUnavailableError("离线模型引用与 Plan 不一致；需要显式固定 CDA_LLM_PROVIDER")
    timeout = selection.timeout_s or 120
    if timeout > 300:
        raise LLMUnavailableError("Debug 单次模型超时上限为300秒")
    identity = {
        "mode": selection.mode.value, "model": model, "provider_id": resolved.provider_id or model_ref,
        "provider_revision": revision, "endpoint": resolved.env.get("LLM_BASE_URL", ""),
        "record_dir": resolved.env.get("LLM_RECORD_DIR", ""),
        "max_tokens": resolved.env.get("LLM_MAX_TOKENS", ""), "timeout_s": timeout,
    }
    return DebugModel(selection, DebugModelPin(
        mode=selection.mode.value, model=model, provider_id=resolved.provider_id or model_ref,
        provider_revision=revision, config_digest=text_bundle_digest(identity),
        max_calls=min(64, resolved.max_calls or 64),
    ), lease_seconds=int(timeout) + 120)


class DebugService:
    def __init__(self, *, store: DebugExecutionStore, runs: LogicalRunStore,
                 manifests: RunManifestStore, designs: RevisionLedgerService,
                 patches: PatchService, proposals: PatchStore, artifacts: ArtifactStore,
                 models: Callable[[ResourceScope, str | None], DebugModel] | None = None,
                 delegated_models: Callable[[ResourceScope, str, str | None, dict], DebugModel] | None = None) -> None:
        self.store = store
        self._runs = runs
        self._manifests = manifests
        self._reports = UnifiedReportService(runs=runs, manifests=manifests)
        self._designs = designs
        self._patches = patches
        self._proposals = proposals
        self._artifacts = artifacts
        self._models = models
        self._delegated_models = delegated_models
        self._slots = BoundedSemaphore(2)

    def get(self, *, scope: ResourceScope, run_id: str) -> DebugExecution:
        result = self.store.get(scope=scope, run_id=run_id)
        if result is None:
            raise ResourceNotFoundError("Debug 执行不存在")
        return result

    @property
    def delegated(self) -> bool:
        return self._delegated_models is not None

    def _model(self, scope: ResourceScope, run_id: str, model_ref: str | None, delegation: dict | None) -> DebugModel:
        if self._delegated_models is not None:
            if delegation is None:
                raise ConflictError("旧 Debug 没有可靠的模型委托，请显式重新提交", reason="MODEL_DELEGATION_REQUIRED")
            return self._delegated_models(scope, run_id, model_ref, delegation)
        if self._models is None:
            raise LLMUnavailableError("Debug 企业模型未配置", reason="MODEL_NOT_CONFIGURED")
        return self._models(scope, model_ref)

    def start(self, *, scope: ResourceScope, run_id: str, stage_id: str, actor: str,
              delegation: dict | None = None) -> DebugExecution:
        existing = self.store.get(scope=scope, run_id=run_id)
        if existing is not None:
            if existing.stage_id != stage_id:
                raise ConflictError("该 Run 已固定 Debug 阶段，不能另开执行重置预算")
            if not self.delegated or self.store.delegation(scope=scope, run_id=run_id) is not None:
                return existing
        run, pin = self._inputs(scope, run_id)
        # 在建账和消费预算前复验原生失败证据；没有 results.xml 不启动模型。
        self._failure(scope, run_id, stage_id, run.manifest.version)
        if delegation is not None and delegation.get("subject") != actor:
            raise InvalidRequestError("Debug 委托与提交主体不一致")
        model = self._model(scope, run_id, pin.plan_pin.agent.model_ref, delegation)
        policy = pin.plan_pin.agent
        now = datetime.now(UTC)
        execution = DebugExecution(
            run_id=run_id, stage_id=stage_id, base_pin_sha256=pin.checksum,
            manifest_version=run.manifest.version, model=model.pin,
            call_limit=min(policy.llm_calls_budget, policy.max_iterations, model.pin.max_calls),
            created_by=actor, created_at=now, updated_at=now,
        )
        if delegation is None:
            return self.store.create(scope=scope, execution=execution)
        return self.store.create(scope=scope, execution=execution, delegation=delegation)

    def cancel(self, *, scope: ResourceScope, run_id: str) -> DebugExecution:
        self.get(scope=scope, run_id=run_id)
        self._proposals.cancel_run(scope=scope, run_id=run_id)
        return self.get(scope=scope, run_id=run_id)

    def housekeeping(self) -> int:
        return self._proposals.expire()

    def trace(self, *, scope: ResourceScope, run_id: str) -> dict[str, Any]:
        current = self.get(scope=scope, run_id=run_id)
        return {"execution": current.model_dump(mode="json"),
                "calls": [self._json(ref) for ref in current.checkpoint.history],
                "simulation_verdict": None, "requires_approval": True}

    def execute(self, *, scope: ResourceScope, run_id: str,
                authorize: Callable[[DebugExecution], None] | None = None) -> DebugExecution:
        # HTTP 与后台共享同一容量和 DB fence，查询/取消不等待模型。
        if not self._slots.acquire(blocking=False):
            raise ConflictError("Debug 执行容量已满，请稍后续跑", reason="DEBUG_CAPACITY")
        try:
            return self._execute(scope=scope, run_id=run_id, authorize=authorize)
        finally:
            self._slots.release()

    def _execute(self, *, scope: ResourceScope, run_id: str,
                 authorize: Callable[[DebugExecution], None] | None = None) -> DebugExecution:
        execution = self.get(scope=scope, run_id=run_id)
        if execution.status in TERMINAL_DEBUG:
            return execution
        if authorize is not None:
            authorize(execution)
        _, pin = self._inputs(scope, run_id, execution)
        delegation = self.store.delegation(scope=scope, run_id=run_id) if self.delegated else None
        if delegation is not None and delegation.get("subject") != execution.created_by:
            raise ArtifactIntegrityError("Debug 委托与账本主体不一致")
        model = self._model(scope, run_id, pin.plan_pin.agent.model_ref, delegation)
        if model.pin != execution.model:
            raise ConflictError("冻结模型配置已变化，拒绝恢复到另一模型", reason="MODEL_CONFIG_DRIFT")
        execution = self.store.claim(scope=scope, run_id=run_id, lease_seconds=model.lease_seconds)
        if execution.status in TERMINAL_DEBUG:
            return execution
        fence = execution.fence

        def checkpoint(current: DebugExecution, **updates: Any) -> DebugGraphState:
            return {"execution": self.store.checkpoint(
                scope=scope, run_id=run_id, fence=fence,
                checkpoint=current.checkpoint.model_copy(update=updates),
            )}

        def collect(state: DebugGraphState) -> DebugGraphState:
            current = state["execution"]
            if authorize is not None:
                authorize(current)
            context = self._context(scope, current)
            if delegation is not None:
                assert_no_secrets(json.dumps(context, ensure_ascii=False), where="Debug 上下文")
            ref = self._put(run_id, "debug_context", context)
            return checkpoint(current, context=ref, phase="infer")

        def infer(state: DebugGraphState) -> DebugGraphState:
            current = state["execution"]
            if authorize is not None:
                authorize(current)
            self._inputs(scope, run_id, current)
            if current.checkpoint.pending_prompt is not None:
                trace = self._put(run_id, "debug_call", {
                    "call": current.calls, "prompt": current.checkpoint.pending_prompt.model_dump(mode="json"),
                    "mode": current.model.mode, "model": current.model.model,
                    "outcome": "INTERRUPTED_UNKNOWN", "response": None,
                })
                current = checkpoint(current, pending_prompt=None,
                                     history=(*current.checkpoint.history, trace))["execution"]
            context = self._json(current.checkpoint.context)
            # 删除固定样本的提示注释只影响模型视图；应用补丁仍对原始字节和摘要。
            visible = {**context, "sources": {
                path: {**item, "text": strip_bug_hints(item["text"])}
                for path, item in context["sources"].items()
            }}
            prompt = debug_prompt(visible, feedback=current.checkpoint.feedback)
            if delegation is None:
                prompt_ref = self._artifacts.put_text(run_id=run_id, name="debug_prompt", text=prompt,
                                                     filename="prompt.txt", kind=ArtifactKind.REPORT)
            else:
                assert_no_secrets(prompt, where="Debug 提示词")
                prompt_ref = self._put(run_id, "debug_prompt_receipt", {
                    "request_sha256": text_digest(prompt), "size_bytes": len(prompt.encode("utf-8")),
                })
            current = self.store.reserve(scope=scope, run_id=run_id, fence=fence,
                                         lease_seconds=model.lease_seconds, prompt=prompt_ref)
            if current.status == "EXHAUSTED":
                return {"execution": current}
            # 预扣完成后才允许 I/O；未知调用不自动退款；异常正文不写日志/Trace。
            try:
                raw = model.selection.client.generate(prompt=prompt, hint="")
            except LLMUnavailableError as error:
                trace = self._put(run_id, "debug_call", {
                    "call": current.calls, "prompt": prompt_ref.model_dump(mode="json"),
                    "mode": current.model.mode, "model": current.model.model,
                    "outcome": "LLM_UNAVAILABLE", "response": None,
                })
                if delegation is not None:
                    reason = str(error.context.get("reason", "LLM_UNAVAILABLE"))
                    if not reason.startswith("MODEL_") or not reason.replace("_", "").isalnum():
                        reason = "LLM_UNAVAILABLE"
                    return {"execution": self.store.checkpoint(
                        scope=scope, run_id=run_id, fence=fence, status="BLOCKED", reason=reason[:128],
                        checkpoint=current.checkpoint.model_copy(update={
                            "history": (*current.checkpoint.history, trace), "pending_prompt": None,
                        }),
                    )}
                return checkpoint(current, history=(*current.checkpoint.history, trace), pending_prompt=None,
                                  feedback="LLM_UNAVAILABLE", phase="infer")
            if len(raw.encode("utf-8")) > 256 * 1024:
                raw = ""  # 超限输出不存正文，不返回给模型；按一次结构错误收费。
            response = self._artifacts.put_text(run_id=run_id, name="debug_response", text=raw,
                                               filename="response.json", kind=ArtifactKind.REPORT)
            trace = self._put(run_id, "debug_call", {
                "call": current.calls, "prompt": prompt_ref.model_dump(mode="json"),
                "mode": current.model.mode, "model": current.model.model,
                "outcome": "RESPONSE_RECEIVED", "response": response.model_dump(mode="json"),
            })
            return checkpoint(current, response=response, pending_prompt=None,
                              history=(*current.checkpoint.history, trace), phase="apply")

        def apply(state: DebugGraphState) -> DebugGraphState:
            current = state["execution"]
            if authorize is not None:
                authorize(current)
            context = self._json(current.checkpoint.context)
            try:
                output = DebugOutput.model_validate_json(self._artifacts.read_bytes(current.checkpoint.response))
                proposed = apply_debug_output(context, output)
            except (ValidationError, InvalidRequestError) as exc:
                reason = (str(exc.context.get("reason", "PATCH_REJECTED"))
                          if isinstance(exc, InvalidRequestError) else "STRUCTURED_OUTPUT_INVALID")
                return checkpoint(current, response=None, feedback=reason, phase="infer")
            ref = self._put(run_id, "debug_candidate", {"files": proposed})
            return checkpoint(current, candidate=ref, phase="register")

        def register(state: DebugGraphState) -> DebugGraphState:
            current = state["execution"]
            if authorize is not None:
                authorize(current)
            self._inputs(scope, run_id, current)
            context = self._json(current.checkpoint.context)
            trace = {
                "schema": 1, "mode": current.model.mode, "model": current.model.model_dump(mode="json"),
                "base_pin_sha256": current.base_pin_sha256, "manifest_version": current.manifest_version,
                "evidence": context["evidence"], "context": current.checkpoint.context.model_dump(mode="json"),
                "calls": [self._json(ref) for ref in current.checkpoint.history],
                "candidate": current.checkpoint.candidate.model_dump(mode="json"),
                "simulation_verdict": None, "requires_approval": True,
            }
            self._patches.register(
                scope=scope, actor=current.created_by, run_id=run_id, stage_id=current.stage_id,
                attempt_id=context["attempt_id"], proposed=self._json(current.checkpoint.candidate)["files"],
                trace=trace, llm_calls=current.calls, now=datetime.now(UTC), debug_fence=fence,
            )
            return {"execution": self.get(scope=scope, run_id=run_id)}

        graph = build_debug_execution_graph(execution, collect=collect, infer=infer, apply=apply, register=register)
        try:
            final = graph.invoke({"execution": execution}, {"recursion_limit": execution.call_limit * 8 + 20})
            return final["execution"]
        finally:
            self.store.release(scope=scope, run_id=run_id, fence=fence)

    def _inputs(self, scope: ResourceScope, run_id: str,
                execution: DebugExecution | None = None) -> tuple[LogicalRun, RunInputPin]:
        run = self._runs.get(scope=scope, run_id=run_id)
        if run is None:
            raise ResourceNotFoundError("逻辑 Run 不存在")
        pin: RunInputPin | None = self._runs.input_pin(scope=scope, run_id=run_id)
        if (run.state is not RunState.FAILED or run.manifest is None or pin is None
                or run.cancel_requested_at is not None or pin.plan_pin is None or not pin.plan_pin.agent.enabled):
            raise ConflictError("Debug 需要已发布失败证据和启用 Agent 的冻结 Plan", reason="DEBUG_NOT_ENABLED")
        if execution is not None and (pin.checksum != execution.base_pin_sha256
                                      or run.manifest.version != execution.manifest_version):
            raise ConflictError("Debug 冻结输入或清单代次已变化", reason="BASE_PIN_DRIFT")
        edge = self._proposals.lineage_by_child(scope=scope, child_run_id=run_id)
        if (edge.generation if edge else 0) >= pin.plan_pin.agent.max_generations:
            raise ConflictError("已达修复世代上限", reason="GENERATION_LIMIT")
        snapshot = self._designs.read_revision(scope=scope, revision_id=run.design_revision_id)
        for asset in pin.plan_pin.assets.protected_files:
            if asset.path in snapshot.texts and text_digest(snapshot.texts[asset.path]) != asset.checksum:
                raise ConflictError("验证资产发生漂移", reason="PROTECTED_INPUT_CHANGED")
        return run, pin

    def _failure(self, scope: ResourceScope, run_id: str, stage_id: str,
                 version: int) -> tuple[StagePublication, TestcasePayload]:
        document = self._manifests.read_document(scope=scope, run_id=run_id, version=version)
        entry = document.stage(stage_id)
        if (entry is None or entry.state is not StageState.FAILED or entry.publication is None
                or entry.publication.simulation is None):
            raise ConflictError("当前 Debug 只接受有原生 results.xml 的仿真失败", reason="EVIDENCE_MISSING")
        view = self._reports.testcases(scope=scope, run_id=run_id, version=version, stage_id=stage_id)
        payload = view.payload
        if payload is None or payload.counts.failures < 1 or payload.counts.tests != payload.expected_tests:
            raise ConflictError("原生报告没有可调试的完整失败测试", reason="EVIDENCE_MISSING")
        return entry.publication, payload

    def _context(self, scope: ResourceScope, current: DebugExecution) -> dict[str, Any]:
        run, pin = self._inputs(scope, current.run_id, current)
        publication, failures = self._failure(scope, run.run_id, current.stage_id, current.manifest_version)
        if isinstance(publication.simulation, RemoteSimulationEvidence):
            raise ConflictError("该 Run 的远程 Provider 未回传本地工具轨迹，当前 Debug 只能分析本地受管仿真",
                                reason="REMOTE_DEBUG_TRACE_UNAVAILABLE")
        snapshot = self._designs.read_revision(scope=scope, revision_id=run.design_revision_id)
        protected = {item.path for item in pin.plan_pin.assets.protected_files}
        sources = {path: {"text": text, "checksum": text_digest(text)} for path, text in snapshot.texts.items()
                   if path not in protected and path.endswith((".v", ".sv", ".vh", ".svh"))}
        if not sources or sum(len(item["text"].encode("utf-8")) for item in sources.values()) > 192 * 1024:
            raise InvalidRequestError("Debug 源码上下文须非空且不超过192 KiB，不能静默截断 RTL")
        evidence = [failures.source.model_dump(mode="json")]
        ref, tool_log = self._manifests.read_stage_artifact(
            scope=scope, run_id=run.run_id, version=current.manifest_version,
            stage_id=current.stage_id, name=publication.simulation.tool_execution.name,
        )
        evidence.append({"name": ref.name, "checksum": ref.checksum, "size_bytes": ref.size_bytes})
        waveform: dict[str, Any] = {"availability": "NOT_PUBLISHED"}
        if publication.simulation.waveform is not None:
            index = self._reports.waveform_index(scope=scope, run_id=run.run_id,
                                                 version=current.manifest_version, stage_id=current.stage_id).payload
            if index is not None and index.last_time is not None:
                end = index.last_time
                start = max(index.first_time or 0, end - max(1, end // 10))
                signals = tuple(signal.path for signal in index.signals[:8])
                window = self._reports.waveform_window(
                    scope=scope, run_id=run.run_id, version=current.manifest_version,
                    stage_id=current.stage_id, start_time=start, end_time=end, signals=signals, max_points=128,
                )
                waveform = {"selection": "末尾10%窗口；不宣称为首个失败时刻", "timescale": index.timescale,
                            "signals": [signal.model_dump(mode="json") for signal in index.signals[:8]],
                            **window.model_dump(mode="json")}
                evidence.append(index.source.model_dump(mode="json"))
        return {
            "schema": 1, "sources": sources, "protected_paths": sorted(protected),
            "top_module": snapshot.body.top_module, "parameters": snapshot.body.parameters,
            "evidence": evidence, "attempt_id": publication.attempt.attempt_id,
            "testcases": failures.model_dump(mode="json"), "waveform": waveform,
            "tool_log": tool_log[:32768].decode("utf-8", errors="replace"),
            "tool_log_truncated": len(tool_log) > 32768,
        }

    def _put(self, run_id: str, name: str, payload: dict) -> ArtifactRef:
        return self._artifacts.put_json(run_id=run_id, name=name, payload=payload, filename=f"{name}.json")

    def _json(self, ref: ArtifactRef | None) -> dict[str, Any]:
        if ref is None:
            raise ArtifactIntegrityError("Debug checkpoint 缺少必需的 Artifact 引用")
        value = json.loads(self._artifacts.read_bytes(ref))
        if not isinstance(value, dict):
            raise ArtifactIntegrityError("Debug Artifact 正文不是对象")
        return value
