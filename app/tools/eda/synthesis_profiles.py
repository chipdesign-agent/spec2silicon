"""综合 Profile 注册与调度。

类似 SimulatorProfile，定义综合工具的配置档案。
Profile 只来自静态登记，请求只能给 profile_id，不能带任意参数。
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.tools.eda.synthesis import SynthesisTarget


class SynthesisProfile(BaseModel):
    """一个综合工具的配置档案。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    profile_id: str
    display_name: str
    tool: str  # "yosys" | "dc" | "genus" | "vivado"
    target: SynthesisTarget
    local_runnable: bool  # 只有 yosys 为 True
    experimental: bool  # 商业工具为 True


#: 内置综合 Profile 目录。
BUILTIN_SYNTHESIS_PROFILES: list[SynthesisProfile] = [
    SynthesisProfile(
        profile_id="yosys-asic",
        display_name="Yosys (ASIC)",
        tool="yosys",
        target=SynthesisTarget.ASIC,
        local_runnable=True,
        experimental=False,
    ),
    SynthesisProfile(
        profile_id="yosys-fpga",
        display_name="Yosys (FPGA)",
        tool="yosys",
        target=SynthesisTarget.FPGA,
        local_runnable=True,
        experimental=False,
    ),
    SynthesisProfile(
        profile_id="dc-asic",
        display_name="Design Compiler (ASIC)",
        tool="dc",
        target=SynthesisTarget.ASIC,
        local_runnable=False,
        experimental=True,
    ),
    SynthesisProfile(
        profile_id="genus-asic",
        display_name="Genus (ASIC)",
        tool="genus",
        target=SynthesisTarget.ASIC,
        local_runnable=False,
        experimental=True,
    ),
    SynthesisProfile(
        profile_id="vivado-fpga",
        display_name="Vivado (FPGA)",
        tool="vivado",
        target=SynthesisTarget.FPGA,
        local_runnable=False,
        experimental=True,
    ),
]

#: profile_id → SynthesisProfile 快速查找表。
_SYNTHESIS_PROFILE_INDEX: dict[str, SynthesisProfile] = {
    p.profile_id: p for p in BUILTIN_SYNTHESIS_PROFILES
}


def find_synthesis_profile(profile_id: str) -> SynthesisProfile:
    """按 profile_id 查找综合 Profile。"""
    profile = _SYNTHESIS_PROFILE_INDEX.get(profile_id)
    if profile is None:
        available = sorted(_SYNTHESIS_PROFILE_INDEX)
        raise KeyError(f"未知的综合 Profile: {profile_id}（可用: {available}）")
    return profile


def list_synthesis_profiles() -> list[SynthesisProfile]:
    """列出所有已注册的综合 Profile。"""
    return list(BUILTIN_SYNTHESIS_PROFILES)


def list_profiles_by_target(target: SynthesisTarget) -> list[SynthesisProfile]:
    """按综合目标筛选 Profile。"""
    return [p for p in BUILTIN_SYNTHESIS_PROFILES if p.target == target]
