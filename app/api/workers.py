"""把一次 API 请求装配成真实工作流运行。

与 ``scripts/run_workflow.py`` 的装配同源（同一批适配器、同一个 ``run_workflow``），
区别只在于依赖由请求参数驱动：

* 确定性路径（默认）：Spec 来自 ``examples/fifo/spec.yaml``，RTL 来自示例目录；
* LLM 路径：``llm.generate_spec / generate_rtl / debug`` 任一为真时用
  :func:`~app.agent.llm_factory.build_llm` 装配；配置不齐会抛
  ``LLMUnavailableError``（→ 运行记录 BLOCKED），绝不降级成"假成功"；
* 隔离：每次运行都重新 :func:`~app.runtime.isolation.resolve_sandbox`，
  因为 daemon 可能在上一次运行之后才启动/退出；``effective`` 如实写进运行记录。
  **不可信输入在 worker 侧同样 fail-closed**（Phase 6.7）：预检通过后 daemon 再掉线，
  不给 ``EDA_ALLOW_UNSAFE_NONE=1`` 就直接以 ``FAILED`` + ``ISOLATION_UNAVAILABLE`` 收口，
  一个子进程都不启动。
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path

from app.agent.debug_policy import InspectOnlyPolicy, LLMDebugPolicy
from app.agent.designers import ExistingRTLDesigner, LLMDesigner
from app.agent.llm_factory import LLMSelection, build_llm
from app.agent.spec_source import design_label
from app.api.schemas import RunRequest
from app.api.service import Runner, RunOutcome
from app.errors import (
    ChipDesignError,
    InvalidRequestError,
    IsolationUnavailableError,
    WorkflowStateError,
)
from app.graph import WorkflowDeps, run_workflow
from app.models.enums import IsolationMode, LLMMode, RunStatus
from app.observability.logging import get_logger
from app.runtime.env import with_eda_on_path
from app.runtime.isolation import (
    DockerProbe,
    ensure_writable_mounts,
    install_sandbox,
    probe_docker,
    requested_isolation,
    resolve_sandbox,
    sandbox_mount_plan,
)
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.runtime.whitelist import CommandRegistry
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.verilator import VerilatorAdapter

logger = get_logger("api.workers")

#: worker 侧探测注入点：默认真实执行 ``docker info``；测试用它构造
#: “预检通过后 daemon 掉线”场景，而隔离**决策**仍然走真实 ``resolve_sandbox``。
DockerProbeFactory = Callable[[ProcessExecutor], DockerProbe]


def _needs_llm(request: RunRequest) -> bool:
    options = request.llm
    if options is None:
        return False
    return options.generate_spec or options.generate_rtl or options.debug


def _isolation_failure(
    exc: IsolationUnavailableError,
    *,
    request: RunRequest,
    source_env: Mapping[str, str],
    run_id: str,
) -> RunOutcome:
    """worker 侧拿不到隔离时的终态：``FAILED`` + ``ISOLATION_UNAVAILABLE``。

    不用 ``BLOCKED``：这不是“环境没装好待补”，而是“拒绝执行”。任一子进程都没启动，
    所以也不会有任何仿真证据；把 ``reason`` 原样写进运行记录，不降级成 ``none`` 继续跑。
    """
    requested = request.isolation
    if requested is None:
        try:
            requested = requested_isolation(source_env)
        except ChipDesignError:  # 配置本身非法：如实留空，不让它掩盖隔离失败
            requested = None
    reason = str(exc.context.get("reason") or exc.message)
    logger.warning(
        "worker refused untrusted run without isolation",
        extra={"run_id": run_id, "reason": reason, "code": exc.code},
    )
    return RunOutcome(
        status=RunStatus.FAILED,
        errors=(exc.to_dict(),),
        history=(
            "worker 侧复探隔离失败：拒绝启动任何仿真进程"
            f"（requested={None if requested is None else requested.value}，"
            f"effective=none）：{reason}",
        ),
        isolation={
            "requested": None if requested is None else requested.value,
            "effective": IsolationMode.NONE.value,
            "reason": reason,
            "unsafe": False,
            "image": None,
            "limits": None,
            "mounts": None,
            "docker": None,
        },
    )


def build_runner(
    *,
    store: ArtifactStore,
    example_dir: Path | str,
    repo_root: Path | str,
    env: Mapping[str, str] | None = None,
    probe_factory: DockerProbeFactory | None = None,
) -> Runner:
    """返回 ``(request, run_id) -> RunOutcome`` 的真实执行函数。

    ``probe_factory`` 只影响“探到什么”，不影响“探到之后怎么决策”（后者固定走
    :func:`~app.runtime.isolation.resolve_sandbox`）。
    """
    example_path = Path(example_dir).expanduser().resolve()
    root = Path(repo_root).expanduser().resolve()
    source_env = dict(os.environ if env is None else env)
    probe_fn = probe_factory or probe_docker

    def _run(request: RunRequest, run_id: str) -> RunOutcome:
        base_env = {key: source_env[key] for key in PASSTHROUGH_ENV if key in source_env}
        executor = ProcessExecutor(
            CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=root
        )
        # API 提交与 LLM 生成的补丁/测试都不可信 → 默认 fail-closed：拿不到 Docker
        # 隔离就拒绝运行，只有 EDA_ALLOW_UNSAFE_NONE=1 才允许知情降级（unsafe=True）。
        try:
            plan = resolve_sandbox(
                executor,
                requested=request.isolation,
                env=source_env,
                untrusted=True,
                probe=probe_fn(executor),
            )
        except IsolationUnavailableError as exc:
            # 预检（POST /runs）通过后 daemon 才掉线：到这一层仍然拒绝执行。
            return _isolation_failure(
                exc, request=request, source_env=source_env, run_id=run_id
            )
        if not plan.sandboxed and not plan.unsafe:  # pragma: no cover - 防御性不变量
            raise WorkflowStateError(
                "不可信输入拿到了无隔离且未标注 unsafe 的执行计划", run_id=run_id
            )
        if plan.sandboxed:
            # 挂载根是仓库根（cocotb 的 PYTHONPATH 指向它），源码只读，产物只能写
            # examples/<design>/{sim_build,out}：容器改不了 RTL / 测试台 / Makefile / Spec。
            plan = sandbox_mount_plan(plan, repo_root=root, example_dir=example_path)
            ensure_writable_mounts(plan)
        executor = install_sandbox(executor, plan)
        logger.info(
            "api run isolation",
            extra={
                "run_id": run_id,
                "requested": plan.requested.value,
                "effective": plan.effective.value,
                "unsafe": plan.unsafe,
                "reason": plan.reason,
            },
        )

        selection: LLMSelection | None = None
        if _needs_llm(request):
            # 配置不齐抛 LLMUnavailableError（ChipDesignError）→ 记录为 BLOCKED
            selection = build_llm(source_env)

        options = request.llm
        generate_spec = options is not None and options.generate_spec
        generate_rtl = options is not None and options.generate_rtl
        use_debug = options is not None and options.debug

        spec_path: Path | None
        if generate_spec:
            spec_path = None
        else:
            if request.spec is None:
                raise InvalidRequestError("必须提供 spec，或开启 llm.generate_spec", field="spec")
            spec_path = example_path / request.spec

        designer = (
            LLMDesigner(example_path, selection.client)
            if generate_rtl and selection is not None
            else ExistingRTLDesigner(example_path, request.rtl)
        )
        debug_policy = (
            LLMDebugPolicy(example_path, selection.client, label=selection.provenance.label())
            if use_debug and selection is not None
            else InspectOnlyPolicy()
        )
        deps = WorkflowDeps(
            store=store,
            example_dir=example_path,
            designer=designer,
            linter=VerilatorAdapter(executor),
            runner=CocotbRunner(
                executor,
                store,
                example_dir=example_path,
                # 设计名必须来自本次请求的 spec（没有 spec 时回退到样本目录名），
                # 不能写死 "fifo"：否则非 FIFO 样本的 artifact 名为 fifo_<stem>_*。
                design=design_label(example_path, spec_path),
            ),
            debug_policy=debug_policy,
            spec_path=spec_path,
            llm=selection.client if selection is not None else None,
            llm_label=selection.provenance.label() if selection is not None else "",
            expected_tests=request.expected_tests,
            seed=request.seed,
            max_retries=request.max_retries,
            waves=request.waves,
            gate_non_rtl_failures=request.gate_non_rtl,
        )

        result = run_workflow(
            deps,
            request.requirement,
            run_id=run_id,
            max_retries=request.max_retries,
            isolation=plan.effective,
            llm_mode=selection.mode if selection is not None else LLMMode.REPLAY,
        )
        if result.paused:  # pragma: no cover - API 不开启 clarify
            raise WorkflowStateError("API 不支持中断等待（clarify=False）", run_id=run_id)

        failure_kind = result.state.get("failure_kind")
        return RunOutcome(
            status=result.status,
            report=None if result.report is None else result.report.model_dump(mode="json"),
            history=tuple(event.to_line() for event in result.state.get("history", [])),
            errors=tuple(
                record.model_dump(mode="json") for record in result.state.get("errors", [])
            ),
            failure_kind=None if failure_kind is None else failure_kind.value,
            isolation=plan.describe(),
            llm=None
            if selection is None
            else {
                "mode": selection.mode.value,
                "config_status": selection.probe.status.value,
            },
        )

    return _run
