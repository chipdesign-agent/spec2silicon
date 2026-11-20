"""examples/<design>/spec.yaml 必须与自己的 golden RTL 接口一致。

E1 基线踩过的坑：5 个最小设计（counter / traffic_fsm / rr_arbiter / shiftreg /
handshake_pipe）的 spec 写了 `parameters: WIDTH/GREEN_HOLD/...`，但 RTL 是固定位宽
实现、根本没有 parameter。`InterfaceContract.check` 一条一条核对 spec 参数，
于是**每个补丁**都被拒成 `INTERFACE_CHANGED`（"缺少 WIDTH"），mutants 与
mutants_private 的 fix_rate 恒为 0——看起来像模型能力问题，其实规格写错了。

这里的测试锁住"spec ↔ golden RTL"的一致性：以后谁再给 spec 加 RTL 里不存在的
parameter（或改端口方向/位宽），会先在这里失败，而不是等到跑 40 个样本之后。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.patches import contract_from_spec, extract_interface
from app.agent.spec_source import load_spec_yaml

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"

DESIGNS = sorted({path.parent.parent.name for path in EXAMPLES.glob("*/rtl/*.sv")})


def test_designs_found() -> None:
    # 至少覆盖 5 个最小设计 + fifo；漏了就说明 glob 约定变了
    assert {"counter", "traffic_fsm", "rr_arbiter", "shiftreg", "handshake_pipe", "fifo"} <= set(
        DESIGNS
    )


@pytest.mark.parametrize("design", DESIGNS)
def test_golden_rtl_satisfies_own_spec(design: str) -> None:
    example_dir = EXAMPLES / design
    spec = load_spec_yaml(example_dir / "spec.yaml")
    rtl = next(iter(sorted((example_dir / "rtl").glob("*.sv"))))
    interface = extract_interface(rtl.read_text(encoding="utf-8"))

    # 修复既有 RTL 时不做 design 名比对（CirFix 的目录名不是 module 名），
    # 但端口方向/位宽与参数必须成立——否则每次补丁都会被拒。
    contract_from_spec(spec).check(interface, require_design_name=False)


@pytest.mark.parametrize("design", DESIGNS)
def test_fixed_width_designs_declare_no_parameters(design: str) -> None:
    """没有 parameter 的 RTL 不能在 spec 里声明参数。"""
    example_dir = EXAMPLES / design
    spec = load_spec_yaml(example_dir / "spec.yaml")
    rtl = next(iter(sorted((example_dir / "rtl").glob("*.sv"))))
    interface = extract_interface(rtl.read_text(encoding="utf-8"))
    if interface.parameters:
        return
    assert dict(spec.parameters) == {}, (
        f"{design}: spec 声明了 {dict(spec.parameters)}，但 RTL 没有 parameter；"
        "接口契约会把每个补丁都拒成 INTERFACE_CHANGED"
    )
