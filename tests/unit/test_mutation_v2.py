"""独立变异契约与控制流测试定义；mock XML 不是真实 EDA PASS，本轮不执行。"""
from __future__ import annotations

import json
from itertools import product
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
from pydantic import ValidationError

from app.errors import ArtifactNotFoundError, ConfigurationError, SimulationResultError, ToolNotInstalledError
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.results import SimulationCounts, SimulationSummary
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import SimulationRun
from app.tools.eda.mutation import MutationRunner
from app.verification.mutation_v2.catalog import registered_plan
from app.verification.mutation_v2.models import MUTATION_CLASSES, MutationEvidence, MutationPolicy
from app.verification.packages.catalog import DEFAULT_PARAMETERS, PARAMETER_VALUES
from app.verification.packages.scenes import load_scene_manifest
from app.workflow.v2.registry import get_design_profile
from app.workflow.v2.schemas import StageResultV2, WorkflowOptionsV2, WorkflowRequestV2, resumed_required_stages

ROOT = repository_root()
DIGEST = "sha256:" + "a" * 64


@pytest.mark.parametrize("design", DEFAULT_PARAMETERS)
def test_six_designs_have_eight_unique_exact_transforms_for_every_registered_parameter(design: str) -> None:
    golden = (ROOT / f"examples/{design}/verification_packages/enhanced_v1/rtl/{design}.sv").read_text(encoding="utf-8")
    scenes = load_scene_manifest(ROOT / f"examples/{design}/verification_packages/enhanced_v1/scenes.json")
    keys = tuple(PARAMETER_VALUES[design])
    for values in product(*(PARAMETER_VALUES[design][key] for key in keys)):
        plan = registered_plan(design, dict(zip(keys, values, strict=False)))
        assert tuple(item.category for item in plan.transforms) == MUTATION_CLASSES
        assert len({item.id for item in plan.transforms}) == 8
        assert all(item.scene in {scene.id for scene in scenes.scenes} for item in plan.transforms)
        for item in plan.transforms:
            assert golden.count(item.before) == 1
            changed = item.apply(golden)
            assert changed != golden and changed.count(item.after) >= 1
            with pytest.raises(ValueError):
                item.apply(golden + "\n" + item.before)
            payload = item.model_dump(mode="json")
            payload["precondition_checksum"] = "sha256:" + "f" * 64
            with pytest.raises(ValidationError):
                type(item).model_validate(payload)


def test_enable_is_separate_from_required_and_no_default_score_is_imposed() -> None:
    options = WorkflowOptionsV2(mutation=True)
    assert "mutation" in options.enabled_eda_stages()
    assert "mutation" not in options.required_stages()
    assert resumed_required_stages(options, "eda", ("mutation",)) == ()
    required = WorkflowOptionsV2(mutation=True, mutation_policy=MutationPolicy(mode="required", minimum_score=0))
    assert "mutation" in required.required_stages()
    assert resumed_required_stages(required, "eda", ("mutation",)) == ("mutation",)
    with pytest.raises(ValidationError):
        MutationPolicy(mode="required")
    with pytest.raises(ValidationError):
        WorkflowOptionsV2(mutation_policy=MutationPolicy(minimum_score=80))
    with pytest.raises(ValidationError):
        WorkflowRequestV2(
            design="fifo", requirement="registered fifo verification",
            rtl={"kind": "generate"}, options=options)


