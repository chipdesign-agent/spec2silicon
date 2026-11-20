"""主图与子图内部路由：纯函数，不碰 IO、不碰 LLM，便于穷举单测。

主图连接约定：

* ``spec`` → ``design`` 或 END（规格阶段失败时直接结束，状态为 BLOCKED）
* ``clarify`` → ``design`` 或 END（人工澄清中止 / 未启用时为直通节点）
* ``design`` → ``verify`` / ``debug`` / ``finalize``（设计阶段失败无 RTL 可调试，直接收口）
* ``verify`` → ``finalize``（results.xml 判定 PASS）或 ``debug``
* ``debug`` → ``verify``（策略给出修复且未到上限）或 ``finalize``

子图内部约定：某一步以"阻塞记录"结束（``status`` 为 FAILED/BLOCKED/NOT_INSTALLED）时，
子图立刻短路到 END，不用残缺输入继续执行后续步骤。
"""

from __future__ import annotations

from typing import Literal

from app.models.enums import RunStatus, Verdict
from app.state.main import MainState
from app.state.subgraphs import RTLDesignState, VerificationState

AfterSpec = Literal["design", "__end__"]
AfterClarify = Literal["design", "__end__"]
AfterDesign = Literal["verification", "debug", "finalize"]
AfterVerification = Literal["finalize", "debug"]
AfterDebug = Literal["verification", "finalize"]
DesignNext = Literal["lint", "__end__"]
VerificationNext = Literal["lint", "simulate", "__end__"]

#: 一旦出现即表示"本阶段已无法继续"
TERMINAL_STATUSES = frozenset(
    {RunStatus.FAILED, RunStatus.BLOCKED, RunStatus.NOT_INSTALLED}
)


def _terminated(state: MainState | RTLDesignState | VerificationState) -> bool:
    return state.get("status") in TERMINAL_STATUSES


def route_after_spec(state: MainState) -> AfterSpec:
    if _terminated(state):
        return "__end__"
    if state.get("spec") is None or state.get("spec_ref") is None:
        return "__end__"
    return "design"


def route_after_clarify(state: MainState) -> AfterClarify:
    """人工澄清被中止（status 终态）或规格丢失时直接收口，不再进入设计。"""
    if _terminated(state) or state.get("spec") is None:
        return "__end__"
    return "design"


def route_after_design(state: MainState) -> AfterDesign:
    """设计阶段失败（无 RTL）直接收口；lint 缺失或有错都进调试。"""
    if _terminated(state):
        return "finalize"
    lint = state.get("lint")
    if lint is None:
        return "debug"
    return "verification" if lint.clean else "debug"


def route_after_verification(state: MainState) -> AfterVerification:
    simulation = state.get("simulation")
    if simulation is None:
        # 没有 results.xml 就没有结论：配置/工具阻塞直接收口，其余进调试记录现场
        return "finalize" if _terminated(state) else "debug"
    return "finalize" if simulation.verdict is Verdict.PASS else "debug"


def route_after_debug(state: MainState) -> AfterDebug:
    """``retries`` 直接数"已经真正发生的 retry 次数"（0 起），
    因此 ``max_retries=N`` 表示最多 N 次重试（N=0 时一次都不重试）。

    ``debug.propose`` 已经按预算把超额的 retry 降成 give_up，这里的预算判断
    是第二道防线（路由不依赖策略自律）。
    """
    retries = int(state.get("retries", 0))
    max_retries = int(state.get("max_retries", 0))
    wants_retry = state.get("debug_next_action") == "retry"
    # 被批准的重试一定已经把 retries +1，所以这里要求 0 < retries <= max_retries
    if wants_retry and 0 < retries <= max_retries:
        return "verification"
    return "finalize"


def route_design_internal(state: RTLDesignState) -> DesignNext:
    """子图内部：设计阶段短路后不再 lint（没有 RTL 可检查）。"""
    if _terminated(state) or not state.get("rtl_relpath"):
        return "__end__"
    return "lint"


def route_verification_internal(state: VerificationState) -> VerificationNext:
    """子图内部：测试登记被阻塞（缺测试 / checksum 变化）时不再 lint / 仿真。"""
    if _terminated(state) or not state.get("testbench_checksum"):
        return "__end__"
    return "lint"


def route_verification_after_lint(state: VerificationState) -> VerificationNext:
    """lint 未通过就不仿真：仿真只会因为编译失败而拿不到 ``results.xml``。

    本步也保证 retry 后的新 RTL 带**最新** lint 证据（设计阶段的 lint 对应旧版本 RTL）。
    """
    lint = state.get("lint")
    if _terminated(state) or lint is None or not lint.clean:
        return "__end__"
    return "simulate"