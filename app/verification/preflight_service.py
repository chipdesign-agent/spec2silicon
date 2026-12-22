"""Verify 预检：把一个 Plan 的完整输入展开成「现在到底能不能跑、为什么」。

对应方案 §5.4 第 156 行：``verification-previews`` 返回完整 input preview、
能力/许可证就绪状态、批准资源、clamp 差异、不可执行原因，**不创建 Run**。
本模块不 import 任何 Run 创建入口，也不写任何表；报告里的 ``created_run`` 恒为
``False``（写死在序列化里，不是可翻转的字段）。

诚实性约束（红线 1/7/9）：

* 能力一律来自注入的探测函数：没注入 = ``unknown``，探测抛异常 = ``unknown``，
  绝不因为「配置里写了 verilator」就声称本机跑得起来；
* 商业仿真器/远程 Provider 的许可证不由本机推断：没有显式探测就是 ``unknown``，
  探测结论为假才报 ``license_unavailable``；远程配方允许被判 ``ready`` 的唯一
  含义是「许可证已确认、可以提交」，不代表已经真实跑过；
* 资源 clamp 只在 Plan 显式接受后才算通过：未接受时列成阻塞项，
  而不是悄悄按小配置预检一遍再报 ready；
* 形式/静态/覆盖率阶段需要仿真证据：图上没有 simulation 节点时直接阻塞，
  不允许 ``sby`` 的 PASS 顶替 ``results.xml``。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from app.errors import ChipDesignError, ConflictError, ResourceNotFoundError
from app.scheduling.models import ResourceLimits, ResourceRequest, decide_resources
from app.security.scope import ResourceScope
from app.verification.plan_models import PROTECTED_ROLES, PlanInputPin, StageProvider
from app.verification.profile_models import PROFILE_RESOURCE_CEILING
from app.verification.profile_service import (
    AVAILABILITY_READY,
    SimulatorProfileService,
)
from app.verification.task_models import VerificationPlanVersionRecord
from app.verification.task_service import VerificationTaskService
from app.verification.workflow_models import NODE_SPECS, WorkflowVersionRecord
from app.verification.workflow_service import VerificationWorkflowService
from app.workflow.unified.models import StageKind

#: 本机可用仿真器名单（例如 ``["verilator"]``）；返回 ``None`` = 探测不到。
SimulatorProbe = Callable[[], "list[str] | None"]
#: 统一执行链已接通的阶段名；返回 ``None`` = 未探测。
StageProbe = Callable[[], "list[str] | None"]
#: 解析固定 Revision 里的验证文件身份：path -> (checksum, size_bytes)。
AssetProbe = Callable[[ResourceScope, str, str], Mapping[str, tuple[str, int]]]
#: Provider 许可证探测：True 可用 / False 不可用 / None 未知。
LicenseProbe = Callable[[ResourceScope, str, str], "bool | str | None"]

STAGE_DISPLAY: dict[str, str] = {
    "lint": "Verilator Lint",
    "simulation": "Cocotb Simulation",
    "formal": "SymbiYosys Formal",
    "coverage": "Coverage 采集",
    "mutation": "Mutation 测试",
    "synthesis": "Yosys 综合",
    "netlist": "Netlist 导出",
}


class PreflightState(StrEnum):
    READY = "ready"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"


class StageReadiness(StrEnum):
    READY = "ready"
    NOT_READY = "not_ready"
    NOT_INSTALLED = "not_installed"
    LICENSE_UNAVAILABLE = "license_unavailable"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class StageCapability:
    """单个阶段的判定：工具身份、交付后端、状态码与人话说明。"""

    stage: str
    state: StageReadiness
    code: str
    message: str
    backend: str = "local"
    provider_id: str | None = None
    recipe: str = "default"
    max_attempts: int = 1
    node_ids: tuple[str, ...] = ()

    def payload(self) -> dict[str, object]:
        return {
            "stage": self.stage,
            "state": self.state.value,
            "code": self.code,
            "message": self.message,
            "backend": self.backend,
            "provider_id": self.provider_id,
            "recipe": self.recipe,
            "max_attempts": self.max_attempts,
            "nodes": list(self.node_ids),
        }


@dataclass(frozen=True)
class Finding:
    """阻塞项或提示；``code`` 是给前端做文案与跳转的稳定键。"""

    code: str
    message: str
    level: str = "error"
    stage: str | None = None
    field: str | None = None

    def payload(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "level": self.level,
            "stage": self.stage,
            "field": self.field,
        }


@dataclass(frozen=True)
class PreflightReport:
    """预检结果；``state`` 只有在全部证据齐备时才可能是 ``ready``。"""

    state: PreflightState
    task_id: str
    design_id: str
    plan_version_id: str
    plan_version: int
    plan_checksum: str
    revision_id: str
    input_digest: str | None = None
    protected_digest: str | None = None
    expected_tests: int | None = None
    workflow: dict[str, object] | None = None
    profile: dict[str, object] | None = None
    resources: dict[str, object] | None = None
    assets: dict[str, object] | None = None
    stages: tuple[StageCapability, ...] = ()
    blockers: tuple[Finding, ...] = ()
    warnings: tuple[Finding, ...] = ()

    def payload(self) -> dict[str, object]:
        return {
            "state": self.state.value,
            "task_id": self.task_id,
            "design_id": self.design_id,
            "plan_version_id": self.plan_version_id,
            "plan_version": self.plan_version,
            "plan_checksum": self.plan_checksum,
            "revision_id": self.revision_id,
            "input_digest": self.input_digest,
            "protected_digest": self.protected_digest,
            "expected_tests": self.expected_tests,
            "workflow": self.workflow,
            "profile": self.profile,
            "resources": self.resources,
            "assets": self.assets,
            "stages": [item.payload() for item in self.stages],
            "blockers": [item.payload() for item in self.blockers],
            "warnings": [item.payload() for item in self.warnings],
            # 预检永远不建 Run：写死常量，避免哪天有人给它加个开关。
            "created_run": False,
        }


class VerificationPreflightService:
    def __init__(
        self,
        *,
        tasks: VerificationTaskService,
        workflows: VerificationWorkflowService,
        profiles: SimulatorProfileService,
        simulators: SimulatorProbe | None = None,
        stages: StageProbe | None = None,
        assets: AssetProbe | None = None,
        licenses: LicenseProbe | None = None,
        limits: ResourceLimits = PROFILE_RESOURCE_CEILING,
    ) -> None:
        self._tasks = tasks
        self._workflows = workflows
        self._profiles = profiles
        self._simulators = simulators
        self._stage_probe = stages
        self._asset_probe = assets
        self._licenses = licenses
        self._limits = limits

    def preview(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        plan_version_id: str,
        revision_id: str,
    ) -> PreflightReport:
        # Task / Design / Plan 的归属与存在性由 tasks 复核：真 404 直接抛，
        # 那是请求错了，不是「环境没就绪」。
        plan = self._tasks.get_plan(
            scope=scope, design_id=design_id, task_id=task_id,
            plan_version_id=plan_version_id,
        )
        record = self._workflows.get_plan_pin(
            scope=scope, design_id=design_id, plan_version_id=plan_version_id
        )
        blockers: list[Finding] = []
        warnings: list[Finding] = []
        if record is None:
            return self._legacy_report(
                plan=plan, design_id=design_id, task_id=task_id,
                plan_version_id=plan_version_id,
                blockers=blockers, warnings=warnings,
            )
        pin = record.pin
        if pin.revision_id != revision_id:
            # 与 Run 创建同一套规则：不能拿别的 Revision 去预检一个已冻结的 Plan。
            raise ConflictError(
                "Plan 固定的 Revision 与请求不一致",
                pinned=pin.revision_id, requested=revision_id,
            )
        self._check_plan_agreement(plan=plan, pin=pin, blockers=blockers)

        version = self._workflow_version(
            scope=scope, design_id=design_id, task_id=task_id, pin=pin, blockers=blockers
        )
        workflow = self._workflow_view(version)
        profile = self._profile_view(
            scope=scope, pin=pin, blockers=blockers, warnings=warnings
        )
        stages = self._stage_views(
            scope=scope, pin=pin, version=version, profile=profile,
            blockers=blockers, warnings=warnings,
        )
        resources = self._resources_view(pin=pin, blockers=blockers, warnings=warnings)
        assets = self._assets_view(
            scope=scope, design_id=design_id, revision_id=revision_id, pin=pin,
            blockers=blockers, warnings=warnings,
        )
        return PreflightReport(
            state=_state(blockers, stages, profile, assets),
            task_id=task_id,
            design_id=design_id,
            plan_version_id=plan_version_id,
            plan_version=plan.version,
            plan_checksum=plan.checksum,
            revision_id=revision_id,
            input_digest=pin.checksum,
            protected_digest=pin.protected_digest,
            expected_tests=pin.expected_tests,
            workflow=workflow,
            profile=profile,
            resources=resources,
            assets=assets,
            stages=stages,
            blockers=tuple(blockers),
            warnings=tuple(warnings),
        )

    # ------------------------------------------------------------- 分项展开

    @staticmethod
    def _check_plan_agreement(
        *, plan: VerificationPlanVersionRecord, pin: PlanInputPin, blockers: list[Finding]
    ) -> None:
        """schema 1 正文与 schema 2 完整输入必须描述同一次运行。

        两行是分开写入的，不一致就意味着有人绕开服务改过数据；
        这时候既不能挑一份当真，也不能假装预检通过。
        """

        body = plan.body
        if body.resources != pin.resources:
            blockers.append(Finding(
                "plan_input_conflict",
                "Plan 正文与完整输入的资源请求不一致，运行期会出现两套批准值；请新建 Plan 版本",
                field="resources",
            ))
        if body.top_module != pin.top_module:
            blockers.append(Finding(
                "plan_input_conflict",
                "Plan 正文与完整输入的 top_module 不一致，请新建 Plan 版本",
                field="top_module",
            ))

    def _workflow_version(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        task_id: str,
        pin: PlanInputPin,
        blockers: list[Finding],
    ) -> WorkflowVersionRecord | None:
        if pin.workflow_version_id is None:
            blockers.append(Finding(
                "workflow_version_missing",
                "完整输入没有固定工作流版本，运行期无从确定阶段图",
                field="workflow_version_id",
            ))
            return None
        try:
            return self._workflows.get_version(
                scope=scope, design_id=design_id, task_id=task_id,
                workflow_version_id=pin.workflow_version_id,
            )
        except ResourceNotFoundError as exc:
            blockers.append(Finding(
                "workflow_version_missing",
                f"登记的工作流版本不存在或不属于当前 Task：{exc.message}",
                field="workflow_version_id",
            ))
        except ChipDesignError as exc:
            blockers.append(Finding(
                "workflow_unavailable", f"工作流版本不可用：{exc.message}",
                field="workflow_version_id",
            ))
        return None

    @staticmethod
    def _workflow_view(version: WorkflowVersionRecord | None) -> dict[str, object] | None:
        if version is None:
            return None
        entries: list[dict[str, object]] = []
        execution: set[str] = set()
        for node in version.graph.nodes:
            spec = NODE_SPECS[node.kind]
            stage = None if spec.execution_stage is None else str(spec.execution_stage)
            if stage is not None:
                execution.add(stage)
            entries.append({"node_id": node.node_id, "kind": node.kind.value, "stage": stage})
        return {
            "workflow_version_id": version.workflow_version_id,
            "version": version.version,
            "checksum": version.checksum,
            "dag_checksum": version.dag_checksum,
            "compiler_version": version.compiler_version,
            "stages": list(version.stage_ids),
            "execution_stages": sorted(execution),
            "nodes": entries,
        }

    def _profile_view(
        self,
        *,
        scope: ResourceScope,
        pin: PlanInputPin,
        blockers: list[Finding],
        warnings: list[Finding],
    ) -> dict[str, object] | None:
        if pin.simulator_profile_version_id is None:
            blockers.append(Finding(
                "profile_version_missing",
                "完整输入没有固定 Simulator Profile 版本，仿真配方无从解析",
                field="simulator_profile_version_id",
            ))
            return None
        try:
            head, version, report = self._profiles.resolve_bound(
                scope=scope, profile_version_id=pin.simulator_profile_version_id
            )
        except (ResourceNotFoundError, ConflictError) as exc:
            blockers.append(Finding(
                "profile_unavailable", f"Simulator Profile 不可绑定：{exc.message}",
                field="simulator_profile_version_id",
            ))
            return None
        for item in report.errors:
            blockers.append(Finding(item.code, item.message, field=item.field))
        for item in report.warnings:
            warnings.append(Finding(item.code, item.message, level="warning", field=item.field))
        return {
            "profile_id": head.profile_id,
            "profile_name": head.name,
            "profile_version_id": version.profile_version_id,
            "version": version.version,
            "simulator": version.simulator,
            "hdl_standard": version.hdl_standard,
            "catalogue_profile_id": version.spec.catalogue_profile_id,
            "trace_format": version.spec.trace_format,
            "coverage": version.spec.coverage,
            "approved_stages": [str(item) for item in version.spec.stages],
            "local_runnable": version.local_runnable,
            "availability": report.availability,
            "checksum": version.checksum,
        }

    def _stage_views(
        self,
        *,
        scope: ResourceScope,
        pin: PlanInputPin,
        version: WorkflowVersionRecord | None,
        profile: dict[str, object] | None,
        blockers: list[Finding],
        warnings: list[Finding],
    ) -> tuple[StageCapability, ...]:
        nodes_by_stage: dict[str, list[str]] = {}
        graph_stages: set[str] = set()
        needs_simulation_evidence = False
        if version is not None:
            for node in version.graph.nodes:
                spec = NODE_SPECS[node.kind]
                if spec.execution_stage is None:
                    continue
                stage = str(spec.execution_stage)
                nodes_by_stage.setdefault(stage, []).append(node.node_id)
                graph_stages.add(stage)
                if spec.requires_simulation_evidence:
                    needs_simulation_evidence = True
        # Plan 里单独声明的阶段（例如只在远程跑的 lint）也要出现在预检里。
        for entry in pin.providers:
            nodes_by_stage.setdefault(str(entry.stage), [])
        if not nodes_by_stage:
            blockers.append(Finding(
                "no_executable_stage", "工作流里没有任何可执行阶段，运行不会产出证据",
                field="workflow_version_id",
            ))
            return ()
        if (needs_simulation_evidence
                and StageKind.SIMULATION.value not in graph_stages):
            # 依据是图上的节点，不是 Plan 声明的后端：在 providers 里写一个
            # simulation 并不能凭空产生 results.xml，证据必须由节点跑出来（红线 9）。
            blockers.append(Finding(
                "simulation_evidence_missing",
                "形式/覆盖率/变异阶段需要仿真证据，但图上没有 simulation 节点；"
                "形式结论不能替代 results.xml",
                stage=StageKind.SIMULATION.value, field="workflow_version_id",
            ))

        approved = {str(item) for item in (profile or {}).get("approved_stages", ())}
        providers = {str(entry.stage): entry for entry in pin.providers}
        declared = self._declared_stages()
        available = self._available_simulators()
        return tuple(
            self._stage_capability(
                scope=scope,
                stage=stage,
                node_ids=tuple(nodes_by_stage[stage]),
                approved=approved,
                entry=providers.get(stage),
                declared=declared,
                available=available,
                profile=profile,
                blockers=blockers,
                warnings=warnings,
            )
            for stage in sorted(nodes_by_stage)
        )

    def _stage_capability(
        self,
        *,
        scope: ResourceScope,
        stage: str,
        node_ids: tuple[str, ...],
        approved: set[str],
        entry: StageProvider | None,
        declared: set[str] | None,
        available: list[str] | None,
        profile: dict[str, object] | None,
        blockers: list[Finding],
        warnings: list[Finding],
    ) -> StageCapability:
        display = STAGE_DISPLAY.get(stage, stage)
        backend = entry.backend if entry is not None else "local"
        provider_id = entry.provider_id if entry is not None else None
        recipe = entry.recipe if entry is not None else "default"
        max_attempts = entry.max_attempts if entry is not None else 1
        base: dict[str, object] = {
            "stage": stage, "backend": backend, "provider_id": provider_id,
            "recipe": recipe, "max_attempts": max_attempts, "node_ids": node_ids,
        }
        if profile is None:
            # profile 解析不出来时，「这个阶段有没有被批准」也是未知：
            # 把不知道说成未批准（配置错误）会指引用户去改一个改不了的东西。
            state, code, message = (StageReadiness.UNKNOWN, "profile_unavailable",
                                    f"{display} 依赖的 Simulator Profile 不可解析，无法判定")
        elif stage not in approved:
            # 能力越界属于配置错误：profile 没批准这个阶段，运行期一定会被拒。
            message = f"{display} 未在 Simulator Profile 的版本里批准，运行会被拒绝"
            blockers.append(Finding("stage_not_approved", message,
                                    stage=stage, field="stages"))
            return StageCapability(state=StageReadiness.UNSUPPORTED,
                                   code="stage_not_approved", message=message, **base)
        elif backend == "provider":
            state, code, message = self._remote_state(
                scope, provider_id,
                entry.provider_version_id if entry is not None else None,
                display,
            )
        elif stage == StageKind.SIMULATION.value:
            state, code, message = self._simulation_state(
                str(profile["simulator"]), available, bool(profile["local_runnable"])
            )
        elif declared is None:
            state, code, message = (StageReadiness.UNKNOWN, "execution_unprobed",
                                    f"尚未探测 {display} 的统一执行链路，无法确认可执行")
        elif stage not in declared:
            state, code, message = (StageReadiness.NOT_READY, "execution_unavailable",
                                    f"{display} 的统一执行链路本轮未接通，提交后会计为 NOT_READY")
        else:
            state, code, message = StageReadiness.READY, "ready", f"{display} 已接通"
        self._record_stage_finding(state, code, message, stage, blockers, warnings)
        return StageCapability(state=state, code=code, message=message, **base)

    @staticmethod
    def _record_stage_finding(
        state: StageReadiness,
        code: str,
        message: str,
        stage: str,
        blockers: list[Finding],
        warnings: list[Finding],
    ) -> None:
        """把阶段判定同时落到「不可执行原因」里。

        只有确定性的否定结论（没装/许可证不可用/链路未接通）才进 blockers；
        没探测过只进 warnings，由 ``state`` 统一降级为 unknown——
        把“不知道”当成“不能跑”会把用户逼去关掉校验。
        """

        if state in {StageReadiness.NOT_INSTALLED, StageReadiness.LICENSE_UNAVAILABLE,
                     StageReadiness.NOT_READY}:
            blockers.append(Finding(code, message, stage=stage, field="stages"))
        elif state is StageReadiness.UNKNOWN:
            warnings.append(Finding(code, message, level="warning", stage=stage,
                                    field="stages"))

    def _simulation_state(
        self, simulator: str, available: list[str] | None, local_runnable: bool
    ) -> tuple[StageReadiness, str, str]:
        if not local_runnable:
            return (StageReadiness.UNKNOWN, "local_execution_unavailable",
                    f"{simulator} 没有本地执行链，需要远程 Provider 才能产出仿真证据")
        if available is None:
            return (StageReadiness.UNKNOWN, "simulator_unprobed",
                    f"尚未探测本机 {simulator}，无法声称可执行")
        if simulator not in available:
            return (StageReadiness.NOT_INSTALLED, "simulator_not_installed",
                    f"本机未探测到 {simulator}，提交执行会返回 NOT_INSTALLED")
        return (StageReadiness.READY, "ready", f"{simulator} 本机可用")

    def _remote_state(
        self, scope: ResourceScope, provider_id: str | None,
        provider_version_id: str | None, display: str,
    ) -> tuple[StageReadiness, str, str]:
        """远程后端只判「许可证是否确认」。

        注册成功、缓存 healthy、许可可用、真实 PASS 是四个不同事实：
        这里最高只能说到「许可证已确认，可以提交」，绝不声称已经跑过。
        """

        if not provider_id:
            return (StageReadiness.UNSUPPORTED, "provider_missing",
                    f"{display} 声明了远程后端但缺少 provider_id")
        if not provider_version_id:
            return (StageReadiness.UNKNOWN, "provider_version_unpinned",
                    f"{display} 缺少不可变 Provider 版本，无法核对许可证事实")
        probe = self._licenses
        if probe is None:
            return (StageReadiness.UNKNOWN, "license_unprobed",
                    f"{display} 走远程 Provider {provider_id}，本轮未探测许可证状态")
        try:
            granted = probe(scope, provider_id, provider_version_id)
        except Exception:  # noqa: BLE001 - 探测失败只能降级为未知，不能当作可用
            return (StageReadiness.UNKNOWN, "license_probe_failed",
                    f"{display} 的 Provider {provider_id} 许可证探测异常，按未知处理")
        if granted is False or granted == "unavailable":
            return (StageReadiness.LICENSE_UNAVAILABLE, "license_unavailable",
                    f"{display} 的 Provider {provider_id} 许可证不可用")
        if granted == "not_required":
            return (StageReadiness.READY, "license_not_required",
                    f"{display} 使用的工具无需商业许可证（尚未真实执行）")
        if granted is True or granted == "available":
            return (StageReadiness.READY, "license_granted",
                    f"{display} 的 Provider 许可证已确认可用（尚未真实执行）")
        if granted is not None:
            return (StageReadiness.UNKNOWN, "license_unprobed",
                    f"{display} 的 Provider {provider_id} 未给出许可证结论")
        return (StageReadiness.UNKNOWN, "license_unprobed",
                f"{display} 的 Provider {provider_id} 未给出许可证结论")

    def _resources_view(
        self, *, pin: PlanInputPin, blockers: list[Finding], warnings: list[Finding]
    ) -> dict[str, object]:
        return self._resources_payload(
            pin.resources, accepted=pin.accept_clamp, blockers=blockers, warnings=warnings
        )

    def _resources_payload(
        self,
        resources: ResourceRequest,
        *,
        accepted: bool,
        blockers: list[Finding],
        warnings: list[Finding],
    ) -> dict[str, object]:
        # 先把差异算出来再判是否被接受：预检要显示「会被裁成什么」，
        # 但不能因为算得出裁剪结果就当作已授权。
        decision = decide_resources(resources, self._limits, accept_clamp=True)
        clamped = [
            {"field": name, "requested": entry.requested, "approved": entry.approved,
             "source": entry.source}
            for name, entry in sorted(decision.clamped.items())
        ]
        if clamped and not accepted:
            blockers.append(Finding(
                "clamp_not_accepted",
                "资源请求超出批准范围，Plan 未显式接受裁剪："
                + "、".join(f"{item['field']} {item['requested']}→{item['approved']}"
                            for item in clamped),
                field="accept_clamp",
            ))
        elif clamped:
            warnings.append(Finding(
                "resources_clamped",
                "已按批准上限裁剪资源，实际执行拿不到请求的量",
                level="warning", field="resources",
            ))
        return {
            "requested": decision.requested.model_dump(mode="json"),
            "approved": decision.approved.model_dump(mode="json"),
            "clamped": clamped,
            "accepted": accepted,
            "limits": self._limits.describe(),
        }

    def _assets_view(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        revision_id: str,
        pin: PlanInputPin,
        blockers: list[Finding],
        warnings: list[Finding],
    ) -> dict[str, object]:
        files = pin.assets.files
        summary: dict[str, object] = {
            "state": "unknown",
            "file_count": len(files),
            "expected_tests": pin.assets.expected_tests,
            "protected_digest": pin.assets.protected_digest,
            "missing": [],
            "changed": [],
            "protected_changed": [],
        }
        if self._asset_probe is None:
            warnings.append(Finding(
                "assets_unverified",
                "未注入 Revision 资产解析，无法核对测试文件是否真的存在且未变化",
                level="warning", field="assets",
            ))
            return summary
        try:
            known = {
                str(key).casefold(): value
                for key, value in self._asset_probe(scope, design_id, revision_id).items()
            }
        except Exception:  # noqa: BLE001 - 存储不可用要如实说明，不能当作「资产没问题」
            blockers.append(Finding(
                "assets_unreadable", "Revision 验证资产不可读取，无法确认可执行",
                field="assets",
            ))
            return summary
        missing: list[str] = []
        changed: list[str] = []
        protected_changed: list[str] = []
        for asset in files:
            entry = known.get(asset.path.casefold())
            if entry is None:
                missing.append(asset.path)
                continue
            checksum, size = entry
            if checksum != asset.checksum or size != asset.size_bytes:
                changed.append(asset.path)
                if asset.role in PROTECTED_ROLES:
                    protected_changed.append(asset.path)
        summary["missing"] = missing
        summary["changed"] = changed
        summary["protected_changed"] = protected_changed
        summary["state"] = "verified" if not (missing or changed) else "drifted"
        if missing:
            blockers.append(Finding(
                "asset_missing", "验证资产在固定 Revision 里不存在：" + "、".join(missing),
                field="assets",
            ))
        if protected_changed:
            # 红线 4：测试/参考模型变了就必须新 Plan 版本，不能沿用旧摘要继续跑。
            blockers.append(Finding(
                "protected_asset_changed",
                "测试或参考模型与 Plan 冻结的 checksum 不一致：" + "、".join(protected_changed)
                + "；禁止靠改动测试来掩盖 RTL 缺陷",
                field="assets",
            ))
        rest = [path for path in changed if path not in protected_changed]
        if rest:
            blockers.append(Finding(
                "asset_checksum_mismatch",
                "验证资产与 Plan 冻结的 checksum 不一致：" + "、".join(rest),
                field="assets",
            ))
        return summary

    # ------------------------------------------------------------ 旧 Plan

    def _legacy_report(
        self,
        *,
        plan: VerificationPlanVersionRecord,
        design_id: str,
        task_id: str,
        plan_version_id: str,
        blockers: list[Finding],
        warnings: list[Finding],
    ) -> PreflightReport:
        """旧 Plan（只有 schema 1）也要能读出「为什么不能在新流程里跑」，而不是 500。"""

        body = plan.body
        # 一个标着 BLOCKED 却不给原因的报告等于没说：这里先把「缺完整输入」落下来。
        blockers.append(Finding(
            "plan_input_missing",
            "该 Plan 版本没有登记 schema 2 完整输入（工作流版本/Simulator Profile/"
            "验证资产清单/阶段后端），新链路无法确定运行输入；请新建 Plan 版本",
            field="plan_version_id",
        ))
        resources = self._resources_payload(
            body.resources, accepted=body.accept_clamp, blockers=blockers, warnings=warnings
        )
        resources["legacy"] = True
        return PreflightReport(
            state=PreflightState.BLOCKED,
            task_id=task_id,
            design_id=design_id,
            plan_version_id=plan_version_id,
            plan_version=plan.version,
            plan_checksum=plan.checksum,
            revision_id="",
            resources=resources,
            workflow={
                "legacy_workflow_profile": body.profile,
                "legacy_workflow_version": body.profile_version,
                "legacy_top_module": body.top_module,
            },
            blockers=tuple(blockers),
            warnings=tuple(warnings),
        )

    # ---------------------------------------------------------------- 内部

    def _declared_stages(self) -> set[str] | None:
        if self._stage_probe is None:
            return None
        try:
            declared = self._stage_probe()
        except Exception:  # noqa: BLE001 - 探测失败 = 未知，不能声称可用
            return None
        return None if declared is None else {str(item) for item in declared}

    def _available_simulators(self) -> list[str] | None:
        if self._simulators is None:
            return None
        try:
            found = self._simulators()
        except Exception:  # noqa: BLE001
            return None
        return None if found is None else [str(item) for item in found]


def _state(
    blockers: list[Finding],
    stages: tuple[StageCapability, ...],
    profile: dict[str, object] | None,
    assets: dict[str, object] | None,
) -> PreflightState:
    """只有全部证据齐备才说 ready；任何一环没探测过都是 unknown。"""

    if blockers:
        return PreflightState.BLOCKED
    if not stages:
        return PreflightState.UNKNOWN
    if any(item.state is StageReadiness.UNKNOWN for item in stages):
        return PreflightState.UNKNOWN
    if profile is None or str(profile.get("availability")) != AVAILABILITY_READY:
        # 没探测过（unknown）与探测到没就绪（not_ready）都不能算 ready；
        # 后者已经在上游落成 warning/阻塞项，这里统一保守成 unknown。
        return PreflightState.UNKNOWN
    if assets is None or assets.get("state") != "verified":
        return PreflightState.UNKNOWN
    return PreflightState.READY


__all__ = [
    "Finding",
    "PreflightReport",
    "PreflightState",
    "StageCapability",
    "StageReadiness",
    "VerificationPreflightService",
]
