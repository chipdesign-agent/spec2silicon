"""工程补丁与归档复核契约定义；fixture XML不是实测EDA证据，本轮不执行。"""
from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.agent.llm import ScriptedLLM
from app.agent.patches import ContractSettings
from app.agent.v2.bundle_contract import module_owners
from app.agent.v2.bundle_patch import (
    BundleFilePatch,
    BundleHunk,
    BundlePatch,
    apply_bundle_patch,
    redact_bundle_sources,
)
from app.agent.v2.debugger import V2Debugger, forbidden_targets
from app.agent.v2.prompts import build_bundle_debug_prompt_v2
from app.errors import ChipDesignError, DesignGenerationError, SimulationResultError
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import validate_archived_simulation
from app.tools.eda.rtl_bundle import read_bundle, store_bundle
from app.workflow.v2.cli import build_parser
from app.workflow.v2.registry import get_design_profile, load_registered_spec
from app.workflow.v2.regression import RegressionCaseV2, RegressionPlanV2

TOP = """module fifo #(parameter DATA_WIDTH = 8, parameter DEPTH = 16) (
 input wire clk, input wire rst, input wire wr_en, input wire rd_en,
 input wire [DATA_WIDTH-1:0] din, output wire [DATA_WIDTH-1:0] dout,
 output wire full, output wire empty
);
 wire link;
 child unit(.x(wr_en), .y(link));
 assign full = 1'b0;
 assign empty = 1'b1;
 assign dout = 0;
endmodule
"""
CHILD = "module child(input wire x, output wire y);\r\n// module decoy; endmodule\r\nassign y = x;\r\nendmodule"


@pytest.fixture
def engineering(tmp_path: Path):
    store = ArtifactStore(tmp_path / "artifacts")
    profile = get_design_profile("fifo", verification_package="enhanced-v1")
    specification = load_registered_spec(profile)
    source = BundleTextInput(top="fifo", entry_file="rtl/fifo.sv", parameters=profile.parameter_values,
        files=(SourceText(path="rtl/child.sv", text=CHILD), SourceText(path="rtl/fifo.sv", text=TOP),
               SourceText(path="include/defs.svh", role="header", text="`define ID 1\n")),
        include_dirs=(".", "include"))
    bundle = store_bundle(store, "bundle-debug-base", source)
    return store, profile, specification, bundle, read_bundle(store, bundle)


def child_patch(bundle, *, path="rtl/child.sv", line=3, old="assign y = x;", new="assign y = ~x;"):
    ref = next(item.artifact for item in bundle.files if item.path == path)
    return BundlePatch(base_bundle_digest=bundle.digest, files=(BundleFilePatch(path=path,
        base_checksum=ref.checksum, hunks=(BundleHunk(start_line=line, old_lines=(old,), new_lines=(new,)),)),))


def test_child_patch_atomic_preserves_headers_interface_owner_and_newlines(engineering):
    store, _, spec, bundle, texts = engineering
    before = store.manifest(bundle.entry.run_id)
    result = apply_bundle_patch(
        bundle=bundle, texts=texts, patch=child_patch(bundle), spec=spec, contract=ContractSettings())
    updated = {item.path: item.text for item in result.candidate.files}
    assert updated["rtl/child.sv"] == CHILD.replace("assign y = x;", "assign y = ~x;")
    assert updated["include/defs.svh"] == texts["include/defs.svh"]
    assert module_owners(updated, result.candidate) == {"child": "rtl/child.sv", "fifo": "rtl/fifo.sv"}
    assert result.changed_lines == 1 and result.hunks == 1
    assert store.manifest(bundle.entry.run_id) == before
    assert read_bundle(store, bundle) == texts
    copied = store_bundle(store, "bundle-debug-next", result.candidate)
    assert copied.digest != bundle.digest
    assert copied.entry.checksum == bundle.entry.checksum


