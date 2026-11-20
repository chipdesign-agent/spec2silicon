"""v2 工程导出：verified / diagnostic 边界、隐藏测试排除与清单一致性。

全部使用真实 ``ArtifactStore`` 与真实设计注册表，但**不执行任何 EDA 工具**：
报告由构造的 Artifact 引用与阶段记录拼出，归档只读仓库内登记的公开资产。
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from app.errors import ConfigurationError
from app.models.enums import ArtifactKind
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.export import (
    ZIP_DATE,
    _hidden_reason,
    _repository_entry,
    export_project,
    report_errors,
)
from app.workflow.v2.registry import get_design_profile
from app.workflow.v2.schemas import (
    SimulationEvidenceV2,
    StageResultV2,
    WorkflowOptionsV2,
    WorkflowReportV2,
)

ROOT = repository_root()
RUN = "v2-export-0001"
DESIGN = "fifo"
FIFO_VISIBLE_TESTS = 7
FIFO_HIDDEN_TESTS = 3


# --------------------------------------------------------------------------- 构造工具


def _store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


def _request(store: ArtifactStore, run_id: str = RUN):
    return store.put_json(
        run_id=run_id,
        name="workflow_request",
        payload={"design": DESIGN, "schema_version": 2},
        filename="workflow_request.json",
    )


def _blocked_report(store: ArtifactStore, *, run_id: str = RUN) -> WorkflowReportV2:
    """无阶段记录的中止运行：状态 BLOCKED，仿真状态只能推导为 UNKNOWN。"""
    return WorkflowReportV2(
        run_id=run_id,
        design=DESIGN,
        status="BLOCKED",
        options=WorkflowOptionsV2(),
        request=_request(store, run_id),
    )


def _evidence(store: ArtifactStore, stage: str, tests: int) -> SimulationEvidenceV2:
    results = store.put_text(
        run_id=RUN,
        name=f"{stage}_results",
        text=f'<testsuite tests="{tests}" failures="0" errors="0" skipped="0"/>',
        kind=ArtifactKind.RESULTS_XML,
        media_type="application/xml",
        filename="results.xml",
    )
    execution = store.put_json(
        run_id=RUN,
        name=f"{stage}_execution",
        payload={"command": "fake", "exit_code": 0},
        filename="execution.json",
    )
    return SimulationEvidenceV2(
        results_xml=results,
        execution=execution,
        tests=tests,
        failures=0,
        skipped=0,
        expected_tests=tests,
        exit_code=0,
        timed_out=False,
    )


def _verified_report(store: ArtifactStore) -> WorkflowReportV2:
    """构造一个自洽的 PASSED 报告：公开 7 / 隐藏 3 条计数来自注册表。"""
    request = _request(store)
    spec = store.put_json(
        run_id=RUN,
        name=f"{DESIGN}_v2_spec",
        payload={"design": DESIGN},
        kind=ArtifactKind.SPEC,
        filename="spec.json",
    )
    rtl = store.put_text(
        run_id=RUN,
        name=f"{DESIGN}_v2_rtl",
        text="module fifo (); endmodule\n",
        kind=ArtifactKind.RTL,
        media_type="text/x-systemverilog",
        filename=f"{DESIGN}.sv",
    )
    dependency_manifest = store.put_json(
        run_id=RUN,
        name=f"{DESIGN}_v2_manifest",
        payload={"modules": [DESIGN]},
        filename="dependency_manifest.json",
    )
    lint_report = store.put_text(
        run_id=RUN,
        name="lint_report",
        text="lint ok\n",
        kind=ArtifactKind.REPORT,
        filename="lint.txt",
    )
    stages = (
        StageResultV2(stage="spec", status="PASSED", attempt=0, artifacts=(spec,)),
        StageResultV2(
            stage="design", status="PASSED", attempt=0, rtl_checksum=rtl.checksum,
            artifacts=(rtl,),
        ),
        StageResultV2(
            stage="lint", status="PASSED", attempt=0, rtl_checksum=rtl.checksum,
            artifacts=(lint_report,),
        ),
        StageResultV2(
            stage="visible", status="PASSED", attempt=0, rtl_checksum=rtl.checksum,
            simulation=_evidence(store, "visible", FIFO_VISIBLE_TESTS),
        ),
        StageResultV2(
            stage="hidden", status="PASSED", attempt=0, rtl_checksum=rtl.checksum,
            simulation=_evidence(store, "hidden", FIFO_HIDDEN_TESTS),
        ),
    )
    return WorkflowReportV2(
        run_id=RUN,
        design=DESIGN,
        status="PASSED",
        options=WorkflowOptionsV2(),
        request=request,
        specification=spec,
        rtl=rtl,
        dependency_manifest=dependency_manifest,
        stages=stages,
    )


def _members(archive: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(archive) as bundle:
        return {name: bundle.read(name) for name in bundle.namelist()}


# --------------------------------------------------------------------------- 诊断包


def test_blocked_run_exports_diagnostic_package(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _blocked_report(store)
    result = export_project(
        store=store, root=ROOT, run_id=RUN, report=report, export_dir=tmp_path / "exports"
    )

    assert result.package == "diagnostic"
    assert result.archive.name == f"{DESIGN}_diagnostic.zip"
    assert result.archive.is_file()
    assert result.ref.kind is ArtifactKind.REPORT
    assert result.ref.media_type == "application/zip"

    members = _members(result.archive)
    assert "diagnostic/DIAGNOSTIC.json" in members
    assert "rtl/fifo.sv" not in members  # 没有候选 RTL 就不凭空生成
    assert "spec/spec.json" not in members
    diagnostic = json.loads(members["diagnostic/DIAGNOSTIC.json"])
    assert diagnostic["verified"] is False
    assert diagnostic["status"] == "BLOCKED"
    assert "BLOCKED" in diagnostic["reason"]

    manifest = json.loads(members["manifest.json"])
    assert manifest["package"] == "diagnostic"
    assert manifest["verified"] is False
    assert manifest["signoff"] is False
    assert manifest["hidden_tests_included"] is False
    assert manifest["status"] == "BLOCKED"
    assert manifest["report_artifact"] is None


def test_export_never_includes_hidden_assets(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _verified_report(store)
    result = export_project(
        store=store, root=ROOT, run_id=RUN, report=report, export_dir=tmp_path / "exports"
    )

    members = _members(result.archive)
    assert not [name for name in members if "hidden" in name]
    manifest = json.loads(members["manifest.json"])
    assert manifest["hidden_tests_included"] is False
    assert not [item for item in manifest["files"] if "hidden" in item["path"]]


def test_hidden_reason_covers_three_rules() -> None:
    profile = get_design_profile(DESIGN, root=ROOT)

    assert _hidden_reason(profile, profile.hidden.path) is not None
    assert _hidden_reason(profile, "examples/fifo/verification_hidden/x.py") is not None
    assert _hidden_reason(profile, "some/dir/fifo_hidden_test.py") is not None
    assert _hidden_reason(profile, profile.visible.path) is None

    with pytest.raises(ConfigurationError):
        _repository_entry(ROOT, profile, profile.hidden.path, "verification/x.py")


# --------------------------------------------------------------------------- 已验证包


def test_verified_run_exports_manifest_and_checksums(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _verified_report(store)
    result = export_project(
        store=store, root=ROOT, run_id=RUN, report=report, export_dir=tmp_path / "exports"
    )

    assert result.package == "verified"
    assert result.archive.name == f"{DESIGN}_verified.zip"
    members = _members(result.archive)
    assert "diagnostic/DIAGNOSTIC.json" not in members
    assert "rtl/fifo.sv" in members
    assert "spec/spec.json" in members
    assert "reports/workflow_report.json" in members
    assert "SHA256SUMS" in members and "manifest.json" in members

    manifest = json.loads(members["manifest.json"])
    assert manifest["package"] == "verified"
    assert manifest["verified"] is True
    assert manifest["simulation_status"] == "PASSED"
    payload_paths = {item["path"] for item in manifest["files"]}
    for item in manifest["files"]:
        data = members[item["path"]]
        assert item["size_bytes"] == len(data)
        assert item["sha256"] == "sha256:" + hashlib.sha256(data).hexdigest()
    assert payload_paths == set(members) - {"manifest.json", "README.txt", "SHA256SUMS"}

    sums = members["SHA256SUMS"].decode("utf-8").splitlines()
    assert sums
    for line in sums:
        digest, _, path = line.partition("  ")
        assert digest == hashlib.sha256(members[path]).hexdigest()
    assert {line.partition("  ")[2] for line in sums} == set(members) - {"SHA256SUMS"}

    readme = members["README.txt"].decode("utf-8")
    assert "signoff=false" in readme
    assert "parents[3]" in readme


def test_export_is_byte_stable_with_fixed_timestamps(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _verified_report(store)
    first = export_project(
        store=store, root=ROOT, run_id=RUN, report=report, export_dir=tmp_path / "one"
    )
    second = export_project(
        store=store, root=ROOT, run_id=RUN, report=report, export_dir=tmp_path / "two"
    )

    assert first.archive.read_bytes() == second.archive.read_bytes()
    assert (first.ref.version, second.ref.version) == (1, 2)
    with zipfile.ZipFile(first.archive) as bundle:
        assert {info.date_time for info in bundle.infolist()} == {ZIP_DATE}


def test_export_refuses_to_overwrite_history(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _blocked_report(store)
    export_project(
        store=store, root=ROOT, run_id=RUN, report=report, export_dir=tmp_path / "exports"
    )
    with pytest.raises(ConfigurationError):
        export_project(
            store=store, root=ROOT, run_id=RUN, report=report,
            export_dir=tmp_path / "exports",
        )


def test_export_rejects_foreign_run_id(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = _blocked_report(store, run_id="v2-export-other")
    with pytest.raises(ConfigurationError):
        export_project(
            store=store, root=ROOT, run_id=RUN, report=report,
            export_dir=tmp_path / "exports",
        )


# --------------------------------------------------------------------------- 错误派生


def test_report_errors_follow_final_stages(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert report_errors(_verified_report(store)) == ()

    blocked = _blocked_report(store)
    items = report_errors(blocked)
    assert len(items) == 1
    assert items[0]["code"] == "BLOCKED"
    assert items[0]["stage"] is None

    failed_stage = StageResultV2(
        stage="visible", status="FAILED", attempt=0, reason_code="SIM_MISMATCH"
    )
    report = WorkflowReportV2(
        run_id=RUN,
        design=DESIGN,
        status="FAILED",
        options=WorkflowOptionsV2(),
        request=_request(store),
        stages=(failed_stage,),
    )
    items = report_errors(report)
    assert [(item["code"], item["stage"], item["attempt"]) for item in items] == [
        ("SIM_MISMATCH", "visible", 0)
    ]
