"""静态规格查询及提交前校验测试定义，不运行 EDA 或环境探测。"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v2.app import ApiV2Settings, create_v2_app
from app.api.v2.schemas import V2RunRequest
from app.api.v2.service import V2RunManager
from app.api.v2.store import V2RunStore
from app.errors import InvalidRequestError, SpecValidationError
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.registry import get_design_profile, load_registered_spec

ROOT = repository_root()


def never_run(*args: object, **kwargs: object) -> object:
    raise AssertionError("静态查询不能执行 runner")


@pytest.fixture
def manager(tmp_path: Path):
    instance = V2RunManager(runner=never_run, artifacts=ArtifactStore(tmp_path / "artifacts"),
                            records=V2RunStore(tmp_path / "state.sqlite3"), repo_root=ROOT)
    yield instance
    instance.close()


def test_design_configuration_is_static_and_does_not_probe(manager: V2RunManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.v2.app.probe_docker", never_run)
    app = create_v2_app(manager=manager, settings=ApiV2Settings(
        artifacts_root=tmp_path / "artifacts", state_db=tmp_path / "state.sqlite3"))
    with TestClient(app) as client:
        response = client.get("/v2/designs/fifo")
        assert response.status_code == 200
        body = response.json()
        assert body["profile"]["verification_package"] == "legacy"
        assert body["specification"]["parameters"] == {"DATA_WIDTH": 8, "DEPTH": 16}
        assert body["parameter_values"] == {"DATA_WIDTH": [8], "DEPTH": [16]}
        for query in ("unknown=8", "DATA_WIDTH=8&DATA_WIDTH=16", "DATA_WIDTH=8&DEPTH=32", "BIT_CYCLES=16"):
            # InvalidRequestError 在 app/errors.py 里固定映射为 422（与既有 API 一致）
            assert client.get(f"/v2/designs/fifo?{query}").status_code == 422
        assert client.get("/v2/designs/unknown").status_code == 422
    assert manager.records.stats() == {"total": 0}


@pytest.mark.parametrize("design", ("fifo", "async_fifo", "apb", "axi_lite", "uart", "spi"))
def test_enhanced_matrix_is_registration_only(manager: V2RunManager, tmp_path: Path,
                                              monkeypatch: pytest.MonkeyPatch, design: str) -> None:
    monkeypatch.setattr("app.api.v2.app.probe_docker", never_run)
    app = create_v2_app(manager=manager, settings=ApiV2Settings(
        artifacts_root=tmp_path / "artifacts", state_db=tmp_path / "state.sqlite3"))
    with TestClient(app) as client:
        response = client.get(f"/v2/designs/{design}?verification_package=enhanced-v1")
        assert response.status_code == 200
        matrix = response.json()["scene_matrix"]
        assert matrix["design"] == design and matrix["specification_version"] == 2
        assert matrix["verification_package"] == "enhanced-v1"
        assert len(matrix["scenes"]) == 6
        assert matrix["private_ids"] == ["private_01", "private_02", "private_03"]
        assert "functional" not in matrix and "hit" not in matrix
        assert "passed" not in matrix and "events" not in matrix
        assert client.get(f"/v2/designs/{design}").json()["scene_matrix"] is None
    assert manager.records.stats() == {"total": 0}


def test_structured_spec_rejected_before_queueing(manager: V2RunManager) -> None:
    spec = load_registered_spec(get_design_profile("fifo", root=ROOT), root=ROOT).model_dump(mode="json")
    spec["functional_requirements"][0]["statement"] += "新增未登记行为"
    request = V2RunRequest(design="fifo", requirement="同步FIFO规格校验", spec_source="structured", specification=spec)
    with pytest.raises(SpecValidationError):
        manager.submit(request)
    assert manager.records.stats() == {"total": 0}


def test_bundle_include_rejected_before_queueing(manager: V2RunManager) -> None:
    request = V2RunRequest(design="fifo", requirement="同步FIFO工程输入", rtl={
        "kind": "bundle", "top": "fifo", "entry_file": "fifo.sv", "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
        "files": [{"path": "fifo.sv", "text": '`include "missing.svh"\nmodule fifo; endmodule'}],
    })
    with pytest.raises(InvalidRequestError):
        manager.submit(request)
    assert manager.records.stats() == {"total": 0}
