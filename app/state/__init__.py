"""State 定义与 reducer。"""

from app.state.main import (
    DebugAttempt,
    ErrorRecord,
    HistoryEvent,
    MainState,
    initial_state,
    new_run_id,
)
from app.state.reducers import append_unique, last_write_wins, merge_artifacts
from app.state.subgraphs import DebugState, RTLDesignState, VerificationState

__all__ = [
    "DebugAttempt",
    "DebugState",
    "ErrorRecord",
    "HistoryEvent",
    "MainState",
    "RTLDesignState",
    "VerificationState",
    "append_unique",
    "initial_state",
    "last_write_wins",
    "merge_artifacts",
    "new_run_id",
]
