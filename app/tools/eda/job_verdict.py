"""企业仿真证据适配：共享 XML 判定 → Artifact → 平台库 → 作业 outcome。"""

from __future__ import annotations

from pathlib import Path

from app.design.binding import DesignBindingRef
from app.errors import ChipDesignError, SimulationResultError
from app.models.enums import ArtifactKind, Verdict
from app.models.execution import ExecutionResult as ToolExecution
from app.runtime.workspace import scratch_root
from app.sandbox.executor import ExecutionOutcome
from app.sandbox.models import ContainerState, FailureClass, design_binding_labels
from app.sandbox.storage import SimulationResultStore
from app.scheduling.models import JobOutcome
from app.scheduling.worker import ExecutionResult
from app.storage.artifact_store import ArtifactStore
from app.storage.scoped import ScopedArtifactStore
from app.tools.eda.native_file import read_native_file
from app.tools.eda.results_xml import assess_results_xml
from app.verification.registry import expected_test_count


class EnterpriseSimulationVerdict:
    """不读取 stdout 中的 PASS；只有归档 XML 与实际执行证据能决定结果。"""

    def __init__(self, artifacts: ArtifactStore, results: SimulationResultStore) -> None:
        self.artifacts = artifacts
        self.results = results

    def __call__(self, native: ExecutionOutcome) -> ExecutionResult:
        claim = native.claim
        if claim is None:
            raise SimulationResultError("执行证据没有绑定领取上下文")
        job = claim.job
        scoped = ScopedArtifactStore(
            self.artifacts,
            scope=job.scope,
            base_run_id=job.job_id,
            attempt=claim.attempt.attempt,
        )
        evidence: dict[str, object] = {
            "schema_version": 1,
            "execution_id": native.execution.execution_id,
            "job_id": job.job_id,
            "attempt": claim.attempt.attempt,
            "fencing_token": claim.lease.fencing_token,
            "container_id": native.inspection.container_id,
            "image_id": native.inspection.image_id,
            "exit_code": native.inspection.exit_code,
            "timed_out": native.timed_out,
            "oom_killed": native.inspection.oom_killed,
            "counts": None,
            "verdict": None,
            "results_xml": None,
            "outcome": JobOutcome.BLOCKED.value,
            "reason": "evidence_invalid",
        }
        try:
            record = native.execution
            if (
                record.job_id != job.job_id
                or record.scope != job.scope
                or record.attempt != claim.attempt.attempt
                or record.fencing_token != claim.lease.fencing_token
                or record.container_id != native.inspection.container_id
                or record.image_id != native.inspection.image_id
            ):
                raise SimulationResultError("容器执行与作业领取身份不一致")
            contract = job.request.get("simulation")
            if not isinstance(contract, dict):
                raise SimulationResultError("命令未登记仿真证据契约")
            design = contract.get("design")
            if not isinstance(design, str):
                raise SimulationResultError("设计身份缺失")
            expected = expected_test_count(design, "visible")
            if contract.get("expected_tests") != expected:
                raise SimulationResultError("期望计数不是登记设计的计数")
            evidence.update(design=design, expected_tests=expected)
            root = Path(job.request["evidence_root"])
            if root.parent.resolve() != scratch_root().resolve() or root.is_symlink():
                raise SimulationResultError("证据目录不属于本次受管工作区")
            reference = DesignBindingRef.from_payload(job.request.get("design_binding"))
            evidence.update(reference.payload(), provenance_status="unverified")
            labels = native.inspection.labels
            if any(labels.get(key) != value for key, value in design_binding_labels(reference).items()):
                raise SimulationResultError("容器版本标签与作业绑定不一致")
            input_digest = read_native_file(root, "snapshot_input.sha256", limit=71).decode("ascii")
            if input_digest != job.request.get("design_input_digest"):
                raise SimulationResultError("仿真实际读取的输入与 Worker 批准快照不一致")
            evidence.update(provenance_status="verified", design_input_digest=input_digest)
            xml = scoped.put_bytes(
                name="simulation_results",
                data=read_native_file(root, "results.xml"),
                kind=ArtifactKind.RESULTS_XML,
                media_type="application/xml",
                filename="results.xml",
            )
            evidence["results_xml"] = xml.model_dump(mode="json")
            # 解析归档后的同一份字节，计数与 checksum 不会来自不同文件快照。
            assessment = assess_results_xml(scoped.path_of(xml), expected_tests=expected)
            evidence.update(counts=assessment.counts.model_dump(), verdict=assessment.verdict.value)
            execution_data = read_native_file(root, "execution.json", limit=1024 * 1024)
            execution_ref = scoped.put_bytes(
                name="simulation_execution",
                data=execution_data,
                kind=ArtifactKind.REPORT,
                media_type="application/json",
                filename="execution.json",
            )
            evidence["tool_execution"] = execution_ref.model_dump(mode="json")
            execution = ToolExecution.model_validate_json(execution_data)
            if execution.command_key != "make.bundle_sim" or not execution.argv:
                raise SimulationResultError("执行报告不是绑定工程仿真入口")
            if native.inspection.state not in {ContainerState.EXITED, ContainerState.DEAD}:
                raise SimulationResultError("容器停止未确认")
            if native.timed_out or execution.timed_out:
                outcome, reason = JobOutcome.TIMEOUT, "execution_timeout"
            elif native.inspection.oom_killed:
                outcome, reason = JobOutcome.OOM, "oom"
            elif assessment.verdict is Verdict.FAIL:
                outcome, reason = JobOutcome.FAILED, "simulation_failed"
            elif assessment.verdict is Verdict.UNKNOWN:
                outcome, reason = JobOutcome.BLOCKED, "simulation_incomplete"
            elif native.inspection.exit_code != 0 or execution.exit_code != 0:
                outcome, reason = JobOutcome.BLOCKED, "execution_error"
            else:
                outcome, reason = JobOutcome.PASSED, "results_xml_verified"
            evidence.update(outcome=outcome.value, reason=reason)
        except (ChipDesignError, OSError, ValueError, KeyError, TypeError):
            # 不外泄原始解析异常；能归档的 XML 保留，不用退出码或日志代替。
            if native.timed_out:
                evidence.update(outcome=JobOutcome.TIMEOUT.value, reason="execution_timeout")
            elif native.inspection.oom_killed:
                evidence.update(outcome=JobOutcome.OOM.value, reason="oom")
            elif native.failure_class in {
                FailureClass.NOT_INSTALLED,
                FailureClass.LICENSE_UNAVAILABLE,
            }:
                evidence["reason"] = native.failure_class.value
        report = scoped.put_json(name="simulation_verdict", payload=evidence)
        evidence["report"] = report.model_dump(mode="json")
        # 该写入失败会抛错，受管执行器只允许 BLOCKED，绝不先返回 PASSED。
        self.results.save(native.execution, evidence)
        return ExecutionResult(
            outcome=JobOutcome(str(evidence["outcome"])),
            reason=str(evidence["reason"]),
        )
