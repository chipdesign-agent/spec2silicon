"""Coordinate persisted ORFS pairs without bypassing the normal run manager."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.agent.llm_factory import LLMSelection
from app.errors import ConflictError, InvalidRequestError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.orfs_experiment_store import OrfsExperimentStore
from app.persistence.orfs_run_store import OrfsRunRecord
from app.security.execution_authorization import experiment_delegation
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.orfs_experiments import (
    ExperimentRequest, OrfsExperiment, OrfsPolicy, OrfsTrial, PromotionDecision, decide_promotion,
)
from app.tools.eda.orfs_exploration import _observation, explore_orfs
from app.tools.eda.orfs_manager import OrfsRunManager
from app.tools.eda.results_xml import assess_results_bytes
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.models import RunState
from app.workflow.unified.runs import LogicalRunStore

_PAIR_GRID = tuple(range(20, 66))


class OrfsExperimentService:
    def __init__(self, store: OrfsExperimentStore, manager: OrfsRunManager, artifacts: ArtifactStore,
                 runs: LogicalRunStore, manifests: RunManifestStore) -> None:
        self.store, self.manager = store, manager
        self.read = artifacts.authoritative_view().read_bytes
        self.runs, self.manifests = runs, manifests

    def _verified_revision(self, scope: ResourceScope, run_id: str, design_id: str, revision: str) -> str:
        run = self.runs.get(scope=scope, run_id=run_id)
        if (run is None or run.design_id != design_id or run.design_revision_id != revision
                or run.state != RunState.PASSED or run.manifest is None):
            raise InvalidRequestError("配对试验需要同一冻结设计版本的已发布仿真 PASS")
        pin = self.runs.input_pin(scope=scope, run_id=run_id)
        if pin is None or not pin.complete:
            raise InvalidRequestError("功能仿真运行缺少完整冻结输入")
        document = self.manifests.read_document(scope=scope, run_id=run_id, version=run.manifest.version)
        if (document.ref != run.manifest or document.state != RunState.PASSED
                or document.design_id != design_id or document.design_revision_id != revision
                or document.snapshot_hash != run.snapshot_hash):
            raise InvalidRequestError("仿真运行与权威清单不一致")
        simulations = [(entry.stage_id, entry.publication.simulation) for entry in document.published()
                       if entry.publication and entry.publication.simulation is not None]
        if not simulations:
            raise InvalidRequestError("未找到原生仿真 PASS 证据")
        for stage_id, native in simulations:
            ref, xml = self.manifests.read_stage_artifact(
                scope=scope, run_id=run_id, version=document.generation, stage_id=stage_id,
                name=native.result.name,
            )
            verified = assess_results_bytes(xml, expected_tests=native.expected_tests)
            if ref != native.result or verified.counts != native.counts or verified.verdict.value != "PASS":
                raise InvalidRequestError("冻结仿真 XML 未通过预期数量与失败门禁")
        return document.ref.checksum

    def start(self, scope: ResourceScope, design_id: str, actor: str,
              request: ExperimentRequest, selection: LLMSelection | None) -> OrfsExperiment:
        baseline = self.manager.get_run(scope=scope, run_id=request.baseline_run_id)
        if baseline is None or baseline.design_id != design_id:
            raise ResourceNotFoundError("当前设计的 ORFS 基线不存在")
        verification = self._verified_revision(scope, request.verification_run_id, design_id, baseline.revision_id)
        load = lambda run_id: self.manager.get_run(scope=scope, run_id=run_id)
        evidence = explore_orfs(
            request, design_id=design_id, load=load, read=self.read, client=None, trial_grid=_PAIR_GRID,
        )
        if not evidence.comparison_certified:
            raise InvalidRequestError("配对试验需要同一摘要锁定镜像的 ORFS 证据")
        assert baseline.report is not None
        source = json.loads(self.read(baseline.report.artifacts["request"]))
        resources = source.get("sandbox_resources")
        if not isinstance(resources, dict) or not resources:
            raise InvalidRequestError("请重新生成带 CPU 和内存资源凭证的 ORFS 基线")
        model = selection.provenance if selection else None
        model_identity = text_bundle_digest({
            "mode": model.mode, "client": model.client, "model": model.model,
            "recording": model.recording, "max_tokens": selection.max_tokens,
        }) if model is not None and selection is not None else None
        champion = self.store.champion(scope, evidence.cohort_digest)
        reserved = frozenset(self.store.reserved_utilizations(scope, evidence.cohort_digest))
        if champion.generator == "history-llm" and (selection is None or champion.model_identity != model_identity):
            raise ConflictError("当前模型配置与现行策略版本不匹配")
        challenger = (OrfsPolicy(generator="history-llm", objective=request.objective, model_identity=model_identity)
                      if selection is not None else OrfsPolicy(generator="utilization-ladder", objective="area"))
        if champion.policy_id == challenger.policy_id:
            raise InvalidRequestError("请为挑战策略选择不同的生成目标")

        def candidates(policy: OrfsPolicy, excluded: frozenset[int]) -> tuple[int, ...]:
            if policy.generator == "utilization-ladder":
                baseline_util = evidence.observations[0].core_utilization
                available = set(_PAIR_GRID).difference(excluded, (obs.core_utilization for obs in evidence.observations))
                result = []
                for offset in (5, 10, 15):
                    if not available:
                        break
                    value = min(available, key=lambda point: (abs(point - (baseline_util + offset)), point))
                    result.append(value)
                    available.remove(value)
                return tuple(result)
            client = selection.client if policy.generator == "history-llm" and selection else None
            preview = explore_orfs(
                request.model_copy(update={"objective": policy.objective}), design_id=design_id,
                load=load, read=self.read, client=client, trial_grid=_PAIR_GRID, reserved_utilizations=excluded,
            )
            if preview.cohort_digest != evidence.cohort_digest:
                raise InvalidRequestError("配对试验的冻结条件已变化")
            return preview.ai_trials if client is not None else preview.fixed_trials

        control = candidates(champion, reserved)
        proposed = candidates(challenger, reserved.union(control))
        if len(control) != 3 or len(proposed) != 3:
            raise InvalidRequestError("未获得三对互不重复的留出试验参数，未提交运行")
        plan = OrfsExperiment(
            experiment_id=uuid4().hex, scope=scope, actor=actor, design_id=design_id,
            revision_id=baseline.revision_id, baseline_run_id=baseline.run_id,
            verification_run_id=request.verification_run_id, verification_manifest_checksum=verification,
            cohort_digest=evidence.cohort_digest, history=evidence.observations,
            sandbox_image=source["sandbox_image"], sandbox_resources=resources,
            control_policy=champion, challenger_policy=challenger,
            control=control, challenger=proposed, created_at=datetime.now(UTC),
        )
        self.store.create(plan)
        return plan

    def advance(self, plan: OrfsExperiment) -> None:
        scope = plan.scope
        _, closed = self.store.get(scope, plan.experiment_id)
        if closed is not None:
            return
        if datetime.now(UTC) - plan.created_at > timedelta(hours=24):
            self.store.finish(plan, PromotionDecision(outcome="blocked", reason="wall_clock_budget"))
            return
        baseline = self.manager.get_run(scope=scope, run_id=plan.baseline_run_id)
        if baseline is None or baseline.design_id != plan.design_id or baseline.revision_id != plan.revision_id:
            raise InvalidRequestError("试验基线已不可用")
        _, identity, image = _observation(baseline, self.read)
        cohort = text_bundle_digest({"inputs": identity, "image": image})
        if image != plan.sandbox_image or cohort != plan.cohort_digest:
            raise InvalidRequestError("试验基线与冻结条件不符")
        observations = []
        for trial in plan.trials():
            record = self.manager.get_run(scope=scope, run_id=trial.run_id)
            if record is None:
                self._launch_trial(plan, baseline, trial)
                return
            if (record.design_id != plan.design_id or record.revision_id != plan.revision_id
                    or record.params.get("experiment_id") != plan.experiment_id
                    or record.params.get("core_utilization") != trial.core_utilization):
                raise InvalidRequestError("试验运行不属于当前计划")
            if record.status == "pending":
                self.manager.resume_pending(scope=scope, run_id=trial.run_id)
                return
            if record.status == "running":
                return
            if record.status != "succeeded":
                continue
            obs, observed_inputs, observed_image = _observation(record, self.read)
            if observed_inputs != identity or observed_image != image:
                raise InvalidRequestError("试验 ORFS 原生证据与冻结条件不符")
            observations.append(obs)
        if self._verified_revision(scope, plan.verification_run_id, plan.design_id, plan.revision_id) != plan.verification_manifest_checksum:
            raise InvalidRequestError("冻结的仿真清单已变化")
        if len(observations) != len(plan.trials()):
            self.store.finish(plan, PromotionDecision(
                outcome="blocked", reason="trial_incomplete", evidence=tuple(observations),
            ))
            return
        self.store.finish(plan, decide_promotion(plan, tuple(observations)))

    def _launch_trial(self, plan: OrfsExperiment, baseline: OrfsRunRecord, trial: OrfsTrial) -> None:
        params = baseline.params
        stage_limit = 1800 if plan.challenger_policy.generator == "utilization-ladder" else 900
        self.manager.submit(
            scope=plan.scope, run_id=trial.run_id, design_id=plan.design_id, revision_id=plan.revision_id,
            authorization=experiment_delegation(plan.actor, plan.scope),
            requested_by=plan.actor, rtl_source=self.read(ArtifactRef.model_validate(params["rtl_ref"])),
            rtl_path=params.get("rtl_path"), top=baseline.top_module, platform=baseline.platform,
            clock_port=params["clock_port"], clock_period_ns=params["clock_period_ns"],
            core_utilization=trial.core_utilization, timeout_s=min(float(params["timeout_s"]), stage_limit),
            expected_image=plan.sandbox_image, expected_resources=plan.sandbox_resources,
            experiment_id=plan.experiment_id,
        )
