"""增强 Formal 契约定义；只用原生格式 fixture，不启动工具，也不构成证明证据。"""
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.api.v3.compat_v2_schemas import DesignViewV2
from app.errors import ConfigurationError, FormalReportError, InvalidRequestError
from app.models.enums import ArtifactKind, ToolStatus
from app.models.formal import FormalReport
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.sby import TASKS, cross_check_registered_locations, registered_cover_hits
from app.verification.packages.catalog import DEFAULT_PARAMETERS
from app.verification.packages.formal import property_source, registered_formal_tasks, render_registered_task
from app.verification.registry import get_design_profile

ROOT = repository_root()
DIGEST = "sha256:" + "a" * 64


def test_legacy_tasks_remain_exactly_registered():
    assert TASKS == {
        "fifo_bmc": ("bmc", 24), "fifo_prove": ("prove", 32), "fifo_cover": ("cover", 48),
        "async_fifo_bmc": ("bmc", 64), "apb_bmc": ("bmc", 32), "uart_bmc": ("bmc", 64),
        "spi_bmc": ("bmc", 64), "axi_lite_bmc": ("bmc", 32),
    }


@pytest.mark.parametrize("design", tuple(DEFAULT_PARAMETERS))
def test_registered_properties_and_mode_specific_source(design):
    tasks = registered_formal_tasks(design, DEFAULT_PARAMETERS[design])
    assert tuple(task.purpose for task in tasks) == (
        "prove_safety", "bmc_integrity_progress", "cover_reachability",
    )
    assert tuple(task.mode for task in tasks) == ("prove", "bmc", "cover")
    assert tasks[0].depth == 64
    for task in tasks:
        raw = (ROOT / task.source).read_text("utf-8")
        derived = property_source(raw, task)
        assert len(derived.splitlines()) == len(raw.splitlines())
        assert task.engine == "smtbmc z3"
        assert task.signoff is False and task.simulation_pass is False
        assert task.structure_dependencies == ()
        assert any(prop.kind == "cover" for prop in task.properties) == (task.mode == "cover")
    profile = get_design_profile(design, root=ROOT, verification_package="enhanced-v1")
    view = DesignViewV2.from_profile(profile)
    # 阶段 5：对外只暴露 name/mode/depth，登记清单（路径、引擎、假设）留在服务端。
    assert [(item.name, item.mode, item.depth) for item in view.formal_tasks] == [
        (task.id, task.mode, task.depth) for task in tasks
    ]
    assert all(not hasattr(item, "manifest") for item in view.formal_tasks)


def test_uart_depth_and_identity_are_not_interchangeable():
    small = registered_formal_tasks("uart", {"BIT_CYCLES": 16})
    actual = registered_formal_tasks("uart", {"BIT_CYCLES": 868})
    assert tuple(task.depth for task in small) == (64, 200, 200)
    assert tuple(task.depth for task in actual) == (64, 10424, 10424)
    assert small[1].digest != actual[1].digest
    with pytest.raises(InvalidRequestError):
        registered_formal_tasks("uart", {"BIT_CYCLES": 17})


def test_progress_assumptions_do_not_leak_into_unconditional_safety():
    safety, bounded, cover = registered_formal_tasks("axi_lite", {})
    assert not any("8周期" in item for item in safety.assumptions)
    assert all(any("8周期" in item for item in task.assumptions) for task in (bounded, cover))
    safety, bounded, _ = registered_formal_tasks("spi", {})
    assert not any("clk_div<=16" in item for item in safety.assumptions)
    assert any("clk_div<=16" in item for item in bounded.assumptions)
    tasks = registered_formal_tasks("async_fifo", DEFAULT_PARAMETERS["async_fifo"])
    assert any("单域重新断言" in item for item in tasks[0].assumptions)