@pytest.mark.parametrize("fault", ["base", "checksum", "line", "old", "header", "interface", "overlap", "budget"])
def test_patch_rejections_never_create_partial_candidates(engineering, fault):
    store, _, spec, bundle, texts = engineering
    patch = child_patch(bundle)
    payload = patch.model_dump(mode="json")
    contract = ContractSettings()
    if fault == "base":
        payload["base_bundle_digest"] = "sha256:" + "0" * 64
    elif fault == "checksum":
        payload["files"][0]["base_checksum"] = "sha256:" + "0" * 64
    elif fault == "line":
        payload["files"][0]["hunks"][0]["start_line"] = 999
    elif fault == "old":
        payload["files"][0]["hunks"][0]["old_lines"] = ["assign y = absent;"]
    elif fault == "header":
        with pytest.raises(ValidationError):
            BundleFilePatch(path="include/defs.svh", base_checksum=bundle.entry.checksum,
                hunks=patch.files[0].hunks)
        return
    elif fault == "interface":
        payload["files"][0]["hunks"][0] = {"start_line": 1,
            "old_lines": [CHILD.splitlines()[0]], "new_lines": ["module child(input wire x, output wire z);"]}
    elif fault == "overlap":
        payload["files"][0]["hunks"].append(payload["files"][0]["hunks"][0])
    else:
        contract = ContractSettings(max_abs_changed_lines=0)
    before = store.manifest(bundle.entry.run_id)
    with pytest.raises(ChipDesignError):
        apply_bundle_patch(
            bundle=bundle, texts=texts, patch=BundlePatch.model_validate(payload),
            spec=spec, contract=contract)
    assert before == store.manifest(bundle.entry.run_id)
    assert read_bundle(store, bundle) == texts


def test_prompt_redacts_entire_hint_comment_and_keeps_original_lines(engineering):
    store, profile, spec, bundle, texts = engineering
    changed = {
        **texts,
        "rtl/child.sv": (
            "module child(input wire x, output wire y);\n/* BUG secret\nanswer */\n"
            "assign y = x;\nendmodule\n"
        ),
    }
    source = BundleTextInput(top=bundle.top, entry_file=bundle.entry_file, parameters=bundle.parameters,
        include_dirs=bundle.include_dirs,
        files=tuple(SourceText(path=item.path, role=item.role, text=changed[item.path]) for item in bundle.files))
    marked = store_bundle(store, "bundle-debug-redaction", source)
    sanitized, protected = redact_bundle_sources(changed)
    assert "secret" not in sanitized["rtl/child.sv"] and "answer" not in sanitized["rtl/child.sv"]
    assert protected["rtl/child.sv"] == frozenset({2, 3})
    rendered = build_bundle_debug_prompt_v2(profile, spec, bundle=marked, texts=changed,
        failure_report="public testcase failure", budget={"max_hunks": 32})
    assert "secret" not in rendered.text and '"line": 4' in rendered.text
    good = child_patch(marked, line=4)
    patched = apply_bundle_patch(
        bundle=marked, texts=changed, patch=good, spec=spec, contract=ContractSettings())
    assert patched.changed_lines == 1
    bad = child_patch(marked, line=2, old="/* BUG secret", new="/* other")
    with pytest.raises(DesignGenerationError) as error:
        apply_bundle_patch(bundle=marked, texts=changed, patch=bad, spec=spec, contract=ContractSettings())
    assert error.value.context["rejection"] == "REDACTED_BOUNDARY"


def test_hidden_verification_assets_never_enter_the_prompt(engineering):
    """Debug 提示词只含公开失败现场；隐藏套件路径/用例名不得出现，且属禁改目标。"""
    _, profile, spec, bundle, texts = engineering
    rendered = build_bundle_debug_prompt_v2(
        profile, spec, bundle=bundle, texts=texts,
        failure_report="公开用例失败：第 3 周期 dout 不匹配", budget={"max_hunks": 8})
    assert "公开仿真失败现场" in rendered.text
    hidden_name = Path(profile.hidden.path).name
    assert hidden_name not in rendered.text
    assert Path(profile.hidden.path).parent.name not in rendered.text
    for test_id in profile.hidden.test_ids:
        assert test_id not in rendered.text
    targets = forbidden_targets(profile)
    assert hidden_name in targets
    assert Path(profile.reference_model).name in targets


