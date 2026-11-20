"""`scripts/bench_debug.py` 的 summary 口径（与 `bench/e1/metrics.py` 对齐）。

重点守住一条：可见通过但 `rounds=0` 且 `llm_calls=0` 的运行是“测试集盲区”，
不进隐藏集过拟合的分母；`rounds=-1`（未知）则**不能**被当成“没叫模型”。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DEBUG = REPO_ROOT / "scripts" / "bench_debug.py"


def _module():
    spec = importlib.util.spec_from_file_location("bench_debug_summary", BENCH_DEBUG)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _entry(
    *,
    name: str,
    visible_pass: bool,
    hidden_pass: bool | None,
    rounds: int,
    llm_calls: int,
    edit_ratio: float | None = 0.05,
) -> dict[str, object]:
    return {
        "sample": name,
        "tier": "fixable",
        "visible_pass": visible_pass,
        "hidden_pass": hidden_pass,
        "rounds": rounds,
        "llm_calls": llm_calls,
        "patches": {"edit_ratio": edit_ratio},
        "tokens_in": 10,
        "tokens_out": 20,
        "wall_seconds": 1.0,
    }


def test_no_model_call_run_is_excluded_from_overfit_denominator() -> None:
    module = _module()
    summary = module.summarize(
        [
            _entry(name="blind", visible_pass=True, hidden_pass=False, rounds=0, llm_calls=0),
            _entry(
                name="real-overfit", visible_pass=True, hidden_pass=False, rounds=2, llm_calls=2
            ),
            _entry(name="fixed", visible_pass=True, hidden_pass=True, rounds=1, llm_calls=1),
        ]
    )
    assert summary["hidden_overfit_denominator"] == 2
    assert summary["hidden_overfit"] == 1
    assert summary["visible_pass_without_llm_calls"] == 1


def test_rounds_negative_one_is_not_treated_as_no_model_call() -> None:
    module = _module()
    summary = module.summarize(
        [_entry(name="unknown", visible_pass=True, hidden_pass=None, rounds=-1, llm_calls=0)]
    )
    assert summary["visible_pass_without_llm_calls"] == 0
    assert summary["hidden_overfit_denominator"] == 1
    assert summary["hidden_overfit"] == 0


def test_counts_stay_consistent_when_only_blind_runs_are_visible_pass() -> None:
    module = _module()
    summary = module.summarize(
        [_entry(name="blind", visible_pass=True, hidden_pass=False, rounds=0, llm_calls=0)]
    )
    assert summary["hidden_overfit_denominator"] == 0
    assert summary["hidden_overfit"] == 0
    assert summary["visible_pass_without_llm_calls"] == 1
