"""增强矩阵/collector/原生库存的契约测试定义；不构成真实 EDA 证据，本轮不执行。"""
from __future__ import annotations

import ast
import json
from itertools import product
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import SimulationResultError
from app.models.workflow_contracts import content_digest
from app.runtime.workspace import repository_root
from app.tools.eda.functional_coverage import FunctionalAssessment, parse_functional_coverage
from app.tools.eda.results_xml import parse_results_xml, validate_test_inventory
from app.verification.packages.catalog import DEFAULT_PARAMETERS, PARAMETER_VALUES, PRIVATE_SCENES, PUBLIC_SCENES
from app.verification.packages.collector import FunctionalCollector
from app.verification.packages.scenes import SceneManifest, load_scene_manifest
from app.verification.registry import get_design_profile, load_registered_spec

ROOT = repository_root()


def manifest_for(design: str = "fifo") -> tuple[SceneManifest, str]:
    path = ROOT / "examples" / design / "verification_packages/enhanced_v1/scenes.json"
    return load_scene_manifest(path), content_digest(path.read_bytes())


@pytest.mark.parametrize("design", DEFAULT_PARAMETERS)
def test_six_public_scenes_and_parameter_specific_suite_identity(design: str) -> None:
    manifest, _ = manifest_for(design)
    profile = get_design_profile(design, root=ROOT, verification_package="enhanced-v1")
    spec = load_registered_spec(profile, root=ROOT)
    requirements = {item.id for item in (*spec.functional_requirements, *spec.corner_cases)}
    assert tuple(scene.id for scene in manifest.scenes) == PUBLIC_SCENES
    assert manifest.private_ids == PRIVATE_SCENES
    assert len(manifest.mandatory_bins) == len(set(manifest.mandatory_bins)) > 0
    assert profile.visible.test_ids == tuple(scene.test for scene in manifest.scenes)
    assert profile.hidden.test_ids == PRIVATE_SCENES
    assert all(set(scene.requirements) <= requirements for scene in manifest.scenes)
    # 公开资产允许静态 AST 库存核对；不读取、解析或导入隐藏源码。
    tree = ast.parse((ROOT / profile.visible.path).read_text(encoding="utf-8"))
    ids = tuple(node.name for node in tree.body if isinstance(node, ast.AsyncFunctionDef))
    assert ids == profile.visible.test_ids
    keys = tuple(PARAMETER_VALUES[design])
    for values in product(*(PARAMETER_VALUES[design][key] for key in keys)):
        parameters = dict(zip(keys, values, strict=False))
        configured = get_design_profile(design, root=ROOT, verification_package="enhanced-v1", parameters=parameters)
        manifest.check_parameters(parameters)
        for visibility in ("visible", "hidden"):
            expected = 2 if parameters == DEFAULT_PARAMETERS[design] else 1
            assert len(configured.suites(visibility)) == expected


def collector_at(tmp_path: Path) -> FunctionalCollector:
    manifest, checksum = manifest_for()
    return FunctionalCollector(manifest=manifest, manifest_checksum=checksum,
        configuration={"schema_version": 1, "design": "fifo", "verification_package": "enhanced-v1",
                       "parameters": DEFAULT_PARAMETERS["fifo"], "suite": manifest.suite,
                       "visibility": "visible", "seed": 7, "bundle_digest": "sha256:" + "a" * 64,
                       "verification_digest": "sha256:" + "b" * 64},
        output=tmp_path / "functional_coverage.json")


def record_scene(collector: FunctionalCollector, scene_id: str, *, complete: bool = True) -> None:
    collector.begin(scene_id)
    scene = collector.manifest.scene(scene_id)
    collector.observe(axes={key: values[0] for key, values in scene.bin_axes.items()},
                      cycle=3, observed={"dout": 17, "full": 0, "empty": 0})
    if complete:
        collector.end()


def assessment_at(path: Path | None, **changes: object) -> FunctionalAssessment:
    manifest, checksum = manifest_for()
    values = {"manifest": manifest, "manifest_checksum": checksum,
              "bundle_digest": "sha256:" + "a" * 64, "verification_digest": "sha256:" + "b" * 64,
              "parameters": DEFAULT_PARAMETERS["fifo"], "seed": 7}
    values.update(changes)
    return parse_functional_coverage(path, **values)


def test_failed_case_does_not_block_later_scenes_or_shrink_denominator(tmp_path: Path) -> None:
    collector = collector_at(tmp_path)
    for scene in collector.manifest.scenes:
        record_scene(collector, scene.id, complete=scene.id != "data")
    raw = json.loads(collector.output.read_bytes())
    assert not raw["complete"] and not raw["cases"]["data"]["completed"]
    assert len(raw["cases"]) == 6 and len(raw["bins"]) == len(collector.manifest.mandatory_bins)
    assessment = assessment_at(collector.output)
    assert assessment.status == "unknown" and assessment.hit is None and assessment.percentage is None
    with pytest.raises(ValueError):
        collector.begin("data")


