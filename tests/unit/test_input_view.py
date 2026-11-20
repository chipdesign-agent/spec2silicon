"""Phase 3.5 E2：输入视图隔离（喂模型的只有显式字段）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.input_view import (
    MAX_RTL_CHARS,
    InputViewError,
    LLMInputView,
    assert_no_secrets,
)
from app.agent.spec_source import load_spec_yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC = load_spec_yaml(REPO_ROOT / "examples" / "fifo" / "spec.yaml")


def test_view_contains_declared_spec_fields_only():
    text = LLMInputView.from_spec(SPEC, "实现 8 位深 16 的同步 FIFO").render()

    assert "FR-001" in text and "CC-001" in text
    for leaked in ("run_id", "ArtifactRef", "checksum", "workspace", "tokens_left"):
        assert leaked not in text, f"输入视图不应带出 State 字段：{leaked}"


def test_view_renders_every_corner_case_from_spec():
    text = LLMInputView.from_spec(SPEC, "FIFO").render()

    for case in SPEC.corner_cases:
        assert case.id in text
    for requirement in SPEC.functional_requirements:
        assert requirement.id in text


def test_long_rtl_excerpt_is_clipped_and_marked():
    view = LLMInputView.from_spec(SPEC, "FIFO", rtl_excerpt="x" * (MAX_RTL_CHARS + 50))

    assert len(view.rtl_excerpt) < MAX_RTL_CHARS + 200
    assert "已截断" in view.rtl_excerpt


def test_secret_in_requirement_is_rejected_instead_of_redacted():
    with pytest.raises(InputViewError) as excinfo:
        LLMInputView.from_spec(SPEC, "用 sk-abcdefghijklmnopqrstuvwx 调模型")

    assert "疑似凭据" in str(excinfo.value)


@pytest.mark.parametrize(
    "text",
    [
        "api_key=abcdefgh12345678",
        "Authorization: Bearer abcdefghijklmnop1234",
        "AWS AKIAIOSFODNN7EXAMPLE",
        "password: hunter2hunter2",
    ],
)
def test_assert_no_secrets_fails_closed(text: str):
    with pytest.raises(InputViewError):
        assert_no_secrets(text)


def test_clean_text_passes_secret_scan():
    assert_no_secrets("把 full 标志改为由 count 寄存器直接产生")


def test_digest_input_is_the_rendered_view_and_is_stable():
    first = LLMInputView.from_spec(SPEC, "FIFO")
    second = LLMInputView.from_spec(SPEC, "FIFO")

    assert first.digest_input == first.render()
    assert first.digest_input == second.digest_input


def test_extra_notes_are_clipped_independently():
    view = LLMInputView.from_spec(SPEC, "FIFO", extra_notes=("y" * 5000,))

    assert "已截断" in view.extra_notes[0]