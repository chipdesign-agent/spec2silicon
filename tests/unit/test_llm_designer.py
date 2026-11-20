"""LLM 设计器测试：只接受完整模块，落盘不覆盖历史版本。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.designers import LLMDesigner, extract_systemverilog
from app.agent.spec_source import load_spec_yaml
from app.errors import DesignGenerationError

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN = load_spec_yaml(REPO_ROOT / "examples" / "fifo" / "spec.yaml")
RTL = "```systemverilog\nmodule fifo (input logic clk);\nendmodule\n```\n"


class CapturingLLM:
    name = "capture"

    def __init__(self, response: str) -> None:
        self.response = response
        self.prompts: list[str] = []

    def generate(self, *, prompt: str, hint: str = "") -> str:
        self.prompts.append(prompt)
        return self.response


def test_extract_accepts_single_block() -> None:
    code = extract_systemverilog(RTL, design="fifo")
    assert code.startswith("module fifo")
    assert code.endswith("\n")


def test_extract_rejects_plain_text() -> None:
    with pytest.raises(DesignGenerationError, match="没有代码块"):
        extract_systemverilog("module fifo; endmodule")


def test_extract_rejects_multiple_blocks() -> None:
    with pytest.raises(DesignGenerationError, match="多个代码块"):
        extract_systemverilog(RTL + RTL, design="fifo")


def test_extract_rejects_placeholders() -> None:
    with pytest.raises(DesignGenerationError, match="占位符"):
        extract_systemverilog(
            "```systemverilog\nmodule fifo;\n// TODO: 实现\nendmodule\n```", design="fifo"
        )


def test_extract_rejects_wrong_module_name() -> None:
    with pytest.raises(DesignGenerationError, match="模块名与规格不一致"):
        extract_systemverilog(RTL, design="uart")


def test_extract_rejects_incomplete_module() -> None:
    with pytest.raises(DesignGenerationError, match="完整模块"):
        extract_systemverilog("```systemverilog\nmodule fifo;\n```", design="fifo")


def test_designer_writes_into_generated_dir(tmp_path: Path) -> None:
    llm = CapturingLLM(RTL)
    designer = LLMDesigner(tmp_path, llm)

    proposal = designer.design(spec=GOLDEN, debug_round=1)

    assert proposal.rtl_relpath.startswith("generated/fifo_")
    assert proposal.rtl_relpath.endswith("_r1.sv")
    assert proposal.source == "llm:capture"
    written = tmp_path / proposal.rtl_relpath
    assert written.is_file()
    assert "module fifo" in written.read_text(encoding="utf-8")
    assert "规格（已通过结构化校验，不得改动）" in llm.prompts[0]
    assert "FR-001" in llm.prompts[0]


def test_designer_never_overwrites_history(tmp_path: Path) -> None:
    designer = LLMDesigner(tmp_path, CapturingLLM(RTL))

    first = designer.design(spec=GOLDEN, debug_round=1)
    second = designer.design(spec=GOLDEN, debug_round=1)

    assert first.rtl_relpath != second.rtl_relpath
    assert second.rtl_relpath.endswith("_v2.sv")
    assert (tmp_path / first.rtl_relpath).is_file()
    assert (tmp_path / second.rtl_relpath).is_file()


def test_designer_rejects_text_without_code_block(tmp_path: Path) -> None:
    designer = LLMDesigner(tmp_path, CapturingLLM("我无法完成这个设计。"))
    with pytest.raises(DesignGenerationError):
        designer.design(spec=GOLDEN, debug_round=1)
    assert not (tmp_path / "generated").exists() or not any(
        (tmp_path / "generated").iterdir()
    )
