"""v2 路由纯函数：只看 State 里已落盘的阶段记录，不做任何 IO。"""
from __future__ import annotations

from typing import Any, Literal

from app.workflow.v2.state import StageRecordV2


def latest_record(state: dict[str, Any], stage: str) -> StageRecordV2 | None:
    selected: StageRecordV2 | None = None
    for record in state.get("history", ()):
        if record.stage != stage:
            continue
        if selected is None or record.attempt > selected.attempt:
            selected = record
    return selected


def route_after_spec(state: dict[str, Any]) -> Literal["design", "finalize"]:
    return "design" if state.get("specification") is not None else "finalize"


def route_design_to_lint(state: dict[str, Any]) -> Literal["lint", "end"]:
    record = latest_record(state, "design")
    return "lint" if record is not None and record.status == "PASSED" else "end"


def route_after_design_subgraph(state: dict[str, Any]) -> Literal["verify", "finalize"]:
    if state.get("rtl") is None:
        return "finalize"
    lint = latest_record(state, "lint")
    return "verify" if lint is not None and lint.status == "PASSED" else "finalize"


def route_visible_to_hidden(state: dict[str, Any]) -> Literal["hidden", "end"]:
    record = latest_record(state, "visible")
    return "hidden" if record is not None and record.status == "PASSED" else "end"


def route_after_verification(
    state: dict[str, Any],
) -> Literal["debug", "eda", "finalize"]:
    attempt = int(state.get("attempt", 0))
    hidden = latest_record(state, "hidden")
    if hidden is not None and hidden.attempt == attempt:
        # 隐藏失败不回喂模型，也不拿未通过的候选去跑 EDA。
        if hidden.status == "PASSED" and state.get("eda_stages"):
            return "eda"
        return "finalize"
    visible = latest_record(state, "visible")
    if visible is not None and visible.status == "PASSED":
        return "finalize"
    return "debug"


def route_gate_to_patch(state: dict[str, Any]) -> Literal["patch", "end"]:
    return "patch" if state.get("debug_next_action") == "retry" else "end"


def route_after_debug(state: dict[str, Any]) -> Literal["design", "finalize"]:
    return "design" if state.get("debug_next_action") == "retry" else "finalize"
