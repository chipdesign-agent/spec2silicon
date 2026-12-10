"""OrchestratingExecutor 单元测试。

验证 Worker ↔ Orchestrator 桥接：
- ClaimResult → ExecutionContract 转换
- ExecutionResult → JobOutcome 映射
- 异常处理
"""
from __future__ import annotations

from unittest.mock import MagicMock

from app.sandbox.orchestrating_executor import OrchestratingExecutor
from app.sandbox.orchestrator import ExecutionContract
from app.sandbox.orchestrator import ExecutionResult as OrchResult
from app.scheduling.models import JobOutcome, ResourceRequest
from app.scheduling.worker import ExecutionResult
from app.tools.eda.execution_provider import ExecutionState


class FakeOrchestrator:
    """ExecutionOrchestrator 替身。"""

    def __init__(self, result: OrchResult | None = None, error: Exception | None = None):
        self._result = result
        self._error = error
        self.contracts: list[ExecutionContract] = []

    def execute(self, contract: ExecutionContract) -> OrchResult:
        self.contracts.append(contract)
        if self._error:
            raise self._error
        return self._result


def _make_claim(**overrides) -> MagicMock:
    """构造 ClaimResult 替身。"""
    claim = MagicMock()
    job = MagicMock()
    job.job_id = "a" * 32
    job.base_run_id = "run-001"
    job.request = {
        "argv": ("verilator.lint", "--timing"),
        "stage": "simulation",
        "tool_name": "verilator",
        "required_capability": "verilator",
        "workdir": "/workspace",
    }
    job.request.update(overrides.pop("request_overrides", {}))
    job.approved = ResourceRequest(cpus=2, memory_mib=4096, timeout_s=600)
    claim.job = job
    claim.lease = MagicMock()
    claim.lease.fencing_token = 1
    return claim


class TestOrchestratingExecutor:
    def test_success_maps_to_passed(self) -> None:
        orch_result = OrchResult(
            contract_id="c1", run_id="r1",
            status=ExecutionState.COMPLETED,
            exit_code=0,
        )
        orchestrator = FakeOrchestrator(result=orch_result)
        executor = OrchestratingExecutor(orchestrator)
        claim = _make_claim()

        result = executor(claim)

        assert isinstance(result, ExecutionResult)
        assert result.outcome == JobOutcome.PASSED
        assert result.stop_confirmed_by == "orchestrator"

    def test_failure_maps_to_failed(self) -> None:
        orch_result = OrchResult(
            contract_id="c1", run_id="r1",
            status=ExecutionState.FAILED,
            exit_code=1,
            error_detail="compilation error",
        )
        orchestrator = FakeOrchestrator(result=orch_result)
        executor = OrchestratingExecutor(orchestrator)
        claim = _make_claim()

        result = executor(claim)

        assert result.outcome == JobOutcome.FAILED
        assert "compilation error" in result.reason

    def test_timeout_maps_to_timeout(self) -> None:
        orch_result = OrchResult(
            contract_id="c1", run_id="r1",
            status=ExecutionState.TIMEOUT,
        )
        orchestrator = FakeOrchestrator(result=orch_result)
        executor = OrchestratingExecutor(orchestrator)
        claim = _make_claim()

        result = executor(claim)

        assert result.outcome == JobOutcome.TIMEOUT

    def test_not_installed_maps_to_blocked(self) -> None:
        orch_result = OrchResult(
            contract_id="c1", run_id="r1",
            status=ExecutionState.NOT_INSTALLED,
        )
        orchestrator = FakeOrchestrator(result=orch_result)
        executor = OrchestratingExecutor(orchestrator)
        claim = _make_claim()

        result = executor(claim)

        assert result.outcome == JobOutcome.BLOCKED

    def test_orchestrator_exception_maps_to_blocked(self) -> None:
        orchestrator = FakeOrchestrator(error=RuntimeError("boom"))
        executor = OrchestratingExecutor(orchestrator)
        claim = _make_claim()

        result = executor(claim)

        assert result.outcome == JobOutcome.BLOCKED
        assert "RuntimeError" in result.reason
        assert result.stop_confirmed_by is None

    def test_contract_built_from_claim(self) -> None:
        orch_result = OrchResult(
            contract_id="c1", run_id="r1",
            status=ExecutionState.COMPLETED,
            exit_code=0,
        )
        orchestrator = FakeOrchestrator(result=orch_result)
        executor = OrchestratingExecutor(orchestrator)
        claim = _make_claim()

        executor(claim)

        assert len(orchestrator.contracts) == 1
        contract = orchestrator.contracts[0]
        assert contract.run_id == "run-001"
        assert contract.tool_name == "verilator"
        assert contract.required_capability == "verilator"
        assert contract.command_key == "verilator.lint"
        assert contract.argv_positionals == ("--timing",)
        assert contract.timeout_s == 600.0

    def test_exit_code_nonzero_overrides_passed(self) -> None:
        """即使 status=completed，exit_code 非零也判 FAILED。"""
        orch_result = OrchResult(
            contract_id="c1", run_id="r1",
            status=ExecutionState.COMPLETED,
            exit_code=137,
        )
        orchestrator = FakeOrchestrator(result=orch_result)
        executor = OrchestratingExecutor(orchestrator)
        claim = _make_claim()

        result = executor(claim)

        assert result.outcome == JobOutcome.FAILED

    def test_default_capability_and_tool(self) -> None:
        """未指定 capability/tool 时使用默认值。"""
        orch_result = OrchResult(
            contract_id="c1", run_id="r1",
            status=ExecutionState.COMPLETED,
            exit_code=0,
        )
        orchestrator = FakeOrchestrator(result=orch_result)
        executor = OrchestratingExecutor(
            orchestrator,
            default_capability="custom_cap",
            default_tool="custom_tool",
        )
        claim = _make_claim(request_overrides={
            "tool_name": "",
            "required_capability": "",
        })
        # 清空 request 中的 tool/capability
        claim.job.request.pop("tool_name", None)
        claim.job.request.pop("required_capability", None)

        executor(claim)

        contract = orchestrator.contracts[0]
        assert contract.tool_name == "custom_tool"
        assert contract.required_capability == "custom_cap"