def test_full_cases_with_partial_bins_are_evaluated_not_assumed_full(tmp_path: Path) -> None:
    collector = collector_at(tmp_path)
    for scene in collector.manifest.scenes:
        record_scene(collector, scene.id)
    assessment = assessment_at(collector.output)
    assert assessment.status == "evaluated" and assessment.hit == 6
    assert assessment.mandatory_total == len(collector.manifest.mandatory_bins)
    assert len(assessment.missing_bins) == assessment.mandatory_total - 6
    assert assessment.percentage is not None and assessment.percentage < 100
    assert FunctionalAssessment.model_validate_json(assessment.model_dump_json()) == assessment


@pytest.mark.parametrize("field,value", [
    ("bundle_digest", "sha256:" + "c" * 64), ("verification_digest", "sha256:" + "c" * 64), ("seed", 99),
    ("scene_manifest_checksum", "sha256:" + "c" * 64), ("suite", "fifo_test"),
    ("parameters", {"DATA_WIDTH": 8, "DEPTH": 32}), ("complete", False),
])
def test_wrong_identity_or_incomplete_report_is_unknown(tmp_path: Path, field: str, value: object) -> None:
    collector = collector_at(tmp_path)
    for scene in collector.manifest.scenes:
        record_scene(collector, scene.id)
    raw = json.loads(collector.output.read_bytes())
    raw[field] = value
    collector.output.write_text(json.dumps(raw), encoding="utf-8")
    assessment = assessment_at(collector.output)
    assert assessment.status == "unknown" and assessment.percentage is None


@pytest.mark.parametrize("corruption", ["missing_bin", "extra_bin", "inflated_hit", "no_events", "wrong_case"])
def test_bins_and_actual_events_must_remain_coherent(tmp_path: Path, corruption: str) -> None:
    collector = collector_at(tmp_path)
    for scene in collector.manifest.scenes:
        record_scene(collector, scene.id)
    raw = json.loads(collector.output.read_bytes())
    identifier = next(iter(raw["bins"]))
    if corruption == "missing_bin":
        raw["bins"].pop(identifier)
    elif corruption == "extra_bin":
        raw["bins"]["invented/bin=value"] = 0
    elif corruption == "inflated_hit":
        raw["bins"][identifier] += 1
    elif corruption == "no_events":
        raw["events"] = []
    else:
        raw["cases"]["data"]["test"] = "test_invented"
    collector.output.write_text(json.dumps(raw), encoding="utf-8")
    assert assessment_at(collector.output).status == "unknown"


def test_missing_report_and_unknown_quality_never_become_one_hundred_percent(tmp_path: Path) -> None:
    assert assessment_at(None).percentage is None
    assert assessment_at(tmp_path / "absent.json").hit is None
    with pytest.raises(ValidationError):
        FunctionalAssessment(status="evaluated", reason="invalid", mandatory_total=0, hit=0)
    with pytest.raises(ValidationError):
        FunctionalAssessment(reason="unknown", mandatory_total=4, hit=4)


@pytest.mark.parametrize("cases", [
    '<testcase classname="fifo_enhanced_test" name="test_data"/>',
    '<testcase classname="fifo_enhanced_test" name="test_data"/>'
    '<testcase classname="fifo_enhanced_test" name="test_data"/>',
    '<testcase classname="different" name="test_data"/><testcase classname="fifo_enhanced_test" name="test_reset"/>',
    '<testcase classname="fifo_enhanced_test" name="test_data"/>'
    '<testcase classname="fifo_enhanced_test" name="invented"/>',
])
def test_xml_inventory_does_not_accept_counts_only(tmp_path: Path, cases: str) -> None:
    path = tmp_path / "results.xml"
    path.write_text(f"<testsuite>{cases}</testsuite>", encoding="utf-8")
    with pytest.raises(SimulationResultError):
        validate_test_inventory(path, suite="fifo_enhanced_test", expected_ids=("test_data", "test_reset"))


def test_xml_inventory_preserves_failure_and_skip_semantics(tmp_path: Path) -> None:
    path = tmp_path / "results.xml"
    path.write_text('<testsuite tests="2" failures="1" skipped="1">'
        '<testcase classname="fifo_enhanced_test" name="test_data"><failure message="real failure"/></testcase>'
        '<testcase classname="fifo_enhanced_test" name="test_reset"><skipped/></testcase>'
        '</testsuite>', encoding="utf-8")
    assert validate_test_inventory(
        path, suite="fifo_enhanced_test", expected_ids=("test_data", "test_reset")
    ) == ("test_data", "test_reset")
    counts = parse_results_xml(path)
    assert counts.failures == counts.skipped == 1
