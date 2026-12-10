"""依赖快照单测定义；所有环境、RTL 和验证文件均为隔离 fixture，非 EDA 证据。"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.errors import ArtifactIntegrityError, ConfigurationError
from app.models.enums import ArtifactKind
from app.models.workflow_contracts import content_digest
from app.models.workflow_report_v2 import WorkflowOptionsV2
from app.storage.artifact_store import ArtifactStore
from app.verification.registry import get_design_profile, load_registered_spec
from app.workflow.v2.dependencies import (
    EnvironmentIdentity,
    ToolIdentity,
    capture_dependencies,
    compare_dependencies,
    rebind_candidate,
    verify_dependencies,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def dependency_fixture(tmp_path):
    root = tmp_path / "repository"
    actual = get_design_profile("fifo", root=ROOT)
    files = {
        actual.spec_path: (ROOT / actual.spec_path).read_bytes(),
        actual.visible.path: b"from app.models.reference.fifo_model import Model\n",
        # 故意不是合法 Python，确认隐藏内容仅计哈希，不进入 AST 或 import。
        actual.hidden.path: b"HIDDEN_FIXTURE = (\n",
        actual.reference_model: b"from app.support import shared\nclass Model: value = 1\n",
        actual.assertions: b"// unit fixture only\n",
        actual.simulation_recipe: b"# unit fixture only\n",
        actual.example_makefile: b"# unit fixture only\n",
        "requirements.lock": b"fixture==1\n",
        "pyproject.toml": b"[project]\nname = 'unit-fixture'\n",
        "app/__init__.py": b'"""unit fixture"""\n',
        "app/models/__init__.py": b'"""unit fixture"""\n',
        "app/support/__init__.py": b"from . import side_effect\n",
        "app/support/shared.py": b"VALUE = 1\n",
        "app/support/side_effect.py": b"VALUE = 2\n",
        "app/tools/eda/cocotb_runner.py": b'"""unit fixture"""\n',
        "app/workflow/v2/dependencies.py": b'"""unit fixture"""\n',
    }
    files.update({task.path: b"# unit fixture only\n" for task in actual.formal_tasks})
    for path, data in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    profile = get_design_profile("fifo", root=root)
    store = ArtifactStore(tmp_path / "artifacts")
    spec = store.put_json(
        run_id="unit-fixture", name="spec", kind=ArtifactKind.SPEC,
        payload=load_registered_spec(profile, root=root).model_dump(mode="json"),
    )
    rtl = store.put_text(
        run_id="unit-fixture", name="rtl", kind=ArtifactKind.RTL,
        text="// 单元测试占位数据，不作为可运行 RTL\n", filename="fixture.sv",
    )
    return {"profile": profile, "root": root, "store": store, "specification": spec, "rtl": rtl}


def environment_fixture(store):
    """仅用于比较算法；版本字符串明确标记为 fixture。"""
    tools = tuple(
        ToolIdentity(name=name, version_output="fixture-not-a-tool-version")
        for name in (
            "verilator", "cocotb", "make", "cxx", "python_host", "python_eda", "pydantic",
        )
    )
    identity = EnvironmentIdentity(
        isolation="docker", platform="unit-fixture", tools=tools,
        image_digest="sha256:" + "a" * 64, python_packages_checksum="sha256:" + "b" * 64,
    )
    evidence = store.put_json(
        run_id="unit-fixture", name="identity", kind=ArtifactKind.ENVIRONMENT,
        payload={"schema_version": 2, "identity": identity.comparison_payload()},
    )
    return EnvironmentIdentity.model_validate({
        **identity.model_dump(mode="python"), "evidence": evidence,
    })


def snapshot(fixture, **changes):
    return capture_dependencies(**{
        **fixture, "options": WorkflowOptionsV2(), **changes,
    })


def test_snapshot_includes_transitive_imports_and_package_initializers(dependency_fixture):
    manifest = snapshot(dependency_fixture)
    by_path = {item.path: item for item in manifest.files}
    for name in ("app/support/shared.py", "app/support/__init__.py", "app/support/side_effect.py"):
        assert name in by_path
    hidden = dependency_fixture["profile"].hidden.path
    assert by_path[hidden].role == "hidden_test"
    assert by_path[hidden].checksum == content_digest(b"HIDDEN_FIXTURE = (\n")
    assert dependency_fixture["profile"].golden_rtl not in by_path
    verify_dependencies(
        manifest, store=dependency_fixture["store"], root=dependency_fixture["root"]
    )


@pytest.mark.parametrize("path", [
    "app/support/shared.py", "app/support/side_effect.py", "app/models/reference/fifo_model.py",
    "examples/fifo/verification/fifo_test.py",
    "examples/fifo/verification_hidden/fifo_hidden_test.py",
    "app/tools/eda/simulation.mk", "requirements.lock", "examples/fifo/formal/fifo_bmc.sby",
])
def test_changed_verification_asset_blocks_reuse(dependency_fixture, path):
    manifest = snapshot(dependency_fixture)
    target = dependency_fixture["root"] / path
    target.write_bytes(target.read_bytes() + b"\n# modified unit fixture\n")
    with pytest.raises(ConfigurationError):
        verify_dependencies(
            manifest, store=dependency_fixture["store"], root=dependency_fixture["root"]
        )


def test_rtl_rebinding_preserves_verification_identity(dependency_fixture):
    identity = environment_fixture(dependency_fixture["store"])
    original = snapshot(dependency_fixture, environment=identity)
    rtl = dependency_fixture["store"].put_text(
        run_id="unit-fixture", name="rtl", kind=ArtifactKind.RTL,
        text="// 第二个单元测试候选\n", filename="fixture.sv",
    )
    changed = rebind_candidate(
        original, rtl, store=dependency_fixture["store"], root=dependency_fixture["root"],
    )
    assert original.rtl.version != changed.rtl.version
    assert original.verification_digest == changed.verification_digest
    assert original.candidate_digest != changed.candidate_digest
    assert compare_dependencies(original, changed) == "COMPARABLE"


def test_unknown_environment_never_compares_equal(dependency_fixture):
    manifest = snapshot(dependency_fixture)
    assert not manifest.environment.complete
    assert compare_dependencies(manifest, manifest) == "ENVIRONMENT_UNKNOWN"


def test_options_and_environment_participate_in_verification_identity(dependency_fixture):
    environment = environment_fixture(dependency_fixture["store"])
    original = snapshot(dependency_fixture, environment=environment)
    changed = snapshot(
        dependency_fixture, environment=environment, options=WorkflowOptionsV2(trace_format="fst"),
    )
    assert compare_dependencies(original, changed) == "VERIFICATION_CHANGED"
    renamed_evidence = dependency_fixture["store"].put_json(
        run_id="unit-fixture-new-location", name="identity", kind=ArtifactKind.ENVIRONMENT,
        payload={"schema_version": 2, "identity": environment.comparison_payload()},
    )
    same_environment = EnvironmentIdentity.model_validate({
        **environment.model_dump(mode="python"), "evidence": renamed_evidence,
    })
    relocated = snapshot(dependency_fixture, environment=same_environment)
    assert compare_dependencies(original, relocated) == "COMPARABLE"


def test_environment_fields_must_match_archived_identity(dependency_fixture):
    identity = environment_fixture(dependency_fixture["store"])
    altered = EnvironmentIdentity.model_validate({
        **identity.model_dump(mode="python"), "image_digest": "sha256:" + "c" * 64,
    })
    with pytest.raises(ArtifactIntegrityError):
        snapshot(dependency_fixture, environment=altered)


def test_artifact_tampering_is_rejected(dependency_fixture):
    store = dependency_fixture["store"]
    store.path_of(dependency_fixture["rtl"]).write_bytes(b"changed fixture")
    with pytest.raises(ArtifactIntegrityError):
        snapshot(dependency_fixture)


def test_snapshot_budget_fails_before_unbounded_collection(dependency_fixture, monkeypatch):
    monkeypatch.setattr("app.workflow.v2.dependencies.MAX_FILES", 2)
    with pytest.raises(ConfigurationError, match="文件数"):
        snapshot(dependency_fixture)


def test_imported_module_missing_is_not_silently_omitted(dependency_fixture):
    root = dependency_fixture["root"]
    (root / "app/support/shared.py").write_text("import app.missing_fixture\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="模块缺失"):
        snapshot(dependency_fixture)
