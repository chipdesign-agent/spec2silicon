"""Agent 层：LLM 契约、客户端装配、Spec 来源、设计器与 Debug 策略。

边界（AGENTS.md）：
* EDA 交互不在这里，全部收敛到 :mod:`app.tools.eda`；
* 本层只做"决策/生成"，任何产物都经 Pydantic 校验后才允许进入 State；
* Phase 3 用 :class:`ScriptedLLM` 回放确定性响应；Phase 4 接上 live/record/replay
  真实客户端（:mod:`~app.agent.llm_transport` / :mod:`~app.agent.recording` /
  :mod:`~app.agent.llm_factory`），接口不变。

Phase 3.5 的四个前置模块（含明确的"不是安全边界"声明）：
:mod:`~app.agent.import_guard`（导入白名单）、:mod:`~app.agent.input_view`
（输入视图隔离）、:mod:`~app.agent.provenance`（模式与来源标注）、
:mod:`~app.agent.prompt_guard`（不可信文本防护）。
"""

from app.agent.debug_policy import (
    DebugPolicy,
    DebugProposal,
    InspectOnlyPolicy,
    LLMDebugPolicy,
    render_failure_report,
    strip_bug_hints,
)
from app.agent.designers import (
    DesignProposal,
    ExistingRTLDesigner,
    LLMDesigner,
    RTLDesigner,
    extract_systemverilog,
    write_once_versioned,
)
from app.agent.import_guard import SourceInspection, check_source, inspect_testbench
from app.agent.input_view import InputViewError, LLMInputView, assert_no_secrets
from app.agent.llm import ScriptedLLM, StructuredLLM, generate_structured
from app.agent.llm_factory import LLMSelection, build_llm
from app.agent.llm_transport import Endpoint, HttpChatClient, redact
from app.agent.prompt_guard import (
    InjectionFinding,
    assert_clean,
    guard_untrusted,
    neutralize,
    render_untrusted,
    scan_injection,
)
from app.agent.prompts import (
    RenderedPrompt,
    build_debug_prompt,
    build_rtl_prompt,
    build_spec_prompt,
)
from app.agent.provenance import LLMConfigProbe, LLMProvenance, probe_llm_configuration
from app.agent.recording import Recording, RecordingClient, ReplayClient, call_fingerprint
from app.agent.spec_source import load_spec_yaml, validate_fifo_golden

__all__ = [
    "DebugPolicy",
    "DebugProposal",
    "DesignProposal",
    "Endpoint",
    "ExistingRTLDesigner",
    "HttpChatClient",
    "InjectionFinding",
    "InputViewError",
    "InspectOnlyPolicy",
    "LLMConfigProbe",
    "LLMDebugPolicy",
    "LLMDesigner",
    "LLMInputView",
    "LLMProvenance",
    "LLMSelection",
    "RTLDesigner",
    "Recording",
    "RecordingClient",
    "RenderedPrompt",
    "ReplayClient",
    "ScriptedLLM",
    "SourceInspection",
    "StructuredLLM",
    "assert_clean",
    "assert_no_secrets",
    "build_llm",
    "build_debug_prompt",
    "build_rtl_prompt",
    "build_spec_prompt",
    "call_fingerprint",
    "check_source",
    "extract_systemverilog",
    "generate_structured",
    "guard_untrusted",
    "inspect_testbench",
    "load_spec_yaml",
    "neutralize",
    "probe_llm_configuration",
    "redact",
    "render_failure_report",
    "render_untrusted",
    "scan_injection",
    "strip_bug_hints",
    "validate_fifo_golden",
    "write_once_versioned",
]