"""State 与 reducer 测试：追加语义要能被 LangGraph 真实接受。"""

from __future__ import annotations

import pytest

from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, Phase, RunStatus
from app.state.main import HistoryEvent, MainState, initial_state
from app.state.reducers import append_unique, merge_artifacts

CHECKSUM = "sha256:" + "c" * 64


def _ref(version: int, name: str = "rtl") -> ArtifactRef:
    return ArtifactRef(
        run_id="run-1",
        name=name,
        version=version,
        filename="fifo.sv",
        checksum=CHECKSUM,
        size_bytes=1,
        media_type="text/x-systemverilog",
        kind=ArtifactKind.RTL,
    )


def test_merge_artifacts_dedupes_by_uri_and_keeps_order():
    first = _ref(1)
    second = _ref(2)

    merged = merge_artifacts([first], [first, second])

    assert merged == [first, second]


def test_merge_artifacts_handles_none_like_empty_lists():
    ref = _ref(1)
    assert merge_artifacts([], [ref]) == [ref]
    assert merge_artifacts([ref], []) == [ref]


def test_append_unique_uses_business_key():
    reducer = append_unique(lambda event: event.node)
    a = HistoryEvent(node="spec", phase=Phase.PHASE_1, summary="first")
    b = HistoryEvent(node="spec", phase=Phase.PHASE_1, summary="second")
    c = HistoryEvent(node="rtl", phase=Phase.PHASE_1, summary="third")

    assert reducer([a], [b, c]) == [a, c]


def test_initial_state_has_required_defaults():
    state = initial_state("build a sync fifo")

    assert state["run_id"].startswith("run-")
    assert state["status"] is RunStatus.PENDING
    assert state["phase"] is Phase.PHASE_1
    assert state["retries"] == 0
    assert state["max_retries"] == 2
    assert state["artifacts"] == []
    assert state["history"] == []


@pytest.mark.parametrize("bad", ["", "   "])
def test_initial_state_rejects_blank_requirement(bad: str):
    with pytest.raises(ValueError):
        initial_state(bad)


def test_initial_state_rejects_negative_max_retries():
    with pytest.raises(ValueError):
        initial_state("fifo", max_retries=-1)


def test_langgraph_accepts_main_state_and_applies_reducers():
    from langgraph.graph import END, START, StateGraph

    def spec_node(state: MainState) -> dict:
        return {
            "artifacts": [_ref(1)],
            "history": [HistoryEvent(node="spec", phase=Phase.PHASE_1, summary="spec ready")],
        }

    def rtl_node(state: MainState) -> dict:
        return {
            "artifacts": [_ref(2)],
            "history": [HistoryEvent(node="rtl", phase=Phase.PHASE_1, summary="rtl drafted")],
        }

    graph = StateGraph(MainState)
    graph.add_node("spec", spec_node)
    graph.add_node("rtl", rtl_node)
    graph.add_edge(START, "spec")
    graph.add_edge("spec", "rtl")
    graph.add_edge("rtl", END)
    compiled = graph.compile()

    result = compiled.invoke(initial_state("build a sync fifo", run_id="run-graph-1"))

    assert [ref.version for ref in result["artifacts"]] == [1, 2]
    assert [event.node for event in result["history"]] == ["spec", "rtl"]
    assert result["run_id"] == "run-graph-1"
