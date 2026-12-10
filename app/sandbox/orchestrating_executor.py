"""OrchestratingExecutor：将 Worker 的 JobExecutor 接口桥接到 Orchestrator。

Worker 调用 executor(claim) → OrchestratingExecutor 将 ClaimResult 转化为
ExecutionContract → 调用 Orchestrator.execute() → 将 ExecutionResult 转化为
Worker 期望的 ExecutionResult(outcome, reason, stop_confirmed_by)。

这样 Worker 不需要任何修改，只需替换注入的 executor 即可走新基础设施。
"""
from __future__ import annotations

from app.observability.logging import get_logger
from app.sandbox.orchestrator import ExecutionContract, ExecutionOrchestrator
from app.sandbox.orchestrator import ExecutionResult as OrchResult
from app.scheduling.models import ClaimResult, JobOutcome
from app.scheduling.worker import ExecutionResult

logger = get_logger("sandbox.orchestrating_executor")


class OrchestratingExecutor:
    """将 Orchestrator 包装为 JobExecutor 接口。

    Worker 视角：
        executor = OrchestratingExecutor(orchestrator)
        result = executor(claim)  # 返回 ExecutionResult(outcome, reason, stop_confirmed_by)

    内部流程：
        claim → ExecutionContract → Orchestrator.execute() → ExecutionResult → JobOutcome
    """

    def __init__(
        self,
        orchestrator: ExecutionOrchestrator,
        *,
        default_capability: str = "verilator",
        default_tool: str = "verilator",
    ) -> None:
        self._orchestrator = orchestrator
        self._default_capability = default_capability
        self._default_tool = default_tool

    def __call__(self, claim: ClaimResult) -> ExecutionResult:
        """Worker 调用入口：消费一次 ClaimResult，返回 ExecutionResult。"""
        job = claim.job

        # 从 claim 的 request 中提取执行参数
        contract = self._build_contract(claim)

        try:
            orch_result = self._orchestrator.execute(contract)
        except Exception as exc:
            logger.error(
                "Orchestrator 执行异常",
                extra={"job": job.job_id, "error": str(exc)},
            )
            return ExecutionResult(
                outcome=JobOutcome.BLOCKED,
                reason=f"orchestrator_error:{type(exc).__name__}",
                stop_confirmed_by=None,
            )

        return self._convert_result(orch_result)

    def _build_contract(self, claim: ClaimResult) -> ExecutionContract:
        """将 ClaimResult 转化为 ExecutionContract。"""
        job = claim.job
        request = job.request

        # 从 request 中提取参数
        argv = tuple(str(a) for a in request.get("argv", ()))
        command_key = argv[0] if argv else "unknown"
        tool_name = request.get("tool_name", self._default_tool)
        capability = request.get("required_capability", self._default_capability)
        environment_id = request.get("environment_id", "")
        resource_profile = request.get("resource_profile", "")
        security_profile = request.get("security_profile", "")
        workspace_path = str(request.get("workdir", "/"))

        return ExecutionContract(
            run_id=job.base_run_id or job.job_id,
            design_id=request.get("design_id", ""),
            revision_id=request.get("revision_id", ""),
            required_capability=capability,
            tool_name=tool_name,
            command_key=command_key,
            argv_positionals=tuple(argv[1:]) if len(argv) > 1 else (),
            timeout_s=float(job.approved.timeout_s),
            workspace_path=workspace_path,
            preferred_environment_id=environment_id,
            preferred_resource_profile=resource_profile,
            preferred_security_profile=security_profile,
        )

    def _convert_result(self, orch_result: OrchResult) -> ExecutionResult:
        """将 Orchestrator 的 ExecutionResult 转化为 Worker 的 ExecutionResult。"""
        # 状态映射
        outcome_map = {
            "completed": JobOutcome.PASSED,
            "failed": JobOutcome.FAILED,
            "timeout": JobOutcome.TIMEOUT,
            "not_installed": JobOutcome.BLOCKED,
            "cancelled": JobOutcome.CANCELED,
        }

        outcome = outcome_map.get(
            orch_result.status.value,
            JobOutcome.FAILED,
        )

        # 如果有 exit_code 且非零，且当前判为 PASSED，覆盖为 FAILED
        if orch_result.exit_code not in (None, 0) and outcome == JobOutcome.PASSED:
            outcome = JobOutcome.FAILED

        reason = orch_result.error_detail or orch_result.status.value

        # 停止确认：Orchestrator 负责完整的生命周期，所以总是确认停止
        stop_confirmed = "orchestrator"

        return ExecutionResult(
            outcome=outcome,
            reason=reason,
            stop_confirmed_by=stop_confirmed,
        )
