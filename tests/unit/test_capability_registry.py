"""Capability Registry 单元测试。

覆盖：
- ToolRegistration 模型验证
- Registry 操作（注册、查找、筛选）
- 内置工具登记完整性
- 能力分层（declared / probed / runnable / licensed）
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.tools.eda.capability import (
    ArtifactProduction,
    CapabilityAssessment,
    CapabilityRegistry,
    CapabilityStatus,
    EDATarget,
    InputRequirement,
    ToolCapability,
    ToolCategory,
    ToolRegistration,
    get_registry,
    reset_registry,
)
from app.workflow.unified.models import StageKind

# ---------------------------------------------------------------------------
# 模型验证
# ---------------------------------------------------------------------------


class TestToolRegistration:
    def test_minimal_registration(self) -> None:
        reg = ToolRegistration(
            tool="test_tool",
            vendor="test",
            display_name="Test Tool",
            category=ToolCategory.SYNTHESIS,
            is_open_source=True,
            capabilities=(
                ToolCapability(
                    stage=StageKind.SYNTHESIS,
                    targets=(EDATarget.ASIC,),
                ),
            ),
        )
        assert reg.tool == "test_tool"
        assert reg.supported_stages == (StageKind.SYNTHESIS,)
        assert reg.supported_targets == (EDATarget.ASIC,)

    def test_supported_targets_includes_both(self) -> None:
        reg = ToolRegistration(
            tool="dual",
            vendor="test",
            display_name="Dual Target",
            category=ToolCategory.SYNTHESIS,
            is_open_source=True,
            capabilities=(
                ToolCapability(
                    stage=StageKind.SYNTHESIS,
                    targets=(EDATarget.BOTH,),
                ),
            ),
        )
        assert EDATarget.BOTH in reg.supported_targets

    def test_frozen_model(self) -> None:
        reg = ToolRegistration(
            tool="frozen",
            vendor="test",
            display_name="Frozen",
            category=ToolCategory.SYNTHESIS,
            is_open_source=True,
            capabilities=(),
        )
        with pytest.raises(ValidationError):
            reg.tool = "changed"  # type: ignore[misc]

    def test_input_requirement(self) -> None:
        req = InputRequirement(
            name="liberty",
            required=True,
            description="Standard cell library",
            extensions=(".lib",),
        )
        assert req.required is True
        assert ".lib" in req.extensions

    def test_artifact_production(self) -> None:
        prod = ArtifactProduction(
            name="netlist",
            description="Gate-level netlist",
            extensions=(".v",),
        )
        assert prod.name == "netlist"

    def test_capability_with_full_io(self) -> None:
        cap = ToolCapability(
            stage=StageKind.SYNTHESIS,
            targets=(EDATarget.ASIC, EDATarget.FPGA),
            inputs=(
                InputRequirement(name="rtl", extensions=(".v", ".sv")),
                InputRequirement(name="liberty", extensions=(".lib",)),
            ),
            outputs=(
                ArtifactProduction(name="netlist", extensions=(".v",)),
                ArtifactProduction(name="area_report", extensions=(".rpt",)),
            ),
            constraints=(
                InputRequirement(name="sdc", extensions=(".sdc",)),
            ),
        )
        assert len(cap.inputs) == 2
        assert len(cap.outputs) == 2
        assert len(cap.constraints) == 1
        assert EDATarget.ASIC in cap.targets
        assert EDATarget.FPGA in cap.targets


# ---------------------------------------------------------------------------
# Registry 操作
# ---------------------------------------------------------------------------


class TestCapabilityRegistry:
    def setup_method(self) -> None:
        self.registry = CapabilityRegistry()

    def test_register_and_get(self) -> None:
        reg = ToolRegistration(
            tool="test",
            vendor="test",
            display_name="Test",
            category=ToolCategory.SYNTHESIS,
            is_open_source=True,
            capabilities=(
                ToolCapability(stage=StageKind.SYNTHESIS, targets=(EDATarget.ASIC,)),
            ),
        )
        self.registry.register(reg)
        assert self.registry.get("test") is reg
        assert self.registry.get("nonexistent") is None

    def test_list_tools(self) -> None:
        for tool_name in ("a", "b", "c"):
            self.registry.register(ToolRegistration(
                tool=tool_name, vendor="v", display_name=tool_name.upper(),
                category=ToolCategory.SYNTHESIS, is_open_source=True,
                capabilities=(ToolCapability(
                    stage=StageKind.SYNTHESIS, targets=(EDATarget.ASIC,),
                ),),
            ))
        assert len(self.registry.list_tools()) == 3

    def test_list_by_category(self) -> None:
        self.registry.register(ToolRegistration(
            tool="synth", vendor="v", display_name="Synth",
            category=ToolCategory.SYNTHESIS, is_open_source=True,
            capabilities=(ToolCapability(
                stage=StageKind.SYNTHESIS, targets=(EDATarget.ASIC,),
            ),),
        ))
        self.registry.register(ToolRegistration(
            tool="sta", vendor="v", display_name="STA",
            category=ToolCategory.STATIC_TIMING, is_open_source=True,
            capabilities=(ToolCapability(
                stage=StageKind.STA, targets=(EDATarget.ASIC,),
            ),),
        ))
        assert len(self.registry.list_by_category(ToolCategory.SYNTHESIS)) == 1
        assert len(self.registry.list_by_category(ToolCategory.STATIC_TIMING)) == 1

    def test_list_by_stage(self) -> None:
        self.registry.register(ToolRegistration(
            tool="synth1", vendor="v", display_name="S1",
            category=ToolCategory.SYNTHESIS, is_open_source=True,
            capabilities=(ToolCapability(
                stage=StageKind.SYNTHESIS, targets=(EDATarget.ASIC,),
            ),),
        ))
        self.registry.register(ToolRegistration(
            tool="synth2", vendor="v", display_name="S2",
            category=ToolCategory.SYNTHESIS, is_open_source=True,
            capabilities=(ToolCapability(
                stage=StageKind.SYNTHESIS, targets=(EDATarget.FPGA,),
            ),),
        ))
        self.registry.register(ToolRegistration(
            tool="sta", vendor="v", display_name="STA",
            category=ToolCategory.STATIC_TIMING, is_open_source=True,
            capabilities=(ToolCapability(
                stage=StageKind.STA, targets=(EDATarget.ASIC,),
            ),),
        ))
        assert len(self.registry.list_by_stage(StageKind.SYNTHESIS)) == 2
        assert len(self.registry.list_by_stage(StageKind.STA)) == 1

    def test_list_by_target(self) -> None:
        self.registry.register(ToolRegistration(
            tool="asic_only", vendor="v", display_name="AO",
            category=ToolCategory.SYNTHESIS, is_open_source=True,
            capabilities=(ToolCapability(
                stage=StageKind.SYNTHESIS, targets=(EDATarget.ASIC,),
            ),),
        ))
        self.registry.register(ToolRegistration(
            tool="fpga_only", vendor="v", display_name="FO",
            category=ToolCategory.SYNTHESIS, is_open_source=True,
            capabilities=(ToolCapability(
                stage=StageKind.SYNTHESIS, targets=(EDATarget.FPGA,),
            ),),
        ))
        self.registry.register(ToolRegistration(
            tool="both", vendor="v", display_name="B",
            category=ToolCategory.SYNTHESIS, is_open_source=True,
            capabilities=(ToolCapability(
                stage=StageKind.SYNTHESIS, targets=(EDATarget.BOTH,),
            ),),
        ))
        assert len(self.registry.list_by_target(EDATarget.ASIC)) == 2
        assert len(self.registry.list_by_target(EDATarget.FPGA)) == 2

    def test_find_tools_for_stage_and_target(self) -> None:
        self.registry.register(ToolRegistration(
            tool="yosys", vendor="yosys", display_name="Yosys",
            category=ToolCategory.SYNTHESIS, is_open_source=True,
            capabilities=(
                ToolCapability(
                    stage=StageKind.SYNTHESIS,
                    targets=(EDATarget.ASIC, EDATarget.FPGA),
                ),
            ),
        ))
        self.registry.register(ToolRegistration(
            tool="opensta", vendor="opensta", display_name="OpenSTA",
            category=ToolCategory.STATIC_TIMING, is_open_source=True,
            capabilities=(
                ToolCapability(stage=StageKind.STA, targets=(EDATarget.ASIC,)),
            ),
        ))
        results = self.registry.find_tools_for_stage_and_target(
            StageKind.SYNTHESIS, EDATarget.ASIC,
        )
        assert len(results) == 1
        assert results[0].tool == "yosys"

        results = self.registry.find_tools_for_stage_and_target(
            StageKind.STA, EDATarget.ASIC,
        )
        assert len(results) == 1
        assert results[0].tool == "opensta"

        results = self.registry.find_tools_for_stage_and_target(
            StageKind.STA, EDATarget.FPGA,
        )
        assert len(results) == 0

    def test_overwrite_registration(self) -> None:
        old = ToolRegistration(
            tool="x", vendor="v1", display_name="Old",
            category=ToolCategory.SYNTHESIS, is_open_source=True,
            capabilities=(),
        )
        new = ToolRegistration(
            tool="x", vendor="v2", display_name="New",
            category=ToolCategory.STATIC_TIMING, is_open_source=False,
            capabilities=(),
        )
        self.registry.register(old)
        self.registry.register(new)
        assert self.registry.get("x").vendor == "v2"
        assert len(self.registry.list_tools()) == 1


# ---------------------------------------------------------------------------
# 内置工具登记
# ---------------------------------------------------------------------------


class TestBuiltinRegistrations:
    def test_import_registrations(self) -> None:
        from app.tools.eda.tool_registrations import BUILTIN_TOOLS
        assert len(BUILTIN_TOOLS) >= 13

    def test_all_tools_have_unique_names(self) -> None:
        from app.tools.eda.tool_registrations import BUILTIN_TOOLS
        names = [t.tool for t in BUILTIN_TOOLS]
        assert len(names) == len(set(names)), f"重复工具名: {names}"

    def test_yosys_supports_asic_and_fpga(self) -> None:
        from app.tools.eda.tool_registrations import YOSYS_REGISTRATION
        assert YOSYS_REGISTRATION.is_open_source is True
        assert StageKind.SYNTHESIS in YOSYS_REGISTRATION.supported_stages
        caps = [
            c for c in YOSYS_REGISTRATION.capabilities
            if c.stage == StageKind.SYNTHESIS
        ]
        assert len(caps) == 1
        assert EDATarget.ASIC in caps[0].targets
        assert EDATarget.FPGA in caps[0].targets

    def test_openroad_is_asic_only(self) -> None:
        from app.tools.eda.tool_registrations import OPENROAD_REGISTRATION
        assert OPENROAD_REGISTRATION.category == ToolCategory.PLACE_AND_ROUTE
        assert EDATarget.ASIC in OPENROAD_REGISTRATION.supported_targets

    def test_vivado_has_multi_stage(self) -> None:
        from app.tools.eda.tool_registrations import VIVADO_REGISTRATION
        stages = VIVADO_REGISTRATION.supported_stages
        assert StageKind.SYNTHESIS in stages
        assert StageKind.PLACEMENT in stages
        assert StageKind.STA in stages
        assert StageKind.BITSTREAM in stages

    def test_dc_is_synthesis_only(self) -> None:
        from app.tools.eda.tool_registrations import DC_REGISTRATION
        assert DC_REGISTRATION.category == ToolCategory.SYNTHESIS
        assert DC_REGISTRATION.supported_stages == (StageKind.SYNTHESIS,)
        assert "SNPSLMD_LICENSE_FILE" in DC_REGISTRATION.license_env_vars

    def test_calibre_has_drc_and_lvs(self) -> None:
        from app.tools.eda.tool_registrations import CALIBRE_REGISTRATION
        assert CALIBRE_REGISTRATION.category == ToolCategory.PHYSICAL_VERIFICATION
        assert StageKind.DRC in CALIBRE_REGISTRATION.supported_stages
        assert StageKind.LVS in CALIBRE_REGISTRATION.supported_stages

    def test_register_builtin_populates_registry(self) -> None:
        reset_registry()
        from app.tools.eda.tool_registrations import register_builtin_tools
        register_builtin_tools()
        registry = get_registry()
        assert len(registry.list_tools()) >= 13
        assert registry.get("yosys") is not None
        assert registry.get("openroad") is not None
        assert registry.get("dc") is not None

    def test_synthesis_tools_for_asic(self) -> None:
        reset_registry()
        from app.tools.eda.tool_registrations import register_builtin_tools
        register_builtin_tools()
        registry = get_registry()
        tools = registry.find_tools_for_stage_and_target(StageKind.SYNTHESIS, EDATarget.ASIC)
        tool_names = {t.tool for t in tools}
        assert "yosys" in tool_names
        assert "dc" in tool_names
        assert "genus" in tool_names

    def test_sta_tools_for_asic(self) -> None:
        reset_registry()
        from app.tools.eda.tool_registrations import register_builtin_tools
        register_builtin_tools()
        registry = get_registry()
        tools = registry.find_tools_for_stage_and_target(StageKind.STA, EDATarget.ASIC)
        tool_names = {t.tool for t in tools}
        assert "opensta" in tool_names
        assert "primetime" in tool_names
        assert "tempus" in tool_names

    def test_bitstream_tools_for_fpga(self) -> None:
        reset_registry()
        from app.tools.eda.tool_registrations import register_builtin_tools
        register_builtin_tools()
        registry = get_registry()
        tools = registry.find_tools_for_stage_and_target(StageKind.BITSTREAM, EDATarget.FPGA)
        tool_names = {t.tool for t in tools}
        assert "vivado" in tool_names
        assert "quartus" in tool_names

    def test_physical_verification_tools(self) -> None:
        reset_registry()
        from app.tools.eda.tool_registrations import register_builtin_tools
        register_builtin_tools()
        registry = get_registry()
        tools = registry.list_by_category(ToolCategory.PHYSICAL_VERIFICATION)
        assert len(tools) >= 1
        assert tools[0].tool == "calibre"


# ---------------------------------------------------------------------------
# 能力评估
# ---------------------------------------------------------------------------


class TestCapabilityAssessment:
    def test_assessment_model(self) -> None:
        assessment = CapabilityAssessment(
            tool="yosys",
            stage=StageKind.SYNTHESIS,
            status=CapabilityStatus.AVAILABLE,
            declared=True,
            probed=True,
            runnable=True,
            licensed=True,
        )
        assert assessment.status == CapabilityStatus.AVAILABLE

    def test_not_installed_assessment(self) -> None:
        assessment = CapabilityAssessment(
            tool="dc",
            stage=StageKind.SYNTHESIS,
            status=CapabilityStatus.NOT_INSTALLED,
            declared=True,
            probed=False,
            runnable=False,
            licensed=False,
            detail="dc_shell not found in PATH",
        )
        assert assessment.probed is False
        assert assessment.status == CapabilityStatus.NOT_INSTALLED

    def test_license_unavailable_assessment(self) -> None:
        assessment = CapabilityAssessment(
            tool="dc",
            stage=StageKind.SYNTHESIS,
            status=CapabilityStatus.LICENSE_UNAVAILABLE,
            declared=True,
            probed=True,
            runnable=True,
            licensed=False,
            detail="SNPSLMD_LICENSE_FILE not set",
        )
        assert assessment.runnable is True
        assert assessment.licensed is False


# ---------------------------------------------------------------------------
# StageKind 扩展验证
# ---------------------------------------------------------------------------


class TestStageKindExtension:
    def test_new_stages_exist(self) -> None:
        assert StageKind.STA == "sta"
        assert StageKind.FLOORPLAN == "floorplan"
        assert StageKind.PLACEMENT == "placement"
        assert StageKind.CTS == "cts"
        assert StageKind.ROUTING == "routing"
        assert StageKind.BITSTREAM == "bitstream"
        assert StageKind.DRC == "drc"
        assert StageKind.LVS == "lvs"

    def test_existing_stages_preserved(self) -> None:
        assert StageKind.SYNTHESIS == "synthesis"
        assert StageKind.SIMULATION == "simulation"
        assert StageKind.FORMAL == "formal"
        assert StageKind.OPENROAD == "openroad"

    def test_edastatus_license_unavailable(self) -> None:
        from app.tools.eda.evidence import EDAStatus
        status: EDAStatus = "LICENSE_UNAVAILABLE"
        assert status == "LICENSE_UNAVAILABLE"
