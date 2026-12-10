"""Flow Definition 与内置 Implementation Flow 单元测试。

覆盖：
- FlowStage / ImplementationFlow 模型验证
- 图验证（端口接线、类型匹配、无环）
- 内置 Flow 完整性
- 拓扑排序
- Flow 注册表操作
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.tools.eda.builtin_flows import (
    ASIC_OPEN_SOURCE_FLOW,
    ASIC_SYNOPSYS_FLOW,
    BUILTIN_FLOWS,
    FPGA_OPEN_SOURCE_FLOW,
    FPGA_VIVADO_FLOW,
    find_flow,
    list_flows,
    list_flows_by_domain,
)
from app.tools.eda.capability import EDATarget, ToolCategory
from app.tools.eda.flow_definition import (
    FlowDomain,
    FlowPort,
    FlowStage,
    FlowStageEdge,
    ImplementationFlow,
)
from app.workflow.unified.models import StageKind

# ---------------------------------------------------------------------------
# FlowStage 模型
# ---------------------------------------------------------------------------


class TestFlowStage:
    def test_minimal_stage(self) -> None:
        stage = FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
        )
        assert stage.stage_id == "synth"
        assert stage.required is True

    def test_stage_with_ports(self) -> None:
        stage = FlowStage(
            stage_id="synth",
            kind=StageKind.SYNTHESIS,
            inputs=(FlowPort(name="rtl", artifact_type="rtl-bundle"),),
            outputs=(FlowPort(name="netlist", artifact_type="gate-netlist"),),
            tool_category=ToolCategory.SYNTHESIS,
            tool_target=EDATarget.ASIC,
        )
        assert len(stage.inputs) == 1
        assert len(stage.outputs) == 1

    def test_duplicate_input_port_names_rejected(self) -> None:
        with pytest.raises(ValidationError):
            FlowStage(
                stage_id="bad",
                kind=StageKind.SYNTHESIS,
                inputs=(
                    FlowPort(name="rtl", artifact_type="rtl-bundle"),
                    FlowPort(name="rtl", artifact_type="other"),
                ),
            )


# ---------------------------------------------------------------------------
# ImplementationFlow 图验证
# ---------------------------------------------------------------------------


class TestImplementationFlow:
    def test_single_stage_flow(self) -> None:
        flow = ImplementationFlow(
            flow_id="single",
            display_name="Single Stage",
            domain=FlowDomain.ASIC,
            stages=(
                FlowStage(
                    stage_id="synth",
                    kind=StageKind.SYNTHESIS,
                    inputs=(FlowPort(name="rtl", artifact_type="rtl-bundle", required=False),),
                    outputs=(FlowPort(name="netlist", artifact_type="gate-netlist"),),
                ),
            ),
        )
        assert flow.topological_order() == ("synth",)

    def test_two_stage_flow(self) -> None:
        flow = ImplementationFlow(
            flow_id="dual",
            display_name="Dual Stage",
            domain=FlowDomain.ASIC,
            stages=(
                FlowStage(
                    stage_id="synth",
                    kind=StageKind.SYNTHESIS,
                    outputs=(FlowPort(name="netlist", artifact_type="gate-netlist"),),
                ),
                FlowStage(
                    stage_id="sta",
                    kind=StageKind.STA,
                    inputs=(FlowPort(name="netlist", artifact_type="gate-netlist"),),
                ),
            ),
            edges=(
                FlowStageEdge(
                    upstream="synth", downstream="sta",
                    output_port="netlist", input_port="netlist",
                ),
            ),
        )
        order = flow.topological_order()
        assert order.index("synth") < order.index("sta")

    def test_duplicate_stage_id_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ImplementationFlow(
                flow_id="dup",
                display_name="Dup",
                domain=FlowDomain.ASIC,
                stages=(
                    FlowStage(stage_id="a", kind=StageKind.SYNTHESIS),
                    FlowStage(stage_id="a", kind=StageKind.STA),
                ),
            )

    def test_missing_upstream_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ImplementationFlow(
                flow_id="bad",
                display_name="Bad",
                domain=FlowDomain.ASIC,
                stages=(
                    FlowStage(stage_id="a", kind=StageKind.SYNTHESIS),
                ),
                edges=(
                    FlowStageEdge(
                        upstream="nonexistent", downstream="a",
                        output_port="x", input_port="y",
                    ),
                ),
            )

    def test_type_mismatch_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ImplementationFlow(
                flow_id="mismatch",
                display_name="Mismatch",
                domain=FlowDomain.ASIC,
                stages=(
                    FlowStage(
                        stage_id="synth",
                        kind=StageKind.SYNTHESIS,
                        outputs=(FlowPort(name="netlist", artifact_type="gate-netlist"),),
                    ),
                    FlowStage(
                        stage_id="sta",
                        kind=StageKind.STA,
                        inputs=(FlowPort(name="netlist", artifact_type="wrong-type"),),
                    ),
                ),
                edges=(
                    FlowStageEdge(
                        upstream="synth", downstream="sta",
                        output_port="netlist", input_port="netlist",
                    ),
                ),
            )

    def test_unwired_required_input_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ImplementationFlow(
                flow_id="unwired",
                display_name="Unwired",
                domain=FlowDomain.ASIC,
                stages=(
                    FlowStage(
                        stage_id="synth",
                        kind=StageKind.SYNTHESIS,
                        outputs=(FlowPort(name="netlist", artifact_type="gate-netlist"),),
                    ),
                    FlowStage(
                        stage_id="sta",
                        kind=StageKind.STA,
                        inputs=(
                            FlowPort(name="netlist", artifact_type="gate-netlist", required=True),
                            FlowPort(name="liberty", artifact_type="liberty-lib", required=True),
                        ),
                    ),
                ),
                edges=(
                    FlowStageEdge(
                        upstream="synth", downstream="sta",
                        output_port="netlist", input_port="netlist",
                    ),
                ),
            )

    def test_optional_input_not_wired_is_ok(self) -> None:
        flow = ImplementationFlow(
            flow_id="optional",
            display_name="Optional",
            domain=FlowDomain.ASIC,
            stages=(
                FlowStage(
                    stage_id="synth",
                    kind=StageKind.SYNTHESIS,
                    outputs=(FlowPort(name="netlist", artifact_type="gate-netlist"),),
                ),
                FlowStage(
                    stage_id="sta",
                    kind=StageKind.STA,
                    inputs=(
                        FlowPort(name="netlist", artifact_type="gate-netlist", required=True),
                        FlowPort(name="spef", artifact_type="spef-parasitic", required=False),
                    ),
                ),
            ),
            edges=(
                FlowStageEdge(
                    upstream="synth", downstream="sta",
                    output_port="netlist", input_port="netlist",
                ),
            ),
        )
        assert flow.topological_order() == ("synth", "sta")

    def test_cycle_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ImplementationFlow(
                flow_id="cycle",
                display_name="Cycle",
                domain=FlowDomain.ASIC,
                stages=(
                    FlowStage(
                        stage_id="a", kind=StageKind.SYNTHESIS,
                        inputs=(FlowPort(name="x", artifact_type="t", required=False),),
                        outputs=(FlowPort(name="y", artifact_type="t"),),
                    ),
                    FlowStage(
                        stage_id="b", kind=StageKind.STA,
                        inputs=(FlowPort(name="y", artifact_type="t"),),
                        outputs=(FlowPort(name="x", artifact_type="t"),),
                    ),
                ),
                edges=(
                    FlowStageEdge(upstream="a", downstream="b", output_port="y", input_port="y"),
                    FlowStageEdge(upstream="b", downstream="a", output_port="x", input_port="x"),
                ),
            )

    def test_get_stage(self) -> None:
        flow = ImplementationFlow(
            flow_id="test",
            display_name="Test",
            domain=FlowDomain.FPGA,
            stages=(
                FlowStage(stage_id="synth", kind=StageKind.SYNTHESIS),
                FlowStage(stage_id="place", kind=StageKind.PLACEMENT),
            ),
        )
        assert flow.get_stage("synth").kind == StageKind.SYNTHESIS
        with pytest.raises(KeyError):
            flow.get_stage("nonexistent")

    def test_upstream_downstream(self) -> None:
        flow = ImplementationFlow(
            flow_id="chain",
            display_name="Chain",
            domain=FlowDomain.FPGA,
            stages=(
                FlowStage(
                    stage_id="a", kind=StageKind.SYNTHESIS,
                    outputs=(FlowPort(name="n", artifact_type="net"),),
                ),
                FlowStage(
                    stage_id="b", kind=StageKind.PLACEMENT,
                    inputs=(FlowPort(name="n", artifact_type="net"),),
                    outputs=(FlowPort(name="p", artifact_type="place"),),
                ),
                FlowStage(
                    stage_id="c", kind=StageKind.ROUTING,
                    inputs=(FlowPort(name="p", artifact_type="place"),),
                ),
            ),
            edges=(
                FlowStageEdge(upstream="a", downstream="b", output_port="n", input_port="n"),
                FlowStageEdge(upstream="b", downstream="c", output_port="p", input_port="p"),
            ),
        )
        assert flow.upstream_of("b") == ["a"]
        assert flow.downstream_of("b") == ["c"]
        assert flow.upstream_of("a") == []
        assert flow.downstream_of("c") == []


# ---------------------------------------------------------------------------
# 内置 Flow 完整性
# ---------------------------------------------------------------------------


class TestBuiltinFlows:
    def test_seven_builtin_flows(self) -> None:
        assert len(BUILTIN_FLOWS) == 7

    def test_unique_flow_ids(self) -> None:
        ids = [f.flow_id for f in BUILTIN_FLOWS]
        assert len(ids) == len(set(ids))

    def test_fpga_flows(self) -> None:
        fpga = list_flows_by_domain(FlowDomain.FPGA)
        assert len(fpga) == 3
        ids = {f.flow_id for f in fpga}
        assert ids == {"fpga-opensource", "fpga-vivado", "fpga-quartus"}

    def test_asic_flows(self) -> None:
        asic = list_flows_by_domain(FlowDomain.ASIC)
        assert len(asic) == 4
        ids = {f.flow_id for f in asic}
        # asic-orfs 是 Phase 12 接进来的开源后端链路（演示级，signoff: false）。
        assert ids == {"asic-opensource", "asic-synopsys", "asic-cadence", "asic-orfs"}

    def test_fpga_opensource_has_synth_and_place(self) -> None:
        stages = {s.stage_id: s for s in FPGA_OPEN_SOURCE_FLOW.stages}
        assert "synth" in stages
        assert "place" in stages
        assert "route" in stages

    def test_vivado_has_bitstream(self) -> None:
        kinds = {s.kind for s in FPGA_VIVADO_FLOW.stages}
        assert StageKind.BITSTREAM in kinds

    def test_asic_opensource_has_openroad_and_sta(self) -> None:
        kinds = {s.kind for s in ASIC_OPEN_SOURCE_FLOW.stages}
        assert StageKind.SYNTHESIS in kinds
        assert StageKind.OPENROAD in kinds
        assert StageKind.STA in kinds

    def test_synopsys_flow_has_three_stages(self) -> None:
        assert len(ASIC_SYNOPSYS_FLOW.stages) == 3

    def test_find_flow(self) -> None:
        flow = find_flow("asic-opensource")
        assert flow.domain == FlowDomain.ASIC

    def test_find_unknown_flow_raises(self) -> None:
        with pytest.raises(KeyError):
            find_flow("nonexistent")

    def test_all_flows_pass_validation(self) -> None:
        """所有内置 Flow 必须通过图验证（构造时已验证）。"""
        for flow in BUILTIN_FLOWS:
            order = flow.topological_order()
            assert len(order) == len(flow.stages)

    def test_all_stages_have_description(self) -> None:
        for flow in BUILTIN_FLOWS:
            for stage in flow.stages:
                assert stage.description, f"{flow.flow_id}/{stage.stage_id} 缺少描述"

    def test_list_flows(self) -> None:
        flows = list_flows()
        assert len(flows) == 7
