"""出向凭据门禁与提示词组装的数据边界（Workspace Phase 2b）。

原 ``tests/unit/test_input_view.py`` 同时测两件东西：``LLMInputView`` 这个从未接线的
抽象，以及若干**只对现役提示词链路才成立**的契约。前者随 :mod:`app.agent.input_view`
一起删除；后者迁到这里，落在真正送模型的 ``build_*`` 上——否则删掉一个死类会顺手
带走一条活的安全断言。

截断与指纹稳定性不在这里重复：前者由 ``test_guard_untrusted_clips_oversized_content``
钉住，后者由 ``tests/unit/test_recording.py`` 钉住。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.prompt_guard import assert_no_secrets
from app.agent.prompts import build_debug_prompt, build_rtl_prompt
from app.agent.spec_source import load_spec_yaml
from app.errors import ChipDesignError, SecretLeakError

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC = load_spec_yaml(REPO_ROOT / "examples" / "fifo" / "spec.yaml")
RTL = REPO_ROOT / "examples" / "fifo" / "rtl" / "fifo.sv"


# ------------------------------------------------------------------ 凭据形态识别

@pytest.mark.parametrize(
    "text",
    [
        "api_key=abcdefgh12345678",
        "Authorization: Bearer abcdefghijklmnop1234",
        "AWS AKIAIOSFODNN7EXAMPLE",
        "password: hunter2hunter2",
        "用 sk-abcdefghijklmnopqrstuvwx 调模型",
    ],
)
def test_assert_no_secrets_fails_closed(text: str):
    with pytest.raises(SecretLeakError):
        assert_no_secrets(text)


def test_clean_text_passes_secret_scan():
    assert_no_secrets("把 full 标志改为由 count 寄存器直接产生")


def test_prompt_gate_is_a_project_error_with_stable_code():
    """挂在运行路径上就必须是可归一化的统一异常，不是裸 ValueError。"""
    assert issubclass(SecretLeakError, ChipDesignError)
    assert SecretLeakError.code == "SECRET_LEAK_DETECTED"
    assert SecretLeakError("").http_status == 422


# ------------------------------------------------------------------ 生产接线（G1）

def _spec_with_secret_in_body():
    """把凭据混进规格正文：这条路不经数据区转义，只有收口层拦得住。"""
    poisoned = SPEC.functional_requirements[0].model_copy(
        update={"statement": "按 api_key=abcdefgh12345678 初始化"}
    )
    return SPEC.model_copy(
        update={"functional_requirements": [poisoned, *list(SPEC.functional_requirements)[1:]]}
    )


def test_secret_smuggled_through_spec_body_is_refused_at_prompt_assembly():
    with pytest.raises(SecretLeakError) as excinfo:
        build_rtl_prompt(_spec_with_secret_in_body())

    assert "疑似凭据" in str(excinfo.value)


def test_secret_in_runtime_log_is_refused_at_prompt_assembly():
    with pytest.raises(SecretLeakError):
        build_debug_prompt(
            SPEC,
            rtl="module fifo; endmodule\n",
            failure_report="env dump: LLM_API_KEY=sk-abcdefghijklmnopqrstuvwx",
        )


def test_prompt_gate_refuses_instead_of_silently_rewriting():
    """只拒不改：静默脱敏会让提示词与录制指纹对不上。"""
    rendered = build_rtl_prompt(SPEC)

    assert_no_secrets(rendered.text, where="提示词")
    assert "FR-001" in rendered.text


@pytest.mark.parametrize(
    "spec_path",
    sorted((REPO_ROOT / "examples").glob("*/spec.yaml")),
    ids=lambda path: path.parent.name,
)
def test_gate_does_not_break_real_prompt_corpus(spec_path: Path):
    """真实语料零误报：接线不得打断既有设计与 Debug 链路。"""
    spec = load_spec_yaml(spec_path)
    rtl_files = sorted(spec_path.parent.rglob("*.sv"))

    build_rtl_prompt(spec, feedback="tests=17 failures=2（results.xml）")
    if rtl_files:
        build_debug_prompt(
            spec,
            rtl=rtl_files[0].read_text(encoding="utf-8", errors="replace"),
            failure_report="AssertionError: full 未在 count==DEPTH 时拉高",
        )


# -------------------------------------------- 从已删除的 LLMInputView 迁来的活契约

#: 这些字段属于 State/运行簿记，出现在外发文本里就是上下文泄漏
_STATE_FIELDS = ("run_id", "ArtifactRef", "workspace", "tokens_left", "stage_history")


def test_rtl_prompt_carries_no_state_bookkeeping():
    """外发的只有规格，不是 State 袋子（原 ``test_view_contains_declared_spec_fields_only``）。"""
    rendered = build_rtl_prompt(SPEC)

    assert "FR-001" in rendered.text and "CC-001" in rendered.text
    for leaked in _STATE_FIELDS:
        assert leaked not in rendered.text, f"提示词不应带出 State 字段：{leaked}"


def test_debug_prompt_carries_no_state_bookkeeping():
    rendered = build_debug_prompt(
        SPEC,
        rtl=RTL.read_text(encoding="utf-8"),
        failure_report="tests=7 failures=1：test_full_flag 在 count==16 后 full 仍为 0",
    )

    for leaked in _STATE_FIELDS:
        assert leaked not in rendered.text, f"Debug 提示词不应带出 State 字段：{leaked}"


def test_every_requirement_and_corner_case_reaches_the_model():
    """规格必须全量渲染：漏一条就是在让模型猜（原 ``test_view_renders_every_corner_case``）。"""
    rtl_prompt = build_rtl_prompt(SPEC).text
    debug_prompt = build_debug_prompt(
        SPEC, rtl="module fifo; endmodule\n", failure_report="failures=1"
    ).text

    for requirement in SPEC.functional_requirements:
        assert requirement.id in rtl_prompt
        assert requirement.id in debug_prompt
    for case in SPEC.corner_cases:
        assert case.id in rtl_prompt
        assert case.id in debug_prompt
