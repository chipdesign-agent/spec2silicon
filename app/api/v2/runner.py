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
from app.runtime.isolation import SandboxPlan
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.contracts import read_repository_file
from app.workflow.v2.export import report_errors
from app.workflow.v2.graph import run_workflow_v2
from app.workflow.v2.registry import DesignProfile, get_design_profile
from app.workflow.v2.sandbox import (
    DockerProbeFactory,
    preflight_plan,
    prepare_executor,
)
from app.workflow.v2.schemas import (
    ArtifactRTLInput,
    GeneratedRTLInput,
    WorkflowRequestV2,
)

MAX_RTL_BYTES = 1024 * 1024


def preflight_isolation(
    *,
    root: Path,
    env: Mapping[str, str] | None = None,
    probe_factory: DockerProbeFactory | None = None,
) -> SandboxPlan:
    """API 提交前的 fail-closed 预检；不可隔离时由 ``resolve_sandbox`` 抛 503。"""
    return preflight_plan(root=root, env=env, probe_factory=probe_factory)


def _rtl_input(
    store: ArtifactStore,
    *,
    root: Path,
    profile: DesignProfile,
    payload: V2RunRequest,
    run_id: str,
) -> ArtifactRTLInput | GeneratedRTLInput:
    if isinstance(payload.rtl, GenerateRTLInput):
        return GeneratedRTLInput()
    if isinstance(payload.rtl, InlineRTLInput):
        data = payload.rtl.text.encode("utf-8")
        if not 0 < len(data) <= MAX_RTL_BYTES:
            raise InvalidRequestError("内联 RTL 为空或超过 1 MiB", design=payload.design)
    else:
        data = read_repository_file(root, profile.golden_rtl, limit=MAX_RTL_BYTES)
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


def _workflow_request(
    store: ArtifactStore,
    *,
    root: Path,
    profile: DesignProfile,
    payload: V2RunRequest,
    run_id: str,
) -> WorkflowRequestV2:
    return WorkflowRequestV2(
        design=payload.design,
        requirement=payload.requirement,
        rtl=_rtl_input(store, root=root, profile=profile, payload=payload, run_id=run_id),
        spec_source=payload.spec_source,
        llm_mode=payload.llm_mode,
        options=payload.options,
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
        profile = get_design_profile(payload.design, root=root)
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
            )
        return V2RunOutcome(
            status=result.status,
            report_ref=result.report_ref,
            report=result.report.model_dump(mode="json"),
            history=_history(plan, result.state),
            errors=report_errors(result.report),
            isolation=isolation,
        )

    return _run


__all__ = ["build_v2_runner", "preflight_isolation"]