def test_debugger_structured_retries_are_bounded_and_audited(engineering):
    _, profile, spec, bundle, texts = engineering
    debugger = V2Debugger(
        ScriptedLLM(["{}", child_patch(bundle).model_dump_json()]),
        profile=profile, contract=ContractSettings())
    result = debugger.repair_bundle(spec=spec, bundle=bundle, texts=texts,
                                    failure_report="public failure", attempt=0)
    assert result.accepted and result.candidate_bundle is not None and result.candidate_text is None
    assert [item["decision"] for item in result.audit] == ["rejected", "accepted"]
    blocked = V2Debugger(ScriptedLLM(["{}"] * 3), profile=profile, contract=ContractSettings()).repair_bundle(
        spec=spec, bundle=bundle, texts=texts, failure_report="public failure", attempt=0)
    assert not blocked.accepted and len(blocked.audit) == 3


def test_archive_verifier_requires_real_inventory_and_bound_configuration(tmp_path: Path):
    store = ArtifactStore(tmp_path / "artifacts")
    xml = store.put_bytes(
        run_id="fixture-xml", name="results",
        data=b'<testsuite tests="1" failures="0"><testcase classname="suite" name="case"/></testsuite>',
        kind=ArtifactKind.RESULTS_XML, filename="results.xml")
    execution = ExecutionResult(
        command_key="make.bundle_sim", argv=("make", "-f", "simulation.mk"),
        exit_code=0, duration_s=1)
    executable = store.put_text(run_id="fixture-xml", name="execution", text=execution.model_dump_json(),
        kind=ArtifactKind.REPORT, filename="execution.json")
    config = {
        "schema_version": 2, "results_checksum": xml.checksum,
        "execution_checksum": executable.checksum, "suite": "suite"}
    config_ref = store.put_json(run_id="fixture-xml", name="configuration", payload=config)
    kwargs = dict(store=store, results_xml=xml, execution_ref=executable, expected_counts=(1, 0, 0),
        expected_tests=1, exit_code=0, timed_out=False, suite="suite", expected_ids=("case",),
        expected_configuration={"suite": "suite"}, require_bound_configuration=True)
    assert validate_archived_simulation(**kwargs, configuration_ref=config_ref)[0].tests == 1
    for changes in ({"schema_version": 1}, {"results_checksum": "sha256:" + "0" * 64}, {"suite": "other"}):
        incorrect = store.put_json(run_id="fixture-xml", name="configuration", payload={**config, **changes})
        with pytest.raises(SimulationResultError):
            validate_archived_simulation(**kwargs, configuration_ref=incorrect)
    with pytest.raises(SimulationResultError):
        validate_archived_simulation(**{**kwargs, "expected_ids": ("missing",)}, configuration_ref=config_ref)
    for text in ("{", "[]", '{"schema_version":2}'):
        malformed = store.put_text(run_id="fixture-xml", name="malformed", text=text, kind=ArtifactKind.REPORT)
        with pytest.raises(SimulationResultError):
            validate_archived_simulation(**kwargs, configuration_ref=malformed)
    malformed_execution = store.put_text(
        run_id="fixture-xml", name="malformed_execution", text='{"private":"secret"}',
        kind=ArtifactKind.REPORT)
    with pytest.raises(SimulationResultError) as rejected:
        validate_archived_simulation(**{**kwargs, "execution_ref": malformed_execution}, configuration_ref=config_ref)
    assert "secret" not in rejected.value.message


