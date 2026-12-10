"""一次性冒烟：确认 asic-orfs flow 与 orfs 能力注册可导入并通过校验。"""
from __future__ import annotations

from app.tools.eda.builtin_flows import ASIC_ORFS_FLOW, find_flow, list_flows_by_domain
from app.tools.eda.capability import get_registry
from app.tools.eda.flow_definition import FlowDomain
from app.tools.eda.tool_registrations import ORFS_REGISTRATION, register_builtin_tools
from app.workflow.unified.models import StageKind

print("order", ASIC_ORFS_FLOW.topological_order())
print("by_domain", [f.flow_id for f in list_flows_by_domain(FlowDomain.ASIC)])
print("find", find_flow("asic-orfs").display_name)
print("stages", [s.value for s in ORFS_REGISTRATION.supported_stages])
print("targets", [t.value for t in ORFS_REGISTRATION.supported_targets])

register_builtin_tools()
register_builtin_tools()  # 幂等：重复注册不得抛错

registry = get_registry()
print("orfs_in_registry", registry.get("orfs") is not None)
for stage in (StageKind.SYNTHESIS, StageKind.FLOORPLAN, StageKind.PLACEMENT,
              StageKind.CTS, StageKind.ROUTING, StageKind.OPENROAD):
    print("by_stage", stage.value, sorted(t.tool for t in registry.list_by_stage(stage)))
