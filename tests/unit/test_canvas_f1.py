"""F 批 Canvas 双视图、锚点与局部改进的纯逻辑测试。

覆盖计划 F 批的硬边界（不连 MySQL、不执行工作流、不启动服务）：

* 结构视图只投影已校验 Specification；缺 parser 不造拓扑，连线不可执行；
* 轨迹保留历史失败轮次，``modified`` 是独立标签，未执行阶段不显示通过；
* 锚点由服务端重建：伪造/过期 graph/bundle/file 身份一律冲突；
* 局部 patch：路径/接口/跨文件边界，确认前再次校验基线；
* 节点只映射既有入口，required 阶段不降级，回退以旧 bundle 新建 run；
* 复现 manifest 指纹稳定且引用父 run 与提案。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.api.v3.run_evidence import load_report
from app.canvas.actions import (
    build_patch_proposal,
    fallback_plan,
    plan_rerun,
    reproduction_manifest,
    validate_instruction,
    verify_proposal_base,
)
from app.canvas.anchors import (
    build_anchor,
    graph_revision,
    verify_file_claims,
    verify_node_request,
)
from app.canvas.models import (
    MAX_INSTRUCTION_BYTES,
    BundleFileView,
    PatchChange,
    RunSnapshot,
    SourceKind,
    StageSnapshot,
    StructureStatus,
    ToolConnection,
    ToolInstance,
    ToolTopology,
)
from app.canvas.projection import project_structure, project_trajectory
from app.errors import ConflictError, InvalidRequestError, StorageBackendError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.results import SourceLocation
from app.models.specification import CornerCase, DesignSpec, FunctionalRequirement, Port
from app.security.scope import ResourceScope
from app.storage.scoped import ScopedArtifactRef

RUN = "acme.widget.flow.a1.run-f1"
SCOPE = ResourceScope.workspace_scope("acme", "widget", "flow", "user:alice")
RTL_PATH = "rtl/fifo.sv"
HELPER_PATH = "rtl/helper.sv"
BUNDLE = "sha256:" + "d" * 64
RTL_CHECKSUM = "sha256:" + "c" * 64
SPEC_DIGEST = "sha256:" + "b" * 64
PROPOSAL_ID = "0123456789abcdef0123456789abcdef"


def _sha(char: str) -> str:
    return "sha256:" + char * 64


def _artifact(
    name: str,
    *,
    kind: ArtifactKind = ArtifactKind.RTL,
    checksum: str | None = None,
    filename: str | None = None,
) -> ArtifactRef:
    return ArtifactRef(
        run_id=RUN,
        name=name,
        version=1,
        filename=filename or f"{name}.sv",
        checksum=checksum or _sha("a"),
        size_bytes=64,
        media_type="text/plain",
        kind=kind,
    )


RTL_REF = _artifact("fifo_src")
HELPER_REF = _artifact("fifo_helper")
LOG_REF = _artifact("lint_log", kind=ArtifactKind.LOG, checksum=_sha("e"), filename="lint.log")
SPEC_REF = _artifact("fifo_spec", kind=ArtifactKind.SPEC, checksum=SPEC_DIGEST,
                     filename="spec.json")
REPORT_REF = _artifact("flow_manifest", kind=ArtifactKind.REPORT, checksum=_sha("f"),
                       filename="manifest.json")
SIM_LOG = _artifact("sim_log", kind=ArtifactKind.LOG, checksum=_sha("9"), filename="sim.log")


def _spec() -> DesignSpec:
    return DesignSpec(
        design="fifo",
        title="Synchronous FIFO",
        ports=[
            Port(name="clk", direction="input"),
            Port(name="rst", direction="input"),
            Port(name="din", direction="input", width=8),
            Port(name="dout", direction="output", width=8),
        ],
        functional_requirements=[FunctionalRequirement(id="FR-001", statement="FIFO stores data")],
        corner_cases=[CornerCase(id="CC-001", condition="full", expected="write ignored")],
        clocking="clk rising edge",
        reset_strategy="synchronous active-high",
    )


def _stage(
    stage: str,
    *,
    status: str = "PASSED",
    attempt: int = 1,
    artifacts: tuple[ArtifactRef, ...] = (),
    locations: tuple[SourceLocation, ...] = (),
    bundle: str | None = BUNDLE,
    rtl: str | None = RTL_CHECKSUM,
    formal: tuple[str, ...] = (),
) -> StageSnapshot:
    return StageSnapshot(
        stage=stage,
        status=status,
        attempt=attempt,
        bundle_digest=bundle,
        rtl_checksum=rtl,
        artifacts=artifacts,
        source_locations=locations,
        formal_tasks=formal,
        has_eda_evidence=stage
        in {"coverage", "mutation", "formal", "synth", "schematic", "backend"},
    )


def _location() -> SourceLocation:
    return SourceLocation(
        path=RTL_PATH,
        line=12,
        column=3,
        severity="error",
        bundle_digest=BUNDLE,
        artifact=RTL_REF,
        evidence=LOG_REF,
    )


def _snapshot(
    *,
    stages: tuple[StageSnapshot, ...] = (),
    required: tuple[str, ...] = ("spec", "design", "lint", "visible", "hidden"),
    enabled_eda: tuple[str, ...] = (),
    dependency: ArtifactRef | None = None,
    files: tuple[BundleFileView, ...] | None = None,
    rtl: str = RTL_CHECKSUM,
) -> RunSnapshot:
    bundle_files = files
    if bundle_files is None:
        bundle_files = (
            BundleFileView(path=RTL_PATH, artifact=RTL_REF),
            BundleFileView(path=HELPER_PATH, artifact=HELPER_REF),
        )
    return RunSnapshot(
        run_id=RUN,
        design="fifo",
        specification_digest=SPEC_DIGEST,
        entry_file=RTL_PATH,
        bundle_digest=BUNDLE,
        rtl_checksum=rtl,
        bundle_files=bundle_files,
        required_stages=required,
        enabled_eda_stages=enabled_eda,
        stages=stages,
        dependency_manifest=dependency,
        options_digest=_sha("7"),
    )


def _lint_failed() -> StageSnapshot:
    return _stage(
        "lint",
        status="FAILED",
        artifacts=(LOG_REF,),
        locations=(_location(),),
    )


def _diff(old: str = "assign x = 0;", new: str = "assign x = 1;") -> str:
    return (
        "--- a/rtl/fifo.sv\n+++ b/rtl/fifo.sv\n@@ -1,1 +1,1 @@\n"
        f"-{old}\n+{new}\n"
    )


def _change(
    path: str = RTL_PATH,
    *,
    checksum: str | None = None,
    diff: str | None = None,
) -> PatchChange:
    known = {RTL_PATH: RTL_REF.checksum, HELPER_PATH: HELPER_REF.checksum}
    return PatchChange(
        path=path,
        base_version=1,
        base_checksum=checksum or known.get(path, _sha("4")),
        diff=diff or _diff(),
    )


# --------------------------------------------------------------------------- 归档读取故障


def test_canvas_report_read_propagates_minio_outage_as_503() -> None:
    report_ref = _artifact("fifo_v2_report", kind=ArtifactKind.REPORT, filename="report.json")

    class _UnavailableScopedStore:
        run_id = RUN
        scope = SCOPE
        attempt = 1

        def manifest(self):
            return (SimpleNamespace(inner=report_ref),)

        def read_authoritative_bytes(self, ref: ScopedArtifactRef) -> bytes:
            assert ref.inner == report_ref
            raise StorageBackendError("MinIO 不可用", detail="connection refused")

    with pytest.raises(StorageBackendError) as excinfo:
        load_report(_UnavailableScopedStore())  # type: ignore[arg-type]
    assert excinfo.value.http_status == 503


# --------------------------------------------------------------------------- 结构视图


def test_structure_only_projects_declared_ports_without_parser() -> None:
    projection = project_structure(_spec())

    assert projection.structure_status is StructureStatus.DECLARED_ONLY
    assert projection.edges == ()
    assert not any(node.kind == "instance" for node in projection.nodes)
    ports = {node.label: node for node in projection.nodes if node.kind == "port"}
    assert ports["din"].direction == "input"
    assert ports["din"].width == 8
    assert ports["dout"].width == 8
    assert any("不按信号名推断拓扑" in note for note in projection.notes)


def test_structure_verified_topology_comes_from_tool_and_edges_not_executable() -> None:
    topology = ToolTopology(
        parser="verilator-xml",
        parser_version="5.0",
        design="fifo",
        instances=(ToolInstance(instance_id="u_sync", module="sync_cell"),),
        connections=(
            ToolConnection(
                connection_id="c1",
                source_ref="port.din",
                target_ref="u_sync",
                signal="din",
            ),
        ),
    )

    projection = project_structure(_spec(), topology=topology)

    assert projection.structure_status is StructureStatus.VERIFIED
    assert projection.structure_source is SourceKind.TOOL
    assert projection.topology_parser == "verilator-xml"
    assert projection.edges[0].label == "din"
    assert projection.edges[0].executable is False
    assert any("CDC" in note for note in projection.notes)


def test_structure_rejects_topology_for_other_design() -> None:
    topology = ToolTopology(
        parser="verilator-xml",
        design="uart",
        instances=(ToolInstance(instance_id="u1", module="cell"),),
    )

    with pytest.raises(ValueError):
        project_structure(_spec(), topology=topology)


# --------------------------------------------------------------------------- 轨迹视图


def test_trajectory_keeps_failed_attempt_and_modified_is_independent() -> None:
    snapshot = _snapshot(
        stages=(
            _stage("visible", status="FAILED", attempt=1, artifacts=(SIM_LOG,)),
            _stage("visible", status="PASSED", attempt=2, artifacts=(SIM_LOG,)),
        )
    )

    nodes = project_trajectory(
        snapshot,
        graph_revision=graph_revision(snapshot),
        modified_nodes={"visible.1"},
    )
    by_id = {node.node_id: node for node in nodes}

    assert by_id["visible.1"].execution_status == "failed"
    assert by_id["visible.1"].modified is True
    assert by_id["visible.2"].execution_status == "passed"
    assert by_id["visible.2"].modified is False


def test_trajectory_fills_idle_required_stage_without_pass_badge() -> None:
    snapshot = _snapshot(stages=(_stage("lint", artifacts=(LOG_REF,), locations=(_location(),)),))

    nodes = project_trajectory(snapshot, graph_revision=graph_revision(snapshot))
    hidden = next(node for node in nodes if node.node_id == "hidden.0")

    assert hidden.execution_status == "idle"
    assert hidden.tool.state == "unbound"
    assert "尚未执行" in hidden.tool.note


# --------------------------------------------------------------------------- 锚点


def test_forged_graph_revision_is_rejected_with_expected_digest() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))

    with pytest.raises(ConflictError) as excinfo:
        verify_node_request(
            snapshot,
            scope=SCOPE,
            node_id="lint.1",
            graph_revision_value=_sha("0"),
            bundle_digest=BUNDLE,
        )

    assert excinfo.value.http_status == 409
    assert excinfo.value.context["expected"] == graph_revision(snapshot)


def test_stale_bundle_digest_is_rejected() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))

    with pytest.raises(ConflictError):
        verify_node_request(
            snapshot,
            scope=SCOPE,
            node_id="lint.1",
            graph_revision_value=graph_revision(snapshot),
            bundle_digest=_sha("1"),
        )


def test_file_version_and_checksum_drift_are_conflicts_but_unknown_paths_are_invalid() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))

    with pytest.raises(ConflictError):
        verify_file_claims(snapshot, {RTL_PATH: (2, RTL_REF.checksum)})
    with pytest.raises(ConflictError):
        verify_file_claims(snapshot, {RTL_PATH: (1, _sha("2"))})
    with pytest.raises(InvalidRequestError):
        verify_file_claims(snapshot, {"rtl/ghost.sv": (1, _sha("3"))})


def test_anchor_is_rebuilt_with_real_files_and_unexecuted_nodes_stay_closed() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))

    lint = build_anchor(snapshot, scope=SCOPE, node_id="lint.1")
    hidden = build_anchor(snapshot, scope=SCOPE, node_id="hidden.0")

    assert lint.executable is True
    assert [file.path for file in lint.files] == [RTL_PATH]
    assert lint.anchor_id.startswith("anchor-")
    assert hidden.executable is False
    assert hidden.files == ()
    assert "尚未执行" in hidden.reason


def test_spec_anchor_never_offers_local_rtl_action() -> None:
    snapshot = _snapshot(
        stages=(_stage("spec", artifacts=(SPEC_REF,), bundle=None, rtl=None),)
    )

    anchor = build_anchor(snapshot, scope=SCOPE, node_id="spec.1")

    assert anchor.executable is False
    assert "新建 run" in anchor.reason


# --------------------------------------------------------------------------- 局部 patch


def test_instruction_limits_are_enforced() -> None:
    with pytest.raises(InvalidRequestError):
        validate_instruction("too short")
    with pytest.raises(InvalidRequestError):
        validate_instruction("x" * (MAX_INSTRUCTION_BYTES + 1))
    assert validate_instruction("  fix fifo write pointer wrap  ") == (
        "fix fifo write pointer wrap"
    )


def test_patch_uses_anchor_file_and_is_stable() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))

    kwargs = {
        "scope": SCOPE,
        "proposal_id": PROPOSAL_ID,
        "node_id": "lint.1",
        "graph_revision_value": graph_revision(snapshot),
        "bundle_digest": BUNDLE,
        "instruction": "fix fifo write pointer wrap",
        "changes": (_change(),),
    }
    first = build_patch_proposal(snapshot, **kwargs)
    second = build_patch_proposal(snapshot, **kwargs)

    assert first.executable is True
    assert first.approval_required is True
    assert first.cross_file is False
    assert first.checksum == second.checksum


def test_patch_rejects_tests_assets_and_interface_changes() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))

    with pytest.raises(InvalidRequestError):
        build_patch_proposal(
            snapshot,
            scope=SCOPE,
            proposal_id=PROPOSAL_ID,
            node_id="lint.1",
            graph_revision_value=graph_revision(snapshot),
            bundle_digest=BUNDLE,
            instruction="patch the testbench",
            changes=(_change("tests/test_fifo.py", diff=_diff()),),
        )
    with pytest.raises(InvalidRequestError):
        build_patch_proposal(
            snapshot,
            scope=SCOPE,
            proposal_id=PROPOSAL_ID,
            node_id="lint.1",
            graph_revision_value=graph_revision(snapshot),
            bundle_digest=BUNDLE,
            instruction="change fifo interface",
            changes=(_change(diff=_diff("logic din;", "input logic din,")),),
        )


def test_patch_cross_file_requires_explicit_confirmation() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))
    base = {
        "scope": SCOPE,
        "proposal_id": PROPOSAL_ID,
        "node_id": "lint.1",
        "graph_revision_value": graph_revision(snapshot),
        "bundle_digest": BUNDLE,
        "instruction": "fix helper pointer wrap",
    }

    with pytest.raises(InvalidRequestError):
        build_patch_proposal(
            snapshot, changes=(_change(HELPER_PATH, diff=_diff()),), **base
        )
    with pytest.raises(InvalidRequestError):
        build_patch_proposal(snapshot, changes=(_change(),), cross_file=True, **base)

    proposal = build_patch_proposal(
        snapshot,
        changes=(_change(), _change(HELPER_PATH, diff=_diff())),
        cross_file=True,
        **base,
    )
    assert proposal.cross_file_paths == (HELPER_PATH,)


def test_patch_rejects_out_of_bounds_total_size() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))
    padding = "a" * (55 * 1024)
    changes = tuple(
        _change(f"rtl/gen{index}.sv", diff=_diff("assign x = 0;", f"assign x = 1; //{padding}"))
        for index in range(5)
    )

    with pytest.raises(InvalidRequestError):
        build_patch_proposal(
            snapshot,
            scope=SCOPE,
            proposal_id=PROPOSAL_ID,
            node_id="lint.1",
            graph_revision_value=graph_revision(snapshot),
            bundle_digest=BUNDLE,
            instruction="fix fifo write pointer wrap",
            changes=changes,
        )


def test_confirm_rejects_stale_base_identity() -> None:
    snapshot = _snapshot(stages=(_lint_failed(),))
    proposal = build_patch_proposal(
        snapshot,
        scope=SCOPE,
        proposal_id=PROPOSAL_ID,
        node_id="lint.1",
        graph_revision_value=graph_revision(snapshot),
        bundle_digest=BUNDLE,
        instruction="fix fifo write pointer wrap",
        changes=(_change(),),
    )
    newer = _snapshot(
        stages=(_lint_failed(), _stage("lint", status="PASSED", attempt=2,
                                       artifacts=(LOG_REF,)))
    )

    with pytest.raises(ConflictError):
        verify_proposal_base(newer, proposal)


# --------------------------------------------------------------------------- 重跑计划


def _passing_snapshot(
    *, dependency: ArtifactRef | None = REPORT_REF, include_hidden: bool = True
) -> RunSnapshot:
    stages = [
        _stage("spec", artifacts=(SPEC_REF,), bundle=None, rtl=None),
        _stage("design", artifacts=(RTL_REF,)),
        _stage("lint", artifacts=(LOG_REF,), locations=(_location(),)),
        _stage("visible", artifacts=(SIM_LOG,)),
    ]
    if include_hidden:
        stages.append(_stage("hidden", artifacts=(SIM_LOG,)))
    stages.append(_stage("coverage", artifacts=(REPORT_REF,)))
    return _snapshot(
        stages=tuple(stages),
        required=("spec", "design", "lint", "visible", "hidden", "coverage"),
        enabled_eda=("coverage",),
        dependency=dependency,
    )


def test_plan_rerun_maps_nodes_to_existing_entries_without_relaxing_gates() -> None:
    snapshot = _passing_snapshot()

    design = plan_rerun(snapshot, scope=SCOPE, node_id="design.1")
    verify = plan_rerun(snapshot, scope=SCOPE, node_id="visible.1")
    eda = plan_rerun(snapshot, scope=SCOPE, node_id="coverage.1")

    assert design.mode == "resume"
    assert design.entry == "design"
    assert design.required_stages == (
        "design", "lint", "visible", "hidden", "coverage"
    )
    assert design.reused_stages == ("spec",)
    assert verify.entry == "verify"
    assert verify.required_stages == ("visible", "hidden", "coverage")
    assert eda.entry == "eda"
    assert eda.required_stages == ("coverage",)


def test_plan_rerun_falls_back_when_prerequisite_evidence_is_missing() -> None:
    snapshot = _snapshot(stages=(_stage("visible", artifacts=(SIM_LOG,)),))

    plan = plan_rerun(snapshot, scope=SCOPE, node_id="visible.1")

    assert plan.entry == "design"
    assert "lint" in plan.reason


def test_plan_rerun_eda_requires_dependency_manifest_and_simulation_evidence() -> None:
    without_manifest = _passing_snapshot(dependency=None)
    without_sim = _passing_snapshot(include_hidden=False)

    downgraded = plan_rerun(without_manifest, scope=SCOPE, node_id="coverage.1")
    sim_downgraded = plan_rerun(without_sim, scope=SCOPE, node_id="coverage.1")

    assert downgraded.entry == "verify"
    assert "依赖清单" in downgraded.reason
    assert sim_downgraded.entry == "verify"


def test_plan_rerun_rejects_later_entries_and_requires_design_after_patch() -> None:
    snapshot = _passing_snapshot()

    with pytest.raises(InvalidRequestError):
        plan_rerun(snapshot, scope=SCOPE, node_id="visible.1", requested_entry="eda")
    with pytest.raises(InvalidRequestError):
        plan_rerun(
            snapshot,
            scope=SCOPE,
            node_id="visible.1",
            requested_entry="verify",
            rtl_changed=True,
        )

    plan = plan_rerun(snapshot, scope=SCOPE, node_id="visible.1", rtl_changed=True)
    assert plan.entry == "design"
    assert "patch" in plan.reason


def test_spec_node_maps_to_new_run_without_reusing_evidence() -> None:
    snapshot = _passing_snapshot()

    plan = plan_rerun(snapshot, scope=SCOPE, node_id="spec.1")

    assert plan.mode == "new_run"
    assert plan.entry == "spec"
    assert plan.reused_stages == ()
    assert plan.required_stages == snapshot.required_stages


def test_fallback_rebuilds_from_old_bundle_without_claiming_old_pass() -> None:
    plan = fallback_plan(_passing_snapshot(), scope=SCOPE)

    assert plan.mode == "new_run"
    assert plan.entry == "design"
    assert plan.invalidated_stages == ()
    assert "保持不变" in plan.reason


def test_reproduction_manifest_is_stable_and_records_parent_identity() -> None:
    snapshot = _passing_snapshot()
    plan = plan_rerun(snapshot, scope=SCOPE, node_id="visible.1", rtl_changed=True)
    proposal = build_patch_proposal(
        snapshot,
        scope=SCOPE,
        proposal_id=PROPOSAL_ID,
        node_id="visible.1",
        graph_revision_value=graph_revision(snapshot),
        bundle_digest=BUNDLE,
        instruction="fix fifo write pointer wrap",
        changes=(_change(),),
    )

    first = reproduction_manifest(snapshot, plan=plan, proposal=proposal)
    second = reproduction_manifest(snapshot, plan=plan, proposal=proposal)

    assert first.checksum == second.checksum
    assert first.checksum.startswith("sha256:")
    assert first.base_run_id == RUN
    assert first.proposal_id == PROPOSAL_ID
    assert first.base_rtl_checksum == RTL_CHECKSUM
    assert json.loads(json.dumps(first.model_dump(mode="json")))["entry"] == "design"
