from pathlib import Path

import pytest

from app.errors import ConflictError
from app.scheduling.unified_publication import (
    HX24_TRACE_RELEASE,
    require_advanced_stage,
    simulation_design,
)
from app.scheduling.unified_publication import SIMULATION_ARTIFACT_TYPE, SIMULATION_PORT
from app.verification.registry import managed_simulation_designs, managed_visible_suite, managed_visible_test_count
from app.workflow.unified.profiles import MANAGED_WORKFLOWS, managed_workflow_keys


def test_hx24_trace_workflow_is_simulation_then_native_synthesis() -> None:
    workflow = MANAGED_WORKFLOWS[HX24_TRACE_RELEASE]
    assert workflow.stage_order() == ("lint", "simulation", "synthesis")
    synthesis = workflow.stages[-1]
    assert synthesis.inputs[0].name == SIMULATION_PORT
    assert synthesis.inputs[0].artifact_type == SIMULATION_ARTIFACT_TYPE
    assert require_advanced_stage(
        synthesis, profile=HX24_TRACE_RELEASE[0], version=HX24_TRACE_RELEASE[1], top="aqx86_soc",
    ) == "synthesis"


def test_hx24_trace_workflow_requires_advanced_image() -> None:
    assert HX24_TRACE_RELEASE in managed_workflow_keys(
        image_id="sha256:" + "1" * 64, advanced_image_id="sha256:" + "2" * 64,
    )
    assert HX24_TRACE_RELEASE not in managed_workflow_keys(image_id="sha256:" + "1" * 64)


def test_hx24_trace_simulation_uses_registered_smoke_suite() -> None:
    assert "aqx86_soc" in managed_simulation_designs()
    assert managed_visible_test_count("aqx86_soc") == 1
    makefile, suite = managed_visible_suite("aqx86_soc", root=Path(__file__).resolve().parents[2])
    assert makefile == "examples/aqx86_soc/Makefile"
    assert suite.path == "examples/aqx86_soc/verification/test_aqx86_trace.py"
    assert "trace" in suite.test_ids[0]

    simulation_makefile = (Path(__file__).resolve().parents[2] / "app/tools/eda/simulation.mk").read_text()
    assert "ifeq ($(COCOTB_TOPLEVEL),aqx86_soc)" in simulation_makefile
    assert "COMPILE_ARGS += -Wno-fatal" in simulation_makefile


def test_hx24_profile_rejects_wrong_top_or_dependency_contract() -> None:
    workflow = MANAGED_WORKFLOWS[HX24_TRACE_RELEASE]
    synthesis = workflow.stages[-1]
    with pytest.raises(ConflictError):
        require_advanced_stage(synthesis, profile=HX24_TRACE_RELEASE[0],
                               version=HX24_TRACE_RELEASE[1], top="fifo")

    with pytest.raises(ConflictError):
        simulation_design(workflow.stages[1], profile=HX24_TRACE_RELEASE[0],
                          version=HX24_TRACE_RELEASE[1], top="fifo")

    wrong = synthesis.model_copy(update={"inputs": ()})
    with pytest.raises(ConflictError):
        require_advanced_stage(wrong, profile=HX24_TRACE_RELEASE[0],
                               version=HX24_TRACE_RELEASE[1], top="aqx86_soc")
    assert simulation_design(workflow.stages[1], profile=HX24_TRACE_RELEASE[0],
                             version=HX24_TRACE_RELEASE[1], top="aqx86_soc") == "aqx86_soc"
