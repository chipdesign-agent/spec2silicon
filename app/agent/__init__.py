"""Agent 层：LLM 契约、客户端装配、Spec 来源、设计器与 Debug 策略。

边界（AGENTS.md）：
* EDA 交互不在这里，全部收敛到 :mod:`app.tools.eda`；
* 本层只做"决策/生成"，任何产物都经 Pydantic 校验后才允许进入 State；
* Phase 3 用 :class:`ScriptedLLM` 回放确定性响应；Phase 4 接上 live/record/replay
  真实客户端（:mod:`~app.agent.llm_transport` / :mod:`~app.agent.recording` /
  :mod:`~app.agent.llm_factory`），接口不变。

Phase 3.5 前置模块里接在生产链上的两个（均含"不是安全边界"声明）：
:mod:`~app.agent.provenance`（模式与来源标注）、
:mod:`~app.agent.prompt_guard`（提示词文本防护：入向注入 + 出向凭据）。

另两个 E1/E2（``import_guard`` / ``LLMInputView``）已于 Workspace Phase 2b 删除：
前者依赖的"LLM 生成并落盘 Python"能力从未上线，后者与 :mod:`~app.agent.prompts`
的 ``build_*`` 职责重复且从未接线。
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
from app.agent.llm import ScriptedLLM, StructuredLLM, generate_structured
from app.agent.llm_factory import LLMSelection, build_llm
from app.agent.llm_transport import Endpoint, HttpChatClient, redact
from app.agent.prompt_guard import (
    InjectionFinding,
    assert_clean,
    assert_no_secrets,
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
    "InspectOnlyPolicy",
    "LLMConfigProbe",
    "LLMDebugPolicy",
    "LLMDesigner",
    "LLMProvenance",
    "LLMSelection",
    "RTLDesigner",
    "Recording",
    "RecordingClient",
    "RenderedPrompt",
    "ReplayClient",
    "ScriptedLLM",
    "StructuredLLM",
    "assert_clean",
    "assert_no_secrets",
    "build_llm",
    "build_debug_prompt",
    "build_rtl_prompt",
    "build_spec_prompt",
    "call_fingerprint",
    "extract_systemverilog",
    "generate_structured",
    "guard_untrusted",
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