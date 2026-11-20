"""缺陷 2 回归：需求文案必须属于该设计自己，不得混入 FIFO 专有描述。

历史上 ``--requirement`` 的默认值是 FIFO 文案，被写进了所有设计的 Report（以及在
``--llm-spec`` 时进入规格生成提示词）。现在改成按设计取 ``spec.functional_requirements``，
取不到显式报错。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from app.agent.prompts import build_debug_prompt
from app.agent.spec_source import load_spec_yaml
from app.errors import ConfigurationError

REPO_ROOT = Path(__file__).resolve().parents[2]

#: FIFO 专有文案：出现在别的设计里就说明"传错了数据"
FIFO_TOKENS = ("FIFO", "fifo", "wr_en", "rd_en", "DEPTH=16")

DESIGNS = (
    "counter",
    "traffic_fsm",
    "rr_arbiter",
    "shiftreg",
    "handshake_pipe",
    "cirfix_decoder_3_to_8_buggy_var",
)


def _run_workflow_module():
    spec = importlib.util.spec_from_file_location(
        "run_workflow_mod", REPO_ROOT / "scripts" / "run_workflow.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_workflow_mod"] = module
    spec.loader.exec_module(module)
    return module


def _first_rtl(design_dir: Path) -> str:
    # CirFix 样本是 Verilog-95 的 .v，其余设计是 SystemVerilog 的 .sv
    candidates = sorted((design_dir / "rtl").glob("*.sv")) + sorted(
        (design_dir / "rtl").glob("*.v")
    )
    return candidates[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("design", DESIGNS)
def test_requirement_from_spec_is_design_specific(design: str) -> None:
    module = _run_workflow_module()
    design_dir = REPO_ROOT / "examples" / design
    spec = load_spec_yaml(design_dir / "spec.yaml")

    text = module.requirement_from_spec(design_dir / "spec.yaml")

    assert spec.functional_requirements[0].statement[:20] in text
    for token in FIFO_TOKENS:
        assert token not in text, f"{design} 的需求文案混入了 FIFO 专有词 {token!r}"


@pytest.mark.parametrize("design", DESIGNS)
def test_debug_prompt_is_design_specific(design: str) -> None:
    design_dir = REPO_ROOT / "examples" / design
    spec = load_spec_yaml(design_dir / "spec.yaml")

    rendered = build_debug_prompt(
        spec, rtl=_first_rtl(design_dir), failure_report="tests=7 failures=1"
    )

    for token in FIFO_TOKENS:
        assert token not in rendered.text, f"{design} 的 debug 提示词混入了 {token!r}"
    assert spec.functional_requirements[0].statement[:20] in rendered.text


def test_requirement_from_spec_missing_file_errors(tmp_path: Path) -> None:
    module = _run_workflow_module()
    with pytest.raises(ConfigurationError) as excinfo:
        module.requirement_from_spec(tmp_path / "no-such-spec.yaml")
    assert "拒绝回落默认文案" in str(excinfo.value)


def test_no_default_fifo_requirement_constant() -> None:
    """默认文案常量必须彻底删除：留着就一定会有人再接回去。"""
    module = _run_workflow_module()
    assert not hasattr(module, "DEFAULT_REQUIREMENT")
