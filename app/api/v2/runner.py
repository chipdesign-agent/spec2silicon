"""把 ``/v2`` 请求翻译成已验证的 domain 请求，并装配真实执行器。

可信边界：

* 客户端只能选 ``inline`` / ``registered`` / ``generate`` 三种 RTL 来源；
  inline 文本在这里落成 ``<design>.sv`` RTL Artifact，绝不接受宿主路径；
* 隔离在 worker 内**再确认一次**（``untrusted=True``），与提交前预检共用
  :mod:`app.workflow.v2.sandbox` 的同一套判定；拿不到隔离就返回 BLOCKED，
  不会静默降级；
* runner 自己把 ``ChipDesignError`` 转成 BLOCKED 并保留 isolation 描述；
  只有未预期异常才交给 manager 落成 ERROR。
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from app.api.v2.schemas import GenerateRTLInput, InlineRTLInput, V2RunRequest
from app.api.v2.service import V2Runner, V2RunOutcome
from app.errors import ChipDesignError, InvalidRequestError
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.observability.logging import get_logger
from app.runtime.isolation import SandboxPlan
from app.runtime.resources import PROFILE_ENV
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.rtl_bundle import store_bundle, store_registered_bundle
from app.tools.eda.verilator import VerilatorAdapter
from app.workflow.v2.contracts import read_repository_file
from app.workflow.v2.export import report_errors
from app.workflow.v2.graph import run_workflow_v2
from app.workflow.v2.registry import DesignProfile, get_design_profile, validate_specification
from app.workflow.v2.sandbox import (
    DockerProbeFactory,
    preflight_plan,
    prepare_executor,
)
from app.workflow.v2.schemas import (
    ArtifactRTLInput,
    BundleRTLInput,
    GeneratedRTLInput,
    ResumeRequestV2,
    WorkflowOptionsV2,
    WorkflowReportV2,
    WorkflowRequestV2,
)

MAX_RTL_BYTES = 1024 * 1024

logger = get_logger("api.v2.runner")


def preflight_isolation(
    *,
    root: Path,
    env: Mapping[str, str] | None = None,
    probe_factory: DockerProbeFactory | None = None,
) -> SandboxPlan:
    """API 提交前的 fail-closed 预检；不可隔离时由 ``resolve_sandbox`` 抛 503。"""
    return preflight_plan(root=root, env=env, probe_factory=probe_factory)


def _environment(
    executor: object, plan: SandboxPlan, *, timeout_s: float | None = None
) -> dict:
    """采集**本次实际生效**的执行环境（写入运行记录，详情只读这一份）。

    仿真器版本来自真实探测；探测失败不影响仿真本身，只是该字段留空。
    旧记录没有这些列，读取侧为 ``None``，不会用当前全局配置补值。
    """

    version: str | None = None
    try:
        version = VerilatorAdapter(executor).probe().version  # type: ignore[arg-type]
    except Exception as exc:  # noqa: BLE001 - 版本探测失败不能拖垮运行
        logger.info("simulator probe failed", extra={"error": type(exc).__name__})
    budget = plan.timeout_s if timeout_s is None else timeout_s
    return {
        "resource_profile": plan.resource_profile or None,
        "cpus": plan.cpus,
        "memory_mib": plan.memory_mib,
        "pids_limit": plan.pids_limit,
        "timeout_s": plan.clamp_timeout(budget),
        "clamped_by": list(plan.clamped_by),
        "simulator": "verilator",
        "simulator_version": version,
        "image": plan.image or None,
        "image_tag": plan.image or None,
        "location": "builtin-sandbox" if plan.sandboxed else "host-restricted",
    }


def _apply_budget(request: WorkflowRequestV2, plan: SandboxPlan) -> WorkflowRequestV2:
    """把本次运行的实际超时预算收敛成「请求值与档位/全局上限取小」。"""

    if not plan.timeout_s or request.options.timeout_s <= plan.timeout_s:
        return request
    options = request.options.model_copy(update={"timeout_s": float(plan.timeout_s)})
    return request.model_copy(update={"options": options})


def _rtl_input(
    store: ArtifactStore,
    *,
    root: Path,
    profile: DesignProfile,
    payload: V2RunRequest,
    run_id: str,
) -> ArtifactRTLInput | BundleRTLInput | GeneratedRTLInput:
    """把结构化源码落成引用；不接收客户端宿主路径或ArtifactRef。"""
    if isinstance(payload.rtl, GenerateRTLInput):
        return GeneratedRTLInput()
    if isinstance(payload.rtl, BundleTextInput):
        return BundleRTLInput(bundle=store_bundle(store, run_id, payload.rtl))
    if isinstance(payload.rtl, InlineRTLInput):
        data = payload.rtl.text.encode("utf-8")
        if not 0 < len(data) <= 64 * 1024:
            raise InvalidRequestError("内联 RTL 为空或超过64 KiB UTF-8字节", design=payload.design)
    else:
        if profile.verification_package != "legacy":
            return BundleRTLInput(bundle=store_registered_bundle(
                store, run_id, root=root, top=profile.top, entry=profile.golden_rtl,
                sources=profile.golden_sources, parameters=profile.parameter_values,
            ))
        data = read_repository_file(root, profile.golden_rtl, limit=MAX_RTL_BYTES)
    if profile.verification_package != "legacy":
        return BundleRTLInput(bundle=store_bundle(store, run_id, BundleTextInput(
            top=profile.top, entry_file=f"{profile.design}.sv",
            files=(SourceText(path=f"{profile.design}.sv", text=data.decode("utf-8")),),
            parameters=profile.parameter_values,
        )))
    ref = store.put_bytes(
        run_id=run_id,
        name=f"{profile.design}_v2_input_rtl",
        data=data,
        kind=ArtifactKind.RTL,
        media_type="text/x-systemverilog",
        filename=f"{profile.design}.sv",
    )
    return ArtifactRTLInput(artifact=ref)


def _history(plan: SandboxPlan, state: Mapping[str, object]) -> tuple[str, ...]:
    lines = [f"isolation={plan.effective.value}: {plan.reason}"]
    if plan.unsafe:
        lines.append("unsafe=true：不可信输入在无隔离环境下运行（配置显式放行）")
    for record in state.get("history", ()):  # type: ignore[union-attr]
        lines.append(f"{record.stage}#{record.attempt} {record.status}")
    return tuple(lines)


def _base_report(
    store: ArtifactStore, *, base_run_id: str, design: str
) -> WorkflowReportV2:
    """读 base run 最新报告；只认服务端归档，不接受客户端给的引用。"""
    ref = store.latest(base_run_id, f"{design}_v2_report")
    if ref is None:
        raise InvalidRequestError(
            "base run 没有该设计的工作流报告，无法续跑",
            base_run_id=base_run_id,
            design=design,
        )
    return WorkflowReportV2.model_validate_json(store.read_bytes(ref))


def _resume_request(
    store: ArtifactStore,
    *,
    root: Path,
    profile: DesignProfile,
    payload: V2RunRequest,
    run_id: str,
) -> WorkflowRequestV2:
    """续跑：需求 / 规格 / 选项从 base run 继承，只允许替换 RTL 与运行选项。"""
    resume = payload.resume
    if resume is None:  # pragma: no cover - 调用方已判断
        raise InvalidRequestError("缺少续跑声明")
    report = _base_report(store, base_run_id=resume.base_run_id, design=payload.design)
    if report.specification is None or report.rtl is None:
        raise InvalidRequestError(
            "base run 缺少规格或 RTL，无法续跑；请直接新开一次运行",
            base_run_id=resume.base_run_id,
        )
    base = WorkflowRequestV2.model_validate_json(store.read_bytes(report.request))
    if (report.run_id != resume.base_run_id or report.design != profile.design
            or base.design != profile.design
            or base.verification_package != profile.verification_package
            or report.verification_package != profile.verification_package
            or (report.parameters is not None and report.parameters != profile.parameter_values)
            or (base.parameters is not None and base.parameters != profile.parameter_values)
            or ((report.verification_package != "legacy" or report.rtl_bundle is not None)
                and (report.parameters is None or report.rtl_bundle is None))):
        raise InvalidRequestError("续跑不能修改或补造包/参数/规格身份；请新建完整run")
    if base.requirement != payload.requirement:
        raise InvalidRequestError("续跑不能修改需求文本：请沿用 base run 的需求")
    rtl: ArtifactRTLInput | BundleRTLInput | GeneratedRTLInput
    if payload.rtl is None:
        # 沿用 base 的候选 RTL：引用跨 run，由 prepare_resume 复制到本次 run。
        rtl = (BundleRTLInput(bundle=report.rtl_bundle) if report.rtl_bundle is not None else
               ArtifactRTLInput(artifact=report.rtl))
    elif isinstance(payload.rtl, GenerateRTLInput):
        rtl = GeneratedRTLInput()
    else:
        rtl = _rtl_input(store, root=root, profile=profile, payload=payload, run_id=run_id)
    return WorkflowRequestV2(
        design=payload.design,
        requirement=base.requirement,
        verification_package=base.verification_package,
        parameters=base.parameters,
        rtl=rtl,
        spec_source="artifact",
        spec_artifact=report.specification,
        llm_mode=payload.llm_mode,
        options=payload.options or report.options,
        resume=ResumeRequestV2(
            base_run_id=resume.base_run_id, stage=resume.stage, eda_stages=resume.eda_stages
        ),
    )


def _workflow_request(
    store: ArtifactStore,
    *,
    root: Path,
    profile: DesignProfile,
    payload: V2RunRequest,
    run_id: str,
) -> WorkflowRequestV2:
    if payload.resume is not None:
        return _resume_request(
            store, root=root, profile=profile, payload=payload, run_id=run_id
        )
    specification_ref = None
    if payload.specification is not None:
        spec = validate_specification(profile, payload.specification, root=root)
        specification_ref = store.put_json(
            run_id=run_id, name=f"{payload.design}_v2_structured_spec_input",
            payload=spec.model_dump(mode="json"), kind=ArtifactKind.SPEC, filename="spec.json",
        )
    return WorkflowRequestV2(
        design=payload.design,
        verification_package=payload.verification_package,
        parameters=payload.parameters,
        requirement=payload.requirement,
        rtl=_rtl_input(store, root=root, profile=profile, payload=payload, run_id=run_id),
        spec_source="artifact" if specification_ref is not None else payload.spec_source,
        spec_artifact=specification_ref,
        llm_mode=payload.llm_mode,
        options=payload.options or WorkflowOptionsV2(),
    )


def build_v2_runner(
    *,
    store: ArtifactStore,
    repo_root: Path,
    env: Mapping[str, str] | None = None,
    probe_factory: DockerProbeFactory | None = None,
) -> V2Runner:
    """构造 worker 入口；真实执行走 domain ``run_workflow_v2``。

    ``env`` 缺省时每次运行都重新读 ``os.environ``：预检与 worker 之间不再
    各拿一份过期快照（运维在同一进程内改开关也能被如实反映）。
    """
    root = Path(repo_root).expanduser().resolve()
    fixed = None if env is None else dict(env)

    def _run(payload: V2RunRequest, run_id: str) -> V2RunOutcome:
        source = dict(os.environ) if fixed is None else dict(fixed)
        if payload.resource_profile is not None:
            source[PROFILE_ENV] = payload.resource_profile
        profile = get_design_profile(payload.design, root=root,
                                     verification_package=payload.verification_package,
                                     parameters=payload.parameters)
        request = _workflow_request(
            store, root=root, profile=profile, payload=payload, run_id=run_id
        )
        try:
            executor, plan = prepare_executor(
                root=root,
                example_dir=root / "examples" / payload.design,
                env=source,
                trusted=False,
                probe_factory=probe_factory,
            )
        except ChipDesignError as exc:
            return V2RunOutcome(
                status="BLOCKED",
                errors=(exc.to_dict(),),
                history=("隔离装配失败：未执行任何工具",),
            )
        isolation = plan.describe()
        request = _apply_budget(request, plan)
        environment = _environment(executor, plan, timeout_s=request.options.timeout_s)
        # 来源和信任由这个执行入口决定；请求不能声明自己可信。
        environment.update(backend_type="builtin", trust_level="untrusted")
        try:
            result = run_workflow_v2(
                request,
                run_id=run_id,
                env=source,
                root=root,
                store=store,
                executor=executor,
            )
        except ChipDesignError as exc:
            lines = [f"isolation={plan.effective.value}: {plan.reason}"]
            if plan.unsafe:
                lines.append("unsafe=true：不可信输入在无隔离环境下运行")
            return V2RunOutcome(
                status="BLOCKED",
                history=tuple(lines),
                errors=(exc.to_dict(),),
                isolation=isolation,
                environment=environment,
            )
        return V2RunOutcome(
            status=result.status,
            report_ref=result.report_ref,
            report=result.report.model_dump(mode="json"),
            history=_history(plan, result.state),
            errors=report_errors(result.report),
            isolation=isolation,
            environment=environment,
        )

    return _run


__all__ = ["build_v2_runner", "preflight_isolation"]
