"""失败归因（Phase 5.5）：把"失败了"分成 RTL / 测试台 / 环境 / 接口 / 未知。

为什么需要它：Debug 的可信度不只是"改完能过"，还包括"改对了地方"。一个把
"测试台期望写错"当成 RTL 缺陷去修的系统，会把**正确的 RTL 改坏**，而可见测试
还会变绿——这比不修更危险。所以归因必须是确定性的规则，不能交给模型自述。

规则（按顺序短路，全部只依赖真实运行证据）：

1. ``failure_kind == TOOL_ERROR`` 或 counts.tests == 0  → ``ENVIRONMENT``
   工具不可用/仿真根本没跑起来，任何 RTL 改动都无从谈起。
2. 提供了对照运行（同一测试台 + golden RTL）且**对照也失败** → ``TESTBENCH``
   被测 RTL 换成 golden 仍然失败，说明问题在测试期望或测试台本身，不在 RTL。
   对照跑不出 results.xml（连 golden 都编不过）→ ``UNKNOWN``（无法归因，不猜）。
3. 当前 RTL 的端口/参数已与 ``interface_contract`` 不符，或所有被拒补丁的原因都是
   ``INTERFACE_CHANGED`` → ``INTERFACE``
   缺陷无法在不改端口的约束下修复。注意第 1 类证据来自对 RTL 文本的确定性解析
   （:func:`app.agent.patches.extract_interface`），不是模型自述。
4. 其余 → ``RTL_LOGIC``。

本模块是纯函数：不跑仿真、不读文件，对照运行由调用方（bench / 节点）注入。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

FailureCategory = Literal["RTL_LOGIC", "TESTBENCH", "ENVIRONMENT", "INTERFACE", "UNKNOWN"]


@dataclass(frozen=True)
class ControlRun:
    """用 golden RTL 在同一测试台下跑一次的对照结果（必须来自真实 results.xml）。"""

    ran: bool
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class Classification:
    category: FailureCategory
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {"category": self.category, "reason": self.reason}


def classify_failure(
    *,
    failure_kind: str,
    tests: int,
    control: ControlRun | None = None,
    rejection_codes: Sequence[str] = (),
    interface_violation: bool = False,
) -> Classification:
    """按真实证据给出失败类别（规则见模块文档，顺序即优先级）。"""
    if failure_kind == "tool_error" or tests == 0:
        return Classification(
            category="ENVIRONMENT",
            reason=(
                f"工具/环境问题：failure_kind={failure_kind}、tests={tests}"
                "（仿真未产生有效结果，不改 RTL）"
            ),
        )
    if control is not None and not control.ran:
        return Classification(
            category="UNKNOWN",
            reason=f"对照运行（golden RTL）没能产出 results.xml：{control.detail}",
        )
    if control is not None and not control.passed:
        return Classification(
            category="TESTBENCH",
            reason=(
                "对照运行失败：golden RTL 在同一测试台下同样不通过，"
                f"问题在测试台/期望而不是被测 RTL（{control.detail}）"
            ),
        )
    if interface_violation:
        return Classification(
            category="INTERFACE",
            reason="当前 RTL 的端口/参数已与 interface_contract 不符，修复必须改接口，被契约禁止",
        )
    codes = [code for code in rejection_codes if code]
    if codes and all(code == "INTERFACE_CHANGED" for code in codes):
        return Classification(
            category="INTERFACE",
            reason=f"全部 {len(codes)} 轮补丁都因改动接口被拒：{', '.join(codes)}",
        )
    return Classification(
        category="RTL_LOGIC",
        reason=f"失败来自 RTL 行为（failure_kind={failure_kind}、tests={tests}）",
    )