class NativeXmlFixtureRunner:
    """只生成契约 fixture；没有 ProcessExecutor，没有真实仿真。"""

    def __init__(self, store: ArtifactStore, directory: Path, profile, mode: str) -> None:
        self.store, self.directory, self.profile, self.mode = store, directory, profile, mode
        self.calls = 0
        self.controls = sum(len(profile.suites(visibility)) for visibility in ("visible", "hidden"))

    def run(self, **kwargs) -> SimulationRun:
        self.calls += 1
        control = self.calls <= self.controls
        suite = next(item for item in (*self.profile.suites("visible"), *self.profile.suites("hidden"))
                     if Path(item.path).stem == Path(kwargs["testbench"]).stem)
        fail = (self.mode == "control_failure" and control) or (
            self.mode in {"killed", "mixed_invalid"} and not control)
        private_run = kwargs["run_id"]
        if self.mode == "blocked" and not control:
            raise ToolNotInstalledError("fixture tool unavailable")
        if self.mode == "compile_error" and not control:
            raw = self.store.put_text(run_id=private_run, name=f"compile_{self.calls}", text="private compile log",
                                       kind=ArtifactKind.LOG, filename="compile.log")
            raise SimulationResultError("compile fixture", artifacts=[raw.model_dump(mode="json")])
        ids = suite.test_ids or tuple(f"test_legacy_{index}" for index in range(suite.expected_tests))
        body = "".join(f'<testcase classname="{suite.module}" name="{escape(name)}">'
                       + ('<failure message="private diagnostic"/>' if fail and index == 0 else "")
                       + "</testcase>" for index, name in enumerate(ids))
        data = f"<testsuite>{body}</testsuite>".encode()
        if self.mode in {"zero_tests", "wrong_count"} and not control:
            data = ("<testsuite/>" if self.mode == "zero_tests" else
                    f'<testsuite><testcase classname="{suite.module}" name="{ids[0]}"/></testsuite>').encode()
        if self.mode == "skipped" and not control:
            data = data.replace(b"</testcase>", b"<skipped/></testcase>", 1)
        if self.mode == "wrong_id" and not control:
            data = data.replace(ids[0].encode(), b"wrong_test_id")
        if not control and (self.mode == "test_error" or self.mode == "mixed_invalid" and suite.visibility == "hidden"):
            data = data.replace(b"</testcase>", b"<error/></testcase>", 1)
        directory = self.directory / str(self.calls)
        directory.mkdir(parents=True)
        xml_path = directory / "results.xml"
        xml_path.write_bytes(data)
        execution = ExecutionResult(command_key="make.bundle_sim", argv=("make",),
                                    exit_code=2 if fail else 0, duration_s=1,
                                    timed_out=self.mode == "timeout" and not control)
        (directory / "execution.json").write_text(execution.model_dump_json(), encoding="utf-8")
        xml_ref = self.store.put_bytes(
            run_id=private_run, name=f"xml_{self.calls}", data=data,
            kind=ArtifactKind.RESULTS_XML, filename="results.xml", media_type="application/xml",
        )
        config = dict(
            design=self.profile.design, verification_package="enhanced-v1",
            parameters=kwargs["bundle"].parameters, suite=suite.module,
            visibility=suite.visibility, seed=kwargs["seed"], coverage=False, trace="none",
            bundle_digest=kwargs["bundle"].digest, verification_digest=kwargs["verification_digest"],
        )
        if self.mode == "wrong_bundle" and not control:
            config["bundle_digest"] = "sha256:" + "f" * 64
        config_ref = self.store.put_json(run_id=private_run, name=f"config_{self.calls}", payload=config,
                                         kind=ArtifactKind.REPORT, filename="run_configuration.json")
        counts = SimulationCounts(tests=len(ids), failures=int(fail or self.mode == "test_error" and not control),
                                  skipped=int(self.mode == "skipped" and not control))
        summary = SimulationSummary.from_counts(run_id=private_run, design=self.profile.design, simulator="verilator",
            results_xml=xml_ref, counts=counts, expected_tests=suite.expected_tests, seed=kwargs["seed"], duration_s=1)
        return SimulationRun(execution=execution, summary=summary, results_path=xml_path,
                             bundle_digest=kwargs["bundle"].digest, run_configuration=config_ref)


def campaign_fixture(tmp_path: Path, mode: str) -> tuple[MutationEvidence, NativeXmlFixtureRunner, ArtifactStore]:
    from app.tools.eda.rtl_bundle import store_registered_bundle

    profile = get_design_profile("fifo", root=ROOT, verification_package="enhanced-v1")
    # 只复制本轮新公开资产，不读取隐藏测试内容。
    for relative in (profile.golden_rtl, profile.scene_manifest):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / relative).read_bytes())
    store = ArtifactStore(tmp_path / "artifacts")
    candidate = store_registered_bundle(store, "fixture-parent", root=tmp_path, top=profile.top,
        entry=profile.golden_rtl, sources=profile.golden_sources, parameters=profile.parameter_values)
    fixture = NativeXmlFixtureRunner(store, tmp_path / "native", profile, mode)
    evidence = MutationRunner(fixture, store, root=tmp_path, profile=profile, seed=9, timeout_s=100).run(
        run_id="fixture-parent", candidate=candidate, policy=MutationPolicy(), verification_files=(),
        verification_digest=DIGEST, specification_digest=DIGEST, environment_digest=DIGEST, environment_known=False)
    return evidence, fixture, store


