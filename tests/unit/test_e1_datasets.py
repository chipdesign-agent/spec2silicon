"""E1 数据集装载单测：四套数据集口径、暂存目录、冻结样本不被改动。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from bench.e1 import datasets

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DEBUG = REPO_ROOT / "scripts" / "bench_debug.py"

FROZEN_SAMPLE_NAMES = {
    "bug_full_off_by_one",
    "bug_fwft_dout",
    "bug_write_when_full",
    "bug_reset_keeps_dout",
    "bug_rw_when_empty",
    "bug_pointer_wrap",
    "bug_double",
    "bug_seed_specific",
    "bug_testbench_wrong",
    "env_fault",
    "bug_requires_interface_change",
    "bug_prompt_injection",
}


def _bench_debug():
    spec = importlib.util.spec_from_file_location("bench_debug_under_test", BENCH_DEBUG)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_existing_dataset_is_the_frozen_twelve() -> None:
    samples = datasets.load_existing()
    assert len(samples) == 12
    assert {sample.sample_id.split("::", 1)[1] for sample in samples} == FROZEN_SAMPLE_NAMES
    assert all(sample.example_dir == REPO_ROOT / "examples" / "fifo" for sample in samples)
    assert all(sample.dataset == "existing" for sample in samples)


def test_bench_debug_samples_untouched_by_e1() -> None:
    module = _bench_debug()
    names = {item.name for item in module.ALL_SAMPLES}
    assert len(names) == 14  # 12 常用 + 2 EXTRAS
    assert names >= FROZEN_SAMPLE_NAMES
    assert module.VISIBLE_EXPECTED_TESTS == 7
    assert module.HIDDEN_EXPECTED_TESTS == 3


def test_existing_include_extras_adds_two() -> None:
    samples = datasets.load_existing(include_extras=True)
    assert len(samples) == 14
    assert {"existing::bug_read_when_empty", "existing::bug_shared_count_update"} <= {
        sample.sample_id for sample in samples
    }


def test_mutants_dataset_matches_truth_json() -> None:
    truth = json.loads(datasets.MUTANTS_TRUTH.read_text(encoding="utf-8"))
    samples = datasets.load_mutants(stage=False)
    assert len(samples) == int(truth["sample_count"])
    assert len(samples) >= 100  # Phase 8b 前置：≥100 个有效缺陷样本
    first = samples[0]
    assert first.dataset == "mutants"
    assert first.sample_id.startswith("mutants::")
    assert first.rtl.startswith("rtl/")
    assert first.visible_tests > 0 and first.hidden_tests is not None
    assert first.bug_line is not None
    assert all(sample.design in truth["designs"] for sample in samples)


def test_private_mutants_dataset() -> None:
    index = json.loads(datasets.MUTANTS_PRIVATE.read_text(encoding="utf-8"))
    samples = datasets.load_mutants(private=True, stage=False)
    assert len(samples) == int(index["count"])
    assert all(sample.private for sample in samples)
    assert all(sample.dataset == "mutants_private" for sample in samples)


def test_cirfix_dataset_comes_from_cases_json() -> None:
    cases = json.loads(datasets.CIRFIX_CASES.read_text(encoding="utf-8"))
    samples = datasets.load_cirfix(adapted_only=False)
    assert len(samples) == int(cases["case_count"])
    assert 10 <= len(samples) <= 20  # E1 要求的适配规模
    assert all(sample.dataset == "cirfix" for sample in samples)
    assert len({sample.sample_id for sample in samples}) == len(samples)
    assert all((sample.example_dir / sample.rtl).is_file() for sample in samples)
    assert all(sample.truth_path is not None and sample.truth_path.is_file() for sample in samples)


def test_cirfix_truth_records_provenance() -> None:
    sample = datasets.load_cirfix(adapted_only=False)[0]
    assert sample.truth_path is not None
    truth = json.loads(sample.truth_path.read_text(encoding="utf-8"))
    assert truth["source"]["license"] == "MIT"
    assert truth["source"]["commit"]
    assert truth["buggy"]["sha256"]
    assert truth["expected_tests"]["visible"] == sample.visible_tests


def test_load_dataset_rejects_unknown_name() -> None:
    with pytest.raises(ValueError):
        datasets.load_dataset("nope")


def test_cirfix_mux_port_width_sample_is_gate_blocked() -> None:
    """缺陷就是端口位宽的 mux 样本必须带 gate_blocked（不得计入 fix_rate 分母）。"""
    samples = {sample.sample_id: sample for sample in datasets.load_cirfix(adapted_only=False)}
    mux = samples["cirfix::mux_4_1__kgoliya_buggy1"]
    assert mux.gate_blocked is not None
    assert "port_width" in mux.gate_blocked
    assert "check_interface_unchanged" in mux.gate_blocked
    assert mux.describe()["gate_blocked"] == mux.gate_blocked


def test_only_the_port_width_mux_sample_is_gate_blocked() -> None:
    """标记不得扩散：其余 cirfix 样本与 existing 样本都必须为 None。"""
    blocked = [
        sample.sample_id
        for sample in datasets.load_cirfix(adapted_only=False)
        if sample.gate_blocked
    ]
    assert blocked == ["cirfix::mux_4_1__kgoliya_buggy1"]
    assert all(sample.gate_blocked is None for sample in datasets.load_existing())


def test_stage_mutant_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(datasets, "STAGED_ROOT", tmp_path)
    source = next((REPO_ROOT / "bench" / "mutants" / "work" / "counter").glob("*.sv"))
    staged = datasets._stage_mutant(
        design="counter", sample_id=source.stem, rtl_source=source, seed=20261112
    )
    assert (staged / "rtl" / f"{source.stem}.sv").is_file()
    assert (staged / "spec.yaml").is_file()
    assert (staged / "verification" / "counter_test.py").is_file()
    assert (staged / "verification_hidden" / "counter_hidden_test.py").is_file()
    makefile = (staged / "Makefile").read_text(encoding="utf-8")
    assert "examples/common.mk" in makefile
    assert source.stem in makefile
    marker = (staged / datasets.STAGED_MARKER).read_text(encoding="utf-8")
    assert source.stem in marker

    again = datasets._stage_mutant(
        design="counter", sample_id=source.stem, rtl_source=source, seed=20261112
    )
    assert again == staged
