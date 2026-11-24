"""静态能力与HTTP派生身份测试定义；不调用真实工具，本轮未执行。"""
from __future__ import annotations

import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v2.app import ApiV2Settings, create_v2_app
from app.api.v2.service import V2RunManager, _public_report
from app.models.enums import ArtifactKind
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.rtl_bundle import store_registered_bundle
from app.workflow.v2.dependencies import capture_dependencies
from app.workflow.v2.registry import get_design_profile, load_registered_spec
from app.workflow.v2.schemas import WorkflowOptionsV2
from tests.support.memory_run_store import MemoryRunStore


def forbidden(*args, **kwargs):
    raise AssertionError("静态登记不得触发执行、环境探测或远程存储")


def test_capabilities_are_authenticated_static_declarations(tmp_path: Path, monkeypatch):
    import app.api.v2.app as api
    from app.runtime.process import ProcessExecutor

    store = ArtifactStore(tmp_path / "artifacts")
    records = MemoryRunStore()
    manager = V2RunManager(runner=forbidden, artifacts=store, records=records, repo_root=repository_root())
    monkeypatch.setattr(api, "base_executor", forbidden)
    monkeypatch.setattr(api, "_storage_health", forbidden)
    monkeypatch.setattr(ProcessExecutor, "run", forbidden)
    monkeypatch.setattr(store, "read_bytes", forbidden)
    app = create_v2_app(manager=manager, settings=ApiV2Settings(token="fixture-token"))
    with TestClient(app) as client:
        assert client.get("/v2/capabilities").status_code == 401
        response = client.get("/v2/capabilities", headers={"Authorization": "Bearer fixture-token"})
        assert response.status_code == 200
        body = response.json()
        assert body["api_revision"] == 3
        assert body["declaration_only"] is True and body["tools_status"] == "unknown"
        assert body["signoff"] is False
        assert body["input_limits"] == {"inline_rtl_bytes": 65536, "bundle_files": 32,
            "source_bytes": 1048576, "bundle_bytes": 8388608, "formal_tasks": 12}
        assert len(body["profiles"]) == 18
        assert {profile["design"] for profile in body["profiles"]} == {
            "fifo", "async_fifo", "apb", "axi_lite", "uart", "spi"}
        assert all(
            set(profile["hidden_scene_ids"]) <= {"private_01", "private_02", "private_03"}
            for profile in body["profiles"])
        uart = [
            profile for profile in body["profiles"]
            if profile["design"] == "uart" and profile["verification_package"] == "enhanced-v1"]
        # 阶段 5：能力声明只带 name/mode/depth，不再外泄登记 manifest。
        depths = {profile["parameters"]["BIT_CYCLES"]: next(task["depth"] for task in profile["formal_tasks"]
            if task["mode"] == "bmc") for profile in uart}
        assert depths == {16: 200, 868: 10424}
        assert body["features"]["stage_resume"] is True
        assert body["features"]["formal_registered_tasks"] is True
        assert records.count_active() == 0


@pytest.fixture
def public_identity(tmp_path: Path):
    root = repository_root()
    store = ArtifactStore(tmp_path / "identity")
    profile = get_design_profile("fifo", root=root, verification_package="enhanced-v1")
    run_id = "http-identity-fixture"
    bundle = store_registered_bundle(store, run_id, root=root, top=profile.top,
        entry=profile.golden_rtl, sources=profile.golden_sources, parameters=profile.parameter_values)
    specification = store.put_json(run_id=run_id, name="specification", kind=ArtifactKind.SPEC,
                                   payload=load_registered_spec(profile, root=root).model_dump(mode="json"))
    manifest = capture_dependencies(profile=profile, specification=specification, rtl=bundle.entry,
        rtl_bundle=bundle, options=WorkflowOptionsV2(), store=store, root=root)
    ref = store.put_json(run_id=run_id, name="dependency", payload=manifest.model_dump(mode="json"))
    report = {"run_id": run_id, "design": "fifo", "verification_package": "enhanced-v1",
        "parameters": profile.parameter_values, "specification": specification.model_dump(mode="json"),
        "rtl": bundle.entry.model_dump(mode="json"), "rtl_bundle": bundle.model_dump(mode="json"),
        "dependency_manifest": ref.model_dump(mode="json")}
    return store, bundle, manifest, report


def test_http_digest_is_derived_without_rewriting_history(public_identity):
    store, bundle, manifest, report = public_identity
    before = copy.deepcopy(report)
    artifacts = store.manifest(report["run_id"])
    view = _public_report(report, store)
    assert view["rtl_bundle"]["digest"] == bundle.digest
    assert view["verification_identity"]["verification_digest"] == manifest.verification_digest
    assert view["verification_identity"]["environment_complete"] is False
    assert "simulation_status" not in view
    assert report == before and "digest" not in report["rtl_bundle"]
    assert store.manifest(report["run_id"]) == artifacts


@pytest.mark.parametrize("changed", [{"design": "uart"}, {"parameters": {"DATA_WIDTH": 16, "DEPTH": 16}},
                                    {"verification_package": "legacy"}, {"run_id": "unrelated"}])
def test_http_mismatched_identity_remains_unknown(public_identity, changed):
    store, _, _, report = public_identity
    view = _public_report({**report, **changed}, store)
    assert view["verification_identity"] is None


def test_old_report_does_not_gain_new_evidence():
    report = {"design": "fifo", "simulation_status": "PASSED", "rtl_bundle": None}
    assert _public_report(report) == report