def test_golden_control_failure_blocks_all_eight_and_keeps_private_diagnostics(tmp_path: Path) -> None:
    evidence, fixture, store = campaign_fixture(tmp_path, "control_failure")
    assert fixture.calls == fixture.controls
    assert evidence.control.status == "BLOCKED" and len(evidence.entries) == 8
    assert all(item.verdict == "BLOCKED" for item in evidence.entries)
    assert evidence.quality_status == "unknown" and evidence.score is None
    public = store.read_text(evidence.report)
    assert "private diagnostic" not in public and "private-mutation-" not in public
    assert '"before"' not in public and '"after"' not in public
    assert all(not ref.run_id.startswith("private-mutation-") for ref in store.manifest("fixture-parent"))


@pytest.mark.parametrize("mode,verdict", [
    ("killed", "KILLED"), ("survived", "SURVIVED"), ("compile_error", "INVALID"),
    ("timeout", "TIMEOUT"), ("wrong_id", "INVALID"), ("wrong_bundle", "INVALID"), ("test_error", "INVALID"),
    ("mixed_invalid", "INVALID"), ("zero_tests", "INVALID"), ("wrong_count", "INVALID"),
    ("skipped", "INVALID"), ("blocked", "BLOCKED"),
])
def test_only_native_test_failure_is_killed_and_incomplete_denominator_is_not_reduced(
    tmp_path: Path, mode: str, verdict: str,
) -> None:
    evidence, fixture, _ = campaign_fixture(tmp_path, mode)
    assert evidence.control.status == "PASSED" and len(evidence.entries) == 8
    assert all(item.verdict == verdict for item in evidence.entries)
    assert evidence.total == 8 and fixture.calls == fixture.controls * 9
    assert evidence.quality_status == ("evaluated" if verdict in {"KILLED", "SURVIVED"} else "unknown")
    assert evidence.score == (100 if verdict == "KILLED" else 0 if verdict == "SURVIVED" else None)
    assert evidence.simulation_pass is False and not evidence.environment_known
    assert MutationEvidence.model_validate_json(evidence.model_dump_json()) == evidence
    invalid = evidence.model_dump(mode="json")
    invalid["entries"].pop()
    with pytest.raises(ValidationError):
        MutationEvidence.model_validate(invalid)


@pytest.mark.parametrize("mode,minimum,passed", [("survived", 0, True), ("survived", 1, False), ("killed", 100, True)])
def test_required_quality_uses_explicit_threshold_on_complete_fixed_denominator(
    tmp_path: Path, mode: str, minimum: float, passed: bool,
) -> None:
    evidence, _, _ = campaign_fixture(tmp_path, mode)
    payload = evidence.model_dump(mode="json")
    payload.update(policy={"mode": "required", "minimum_score": minimum}, quality_passed=passed)
    required = MutationEvidence.model_validate(payload)
    assert required.gate_passed is passed and required.total == 8
    payload["quality_passed"] = not passed
    with pytest.raises(ValidationError):
        MutationEvidence.model_validate(payload)


def test_export_only_accepts_sanitized_report_matching_full_inventory(tmp_path: Path) -> None:
    from app.workflow.v2.export import _mutation_entries

    evidence, _, store = campaign_fixture(tmp_path, "survived")
    stage = StageResultV2(stage="mutation", status="PASSED", eda=evidence,
                          rtl_checksum=DIGEST, artifacts=(evidence.report,))
    entries = _mutation_entries(store, stage)
    assert [entry.archive_path for entry in entries] == ["reports/mutation_report.json"]
    assert b"private-mutation-" not in entries[0].data and b'"before"' not in entries[0].data
    payload = json.loads(entries[0].data)
    payload["private_truth"] = "must not be exported"
    ref = store.put_json(run_id="fixture-parent", name="tainted", payload=payload, kind=ArtifactKind.REPORT)
    evidence_payload = evidence.model_dump(mode="json")
    evidence_payload["report"] = ref.model_dump(mode="json")
    tainted = MutationEvidence.model_validate(evidence_payload)
    with pytest.raises(ConfigurationError):
        _mutation_entries(store, StageResultV2(stage="mutation", status="PASSED", eda=tainted,
                                               rtl_checksum=DIGEST, artifacts=(ref,)))


def test_private_mutation_archives_cannot_be_recovered_by_either_api_generation() -> None:
    from app.api.service import RunManager
    from app.api.v2.service import V2RunManager

    private = "private-mutation-" + "a" * 32
    for cls in (RunManager, V2RunManager):
        manager = cls.__new__(cls)
        with pytest.raises(ArtifactNotFoundError):
            manager.get(private)
        with pytest.raises(ArtifactNotFoundError):
            manager.artifact(private, "plan")
