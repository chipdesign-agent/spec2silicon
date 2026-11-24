"""完整工程归档与原生证据契约；合成XML仅测控制流，不是EDA验收，未执行。"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.errors import ArtifactIntegrityError, ArtifactNotFoundError, InvalidRequestError, SimulationResultError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.rtl_bundle import copy_bundle, read_bundle, store_bundle, store_registered_bundle
from app.workflow.v2.dependencies import EnvironmentIdentity, ToolIdentity, capture_dependencies, verify_dependencies
from app.workflow.v2.export import export_project
from app.workflow.v2.graph import WorkflowResultV2
from app.workflow.v2.registry import get_design_profile, load_registered_spec
from app.workflow.v2.regression import observation_from_workflow
from app.workflow.v2.schemas import (
    BundleRTLInput,
    ResumeRequestV2,
    SimulationEvidenceV2,
    StageResultV2,
    WorkflowOptionsV2,
    WorkflowReportV2,
    WorkflowRequestV2,
)
from app.workflow.v2.services import WorkflowServicesV2, prepare_resume
from app.workflow.v2.simulation import validate_simulation_stage


@pytest.fixture
def lifecycle(tmp_path: Path):
    root = repository_root()
    store = ArtifactStore(tmp_path / "artifacts")
    profile = get_design_profile("fifo", root=root, verification_package="enhanced-v1")
    run_id = "bundle-lifecycle-fixture"
    bundle = store_registered_bundle(store, run_id, root=root, top=profile.top,
        entry=profile.golden_rtl, sources=profile.golden_sources, parameters=profile.parameter_values)
    spec = store.put_json(run_id=run_id, name="spec", kind=ArtifactKind.SPEC,
                          payload=load_registered_spec(profile, root=root).model_dump(mode="json"))
    options = WorkflowOptionsV2(max_debug_attempts=0, trace_format="none")
    manifest = capture_dependencies(profile=profile, specification=spec, rtl=bundle.entry,
        rtl_bundle=bundle, options=options, store=store, root=root)
    manifest_ref = store.put_json(run_id=run_id, name="dependency", payload=manifest.model_dump(mode="json"))
    request = store.put_json(run_id=run_id, name="request", payload=WorkflowRequestV2(
        design="fifo", requirement="registered FIFO semantics", verification_package="enhanced-v1",
        parameters=profile.parameter_values, rtl=BundleRTLInput(bundle=bundle), options=options,
    ).model_dump(mode="json"))
    report = WorkflowReportV2(run_id=run_id, design="fifo", status="BLOCKED", request=request,
        options=options, verification_package="enhanced-v1", parameters=profile.parameter_values,
        specification=spec, rtl=bundle.entry, rtl_bundle=bundle, dependency_manifest=manifest_ref)
    return store, root, profile, manifest, report


def archive_members(result):
    with zipfile.ZipFile(result.archive) as archive:
        assert len(archive.namelist()) == len(set(archive.namelist()))
        return {name: archive.read(name) for name in archive.namelist()}


def test_export_complete_tree_preserves_versions_and_same_byte_evidence(lifecycle, tmp_path):
    store, root, _, _, report = lifecycle
    log_a = store.put_text(
        run_id=report.run_id, name="first_log", text="fixture only",
        kind=ArtifactKind.LOG, filename="tool.log")
    log_b = store.put_text(
        run_id=report.run_id, name="second_log", text="fixture only",
        kind=ArtifactKind.LOG, filename="tool.log")
    stage = StageResultV2(stage="lint", status="FAILED", attempt=0, rtl_checksum=report.rtl.checksum,
        bundle_digest=report.rtl_bundle.digest, artifacts=(log_a, log_b))
    changed = report.model_copy(update={"stages": (stage,)})
    result = export_project(store=store, root=root, run_id=report.run_id, report=changed,
                            export_dir=tmp_path / "exports")
    members = archive_members(result)
    assert result.package == "diagnostic"
    bundle = json.loads(members["rtl/bundle_manifest.json"])
    refs = {item.path: item.artifact for item in report.rtl_bundle.files}
    for item in bundle["files"]:
        assert members["rtl/tree/" + item["path"]] == store.read_bytes(refs[item["path"]])
    mapping = json.loads(members["reports/evidence_sources.json"])
    assert len(mapping) == 2 and mapping[0]["archive_path"] != mapping[1]["archive_path"]
    assert all("verification_hidden" not in name and not name.endswith("_hidden_test.py") for name in members)
    assert json.loads(members["manifest.json"])["stage_scope"]["visible"] == "not_run"
    assert any(name.startswith("history/") and name.endswith("bundle_manifest.json") for name in members)


def test_export_does_not_replace_historical_test_bytes(lifecycle, tmp_path, monkeypatch):
    store, root, profile, _, report = lifecycle
    import app.workflow.v2.export as exporting
    original = exporting.read_repository_file
    target = profile.suites("visible")[0].path

    def drifted(root, relative, **kwargs):
        data = original(root, relative, **kwargs)
        return data + b"\n# fixture drift\n" if relative == target else data

    monkeypatch.setattr(exporting, "read_repository_file", drifted)
    result = export_project(store=store, root=root, run_id=report.run_id, report=report,
                            export_dir=tmp_path / "drift")
    members = archive_members(result)
    assert "verification/" + Path(target).name not in members
    source_report = json.loads(members["reports/asset_sources.json"])
    assert not source_report["historical_assets_complete"]
    assert any(item["path"] == target and item["status"] == "checksum_drift" for item in source_report["sources"])


def suite_evidence(store, profile, manifest, suite, visibility):
    source_run = "fixture-" + suite.module
    # 合成 XML 只驱动控制流，但每条登记 suite 都必须有可计数的 testcase：
    # enhanced 可见阶段还会带 legacy 基线套件，它没有登记 test_ids，用序号补齐；
    # 否则统一门禁会按红线 1 拒收（声明 tests=N 却零 testcase）。
    ids = suite.test_ids or tuple(f"test_{index + 1}" for index in range(suite.expected_tests))
    cases = "".join(f'<testcase classname="{suite.module}" name="{name}"/>' for name in ids)
    xml = store.put_text(run_id=source_run, name="xml", kind=ArtifactKind.RESULTS_XML,
        text=f'<testsuite tests="{suite.expected_tests}" failures="0">{cases}</testsuite>', filename="results.xml")
    execution = store.put_json(run_id=source_run, name="execution", payload=ExecutionResult(
        command_key="make.bundle_sim", argv=("make", "-f", "simulation.mk"), exit_code=0,
        duration_s=1).model_dump(mode="json"))
    configuration = store.put_json(run_id=source_run, name="configuration", payload={
        "schema_version": 2, "results_checksum": xml.checksum, "execution_checksum": execution.checksum,
        "design": profile.design, "top": profile.top, "verification_package": profile.verification_package,
        "parameters": profile.parameter_values, "suite": suite.module, "visibility": visibility,
        "bundle_digest": manifest.rtl_bundle.digest, "verification_digest": manifest.verification_digest,
        "seed": manifest.configuration.seed, "coverage": False, "trace": manifest.configuration.trace_format,
        "timeout_s": manifest.configuration.timeout_s, "assertions": False, "assertions_checksum": None})
    return SimulationEvidenceV2(results_xml=xml, execution=execution, tests=suite.expected_tests,
        expected_tests=suite.expected_tests, failures=0, skipped=0, exit_code=0, timed_out=False,
        suite=suite.module, test_ids=suite.test_ids, expected_test_ids=suite.test_ids,
        bundle_digest=manifest.rtl_bundle.digest, verification_digest=manifest.verification_digest,
        run_configuration=configuration)


def test_all_suites_require_native_identity_and_unknown_environment_cannot_be_reused(lifecycle):
    store, _, profile, manifest, report = lifecycle
    suites = profile.suites("visible")
    evidence = [suite_evidence(store, profile, manifest, suite, "visible") for suite in suites]
    primary = evidence[0].model_copy(update={"additional_suites": tuple(evidence[1:])})
    stage = StageResultV2(stage="visible", status="PASSED", attempt=0,
        rtl_checksum=report.rtl.checksum, bundle_digest=report.rtl_bundle.digest, simulation=primary)
    kwargs = dict(store=store, profile=profile, manifest=manifest, visibility="visible")
    validate_simulation_stage(**kwargs, result=stage)
    with pytest.raises(SimulationResultError):
        validate_simulation_stage(**kwargs, result=stage, reuse=True)
    for update in ({"bundle_digest": "sha256:" + "0" * 64},
                   {"simulation": primary.model_copy(update={"additional_suites": ()})}):
        with pytest.raises(SimulationResultError):
            validate_simulation_stage(**kwargs, result=stage.model_copy(update=update))


def test_header_and_order_changes_invalidate_complete_candidate_not_verification(lifecycle):
    store, root, profile, manifest, report = lifecycle
    text = store.read_text(report.rtl)
    first = BundleTextInput(top="fifo", entry_file="fifo.sv", parameters=profile.parameter_values,
        files=(SourceText(path="fifo.sv", text=text), SourceText(path="defs.svh", role="header", text="`define X 1\n")))
    second = first.model_copy(update={"files": (
        first.files[0], SourceText(path="defs.svh", role="header", text="`define X 2\n"))})
    reordered = first.model_copy(update={"files": tuple(reversed(first.files))})
    bundles = [store_bundle(store, "fixture-header-" + str(index), source)
               for index, source in enumerate((first, second, reordered))]
    captures = [capture_dependencies(profile=profile, specification=report.specification, rtl=bundle.entry,
        rtl_bundle=bundle, options=report.options, store=store, root=root) for bundle in bundles]
    assert bundles[0].entry.checksum == bundles[1].entry.checksum
    assert bundles[0].digest != bundles[1].digest
    assert captures[0].verification_digest == captures[1].verification_digest == manifest.verification_digest
    assert captures[0].candidate_digest != captures[1].candidate_digest
    assert bundles[0].entry.checksum == bundles[2].entry.checksum
    assert bundles[0].digest != bundles[2].digest
    assert captures[0].verification_digest == captures[2].verification_digest
    assert captures[0].candidate_digest != captures[2].candidate_digest


def test_export_accepts_maximal_logical_path_with_controlled_prefix(lifecycle, tmp_path):
    store, root, profile, _, report = lifecycle
    path = "/".join(("a" * 100, "b" * 100, "c" * 35 + ".sv"))
    assert len(path) == 240
    source = BundleTextInput(top="fifo", entry_file=path, parameters=profile.parameter_values,
                            files=(SourceText(path=path, text=store.read_text(report.rtl)),))
    bundle = store_bundle(store, report.run_id, source)
    manifest = capture_dependencies(profile=profile, specification=report.specification, rtl=bundle.entry,
        rtl_bundle=bundle, options=report.options, store=store, root=root)
    ref = store.put_json(run_id=report.run_id, name="long_dependency", payload=manifest.model_dump(mode="json"))
    updated = report.model_copy(update={"rtl": bundle.entry, "rtl_bundle": bundle, "dependency_manifest": ref})
    result = export_project(store=store, root=root, run_id=report.run_id, report=updated,
                            export_dir=tmp_path / "long_path")
    assert archive_members(result)["rtl/tree/" + path] == store.read_bytes(bundle.entry)


def complete_environment(store, run_id):
    # 仅登记明确标为fixture的合成环境，不探测或声称真实工具已安装。
    identity = EnvironmentIdentity(isolation="none", platform="contract-fixture",
        tools=tuple(ToolIdentity(name=name, version_output="fixture-only") for name in
                    ("verilator", "cocotb", "make", "cxx", "python_host", "python_eda", "pydantic")),
        python_packages_checksum="sha256:" + "0" * 64)
    ref = store.put_json(run_id=run_id, name="fixture_environment", kind=ArtifactKind.ENVIRONMENT,
        payload={"schema_version": 2, "identity": identity.comparison_payload()})
    return identity.model_copy(update={"evidence": ref})


def executed_report(lifecycle, *, environment=None, native_environment=True):
    store, root, profile, _, report = lifecycle
    manifest = capture_dependencies(profile=profile, specification=report.specification, rtl=report.rtl,
        rtl_bundle=report.rtl_bundle, options=report.options, store=store, root=root,
        environment=environment or EnvironmentIdentity())
    ref = store.put_json(run_id=report.run_id, name="execution_dependency", payload=manifest.model_dump(mode="json"))
    log = store.put_text(run_id=report.run_id, name="lint_log", text="fixture-only", kind=ArtifactKind.LOG)
    stages = [StageResultV2(stage="spec", status="PASSED", artifacts=(report.specification,)),
              StageResultV2(stage="design", status="PASSED", rtl_checksum=report.rtl.checksum,
                  bundle_digest=report.rtl_bundle.digest, artifacts=(report.rtl,)),
              StageResultV2(stage="lint", status="PASSED", rtl_checksum=report.rtl.checksum,
                  bundle_digest=report.rtl_bundle.digest, artifacts=(log,))]
    for visibility in ("visible", "hidden"):
        entries = []
        for suite in profile.suites(visibility):
            evidence = suite_evidence(store, profile, manifest, suite, visibility)
            if environment is not None and native_environment:
                configuration = json.loads(store.read_bytes(evidence.run_configuration))
                configuration["actual_build_environment"] = {
                    "isolation": environment.isolation,
                    "tools": {tool.name: tool.version_output for tool in environment.tools},
                }
                config_ref = store.put_json(run_id=evidence.run_configuration.run_id, name="native_configuration",
                    payload=configuration)
                evidence = evidence.model_copy(update={"run_configuration": config_ref})
            entries.append(evidence)
        stages.append(StageResultV2(stage=visibility, status="PASSED", rtl_checksum=report.rtl.checksum,
            bundle_digest=report.rtl_bundle.digest,
            simulation=entries[0].model_copy(update={"additional_suites": tuple(entries[1:])})))
    updated = WorkflowReportV2.model_validate({**report.model_dump(mode="python"),
        "status": "PASSED", "dependency_manifest": ref, "stages": tuple(stages)})
    return manifest, updated


def resume_services(lifecycle, tmp_path, report, *, stage="design", candidate=None, options=None, environment=None):
    store, root, profile, _, _ = lifecycle
    store.put_json(run_id=report.run_id, name="fifo_v2_report", payload=report.model_dump(mode="json"))
    request = WorkflowRequestV2(design="fifo", requirement="registered FIFO semantics",
        verification_package="enhanced-v1", parameters=profile.parameter_values,
        spec_source="artifact", spec_artifact=report.specification,
        rtl=BundleRTLInput(bundle=candidate or report.rtl_bundle), options=options or report.options,
        resume=ResumeRequestV2(base_run_id=report.run_id, stage=stage,
            eda_stages=("coverage",) if stage == "eda" else None))
    blocked_tool = Mock(side_effect=AssertionError("契约测试不得执行工具"))
    return WorkflowServicesV2(run_id="resume-contract", root=root, store=store, example_dir=root / "examples/fifo",
        candidates_dir=tmp_path / "candidates", profile=profile, request=request, options=request.options,
        environment=environment or EnvironmentIdentity(), llm=None, llm_label="fixture-only",
        linter=blocked_tool, simulation=blocked_tool, designer=blocked_tool, debugger=blocked_tool)


@pytest.mark.parametrize("missing", ["parameters", "rtl_bundle"])
def test_resume_missing_enhanced_identity_is_readable_but_not_reusable(lifecycle, tmp_path, missing):
    store, _, _, _, original = lifecycle
    report = original.model_copy(update={missing: None})
    assert WorkflowReportV2.model_validate_json(report.model_dump_json()).run_id == original.run_id
    services = resume_services(lifecycle, tmp_path, report, candidate=original.rtl_bundle)
    before = store.manifest(services.run_id)
    with pytest.raises(InvalidRequestError):
        prepare_resume(services)
    assert store.manifest(services.run_id) == before


@pytest.mark.parametrize("stage", ["verify", "eda"])
def test_header_change_requires_design_even_when_entry_and_base_simulation_match(lifecycle, tmp_path, stage):
    store, _, profile, _, _ = lifecycle
    environment = complete_environment(store, "environment-fixture")
    _, report = executed_report(lifecycle, environment=environment)
    source = BundleTextInput(top="fifo", entry_file="fifo.sv", parameters=profile.parameter_values,
        files=(SourceText(path="fifo.sv", text=store.read_text(report.rtl)),
               SourceText(path="defs.svh", role="header", text="`define X 1\n")))
    candidate = store_bundle(store, "header-edit-fixture", source)
    assert candidate.entry.checksum == report.rtl.checksum and candidate.digest != report.rtl_bundle.digest
    services = resume_services(lifecycle, tmp_path, report, stage=stage, candidate=candidate,
        options=report.options.model_copy(update={"coverage": True}), environment=environment)
    with pytest.raises(InvalidRequestError):
        prepare_resume(services)
    assert store.manifest(services.run_id) == []


def test_eda_only_reuses_original_native_sources_and_rejects_changed_conditions(lifecycle, tmp_path):
    store, _, _, _, _ = lifecycle
    environment = complete_environment(store, "environment-fixture")
    _, report = executed_report(lifecycle, environment=environment)
    options = report.options.model_copy(update={"coverage": True})
    services = resume_services(lifecycle, tmp_path, report, stage="eda", options=options, environment=environment)
    plan = prepare_resume(services)
    assert plan.stage == "eda" and plan.eda_stages == ("coverage",)
    assert plan.rtl_bundle.digest == report.rtl_bundle.digest
    assert all(item.artifact.run_id == services.run_id for item in plan.rtl_bundle.files)
    assert plan.base_report.run_id == report.run_id
    assert store.read_bytes(plan.specification) == store.read_bytes(report.specification)
    assert plan.environment == environment
    assert not any(ref.name.endswith("_visible_stage") or ref.name.endswith("_hidden_stage")
                   for ref in store.manifest(services.run_id))
    for delta in ({"seed": options.seed + 1}, {"timeout_s": options.timeout_s + 1},
                  {"trace_format": "vcd"}, {"assertions": True}):
        changed = resume_services(lifecycle, tmp_path, report, stage="eda",
            options=options.model_copy(update=delta), environment=environment)
        before = store.manifest(changed.run_id)
        with pytest.raises(InvalidRequestError):
            prepare_resume(changed)
        assert store.manifest(changed.run_id) == before


def test_regression_observation_keeps_unknown_native_environment_and_final_stage(lifecycle):
    store, root, _, _, _ = lifecycle
    environment = complete_environment(store, "environment-fixture")
    for native_environment in (False, True):
        _, report = executed_report(lifecycle, environment=environment, native_environment=native_environment)
        ref = store.put_json(run_id=report.run_id, name="fifo_v2_report", payload=report.model_dump(mode="json"))
        result = WorkflowResultV2(run_id=report.run_id, status=report.status, report=report, report_ref=ref, state={})
        observation = observation_from_workflow(store, result, suite="visible", root=root)
        assert observation.status == "PASSED"
        assert observation.bundle_digest == report.rtl_bundle.digest
        assert observation.environment_complete is native_environment
    failed = StageResultV2(stage="visible", attempt=1, status="FAILED", rtl_checksum=report.rtl.checksum,
                          bundle_digest=report.rtl_bundle.digest, reason_code="MISSING_NATIVE_REPORT")
    changed = WorkflowReportV2.model_validate({**report.model_dump(mode="python"),
        "stages": (*report.stages, failed), "status": "FAILED",
        "options": report.options.model_copy(update={"max_debug_attempts": 1})})
    ref = store.put_json(run_id=report.run_id, name="fifo_v2_report", payload=changed.model_dump(mode="json"))
    result = WorkflowResultV2(run_id=report.run_id, status=changed.status, report=changed, report_ref=ref, state={})
    observation = observation_from_workflow(store, result, suite="visible", root=root)
    assert observation.reason_code == "NATIVE_EVIDENCE_UNVERIFIABLE"


def test_dependency_missing_parameters_cannot_gain_default_enhanced_identity(lifecycle):
    store, root, _, manifest, _ = lifecycle
    with pytest.raises(ArtifactIntegrityError):
        verify_dependencies(manifest.model_copy(update={"parameters": None}), store=store, root=root)


def test_http_resume_does_not_silently_ignore_changed_package(lifecycle):
    from app.api.v2.runner import _resume_request
    from app.api.v2.schemas import V2ResumeInput, V2RunRequest

    store, root, _, _, report = lifecycle
    store.put_json(run_id=report.run_id, name="fifo_v2_report", payload=report.model_dump(mode="json"))
    payload = V2RunRequest(design="fifo", requirement="registered FIFO semantics", verification_package="legacy",
        resume=V2ResumeInput(base_run_id=report.run_id, stage="design"))
    with pytest.raises(InvalidRequestError):
        _resume_request(store, root=root, profile=get_design_profile("fifo", root=root),
            payload=payload, run_id="changed-package-fixture")
    assert store.manifest("changed-package-fixture") == []


def test_http_display_environment_requires_original_native_sources_without_history_writes(lifecycle):
    from app.api.v2.service import _public_report

    store, root, _, _, _ = lifecycle
    environment = complete_environment(store, "environment-fixture")
    for native in (False, True):
        manifest, report = executed_report(lifecycle, environment=environment, native_environment=native)
        body = report.model_dump(mode="json")
        before = json.dumps(body, sort_keys=True)
        refs = store.manifest(report.run_id)
        view = _public_report(body, store, root=root)
        assert view["verification_identity"]["environment_complete"] is native
        assert view["verification_identity"]["verification_digest"] == manifest.verification_digest
        assert json.dumps(body, sort_keys=True) == before and store.manifest(report.run_id) == refs


class MemoryObjects:
    """MinIO协议内存替身；不会连接、探测或删除任何真实对象。"""

    name = "contract-minio"

    def __init__(self):
        self.objects: dict[str, bytes] = {}

    def put(self, key, data, *, media_type):
        self.objects[key] = data

    def get(self, key):
        if key not in self.objects:
            raise ArtifactNotFoundError("fixture对象不存在", key=key)
        return self.objects[key]

    def exists(self, key):
        return key in self.objects

    def list_prefix(self, prefix):
        return [(key, len(data)) for key, data in self.objects.items() if key.startswith(prefix)]


class MemoryIndex:
    """MySQL引用索引内存替身；仅测试run/name/version/checksum契约。"""

    name = "contract-mysql"

    def __init__(self):
        self.rows: dict[tuple[str, str, int], ArtifactRef] = {}

    def record(self, ref):
        key = (ref.run_id, ref.name, ref.version)
        if key in self.rows and self.rows[key].checksum != ref.checksum:
            raise ArtifactIntegrityError("fixture索引版本冲突")
        self.rows.setdefault(key, ref)

    def get(self, run_id, name, version):
        return self.rows.get((run_id, name, version))

    def versions(self, run_id, name):
        return sorted((ref for (rid, key, _), ref in self.rows.items() if rid == run_id and key == name),
                      key=lambda ref: ref.version)

    def latest(self, run_id, name):
        versions = self.versions(run_id, name)
        return versions[-1] if versions else None

    def list_run(self, run_id):
        return sorted((ref for (rid, _, _), ref in self.rows.items() if rid == run_id),
                      key=lambda ref: (ref.name, ref.version))

    def count(self):
        return len(self.rows)


def test_remote_protocol_bundle_roundtrip_fresh_cache_history_and_corruption(lifecycle, tmp_path):
    local, root, profile, _, report = lifecycle
    backend, index = MemoryObjects(), MemoryIndex()
    store = ArtifactStore(tmp_path / "remote_cache", backend=backend, index=index)
    source = BundleTextInput(top="fifo", entry_file="rtl/fifo.sv", include_dirs=(".", "include"),
        parameters=profile.parameter_values, files=(SourceText(path="pkg.sv", text="package pkg; endpackage\n"),
        SourceText(path="rtl/fifo.sv", text=local.read_text(report.rtl)),
        SourceText(path="include/defs.svh", role="header", text="`define X 1\n")))
    first = store_bundle(store, "remote-bundle-contract", source)
    original_objects = dict(backend.objects)
    for item in first.files:
        ref = index.get(item.artifact.run_id, item.artifact.name, item.artifact.version)
        assert ref == item.artifact
        assert backend.objects[ref.relative_path] == store.read_bytes(ref)
        meta_key = f"{ref.run_id}/{ref.name}/v{ref.version:04d}/meta.json"
        assert ArtifactRef.from_manifest(json.loads(backend.objects[meta_key])) == ref
    # 换用全新缓存目录，无需删除原缓存、历史或索引。
    fresh = ArtifactStore(tmp_path / "fresh_cache", backend=backend, index=index)
    assert read_bundle(fresh, first) == {item.path: item.text for item in source.files}
    copied = copy_bundle(fresh, "remote-bundle-copy", first)
    assert copied.digest == first.digest and copied.entry.run_id == "remote-bundle-copy"
    assert all(backend.objects[key] == data for key, data in original_objects.items())
    spec = fresh.put_json(run_id=copied.entry.run_id, name="spec", kind=ArtifactKind.SPEC,
        payload=load_registered_spec(profile, root=root).model_dump(mode="json"))
    manifest = capture_dependencies(profile=profile, specification=spec, rtl=copied.entry, rtl_bundle=copied,
        options=report.options, store=fresh, root=root)
    verify_dependencies(manifest, store=fresh, root=root)
    broken = next(item.artifact for item in first.files if item.role == "header")
    backend.objects[broken.relative_path] += b"fixture corruption"
    cold = ArtifactStore(tmp_path / "cold_cache", backend=backend, index=index)
    with pytest.raises(ArtifactIntegrityError):
        read_bundle(cold, first)
