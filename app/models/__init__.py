"""结构化数据模型（Pydantic v2）。"""

from app.models.enums import (
    ArtifactKind,
    FailureKind,
    IsolationMode,
    LLMMode,
    Phase,
    RunStatus,
    ToolStatus,
    Verdict,
)

__all__ = [
    "ArtifactKind",
    "FailureKind",
    "IsolationMode",
    "LLMMode",
    "Phase",
    "RunStatus",
    "ToolStatus",
    "Verdict",
]
