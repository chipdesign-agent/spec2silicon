"""Implementation API 端点单元测试。

覆盖：
- GET /api/v3/implementation/tools — 工具目录
- GET /api/v3/implementation/tools/{name} — 工具详情
- GET /api/v3/implementation/flows — Flow 列表
- GET /api/v3/implementation/flows/{id} — Flow 详情
- GET /api/v3/implementation/stages — 阶段类型
- GET /api/v3/implementation/categories — 工具类别
- GET /api/v3/implementation/targets — 实现目标
"""
from __future__ import annotations

import pytest

from app.api.v3.implementation import (
    FlowListView,
    ToolCatalogueView,
    _flow_to_dto,
    _tool_to_dto,
)
from app.tools.eda.builtin_flows import BUILTIN_FLOWS, find_flow, list_flows
from app.tools.eda.capability import get_registry
from app.tools.eda.tool_registrations import register_builtin_tools


@pytest.fixture(autouse=True)
def _setup_registry():
    """确保每个测试前 Registry 已初始化。"""
    register_builtin_tools()


class TestToolDTO:
    def test_yosys_dto(self) -> None:
        registry = get_registry()
        yosys = registry.get("yosys")
        assert yosys is not None
        dto = _tool_to_dto(yosys)
        assert dto.tool == "yosys"
        assert dto.is_open_source is True
        assert "synthesis" in dto.supported_stages
        assert len(dto.capabilities) >= 1

    def test_dc_dto(self) -> None:
        registry = get_registry()
        dc = registry.get("dc")
        assert dc is not None
        dto = _tool_to_dto(dc)
        assert dto.vendor == "synopsys"
        assert dto.is_open_source is False
        assert "SNPSLMD_LICENSE_FILE" in dto.license_env_vars

    def test_vivado_dto(self) -> None:
        registry = get_registry()
        vivado = registry.get("vivado")
        assert vivado is not None
        dto = _tool_to_dto(vivado)
        assert "synthesis" in dto.supported_stages
        assert "placement" in dto.supported_stages
        assert "bitstream" in dto.supported_stages


class TestFlowDTO:
    def test_fpga_opensource_dto(self) -> None:
        flow = find_flow("fpga-opensource")
        dto = _flow_to_dto(flow)
        assert dto.flow_id == "fpga-opensource"
        assert dto.domain == "fpga"
        assert len(dto.stages) == 3
        assert dto.stage_order == ["synth", "place", "route"]

    def test_asic_synopsys_dto(self) -> None:
        flow = find_flow("asic-synopsys")
        dto = _flow_to_dto(flow)
        assert dto.domain == "asic"
        assert len(dto.stages) == 3
        stage_ids = [s.stage_id for s in dto.stages]
        assert "synth" in stage_ids
        assert "physical" in stage_ids
        assert "sta" in stage_ids

    def test_all_flows_have_order(self) -> None:
        for flow in BUILTIN_FLOWS:
            dto = _flow_to_dto(flow)
            assert len(dto.stage_order) == len(dto.stages)


class TestCatalogueView:
    def test_all_tools(self) -> None:
        registry = get_registry()
        tools = registry.list_tools()
        view = ToolCatalogueView(
            tools=[_tool_to_dto(t) for t in tools],
            total=len(tools),
        )
        assert view.total >= 13
        tool_names = {t.tool for t in view.tools}
        assert "yosys" in tool_names
        assert "openroad" in tool_names
        assert "dc" in tool_names

    def test_filter_by_category(self) -> None:
        registry = get_registry()
        from app.tools.eda.capability import ToolCategory
        synth_tools = registry.list_by_category(ToolCategory.SYNTHESIS)
        assert len(synth_tools) >= 3  # yosys, dc, genus at minimum

    def test_filter_by_stage(self) -> None:
        registry = get_registry()
        from app.workflow.unified.models import StageKind
        sta_tools = registry.list_by_stage(StageKind.STA)
        tool_names = {t.tool for t in sta_tools}
        assert "opensta" in tool_names
        assert "primetime" in tool_names


class TestFlowListView:
    def test_all_flows(self) -> None:
        flows = list_flows()
        view = FlowListView(
            flows=[_flow_to_dto(f) for f in flows],
            total=len(flows),
        )
        assert view.total == 7

    def test_fpga_flows(self) -> None:
        from app.tools.eda.builtin_flows import FlowDomain, list_flows_by_domain
        flows = list_flows_by_domain(FlowDomain.FPGA)
        assert len(flows) == 3
        ids = {f.flow_id for f in flows}
        assert ids == {"fpga-opensource", "fpga-vivado", "fpga-quartus"}

    def test_asic_flows(self) -> None:
        from app.tools.eda.builtin_flows import FlowDomain, list_flows_by_domain
        flows = list_flows_by_domain(FlowDomain.ASIC)
        # 含 asic-orfs（Phase 12 开源后端链路）。
        assert len(flows) == 4


# ---------------------------------------------------------------------------
# Environment API
# ---------------------------------------------------------------------------


class TestEnvironmentAPI:
    def test_list_environments(self) -> None:
        from app.sandbox.environment import get_environment_registry, register_builtin_environments
        register_builtin_environments()
        registry = get_environment_registry()
        envs = registry.list_environments()
        assert len(envs) >= 4
        ids = {e.environment_id for e in envs}
        assert "cda-eda-simulation" in ids
        assert "cda-eda-backend" in ids

    def test_get_environment(self) -> None:
        from app.sandbox.environment import get_environment_registry, register_builtin_environments
        register_builtin_environments()
        registry = get_environment_registry()
        env = registry.get("cda-eda-simulation")
        assert env is not None
        assert env.toolchain.get_tool("verilator") is not None

    def test_find_by_capability(self) -> None:
        from app.sandbox.environment import get_environment_registry, register_builtin_environments
        register_builtin_environments()
        registry = get_environment_registry()
        envs = registry.find_by_capability("yosys")
        assert len(envs) >= 2  # synthesis + formal + backend

    def test_find_by_tool(self) -> None:
        from app.sandbox.environment import get_environment_registry, register_builtin_environments
        register_builtin_environments()
        registry = get_environment_registry()
        envs = registry.find_by_tool("openroad")
        assert len(envs) >= 1
        assert any(e.environment_id == "cda-eda-backend" for e in envs)

    def test_resource_profiles(self) -> None:
        from app.sandbox.environment import BUILTIN_RESOURCE_PROFILES
        assert len(BUILTIN_RESOURCE_PROFILES) >= 3
        assert "small" in BUILTIN_RESOURCE_PROFILES
        assert "medium" in BUILTIN_RESOURCE_PROFILES
        assert "large" in BUILTIN_RESOURCE_PROFILES

    def test_security_profiles(self) -> None:
        from app.sandbox.environment import BUILTIN_SECURITY_PROFILES
        assert len(BUILTIN_SECURITY_PROFILES) >= 2
        assert "sandbox-strict" in BUILTIN_SECURITY_PROFILES
        strict = BUILTIN_SECURITY_PROFILES["sandbox-strict"]
        assert strict.read_only_rootfs is True
        assert strict.cap_drop_all is True
