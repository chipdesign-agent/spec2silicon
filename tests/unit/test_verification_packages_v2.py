"""版本化 Profile 与结构化规格测试定义；本轮不执行。"""
from __future__ import annotations

from itertools import product
from pathlib import Path

import pytest

from app.errors import InvalidRequestError, SpecValidationError
from app.models.specification import DesignSpec
from app.models.workflow_contracts import stable_digest
from app.runtime.workspace import repository_root
from app.verification.packages.catalog import DEFAULT_PARAMETERS, PARAMETER_VALUES, select_parameters
from app.verification.registry import get_design_profile, load_registered_spec, validate_specification

ROOT = repository_root()


@pytest.mark.parametrize("design", DEFAULT_PARAMETERS)
def test_legacy_profile_identity_and_suites_remain_compatible(design: str) -> None:
    profile = get_design_profile(design, root=ROOT)
    # legacy 摘要必须与未引入验证包字段前的 payload 一致；排除项即 HEAD 版
    # DesignProfile 之后新增的全部字段。
    old_payload = profile.model_dump(mode="json", exclude={
        "verification_package", "additional_suites", "scene_manifest", "golden_sources",
        "mutation_plan", "formal_manifest",
    })
    for name in ("visible", "hidden"):
        old_payload[name].pop("test_ids")
    for task in old_payload["formal_tasks"]:
        task.pop("manifest")
    assert profile.digest() == stable_digest(old_payload)
    assert profile.verification_package == "legacy"
    assert profile.parameter_values == DEFAULT_PARAMETERS[design]
    assert profile.suites("visible") == (profile.visible,)
    assert profile.suites("hidden") == (profile.hidden,)


@pytest.mark.parametrize("design", DEFAULT_PARAMETERS)
def test_registered_enhanced_parameter_cartesian_product(design: str) -> None:
    keys = list(PARAMETER_VALUES[design])
    for combination in product(*(PARAMETER_VALUES[design][key] for key in keys)):
        parameters = dict(zip(keys, combination, strict=False))
        assert select_parameters(design, "enhanced-v1", parameters) == parameters


@pytest.mark.parametrize("design,package,parameters", [
    ("fifo", "enhanced-v1", {"DATA_WIDTH": 16, "DEPTH": 16}),
    ("fifo", "legacy", {"DATA_WIDTH": 8, "DEPTH": 32}),
    ("async_fifo", "enhanced-v1", {"DATA_WIDTH": 8, "DEPTH": 8}),
    ("uart", "enhanced-v1", {"BIT_CYCLES": 15}),
    ("uart", "enhanced-v1", {"BIT_CYCLES": True}),
    ("uart", "enhanced-v1", {"BIT_CYCLES": "16"}),
    ("apb", "enhanced-v1", {"clk_div": 4}),
    ("fifo", "unknown", None),
])
def test_unregistered_parameters_never_fall_back(design: str, package: str, parameters: dict | None) -> None:
    with pytest.raises(InvalidRequestError):
        select_parameters(design, package, parameters)


def test_editable_descriptions_do_not_open_functional_contract() -> None:
    profile = get_design_profile("fifo", root=ROOT)
    spec = load_registered_spec(profile, root=ROOT)
    payload = spec.model_dump(mode="json")
    payload["title"] = "用户标题"
    payload["ports"][0]["description"] = "用户说明"
    assert validate_specification(profile, DesignSpec.model_validate(payload), root=ROOT).title == "用户标题"
    payload["functional_requirements"][0]["statement"] += "新增 FWFT 模式"
    with pytest.raises(SpecValidationError):
        validate_specification(profile, DesignSpec.model_validate(payload), root=ROOT)


@pytest.mark.parametrize("field,value", [
    ("version", 2), ("parameters", {"DATA_WIDTH": 8, "DEPTH": 32}),
    ("reset_strategy", "异步低有效复位"), ("clocking", "negedge clk"),
])
def test_structured_input_cannot_change_registered_semantics(field: str, value: object) -> None:
    profile = get_design_profile("fifo", root=ROOT)
    payload = load_registered_spec(profile, root=ROOT).model_dump(mode="json")
    payload[field] = value
    with pytest.raises(SpecValidationError):
        validate_specification(profile, DesignSpec.model_validate(payload), root=ROOT)


def test_enhanced_profiles_parameter_suite_and_spec_isolation(tmp_path: Path) -> None:
    for design in ("async_fifo", "uart"):
        spec = load_registered_spec(get_design_profile(design, root=ROOT), root=ROOT)
        base = tmp_path / "examples" / design
        base.mkdir(parents=True)
        (base / "spec.yaml").write_text(spec.model_dump_json(), encoding="utf-8")
        package = base / "verification_packages" / "enhanced_v1"
        package.mkdir(parents=True)
        payload = spec.model_dump(mode="json")
        payload["version"] = 2
        (package / "spec.yaml").write_text(DesignSpec.model_validate(payload).model_dump_json(), encoding="utf-8")
        default = get_design_profile(design, root=tmp_path, verification_package="enhanced-v1")
        parameters = {"DATA_WIDTH": 16, "DEPTH": 4} if design == "async_fifo" else {"BIT_CYCLES": 16}
        configured = get_design_profile(
            design, root=tmp_path, verification_package="enhanced-v1", parameters=parameters)
        assert len(default.suites("visible")) == len(default.suites("hidden")) == 2
        assert len(configured.suites("visible")) == len(configured.suites("hidden")) == 1
        assert configured.digest() != default.digest()
        instantiated = load_registered_spec(configured, root=tmp_path)
        assert instantiated.version == 2 and instantiated.parameters == parameters
        if design == "async_fifo":
            assert all(port.width == 16 for port in instantiated.ports if port.name in {"din", "dout"})
        else:
            assert configured.formal_tasks[1].depth == 200
            assert default.formal_tasks[1].depth == 10424