def test_regression_bundle_identity_and_incremental_plan_version(engineering):
    _, profile, _, bundle, _ = engineering
    case = RegressionCaseV2(case_id="fifo_bundle", design="fifo", rtl=bundle.entry, rtl_bundle=bundle,
        verification_package="enhanced-v1", parameters=profile.parameter_values)
    with pytest.raises(ValidationError):
        RegressionPlanV2(cases=(case,), suites=("visible",), seeds=(1,), repetitions=1)
    plan = RegressionPlanV2(schema_version=3, cases=(case,), suites=("visible", "hidden"), seeds=(1,), repetitions=1)
    assert RegressionPlanV2.model_validate_json(plan.model_dump_json()) == plan
    with pytest.raises(ValidationError):
        RegressionCaseV2(case_id="entry_only", design="fifo", rtl=bundle.entry)


def test_cli_contract_exposes_bundle_package_parameters_and_policies_without_running():
    args = build_parser().parse_args(["run", "--design", "fifo", "--requirement", "registered FIFO semantics",
        "--bundle", "input.json", "--verification-package", "enhanced-v1",
        "--parameters", '{"DATA_WIDTH":8,"DEPTH":16}',
        "--coverage", "--coverage-required", "--line-min", "75",
        "--mutation", "--mutation-required", "--mutation-minimum", "50"])
    assert args.bundle == "input.json" and args.verification_package == "enhanced-v1"
    assert args.line_min == 75 and args.mutation_minimum == 50


def test_native_tool_location_requires_exact_bundle_path_and_log(engineering, tmp_path):
    from app.tools.eda.verilator import VerilatorAdapter
    from app.workflow.v2.schemas import StageResultV2

    store, _, _, bundle, texts = engineering
    root = tmp_path / "staged" / "rtl"
    path = (root / "rtl/child.sv").resolve().as_posix()
    log = store.put_text(run_id=bundle.entry.run_id, name="lint_positions", kind=ArtifactKind.LOG,
        text=f"%Error: {path}:3:1: fixture diagnostic\n")
    kwargs = dict(root=root, bundle=bundle, texts=texts, evidence=log)
    locations = VerilatorAdapter.bundle_locations(output=store.read_text(log), **kwargs)
    assert len(locations) == 1 and locations[0].path == "rtl/child.sv" and locations[0].line == 3
    assert locations[0].artifact == bundle.files[0].artifact and locations[0].bundle_digest == bundle.digest
    stage = StageResultV2(stage="lint", status="FAILED", rtl_checksum=bundle.entry.checksum,
        bundle_digest=bundle.digest, artifacts=(log,), source_locations=locations)
    assert StageResultV2.model_validate_json(stage.model_dump_json()) == stage
    with pytest.raises(ValidationError):
        StageResultV2.model_validate({**stage.model_dump(), "bundle_digest": "sha256:" + "0" * 64})
    for output in ("%Error: child.sv:3:1: basename is not mapping", f"%Error: {path}:999:1: out of range",
                   f"%Error: {path}:3:999: invalid column", "%Error: external.sv:1:1: unrelated"):
        assert VerilatorAdapter.bundle_locations(output=output, **kwargs) == ()
    assert VerilatorAdapter.bundle_locations(output=store.read_text(log), **{**kwargs,
        "texts": {**texts, "rtl/child.sv": '`line 3 "rtl/child.sv" 0\n' + texts["rtl/child.sv"]}}) == ()


def test_multi_file_patch_failure_does_not_apply_first_valid_hunk(engineering):
    store, _, spec, bundle, texts = engineering
    first = child_patch(bundle).files[0]
    top = next(item for item in bundle.files if item.path == bundle.entry_file)
    invalid = BundleFilePatch(path=top.path, base_checksum=top.artifact.checksum,
        hunks=(BundleHunk(start_line=1, old_lines=("not the source",), new_lines=("bad",)),))
    patch = BundlePatch(base_bundle_digest=bundle.digest, files=(first, invalid))
    before = store.manifest(bundle.entry.run_id)
    with pytest.raises(ChipDesignError):
        apply_bundle_patch(bundle=bundle, texts=texts, patch=patch, spec=spec, contract=ContractSettings())
    assert store.manifest(bundle.entry.run_id) == before and read_bundle(store, bundle) == texts