def test_fixed_template_rejects_mode_engine_or_free_script_changes():
    task = registered_formal_tasks("fifo", DEFAULT_PARAMETERS["fifo"])[0]
    template = (ROOT / task.template).read_text("utf-8")
    rendered = render_registered_task(template, task, sources=("rtl/ordered/pkg.sv", "rtl/top.sv"),
        files=("rtl/top.sv ../rtl/top.sv", "rtl/defs.vh ../rtl/defs.vh"), include_dirs=("rtl",))
    assert "mode prove\ndepth 64" in rendered
    assert "smtbmc z3" in rendered
    assert rendered.index("rtl/ordered/pkg.sv") < rendered.index("rtl/top.sv")
    assert "prep -top fifo_formal" in rendered and "-Irtl" in rendered
    with pytest.raises(ConfigurationError):
        render_registered_task(template.replace("smtbmc z3", "abc"), task,
            sources=("rtl/top.sv",), files=(), include_dirs=())
    raw = (ROOT / task.source).read_text("utf-8")
    with pytest.raises(ConfigurationError):
        property_source(raw + "\nextra_property: assert(1);\n", task)


def _report_fields(store, task):
    def ref(name, kind):
        return store.put_text(run_id="formal-fixture", name=name, text="fixture", kind=kind, filename=name)
    return dict(schema_version=2, task_manifest=task, tasks=(task.id,), mode=task.mode,
        depth=task.depth, parameters=task.parameters, verification_package="enhanced-v1",
        bundle_digest=DIGEST, verification_digest=DIGEST, specification_digest=DIGEST,
        isolation="none", workspace="fixture", rtl=ref("rtl", ArtifactKind.RTL),
        manifest_artifact=ref("manifest", ArtifactKind.FORMAL),
        status_artifact=ref("status", ArtifactKind.FORMAL),
        assertion_check_artifact=ref("inventory", ArtifactKind.FORMAL),
        engine_log_artifacts=(ref("log", ArtifactKind.LOG),),
        assertion_count=sum(item.kind == "assert" for item in task.properties),
        cover_count=sum(item.kind == "cover" for item in task.properties))


def test_native_cover_hits_must_be_exact_registered_set(tmp_path):
    store = ArtifactStore(tmp_path / "artifacts")
    task = registered_formal_tasks("fifo", DEFAULT_PARAMETERS["fifo"])[2]
    fields = _report_fields(store, task)
    names = tuple(prop.name for prop in task.properties if prop.kind == "cover")
    assert FormalReport(**fields, tool_status=ToolStatus.OK, status="PASS", cover_hits=names).simulation_pass is False
    for hits in ((), ("invented_a", "invented_b"), (*names, names[0])):
        with pytest.raises(ValidationError):
            FormalReport(**fields, tool_status=ToolStatus.OK, status="PASS", cover_hits=hits)
    with pytest.raises(ValidationError):
        FormalReport(**{**fields, "depth": 24}, tool_status=ToolStatus.OK, status="PASS", cover_hits=names)
    with pytest.raises(ValidationError):
        FormalReport(**fields, tool_status=ToolStatus.NOT_INSTALLED, status="PASS")
    assert FormalReport(**fields, tool_status=ToolStatus.UNSUPPORTED).status is None


def test_native_source_locations_and_cover_reachability(tmp_path: Path):
    task = registered_formal_tasks("fifo", DEFAULT_PARAMETERS["fifo"])[2]
    counts = {"labels": [{"name": "reach_full", "kind": "cover", "line": 10}]}
    inventory = tmp_path / "inventory.il"
    inventory.write_text('attribute \\src "fifo_sva.sv:10.1-10.30"\ncell $cover \\fixture\nend\n', encoding="utf-8")
    cross_check_registered_locations(task, counts, inventory)
    # 2026-12-13 实测的 smtbmc 真实措辞（yosys-smtbmc:1950）：命中标签在层级后面。
    log = "##   0:00:00  Reached cover statement in step 12 at fifo: fifo_properties.reach_full\nStatus: passed\n"
    assert registered_cover_hits(task, counts, log) == ("reach_full",)
    # 只有原生 source 范围时也必须能对上登记属性。
    assert registered_cover_hits(
        task, counts, "Reached cover statement in step 3 at fifo: fifo_sva.sv:10.1-10.30\n"
    ) == ("reach_full",)
    assert registered_cover_hits(task, counts, "Status: PASSED\n") == ()
    assert registered_cover_hits(task, counts, "Reached cover statement in step 3 at fifo: other.sv:99.1-99.9\n") == ()
    inventory.write_text('attribute \\src "candidate.sv:10.1-10.30"\ncell $cover \\fixture\nend\n', encoding="utf-8")
    with pytest.raises(FormalReportError):
        cross_check_registered_locations(task, counts, inventory)
