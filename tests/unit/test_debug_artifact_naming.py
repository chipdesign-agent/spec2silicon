"""修复产物的文件名不能随调试轮次增长。

E1 基线踩过的坑：第 N 轮修复的输入是第 N-1 轮生成的 RTL，文件名模板把整个
stem 再前缀一遍，于是

    round1: <design>_<orig>_<digest>_dbg1_r1.sv
    round2: <design>_<design>_<orig>_<digest>_dbg1_r1_<digest>_dbg2_r1.sv

CirFix 的长样本名两轮之后就超过 ``ArtifactRef.name`` 的 128 字符上限，
pydantic 直接抛 ``string_too_long``，样本 exit=1 且**不写 JSON 摘要**，
在基准里显示成一条 UNKNOWN / 崩溃（真实原因是我们的命名 bug，不是模型）。

这里锁住：轮次增长时文件名长度不变，且不重复设计名前缀。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agent.debug_policy import _source_tag, debug_rtl_filename
from app.agent.spec_source import load_spec_yaml
from app.tools.eda.cocotb_runner import ARTIFACT_NAME_LIMIT, artifact_name

ROOT = Path(__file__).resolve().parents[2]
CIRFIX_SPEC = ROOT / "examples" / "cirfix_decoder_3_to_8_buggy_num" / "spec.yaml"
CIRFIX_RTL = "rtl/cirfix_decoder_3_to_8_buggy_num_decoder_3to8_buggy.v"


@pytest.fixture(scope="module")
def cirfix_spec():
    return load_spec_yaml(CIRFIX_SPEC)


def test_source_tag_strips_generated_chain() -> None:
    one = "cirfix_decoder_3_to_8_buggy_num_decoder_3to8_buggy_fe063e76a3a9_dbg1_r1"
    assert _source_tag(one) == "cirfix_decoder_3_to_8_buggy_num_decoder_3to8_buggy"

    two = f"{one}_fe063e76a3a9_dbg2_r1"
    assert _source_tag(two) == "cirfix_decoder_3_to_8_buggy_num_decoder_3to8_buggy"


def test_source_tag_keeps_plain_stem() -> None:
    assert _source_tag("rtl/fifo_bug_full_off_by_one.sv") == "fifo_bug_full_off_by_one"
    assert _source_tag("") == "rtl"


def test_round_two_name_does_not_grow(cirfix_spec) -> None:
    name1 = debug_rtl_filename(cirfix_spec, CIRFIX_RTL, 1)
    name2 = debug_rtl_filename(cirfix_spec, f"generated/{name1}", 2)
    name3 = debug_rtl_filename(cirfix_spec, f"generated/{name2}", 3)

    assert len(name2) == len(name1)
    assert len(name3) == len(name1)
    assert name1.count(cirfix_spec.design) == 1
    assert name2.count(cirfix_spec.design) == 1


def test_artifact_name_fits_limit(cirfix_spec) -> None:
    name1 = debug_rtl_filename(cirfix_spec, CIRFIX_RTL, 1)
    name2 = debug_rtl_filename(cirfix_spec, f"generated/{name1}", 2)

    for stem in (name1, name2):
        full = artifact_name(cirfix_spec.design, stem.removesuffix(".sv"), "results")
        assert len(full) <= ARTIFACT_NAME_LIMIT < 128


def test_artifact_name_clamps_long_input() -> None:
    long_name = artifact_name("design", "x" * 300, "results")
    assert len(long_name) <= ARTIFACT_NAME_LIMIT
    # 同名输入必须稳定（不能每次跑出不同名字）
    assert long_name == artifact_name("design", "x" * 300, "results")
    # 短名字保持原样
    assert artifact_name("fifo", "fifo", "results") == "fifo_fifo_results"
